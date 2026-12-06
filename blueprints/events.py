import csv
import io
import json
import os
import uuid
from datetime import datetime, date

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash,
    abort, current_app, Response, send_file,
)
from flask_login import login_required, current_user
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import text, inspect
from werkzeug.utils import secure_filename

from extensions import db
from models import Event, EventRegistration, EventSubEvent, User
from utils.decorators import role_required

bp = Blueprint("events", __name__)


# ---------------------------------------------------------------------------
# Schema migration — runs once per process when blueprint is registered
# ---------------------------------------------------------------------------

@bp.record_once
def _register_schema_upgrade(state):
    with state.app.app_context():
        _ensure_schema()


def _ensure_schema():
    """Idempotent in-place migration for multi-day + sub-event columns."""
    try:
        insp = inspect(db.engine)

        # 1. events.end_date
        ev_cols = {c["name"] for c in insp.get_columns("events")}
        if "end_date" not in ev_cols:
            with db.engine.begin() as conn:
                conn.execute(text("ALTER TABLE events ADD COLUMN end_date DATE"))

        # 2. attendance_logs.attendance_date / sub_event_id
        att_cols = {c["name"] for c in insp.get_columns("attendance_logs")}
        if "attendance_date" not in att_cols:
            with db.engine.begin() as conn:
                conn.execute(text("ALTER TABLE attendance_logs ADD COLUMN attendance_date DATE"))
        if "sub_event_id" not in att_cols:
            with db.engine.begin() as conn:
                conn.execute(text("ALTER TABLE attendance_logs ADD COLUMN sub_event_id INTEGER"))

        # 3. Backfill attendance_date for existing rows
        with db.engine.begin() as conn:
            conn.execute(text("""
                UPDATE attendance_logs
                SET attendance_date = COALESCE(
                    DATE(time_in),
                    (SELECT event_date FROM events WHERE events.id = attendance_logs.event_id)
                )
                WHERE attendance_date IS NULL
            """))

        # 4. Recreate table if old (event_id, student_id) unique constraint is still present
        with db.engine.begin() as conn:
            create_sql = conn.execute(text(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='attendance_logs'"
            )).scalar() or ""
        needs_recreate = "uq_event_student_day" not in create_sql

        if needs_recreate:
            with db.engine.begin() as conn:
                conn.execute(text("PRAGMA foreign_keys=OFF"))
                conn.execute(text("ALTER TABLE attendance_logs RENAME TO attendance_logs_old"))
                conn.execute(text("""
                    CREATE TABLE attendance_logs (
                        id INTEGER NOT NULL,
                        event_id INTEGER NOT NULL,
                        student_id INTEGER NOT NULL,
                        time_in DATETIME,
                        time_out DATETIME,
                        status VARCHAR(10) DEFAULT 'PRESENT',
                        verified_by INTEGER,
                        face_verified BOOLEAN DEFAULT 0,
                        location_verified BOOLEAN DEFAULT 0,
                        latitude FLOAT,
                        longitude FLOAT,
                        distance_m INTEGER,
                        verification_source VARCHAR(20) DEFAULT 'MANUAL',
                        attendance_date DATE,
                        sub_event_id INTEGER,
                        PRIMARY KEY (id),
                        FOREIGN KEY(event_id) REFERENCES events (id),
                        FOREIGN KEY(student_id) REFERENCES users (id),
                        FOREIGN KEY(verified_by) REFERENCES users (id),
                        FOREIGN KEY(sub_event_id) REFERENCES event_sub_events (id),
                        CONSTRAINT uq_event_student_day UNIQUE (event_id, student_id, attendance_date)
                    )
                """))
                conn.execute(text("""
                    INSERT INTO attendance_logs (
                        id, event_id, student_id, time_in, time_out, status, verified_by,
                        face_verified, location_verified, latitude, longitude, distance_m,
                        verification_source, attendance_date, sub_event_id
                    )
                    SELECT
                        id, event_id, student_id, time_in, time_out, status, verified_by,
                        face_verified, location_verified, latitude, longitude, distance_m,
                        verification_source, attendance_date, sub_event_id
                    FROM attendance_logs_old
                """))
                conn.execute(text("DROP TABLE attendance_logs_old"))
                conn.execute(text("PRAGMA foreign_keys=ON"))

        db.session.commit()
    except Exception as exc:  # pragma: no cover
        db.session.rollback()
        print(f"[schema-upgrade] {exc}")


# ---------------------------------------------------------------------------
# Upload helpers
# ---------------------------------------------------------------------------

