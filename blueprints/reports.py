import csv
import io

from flask import Blueprint, render_template, request, Response, send_file
from flask_login import login_required, current_user
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from extensions import db
from models import Event, EventRegistration, AttendanceLog, User

bp = Blueprint("reports", __name__)


def _events_for_user():
    """Return the approved events visible to the current user."""
    q = Event.query.filter_by(status="APPROVED")
    if current_user.role == "CLUB":
        q = q.filter_by(organizer_id=current_user.id)
    return q.order_by(Event.event_date.desc()).all()


def _filtered_logs():
    """Return attendance logs the current user is allowed to see."""
    q = (AttendanceLog.query
         .join(Event, AttendanceLog.event_id == Event.id)
         .join(User, AttendanceLog.student_id == User.id))

    if current_user.role == "CLUB":
        q = q.filter(Event.organizer_id == current_user.id)

    eid = request.args.get("event_id")
    if eid:
        try:
            q = q.filter(Event.id == int(eid))
        except ValueError:
            pass

    return q.order_by(AttendanceLog.time_in.desc())


def _target_population(ev):
    """Population that 'should' attend — mirrors events.py logic."""
    registrations = (
        EventRegistration.query
        .filter_by(event_id=ev.id)
        .filter(EventRegistration.status != "CANCELLED")
        .all()
    )
    if registrations:
        target_ids = {r.student_id for r in registrations}
        return User.query.filter(User.id.in_(target_ids)).all()
    return User.query.filter_by(role="STUDENT").all()


def _absent_for_events(events):
    """Return [(event, user)] pairs for students who did not attend."""
    results = []
    for ev in events:
        attended_ids = {l.student_id for l in ev.attendance_logs}
        target_users = _target_population(ev)
        for u in target_users:
            if u.id not in attended_ids:
                results.append((ev, u))
    results.sort(key=lambda pair: (pair[0].title.lower(),
                                   pair[1].full_name.lower()))
    return results


@bp.route("/")
@login_required
def index():
    logs = _filtered_logs().limit(300).all()
    events = _events_for_user()

    total_present = AttendanceLog.query.count()
    present = sum(1 for l in logs if l.status == "PRESENT")
    late = sum(1 for l in logs if l.status == "LATE")
    denom = len(logs) or 1
    avg_rate = round(((present + late) / denom) * 100) if logs else 0
    present_pct = round((present / denom) * 100)
    late_pct = round((late / denom) * 100)
    absent_pct = max(0, 100 - present_pct - late_pct)

    summary = []
    for ev in events[:6]:
        t = len(ev.attendance_logs)
        if t > 15:
            badge_class, badge_text = "is-ok", "Best"
        elif t > 5:
            badge_class, badge_text = "is-info", "Good"
        else:
            badge_class, badge_text = "is-warn", "Low"

        attended_ids = {l.student_id for l in ev.attendance_logs}
        target_users = _target_population(ev)
        absent_count = sum(1 for u in target_users if u.id not in attended_ids)

        summary.append({
            "event": ev,
            "total": t,
            "present": sum(1 for l in ev.attendance_logs
                           if l.status == "PRESENT"),
            "late": sum(1 for l in ev.attendance_logs
                        if l.status == "LATE"),
            "absent": absent_count,
            "badge_class": badge_class,
            "badge_text": badge_text,
        })

    # Global no_shows = sum of absent across all visible approved events
    no_shows = 0
    for ev in events:
        attended_ids = {l.student_id for l in ev.attendance_logs}
        target_users = _target_population(ev)
        no_shows += sum(1 for u in target_users if u.id not in attended_ids)

    return render_template(
        "reports.html",
        logs=logs,
        events=events,
        summary=summary,
        total_present=total_present,
        avg_rate=avg_rate,
        no_shows=no_shows,
        present_pct=present_pct,
        late_pct=late_pct,
        absent_pct=absent_pct,
    )


# ---------------------------------------------------------------------------
# Existing exports
# ---------------------------------------------------------------------------

@bp.route("/export.csv")
@login_required
def export_csv():
    logs = _filtered_logs().all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Event", "Date", "Venue", "Student ID", "Name",
                "Organization", "Time In", "Status"])
    for l in logs:
        w.writerow([
            l.event.title,
            l.event.event_date,
            l.event.venue or "",
            l.student.school_id,
            l.student.full_name,
            l.student.organization_name or "",
            l.time_in.strftime("%Y-%m-%d %H:%M"),
            l.status,
        ])
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment;filename=attendance.csv"},
    )


@bp.route("/export.xlsx")
@login_required
def export_xlsx():
    logs = _filtered_logs().all()
    wb = Workbook()
    ws = wb.active
    ws.title = "Attendance"

    headers = ["Event", "Date", "Venue", "Student ID", "Name",
               "Organization", "Time In", "Status"]
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="142B50")

    for l in logs:
        ws.append([
            l.event.title,
            l.event.event_date,
            l.event.venue or "",
            l.student.school_id,
            l.student.full_name,
            l.student.organization_name or "",
            l.time_in.strftime("%Y-%m-%d %H:%M"),
            l.status,
        ])

    for i in range(1, len(headers) + 1):
        ws.column_dimensions[chr(64 + i)].width = 22

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(
        buf,
        as_attachment=True,
        download_name="attendance.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# ---------------------------------------------------------------------------
# NEW — Did Not Attend / Sanction exports (all visible approved events)
# ---------------------------------------------------------------------------

@bp.route("/absent.csv")
@login_required
def export_absent_csv():
    events = _events_for_user()
    pairs = _absent_for_events(events)

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([
        "Event", "Event Date", "Venue",
        "Student ID", "Full Name", "Email",
        "Organization", "Sanction Status",
    ])
    for ev, u in pairs:
        w.writerow([
            ev.title,
            ev.event_date.strftime("%Y-%m-%d") if ev.event_date else "",
            ev.venue or "",
            u.school_id,
            u.full_name,
            u.email,
            u.organization_name or "",
            "ABSENT - SANCTION",
        ])

    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment;filename=absent_sanction_all.csv"},
    )


@bp.route("/absent.xlsx")
@login_required
def export_absent_xlsx():
    events = _events_for_user()
    pairs = _absent_for_events(events)

    wb = Workbook()
    ws = wb.active
    ws.title = "Absent Sanctions"

    headers = ["Event", "Event Date", "Venue", "Student ID",
               "Full Name", "Email", "Organization", "Sanction Status"]
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="142B50")

    for ev, u in pairs:
        ws.append([
            ev.title,
            ev.event_date.strftime("%Y-%m-%d") if ev.event_date else "",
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
    return send_file(
        buf,
        as_attachment=True,
        download_name="absent_sanction_all.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )