import os
import uuid
from datetime import datetime, date

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash, abort, current_app,
)
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename

from extensions import db
from models import Event
from utils.decorators import role_required

bp = Blueprint("events", __name__)


# ---------------------------------------------------------------------------
# Upload helpers
# ---------------------------------------------------------------------------

ALLOWED_UPLOAD_EXT = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".jpg", ".jpeg", ".png"}
MAX_FILE_BYTES = 10 * 1024 * 1024      # 10 MB per file (matches capstone spec)
MAX_FILES = 10                          # hard cap per submission


def _allowed_upload(filename: str) -> bool:
    return any(filename.lower().endswith(ext) for ext in ALLOWED_UPLOAD_EXT)


def _save_uploads(files, event_id: int):
    """
    Save one or more FileStorage items into static/uploads/proposals/<event_id>/.
    Returns a list of metadata dicts (name / stored / size / url).
    Silently skips any file that is empty, disallowed, or too large.
    """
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
# Buckets helper
# ---------------------------------------------------------------------------

def _count_ssg_buckets(events):
    today = date.today()
    upcoming = ongoing = completed = 0
    for ev in events:
        if not ev.event_date:
            continue
        if ev.event_date > today:
            upcoming += 1
        elif ev.event_date == today:
            ongoing += 1
        else:
            completed += 1
    return upcoming, ongoing, completed


# ---------------------------------------------------------------------------
# Event list (role-aware)
# ---------------------------------------------------------------------------

@bp.route("/")
@login_required
def list_events():
    today = date.today()
    status_filter = request.args.get("status")
    view_filter = request.args.get("filter")

    # ---- SSG: Event Management ----
    if current_user.role == "SSG":
        all_approved = (
            Event.query
            .filter_by(status="APPROVED")
            .order_by(Event.event_date.desc())
            .all()
        )
        ssg_upcoming, ssg_ongoing, ssg_completed = _count_ssg_buckets(all_approved)

        if view_filter and view_filter != "all":
            if view_filter == "upcoming":
                all_approved = [
                    e for e in all_approved if e.event_date and e.event_date > today
                ]
            elif view_filter == "ongoing":
                all_approved = [
                    e for e in all_approved if e.event_date == today
                ]
            elif view_filter == "completed":
                all_approved = [
                    e for e in all_approved if e.event_date and e.event_date < today
                ]

        return render_template(
            "events_ssg.html",
            events=all_approved,
            today=today,
            ssg_upcoming=ssg_upcoming,
            ssg_ongoing=ssg_ongoing,
            ssg_completed=ssg_completed,
        )

    # ---- CLUB / SAS ----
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
# My Proposals
# ---------------------------------------------------------------------------

@bp.route("/proposals")
@login_required
@role_required("SSG", "CLUB")
def proposals_list():
    events = (
        Event.query
        .filter_by(organizer_id=current_user.id)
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
        Event.query
        .filter_by(status="APPROVED")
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
# Create proposal (GET form / POST submit)
# ---------------------------------------------------------------------------

@bp.route("/new", methods=["GET"])
@login_required
@role_required("CLUB", "SSG", "SAS")
def create_proposal_form():
    return render_template("create_proposal.html")


@bp.route("/new", methods=["POST"])
@login_required
@role_required("CLUB", "SSG", "SAS")
def create_event():
    try:
        # Unified field names (snake_case); fallbacks cover the SSG mockup's
        # camelCase names in case a dev posts from the standalone HTML.
        title = (
            request.form.get("title")
            or request.form.get("eventTitle")
            or ""
        ).strip()
        if not title:
            raise ValueError("Event title is required.")

        description = (
            request.form.get("description")
            or request.form.get("eventDesc")
            or ""
        ).strip()
        objectives = (
            request.form.get("objectives")
            or request.form.get("eventObjectives")
            or ""
        ).strip()
        if objectives:
            description = (
                f"{description}\n\nObjectives:\n{objectives}"
                if description
                else f"Objectives:\n{objectives}"
            )

        category = (
            request.form.get("category")
            or request.form.get("eventCategory")
            or ""
        ).strip()

        venue = (request.form.get("venue") or "").strip()
        audience = (
            request.form.get("target_audience")
            or request.form.get("targetParticipants")
            or ""
        ).strip()

        event_date_s = request.form.get("event_date") or request.form.get("eventDate")
        start_s = request.form.get("start_time") or request.form.get("startTime")
        end_s = request.form.get("end_time") or request.form.get("endTime")
        if not (event_date_s and start_s and end_s):
            raise ValueError("Date, start time, and end time are required.")

        expected_raw = (
            request.form.get("expected_count")
            or request.form.get("expectedCount")
            or "0"
        )
        budget_raw = request.form.get("budget") or "0"

        ev = Event(
            title=title,
            description=description,
            organizer_id=current_user.id,
            venue=venue,
            event_date=datetime.strptime(event_date_s, "%Y-%m-%d").date(),
            start_time=datetime.strptime(start_s, "%H:%M").time(),
            end_time=datetime.strptime(end_s, "%H:%M").time(),
            target_audience=audience,
            category=(category or None),
            expected_count=int(expected_raw or 0),
            budget=float(budget_raw or 0),
            status="PENDING_SSG",
        )
        db.session.add(ev)
        db.session.flush()  # materialize ev.id before saving uploads

        files = (
            request.files.getlist("attachments")
            or request.files.getlist("documents")
        )
        saved = _save_uploads(files, ev.id)
        if saved:
            ev.set_attachments(saved)

        db.session.commit()
        flash(
            f"\u201c{ev.title}\u201d submitted for review.",
            "success",
        )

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
        today=date.today(),
    )


# ---------------------------------------------------------------------------
# Event attendance
# ---------------------------------------------------------------------------

@bp.route("/<int:eid>/attendance")
@login_required
def attendance(eid):
    ev = db.session.get(Event, eid) or abort(404)
    if ev.status != "APPROVED":
        flash("Only approved events accept attendance.", "warning")
        return redirect(url_for("events.list_events"))

    logs = list(ev.attendance_logs)
    total = len(logs)
    present = sum(1 for l in logs if l.status == "PRESENT")
    late = sum(1 for l in logs if l.status == "LATE")

    # Present rate among checked-in students (works even without expected_count)
    rate = round((present / total) * 100, 1) if total else 0.0

    # Present-vs-expected rate, only when expected_count is set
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
    )


# ---------------------------------------------------------------------------
# QR scanner
# ---------------------------------------------------------------------------

@bp.route("/<int:eid>/scanner")
@login_required
def scanner(eid):
    ev = db.session.get(Event, eid) or abort(404)
    if ev.status != "APPROVED":
        flash("Only approved events accept attendance.", "warning")
        return redirect(url_for("events.list_events"))
    return render_template("scanner.html", event=ev, logs=ev.attendance_logs)