ALLOWED_UPLOAD_EXT = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".jpg", ".jpeg", ".png"}
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 10


def _allowed_upload(filename: str) -> bool:
    return any(filename.lower().endswith(ext) for ext in ALLOWED_UPLOAD_EXT)


def _save_uploads(files, event_id: int):
    if not files:
        return []
    base_dir = os.path.join(
        current_app.root_path, "static", "uploads", "proposals", str(event_id)
    )
    os.makedirs(base_dir, exist_ok=True)
    saved = []
    for f in files[:MAX_FILES]:
        if not f or not f.filename:
            continue
        if not _allowed_upload(f.filename):
            continue
        safe_name = secure_filename(f.filename)
        if not safe_name:
            continue
        stored_name = f"{uuid.uuid4().hex[:10]}_{safe_name}"
        dest = os.path.join(base_dir, stored_name)
        f.save(dest)
        size = os.path.getsize(dest)
        if size > MAX_FILE_BYTES:
            os.remove(dest)
            continue
        saved.append({
            "name": f.filename,
            "stored": stored_name,
            "size": size,
            "url": url_for(
                "static",
                filename=f"uploads/proposals/{event_id}/{stored_name}",
            ),
        })
    return saved


# ---------------------------------------------------------------------------
# Attendance management helpers
# ---------------------------------------------------------------------------

def _can_manage_attendance(ev):
    if current_user.role in ("SSG", "SAS"):
        return True
    if current_user.role == "CLUB" and ev.organizer_id == current_user.id:
        return True
    return False


def _count_ssg_buckets(events):
    today = date.today()
    upcoming = ongoing = completed = 0
    for ev in events:
        if not ev.event_date:
            continue
        end = ev.effective_end_date
        if ev.event_date > today:
            upcoming += 1
        elif end and end < today:
            completed += 1
        else:
            ongoing += 1
    return upcoming, ongoing, completed


def _target_population(ev):
    registrations = (
        EventRegistration.query
        .filter_by(event_id=ev.id)
        .filter(EventRegistration.status != "CANCELLED")
        .all()
    )
    if registrations:
        target_ids = {r.student_id for r in registrations}
        users = User.query.filter(User.id.in_(target_ids)).all()
        label = "registered students"
    else:
        users = User.query.filter_by(role="STUDENT").all()
        label = "all active students (no prior registration required)"
    return users, label


def _absent_students(ev, day=None):
    """Students absent for a given day (or across all days if day=None)."""
    logs = list(ev.attendance_logs)
    if day is not None:
        logs = [l for l in logs if l.effective_date == day]
    attended_ids = {l.student_id for l in logs}
    target_users, _label = _target_population(ev)
    absent = [u for u in target_users if u.id not in attended_ids]
    absent.sort(key=lambda u: (u.full_name or "").lower())
    return absent


def _absent_records_for_export(ev):
    """Yield (user, day, is_multiday) for CSV/XLSX exports — one row per (student, missed day)."""
    target_users, _ = _target_population(ev)
    days = ev.event_days or ([ev.event_date] if ev.event_date else [])
    records = []
    for day in days:
        attended_ids = {
            l.student_id for l in ev.attendance_logs if l.effective_date == day
        }
        for u in target_users:
            if u.id not in attended_ids:
                records.append((u, day))
    records.sort(key=lambda p: (
        p[1] or date.min,
        (p[0].full_name or "").lower(),
    ))
    return records


# ---------------------------------------------------------------------------
# Event list
# ---------------------------------------------------------------------------

@bp.route("/")
@login_required
def list_events():
    today = date.today()
    status_filter = request.args.get("status")
    view_filter = request.args.get("filter")

    if current_user.role == "SSG":
        all_approved = (
            Event.query.filter_by(status="APPROVED")
            .order_by(Event.event_date.desc())
            .all()
        )
        ssg_upcoming, ssg_ongoing, ssg_completed = _count_ssg_buckets(all_approved)

        if view_filter and view_filter != "all":
            if view_filter == "upcoming":
                all_approved = [e for e in all_approved
                                if e.event_date and e.event_date > today]
            elif view_filter == "ongoing":
                all_approved = [e for e in all_approved
                                if e.event_date and e.event_date <= today
                                and (e.effective_end_date or e.event_date) >= today]
            elif view_filter == "completed":
                all_approved = [e for e in all_approved
                                if e.effective_end_date and e.effective_end_date < today]

        return render_template(
            "events_ssg.html",
            events=all_approved,
            today=today,
            ssg_upcoming=ssg_upcoming,
            ssg_ongoing=ssg_ongoing,
            ssg_completed=ssg_completed,
        )

    if current_user.role == "CLUB":
        q = Event.query.filter(
            (Event.status == "APPROVED") | (Event.organizer_id == current_user.id)
        )
    else:
        q = Event.query

    if status_filter:
        q = q.filter_by(status=status_filter)

    events = q.order_by(Event.event_date.desc()).all()
    upcoming_count = Event.query.filter(
        Event.status == "APPROVED", Event.event_date >= today
    ).count()

    return render_template(
        "events.html",
        events=events,
        today=today,
        upcoming_count=upcoming_count,
    )


# ---------------------------------------------------------------------------
# Proposals list
# ---------------------------------------------------------------------------

@bp.route("/proposals")
@login_required
@role_required("SSG", "CLUB")
def proposals_list():
    events = (
        Event.query.filter_by(organizer_id=current_user.id)
        .order_by(Event.created_at.desc())
        .all()
    )
    total = len(events)
    pending = sum(1 for e in events if e.is_pending)
    approved = sum(1 for e in events if e.status == "APPROVED")

    return render_template(
        "proposals.html",
        events=events,
        today=date.today(),
        proposals_total=total,
        proposals_pending=pending,
        proposals_approved=approved,
    )


# ---------------------------------------------------------------------------
# Attendance hub
# ---------------------------------------------------------------------------

@bp.route("/attendance-hub")
@login_required
@role_required("SSG", "CLUB", "SAS")
def attendance_hub():
    events = (
        Event.query.filter_by(status="APPROVED")
        .order_by(Event.event_date.desc())
        .all()
    )
    today = date.today()
    upcoming_count = Event.query.filter(
        Event.status == "APPROVED", Event.event_date >= today
    ).count()

    return render_template(
        "attendance_hub.html",
        events=events,
        today=today,
        upcoming_count=upcoming_count,
    )


# ---------------------------------------------------------------------------
# Create proposal
# ---------------------------------------------------------------------------

@bp.route("/new", methods=["GET"])
@login_required
@role_required("CLUB", "SSG")
def create_proposal_form():
    return render_template("create_proposal.html")


