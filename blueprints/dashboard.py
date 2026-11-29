from datetime import date, datetime, timedelta

from flask import Blueprint, render_template, redirect, url_for
from flask_login import login_required, current_user
from sqlalchemy import func

from extensions import db
from models import User, Event, AttendanceLog

bp = Blueprint("dashboard", __name__)


@bp.route("/")
def index():
    """Landing route — send authenticated users to their dashboard."""
    if current_user.is_authenticated:
        if current_user.role == "STUDENT":
            return redirect(url_for("student.index"))
        return redirect(url_for("dashboard.home"))
    return redirect(url_for("auth.login"))


@bp.route("/dashboard")
@login_required
def home():
    if current_user.role == "STUDENT":
        return redirect(url_for("student.index"))

    today = date.today()

    # --- KPI: registered students ---
    total_students = User.query.filter_by(role="CLUB").count()

    # --- KPI: active attendees in the last 30 days ---
    active_attendees = (
        db.session.query(func.count(func.distinct(AttendanceLog.student_id)))
        .filter(AttendanceLog.time_in >= datetime.utcnow() - timedelta(days=30))
        .scalar()
        or 0
    )

    # --- KPI: pending approvals (role-aware) ---
    if current_user.role == "SAS":
        pending_q = Event.query.filter_by(status="PENDING_SAS")
    elif current_user.role == "SSG":
        pending_q = Event.query.filter_by(status="PENDING_SSG")
    else:  # CLUB
        pending_q = Event.query.filter_by(
            organizer_id=current_user.id, status="PENDING_SSG"
        )
    pending_count = pending_q.count()

    # --- Upcoming approved events (CLUB sees only their own) ---
    upcoming_q = Event.query.filter(
        Event.status == "APPROVED", Event.event_date >= today
    )
    if current_user.role == "CLUB":
        upcoming_q = upcoming_q.filter_by(organizer_id=current_user.id)
    upcoming = upcoming_q.order_by(Event.event_date).limit(6).all()

    # --- Completed events ---
    completed_q = Event.query.filter(
        Event.status == "APPROVED", Event.event_date < today
    )
    if current_user.role == "CLUB":
        completed_q = completed_q.filter_by(organizer_id=current_user.id)
    completed_count = completed_q.count()

    # --- Attendance rate (%) ---
    approved_q = Event.query.filter_by(status="APPROVED")
    if current_user.role == "CLUB":
        approved_q = approved_q.filter_by(organizer_id=current_user.id)
    approved_total = approved_q.count() or 1

    attendance_q = AttendanceLog.query
    if current_user.role == "CLUB":
        attendance_q = (
            attendance_q
            .join(Event, AttendanceLog.event_id == Event.id)
            .filter(Event.organizer_id == current_user.id)
        )
    total_attendance = attendance_q.count()

    attendance_rate = round(
        (total_attendance / (approved_total * max(total_students, 1))) * 100, 1
    )
    if attendance_rate > 100:
        attendance_rate = 100.0

    # --- Chart data: last 6 approved events ---
    recent_events = (
        approved_q
        .order_by(Event.event_date.desc())
        .limit(6)
        .all()
    )[::-1]

    chart_labels = [
        e.event_date.strftime("%b") if e.event_date else "—"
        for e in recent_events
    ]
    chart_values = [len(e.attendance_logs) for e in recent_events]

    # --- "Needs your attention" items ---
    attention = []
    if current_user.role in ("SSG", "SAS") and pending_count:
        attention.append({
            "icon": "clipboard",
            "tint": "warn",
            "title": (
                f"{pending_count} proposal"
                f"{'s' if pending_count != 1 else ''} awaiting approval"
            ),
            "sub": "Click to review submissions",
            "goto": "approvals.index",
        })
    elif current_user.role == "CLUB" and pending_count:
        attention.append({
            "icon": "clipboard",
            "tint": "warn",
            "title": (
                f"{pending_count} of your proposal"
                f"{'s' if pending_count != 1 else ''} pending review"
            ),
            "sub": "Awaiting SSG endorsement",
            "goto": "events.list_events",
        })

    for ev in upcoming[:2]:
        days = (ev.event_date - today).days
        attention.append({
            "icon": "calendar",
            "tint": "brand",
            "title": f"{ev.title} in {days} day{'s' if days != 1 else ''}",
            "sub": f"{len(ev.attendance_logs)} checked in",
            "goto": "events.list_events",   # was "events.details"
        })

    return render_template(
        "dashboard.html",
        total_students=total_students,
        active_attendees=active_attendees,
        pending_count=pending_count,
        upcoming=upcoming,
        completed_count=completed_count,
        attendance_rate=attendance_rate,
        chart_labels=chart_labels,
        chart_values=chart_values,
        attention=attention,
        today=today,
    )