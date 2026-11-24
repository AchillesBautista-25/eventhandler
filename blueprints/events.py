from datetime import datetime, date

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user

from extensions import db
from models import Event
from utils.decorators import role_required

bp = Blueprint("events", __name__)


@bp.route("/")
@login_required
def list_events():
    status_filter = request.args.get("status")

    if current_user.role == "CLUB":
        q = Event.query.filter(
            (Event.status == "APPROVED") | (Event.organizer_id == current_user.id)
        )
    else:
        q = Event.query

    if status_filter:
        q = q.filter_by(status=status_filter)

    events = q.order_by(Event.event_date.desc()).all()
    today = date.today()
    upcoming_count = Event.query.filter(
        Event.status == "APPROVED", Event.event_date >= today
    ).count()

    return render_template(
        "events.html",
        events=events,
        today=today,
        upcoming_count=upcoming_count,
    )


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
        ev = Event(
            title=request.form["title"].strip(),
            description=request.form.get("description", "").strip(),
            organizer_id=current_user.id,
            venue=request.form.get("venue", "").strip(),
            event_date=datetime.strptime(request.form["event_date"], "%Y-%m-%d").date(),
            start_time=datetime.strptime(request.form["start_time"], "%H:%M").time(),
            end_time=datetime.strptime(request.form["end_time"], "%H:%M").time(),
            target_audience=request.form.get("target_audience", "").strip(),
            budget=float(request.form.get("budget", 0) or 0),
            status="PENDING_SSG",
        )
        db.session.add(ev)
        db.session.commit()
        flash(f"\u201c{ev.title}\u201d submitted for SSG review.", "success")
    except (KeyError, ValueError) as exc:
        flash(f"Invalid form: {exc}", "error")
    return redirect(url_for("events.list_events"))


@bp.route("/<int:eid>")
@login_required
def details(eid):
    ev = db.session.get(Event, eid) or abort(404)
    return render_template("event_details.html", event=ev)


@bp.route("/<int:eid>/attendance")
@login_required
def attendance(eid):
    ev = db.session.get(Event, eid) or abort(404)
    if ev.status != "APPROVED":
        flash("Only approved events accept attendance.", "warning")
        return redirect(url_for("events.list_events"))
    return render_template("attendance.html", event=ev)


@bp.route("/<int:eid>/scanner")
@login_required
def scanner(eid):
    ev = db.session.get(Event, eid) or abort(404)
    if ev.status != "APPROVED":
        flash("Only approved events accept attendance.", "warning")
        return redirect(url_for("events.list_events"))
    return render_template("scanner.html", event=ev, logs=ev.attendance_logs)