@bp.route("/new", methods=["POST"])
@login_required
@role_required("CLUB", "SSG")
def create_event():
    try:
        title = (request.form.get("title") or "").strip()
        if not title:
            raise ValueError("Event title is required.")

        description = (request.form.get("description") or "").strip()
        objectives = (request.form.get("objectives") or "").strip()
        if objectives:
            description = (
                f"{description}\n\nObjectives:\n{objectives}"
                if description
                else f"Objectives:\n{objectives}"
            )

        category = (request.form.get("category") or "").strip()
        venue = (request.form.get("venue") or "").strip()
        audience = (request.form.get("target_audience") or "").strip()

        event_date_s = request.form.get("event_date")
        end_date_s = (request.form.get("end_date") or "").strip()
        start_s = request.form.get("start_time")
        end_s = request.form.get("end_time")
        if not (event_date_s and start_s and end_s):
            raise ValueError("Date, start time, and end time are required.")

        event_date = datetime.strptime(event_date_s, "%Y-%m-%d").date()
        end_date = (
            datetime.strptime(end_date_s, "%Y-%m-%d").date()
            if end_date_s else event_date
        )
        if end_date < event_date:
            raise ValueError("End date cannot be before start date.")

        expected_raw = request.form.get("expected_count") or "0"
        budget_raw = request.form.get("budget") or "0"

        initial_status = "APPROVED" if current_user.role == "SSG" else "PENDING_SSG"

        # Main-venue geofence (posted from the Leaflet picker)
        def _f(name):
            v = (request.form.get(name) or "").strip()
            try:
                return float(v) if v else None
            except ValueError:
                return None

        def _i(name, default):
            v = (request.form.get(name) or "").strip()
            try:
                return int(v) if v else default
            except ValueError:
                return default

        ev = Event(
            title=title,
            description=description,
            organizer_id=current_user.id,
            venue=venue,
            event_date=event_date,
            end_date=end_date,
            start_time=datetime.strptime(start_s, "%H:%M").time(),
            end_time=datetime.strptime(end_s, "%H:%M").time(),
            target_audience=audience,
            category=(category or None),
            expected_count=int(expected_raw or 0),
            budget=float(budget_raw or 0),
            status=initial_status,
            geofence_lat=_f("geofence_lat"),
            geofence_lng=_f("geofence_lng"),
            geofence_radius_m=_i("geofence_radius_m", 100),
            geofence_label=(request.form.get("geofence_label") or "").strip() or None,
        )
        db.session.add(ev)
        db.session.flush()

        # Sub-events JSON
        try:
            sub_events_data = json.loads(request.form.get("sub_events_json") or "[]")
        except (ValueError, TypeError):
            sub_events_data = []

        for item in sub_events_data:
            if not isinstance(item, dict):
                continue
            stitle = (item.get("title") or "").strip()
            if not stitle:
                continue
            sdate_s = (item.get("sub_date") or "").strip()
            sdate = (
                datetime.strptime(sdate_s, "%Y-%m-%d").date()
                if sdate_s else None
            )
            stime_in = (item.get("start_time") or "").strip() or None
            stime_out = (item.get("end_time") or "").strip() or None
            try:
                st_in = datetime.strptime(stime_in, "%H:%M").time() if stime_in else None
                st_out = datetime.strptime(stime_out, "%H:%M").time() if stime_out else None
            except ValueError:
                st_in = st_out = None
            try:
                s_lat = float(item["latitude"]) if item.get("latitude") else None
                s_lng = float(item["longitude"]) if item.get("longitude") else None
            except (ValueError, TypeError):
                s_lat = s_lng = None
            try:
                s_radius = int(item.get("geofence_radius_m") or 100)
            except (ValueError, TypeError):
                s_radius = 100

            db.session.add(EventSubEvent(
                event_id=ev.id,
                title=stitle,
                venue_name=(item.get("venue_name") or "").strip() or None,
                sub_date=sdate,
                start_time=st_in,
                end_time=st_out,
                latitude=s_lat,
                longitude=s_lng,
                geofence_radius_m=max(10, min(50_000, s_radius)),
            ))

        files = (
            request.files.getlist("attachments")
            or request.files.getlist("documents")
        )
        saved = _save_uploads(files, ev.id)
        if saved:
            ev.set_attachments(saved)

        db.session.commit()
        flash(f"\u201c{ev.title}\u201d submitted for review.", "success")

        if current_user.role == "SSG":
            return redirect(url_for("events.proposals_list"))
        return redirect(url_for("events.list_events"))

    except (KeyError, ValueError) as exc:
        db.session.rollback()
        flash(f"Could not submit proposal: {exc}", "error")
        return redirect(url_for("events.create_proposal_form"))


# ---------------------------------------------------------------------------
# Event details
# ---------------------------------------------------------------------------

@bp.route("/<int:eid>")
@login_required
def details(eid):
    ev = db.session.get(Event, eid) or abort(404)
    logs = list(ev.attendance_logs)
    total = len(logs)
    present = sum(1 for l in logs if l.status == "PRESENT")
    late = sum(1 for l in logs if l.status == "LATE")

    return render_template(
        "event_details.html",
        event=ev,
        logs=logs,
        attendance_total=total,
        attendance_present=present,
        attendance_late=late,
        expected_count=ev.expected_count,
        can_manage_attendance=_can_manage_attendance(ev),
        today=date.today(),
        sub_events=ev.sub_events,
    )


# ---------------------------------------------------------------------------
# Attendance — multi-day aware
# ---------------------------------------------------------------------------

@bp.route("/<int:eid>/attendance")
@login_required
@role_required("CLUB", "SSG", "SAS")
def attendance(eid):
    ev = db.session.get(Event, eid) or abort(404)
    if ev.status != "APPROVED":
        flash("Only approved events accept attendance.", "warning")
        return redirect(url_for("events.list_events"))

    target_users, target_label = _target_population(ev)
    total_target = len(target_users)
    days = ev.event_days or []

    # Build per-day breakdown
    day_stats = []
    for day in days:
        day_logs = [l for l in ev.attendance_logs if l.effective_date == day]
        day_logs.sort(key=lambda l: (l.time_in or datetime.min), reverse=True)
        day_attended_ids = {l.student_id for l in day_logs}
        day_absent = [u for u in target_users if u.id not in day_attended_ids]
        day_absent.sort(key=lambda u: (u.full_name or "").lower())
        day_stats.append({
            "date": day,
            "day_index": ev.day_index(day),
            "logs": day_logs,
            "attended_count": len(day_attended_ids),
            "absent_count": len(day_absent),
            "absent_students": day_absent,
            "total_target": total_target,
            "rate": (round(len(day_attended_ids) / max(total_target, 1) * 100, 1)
                     if total_target else 0.0),
        })

    # Choose selected day (query param, else first day)
    selected_day_iso = request.args.get("day")
    selected_day = None
    if selected_day_iso:
        try:
            selected_day = datetime.strptime(selected_day_iso, "%Y-%m-%d").date()
        except ValueError:
            selected_day = None
    if selected_day is None and day_stats:
        selected_day = day_stats[0]["date"]

    current = next(
        (d for d in day_stats if d["date"] == selected_day),
        day_stats[0] if day_stats else None,
    )

    if current:
        logs = current["logs"]
        total = len(current["logs"])
        present = sum(1 for l in logs if l.status == "PRESENT")
        late = sum(1 for l in logs if l.status == "LATE")
        absent_students = current["absent_students"]
        absent_count = current["absent_count"]
        rate_target = current["rate"]
        attended_count = current["attended_count"]
    else:
        logs = []
        total = present = late = absent_count = attended_count = 0
        absent_students = target_users
        rate_target = 0.0

    # Overall unique attendees across all days
    attended_any = len({l.student_id for l in ev.attendance_logs})

    rate = round((present / total) * 100, 1) if total else 0.0
    rate_expected = (
        round((present / max(ev.expected_count, 1)) * 100, 1)
        if ev.expected_count else None
    )

    return render_template(
        "attendance.html",
        event=ev,
        logs=logs,
        total=total,
        present=present,
        late=late,
        rate=rate,
        rate_expected=rate_expected,
        expected_count=ev.expected_count,
        attended_count=attended_count,
        absent_students=absent_students,
        absent_count=absent_count,
        total_target=total_target,
        rate_target=rate_target,
        target_label=target_label,
        # ---- multi-day ----
        day_stats=day_stats,
        selected_day=selected_day,
        is_multi_day=ev.is_multi_day,
        total_days=ev.total_days,
        attended_any=attended_any,
    )


# ---------------------------------------------------------------------------
# Absent / sanction exports
# ---------------------------------------------------------------------------

@bp.route("/<int:eid>/attendance/absent.csv")
@login_required
@role_required("CLUB", "SSG", "SAS")
def export_absent_csv(eid):
    ev = db.session.get(Event, eid) or abort(404)
    if ev.status != "APPROVED":
        abort(404)

    # Optional ?day=YYYY-MM-DD filter
    day_filter_s = request.args.get("day")
    day_filter = None
    if day_filter_s:
        try:
            day_filter = datetime.strptime(day_filter_s, "%Y-%m-%d").date()
        except ValueError:
            pass

    if day_filter:
        records = [(u, day_filter) for u in _absent_students(ev, day=day_filter)]
    else:
        records = _absent_records_for_export(ev)

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([
        "Event", "Event Date", "Day", "Venue",
        "Student ID", "Full Name", "Email",
        "Organization", "Sanction Status",
    ])
    for u, day in records:
        w.writerow([
            ev.title,
            ev.event_date.strftime("%Y-%m-%d") if ev.event_date else "",
            day.strftime("%Y-%m-%d") if day else "",
            ev.venue or "",
            u.school_id,
            u.full_name,
            u.email,
            u.organization_name or "",
            "ABSENT - SANCTION",
        ])

    suffix = f"_day{day_filter.strftime('%Y%m%d')}" if day_filter else ""
    filename = f"absent_sanction_{ev.id}{suffix}.csv"
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment;filename="{filename}"'},
    )


