import base64
import os
import re
import uuid
from datetime import date, datetime
from math import radians, sin, cos, atan2, sqrt

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash, abort,
    current_app, jsonify,
)
from flask_login import login_required, current_user
from sqlalchemy import or_, and_, func

from extensions import db
from models import Event, AttendanceLog, EventRegistration, EventSubEvent
from utils.decorators import role_required

bp = Blueprint("student", __name__)


def _json_error(msg, code=400):
    return jsonify(ok=False, message=msg), code


def _haversine_m(lat1, lng1, lat2, lng2):
    R = 6_371_000
    p1, p2 = radians(lat1), radians(lat2)
    dp = radians(lat2 - lat1)
    dl = radians(lng2 - lng1)
    a = sin(dp / 2) ** 2 + cos(p1) * cos(p2) * sin(dl / 2) ** 2
    return int(2 * R * atan2(sqrt(a), sqrt(1 - a)))


def _save_face_capture(data_uri, event_id, student_id):
    match = re.match(r"data:image/(\w+);base64,(.+)", data_uri or "")
    if not match:
        return None
    ext, payload = match.groups()
    if ext.lower() not in ("jpeg", "jpg", "png", "webp"):
        return None
    try:
        raw = base64.b64decode(payload)
    except Exception:
        return None
    if not raw or len(raw) > 500_000:
        return None
    base_dir = os.path.join(
        current_app.root_path, "static", "uploads", "faces", str(event_id)
    )
    os.makedirs(base_dir, exist_ok=True)
    fname = f"{student_id}_{uuid.uuid4().hex[:8]}.{ext}"
    path = os.path.join(base_dir, fname)
    with open(path, "wb") as fh:
        fh.write(raw)
    return f"uploads/faces/{event_id}/{fname}"


def _attendance_stats(student_id):
    attended = AttendanceLog.query.filter_by(student_id=student_id).count()
    missed = (
        EventRegistration.query
        .join(Event, EventRegistration.event_id == Event.id)
        .filter(
            EventRegistration.student_id == student_id,
            EventRegistration.status == "REGISTERED",
            Event.event_date < date.today(),
        )
        .count()
    )
    upcoming = (
        EventRegistration.query
        .join(Event, EventRegistration.event_id == Event.id)
        .filter(
            EventRegistration.student_id == student_id,
            EventRegistration.status == "REGISTERED",
            Event.event_date >= date.today(),
        )
        .count()
    )
    total = attended + missed
    rate = round((attended / total) * 100) if total else 0
    return {
        "attended": attended, "missed": missed,
        "upcoming": upcoming, "rate": rate,
    }


@bp.before_app_request
def _redirect_student_from_staff_surfaces():
    if not current_user.is_authenticated:
        return
    if current_user.role != "STUDENT":
        return
    ep = request.endpoint or ""
    staff_prefixes = ("dashboard.", "approvals.", "reports.")
    events_staff = ep in (
        "events.list_events", "events.details",
        "events.create_proposal_form", "events.create_event",
        "events.attendance", "events.station",
        "events.attendance_settings", "events.attendance_state",
        "events.proposals_list", "events.attendance_hub",
    )
    if ep.startswith(staff_prefixes) or events_staff:
        return redirect(url_for("student.index"))


@bp.route("/")
@login_required
@role_required("STUDENT")
def index():
    today = date.today()

    registered_today = (
        EventRegistration.query
        .join(Event, EventRegistration.event_id == Event.id)
        .filter(
            EventRegistration.student_id == current_user.id,
            EventRegistration.status == "REGISTERED",
            Event.event_date == today,
            Event.status == "APPROVED",
        )
        .order_by(Event.start_time.asc())
        .first()
    )
    next_reg = registered_today
    if not next_reg:
        next_reg = (
            EventRegistration.query
            .join(Event, EventRegistration.event_id == Event.id)
            .filter(
                EventRegistration.student_id == current_user.id,
                EventRegistration.status == "REGISTERED",
                Event.event_date > today,
                Event.status == "APPROVED",
            )
            .order_by(Event.event_date.asc(), Event.start_time.asc())
            .first()
        )

    featured_event = (
        Event.query
        .filter(Event.status == "APPROVED", Event.event_date >= today)
        .order_by(Event.event_date.asc(), Event.start_time.asc())
        .first()
    )
    featured_registration_count = 0
    featured_is_registered = False
    if featured_event:
        featured_registration_count = (
            EventRegistration.query
            .filter_by(event_id=featured_event.id, status="REGISTERED")
            .count()
        )
        featured_is_registered = (
            EventRegistration.query.filter_by(
                student_id=current_user.id,
                event_id=featured_event.id,
                status="REGISTERED",
            ).first() is not None
        )

    stats = _attendance_stats(current_user.id)
    week_count = (
        EventRegistration.query
        .join(Event, EventRegistration.event_id == Event.id)
        .filter(
            EventRegistration.student_id == current_user.id,
            EventRegistration.status == "REGISTERED",
            Event.event_date >= today,
            Event.event_date <= today.replace(day=min(today.day + 7, 28)),
        )
        .count()
    )

    return render_template(
        "student_home.html",
        today=today,
        next_registration=next_reg,
        upcoming_registrations=[],
        week_count=week_count,
        stats=stats,
        featured_event=featured_event,
        featured_registration_count=featured_registration_count,
        featured_is_registered=featured_is_registered,
    )


