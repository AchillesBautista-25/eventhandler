import csv
import io
from flask import Blueprint, render_template, request, Response, send_file
from flask_login import login_required, current_user
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from extensions import db
from models import Event, AttendanceLog, User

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

    # Club Officers only see their own org's events
    if current_user.role == "CLUB":
        q = q.filter(Event.organizer_id == current_user.id)

    eid = request.args.get("event_id")
    if eid:
        try:
            q = q.filter(Event.id == int(eid))
        except ValueError:
            pass

    return q.order_by(AttendanceLog.time_in.desc())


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
    no_shows = max(0, len(events) * 24 - total_present)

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

        summary.append({
            "event": ev,
            "total": t,
            "present": sum(1 for l in ev.attendance_logs if l.status == "PRESENT"),
            "late": sum(1 for l in ev.attendance_logs if l.status == "LATE"),
            "badge_class": badge_class,
            "badge_text": badge_text,
        })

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