@bp.route("/<int:eid>/attendance/absent.xlsx")
@login_required
@role_required("CLUB", "SSG", "SAS")
def export_absent_xlsx(eid):
    ev = db.session.get(Event, eid) or abort(404)
    if ev.status != "APPROVED":
        abort(404)

    day_filter_s = request.args.get("day")
    day_filter = None
    if day_filter_s:
        try:
            day_filter = datetime.strptime(day_filter_s, "%Y-%m-%d").date()
        except ValueError:
            pass

    if day_filter:
        records = [(u, day_filter) for u in _absent_students(ev, day=day_filter)]
    else:
        records = _absent_records_for_export(ev)

    wb = Workbook()
    ws = wb.active
    ws.title = "Absent Sanctions"

    headers = [
        "Event", "Event Date", "Day", "Venue",
        "Student ID", "Full Name", "Email",
        "Organization", "Sanction Status",
    ]
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="142B50")

    for u, day in records:
        ws.append([
            ev.title,
            ev.event_date.strftime("%Y-%m-%d") if ev.event_date else "",
            day.strftime("%Y-%m-%d") if day else "",
            ev.venue or "",
            u.school_id,
            u.full_name,
            u.email,
            u.organization_name or "",
            "ABSENT - SANCTION",
        ])

    for i in range(1, len(headers) + 1):
        ws.column_dimensions[chr(64 + i)].width = 22

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    suffix = f"_day{day_filter.strftime('%Y%m%d')}" if day_filter else ""
    return send_file(
        buf,
        as_attachment=True,
        download_name=f"absent_sanction_{ev.id}{suffix}.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# ---------------------------------------------------------------------------
# PR6: Attendance Station
# ---------------------------------------------------------------------------

@bp.route("/<int:eid>/station")
@login_required
@role_required("CLUB", "SSG", "SAS")
def station(eid):
    ev = db.session.get(Event, eid) or abort(404)
    if not _can_manage_attendance(ev):
        abort(403)
    if ev.status != "APPROVED":
        flash("Only approved events have an attendance station.", "warning")
        return redirect(url_for("events.list_events"))

    logs = list(ev.attendance_logs)
    logs.sort(key=lambda l: (l.time_in or datetime.min), reverse=True)
    ok, reason = ev.attendance_is_open

    return render_template(
        "attendance_station.html",
        event=ev,
        logs=logs,
        attendance_is_open=ok,
        attendance_reason=reason,
        today=date.today(),
    )


@bp.route("/<int:eid>/state", methods=["POST"])
@login_required
@role_required("CLUB", "SSG", "SAS")
def attendance_state(eid):
    ev = db.session.get(Event, eid) or abort(404)
    if not _can_manage_attendance(ev):
        abort(403)

    new_state = (request.form.get("state") or "").upper()
    if new_state not in ("AUTO", "OPEN", "CLOSED"):
        flash("Invalid attendance state.", "error")
        return redirect(url_for("events.station", eid=ev.id))

    ev.attendance_state = new_state
    if new_state == "OPEN" and not ev.attendance_open_at:
        ev.attendance_open_at = datetime.now()
    db.session.commit()
    flash(f"Attendance state set to {ev.attendance_state_label}.", "success")
    return redirect(url_for("events.station", eid=ev.id))


@bp.route("/<int:eid>/attendance/settings", methods=["GET", "POST"])
@login_required
@role_required("CLUB", "SSG", "SAS")
def attendance_settings(eid):
    ev = db.session.get(Event, eid) or abort(404)
    if not _can_manage_attendance(ev):
        abort(403)

    if request.method == "POST":
        try:
            open_at_s = (request.form.get("attendance_open_at") or "").strip()
            close_at_s = (request.form.get("attendance_close_at") or "").strip()
            ev.attendance_open_at = (
                datetime.strptime(open_at_s, "%Y-%m-%dT%H:%M") if open_at_s else None
            )
            ev.attendance_close_at = (
                datetime.strptime(close_at_s, "%Y-%m-%dT%H:%M") if close_at_s else None
            )
            if ev.attendance_open_at and ev.attendance_close_at:
                if ev.attendance_open_at >= ev.attendance_close_at:
                    raise ValueError("Attendance close time must be after open time.")

            lat_raw = (request.form.get("geofence_lat") or "").strip()
            lng_raw = (request.form.get("geofence_lng") or "").strip()
            if lat_raw and lng_raw:
                lat = float(lat_raw)
                lng = float(lng_raw)
                if not (-90 <= lat <= 90):
                    raise ValueError("Latitude must be between -90 and 90.")
                if not (-180 <= lng <= 180):
                    raise ValueError("Longitude must be between -180 and 180.")
                ev.geofence_lat = lat
                ev.geofence_lng = lng
            else:
                ev.geofence_lat = None
                ev.geofence_lng = None

            radius_raw = (request.form.get("geofence_radius_m") or "").strip()
            ev.geofence_radius_m = (
                max(10, min(50_000, int(radius_raw))) if radius_raw else 100
            )
            ev.geofence_label = (
                (request.form.get("geofence_label") or "").strip() or None
            )

            db.session.commit()
            flash("Attendance settings saved.", "success")

        except (ValueError, TypeError) as exc:
            db.session.rollback()
            flash(f"Invalid settings: {exc}", "error")

        return redirect(url_for("events.attendance_settings", eid=ev.id))

    return render_template(
        "attendance_settings.html",
        event=ev,
        today=date.today(),
    )