@bp.route("/explore")
@login_required
@role_required("STUDENT")
def explore():
    q = (request.args.get("q") or "").strip().lower()
    cat = (request.args.get("cat") or "all").lower()

    events = (
        Event.query
        .filter(Event.status == "APPROVED", Event.event_date >= date.today())
        .order_by(Event.event_date.asc(), Event.start_time.asc())
        .all()
    )

    if q:
        events = [
            e for e in events
            if q in (e.title or "").lower()
            or q in (e.venue or "").lower()
            or q in (e.category or "").lower()
            or q in (e.organizer.organization_name or "").lower()
        ]
    if cat != "all":
        events = [e for e in events if (e.category or "").lower() == cat]

    my_reg_ids = {
        r.event_id for r in
        EventRegistration.query.filter_by(
            student_id=current_user.id, status="REGISTERED"
        ).all()
    }

    return render_template(
        "student_explore.html",
        events=events,
        my_reg_ids=my_reg_ids,
        active_cat=cat,
        search_q=request.args.get("q", ""),
    )


@bp.route("/events")
@login_required
@role_required("STUDENT")
def my_events():
    today = date.today()
    upcoming = (
        EventRegistration.query
        .join(Event, EventRegistration.event_id == Event.id)
        .filter(
            EventRegistration.student_id == current_user.id,
            EventRegistration.status == "REGISTERED",
            Event.event_date >= today,
        )
        .order_by(Event.event_date.asc(), Event.start_time.asc())
        .all()
    )
    completed = (
        EventRegistration.query
        .join(Event, EventRegistration.event_id == Event.id)
        .filter(
            EventRegistration.student_id == current_user.id,
            EventRegistration.status.in_(["ATTENDED"]),
        )
        .order_by(Event.event_date.desc())
        .all()
    )
    cancelled = (
        EventRegistration.query
        .join(Event, EventRegistration.event_id == Event.id)
        .filter(
            EventRegistration.student_id == current_user.id,
            EventRegistration.status == "CANCELLED",
        )
        .order_by(Event.event_date.desc())
        .all()
    )
    return render_template(
        "student_my_events.html",
        upcoming=upcoming, completed=completed, cancelled=cancelled, today=today,
    )


@bp.route("/events/<int:eid>/register", methods=["POST"])
@login_required
@role_required("STUDENT")
def register(eid):
    ev = db.session.get(Event, eid) or abort(404)
    if ev.status != "APPROVED":
        flash("That event is not open for registration.", "warning")
        return redirect(url_for("student.explore"))

    existing = EventRegistration.query.filter_by(
        student_id=current_user.id, event_id=ev.id
    ).first()

    if existing and existing.status == "REGISTERED":
        flash(f"You are already registered for \u201c{ev.title}\u201d.", "info")
    elif existing:
        existing.status = "REGISTERED"
        existing.registered_at = datetime.utcnow()
        db.session.commit()
        flash(f"Registered for \u201c{ev.title}\u201d.", "success")
    else:
        db.session.add(EventRegistration(
            event_id=ev.id, student_id=current_user.id, status="REGISTERED",
        ))
        db.session.commit()
        flash(f"Registered for \u201c{ev.title}\u201d.", "success")

    return redirect(request.referrer or url_for("student.my_events"))


@bp.route("/events/<int:eid>/cancel", methods=["POST"])
@login_required
@role_required("STUDENT")
def cancel(eid):
    ev = db.session.get(Event, eid) or abort(404)
    reg = EventRegistration.query.filter_by(
        student_id=current_user.id, event_id=ev.id
    ).first()
    if not reg:
        flash("No registration found.", "warning")
        return redirect(url_for("student.my_events"))
    if reg.status == "ATTENDED":
        flash("You cannot cancel after attending.", "warning")
    else:
        reg.status = "CANCELLED"
        db.session.commit()
        flash(f"Cancelled registration for \u201c{ev.title}\u201d.", "info")
    return redirect(url_for("student.my_events"))


@bp.route("/attendance")
@login_required
@role_required("STUDENT")
def attendance():
    """
    Student-facing attendance page.

    Shows any APPROVED event the student is REGISTERED/ATTENDED to that is:
      (a) manually set to OPEN by an officer (any date), OR
      (b) today falls within the event's date range
          (event_date <= today <= (end_date or event_date)).

    This ensures a future event whose attendance has been manually
    opened by an officer still appears as ready for check-in.
    """
    today = date.today()

    today_registrations = (
        EventRegistration.query
        .join(Event, EventRegistration.event_id == Event.id)
        .filter(
            EventRegistration.student_id == current_user.id,
            EventRegistration.status.in_(["REGISTERED", "ATTENDED"]),
            Event.status == "APPROVED",
            or_(
                # (a) manually opened — regardless of date
                Event.attendance_state == "OPEN",
                # (b) today within the event's date range
                and_(
                    Event.event_date <= today,
                    func.coalesce(Event.end_date, Event.event_date) >= today,
                ),
            ),
        )
        .order_by(Event.start_time.asc())
        .all()
    )

    checked_in_today = {
        log.event_id for log in
        AttendanceLog.query.filter_by(
            student_id=current_user.id, attendance_date=today
        ).all()
    }

    recent_history = (
        AttendanceLog.query
        .filter_by(student_id=current_user.id)
        .order_by(AttendanceLog.time_in.desc())
        .limit(8)
        .all()
    )
    stats = _attendance_stats(current_user.id)

    return render_template(
        "student_attendance.html",
        today=today,
        today_registrations=today_registrations,
        checked_in_ids=checked_in_today,
        recent_history=recent_history,
        stats=stats,
    )


@bp.route("/events/<int:eid>/check-in", methods=["POST"])
@login_required
@role_required("STUDENT")
def check_in(eid):
    ev = db.session.get(Event, eid) or abort(404)

    if ev.status != "APPROVED":
        return _json_error("Only approved events accept attendance.")

    reg = EventRegistration.query.filter_by(
        student_id=current_user.id, event_id=ev.id, status="REGISTERED"
    ).first()
    if not reg:
        return _json_error("You must register for this event before checking in.")

    # --- Multi-day: determine which day this check-in belongs to ---
    today = date.today()
    if not ev.event_date:
        return _json_error("Event has no scheduled date.")
    effective_end = ev.effective_end_date or ev.event_date
    is_manually_open = (ev.attendance_state or "AUTO").upper() == "OPEN"

    # Date-range validation:
    #   - If manually OPEN, skip the "future/expired" guards entirely
    #     (officer override — student records attendance_date = today)
    #   - Otherwise enforce the natural date range
    if not is_manually_open:
        if today < ev.event_date:
            return _json_error("This event hasn't started yet.")
        if today > effective_end:
            return _json_error("This event has already ended.")
    attendance_date = today

    # Per-day duplicate check (still keyed on today)
    if AttendanceLog.query.filter_by(
        event_id=ev.id, student_id=current_user.id, attendance_date=attendance_date
    ).first():
        return _json_error(
            f"You've already checked in for "
            f"{'today' if is_manually_open else f'Day {ev.day_index(attendance_date)}'}.",
            409,
        )

    # Window / manual state (respects OPEN/CLOSED/AUTO)
    window_ok, reason = ev.attendance_is_open
    if not window_ok:
        return _json_error(reason)

    # Face capture
    face_image = (request.form.get("face_image") or "").strip()
    if not face_image.startswith("data:image/") or len(face_image) < 50:
        return _json_error("Face verification failed — no capture received.")

    # Location
    try:
        lat = float(request.form.get("latitude") or "")
        lng = float(request.form.get("longitude") or "")
    except (ValueError, TypeError):
        return _json_error("Location missing — please enable location access.")

    # --- Sub-event matching (only sub-events active today) ---
    matched_sub = None
    best_distance = None
    for sub in ev.sub_events:
        if not sub.has_geofence:
            continue
        if sub.sub_date and sub.sub_date != attendance_date:
            continue
        d = _haversine_m(lat, lng, sub.latitude, sub.longitude)
        if d <= (sub.geofence_radius_m or 100):
            if best_distance is None or d < best_distance:
                matched_sub = sub
                best_distance = d

    # --- Geofence validation ---
    distance = None
    if matched_sub:
        distance = best_distance
    elif ev.geofence_lat is not None and ev.geofence_lng is not None:
        distance = _haversine_m(lat, lng, ev.geofence_lat, ev.geofence_lng)
        if distance > ev.geofence_radius_m:
            return _json_error(
                f"You are ~{distance} m away from "
                f"{ev.geofence_label or 'the venue'} — "
                f"you must be within {ev.geofence_radius_m} m."
            )

    try:
        _save_face_capture(face_image, ev.id, current_user.id)
    except Exception:
        pass

    log = AttendanceLog(
        event_id=ev.id,
        student_id=current_user.id,
        attendance_date=attendance_date,
        sub_event_id=matched_sub.id if matched_sub else None,
        status="PRESENT",
        face_verified=True,
        location_verified=(distance is not None),
        latitude=lat,
        longitude=lng,
        distance_m=distance,
        verification_source=("FACE+GEO" if distance is not None else "FACE"),
    )
    db.session.add(log)
    reg.status = "ATTENDED"
    db.session.commit()

    sub_msg = f" at {matched_sub.title}" if matched_sub else ""
    return jsonify(
        ok=True,
        message=f"Checked in to \u201c{ev.title}\u201d{sub_msg}.",
        day=attendance_date.isoformat(),
        day_index=ev.day_index(attendance_date) if ev.day_index(attendance_date) > 0 else 0,
        distance_m=distance,
        sub_event=matched_sub.title if matched_sub else None,
        status=log.status,
    )