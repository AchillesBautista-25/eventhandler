import json
import uuid
from datetime import datetime, timedelta

from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

from extensions import db, login_manager

ROLE_LABELS = {
    "CLUB": "Club Officer",
    "SSG": "SSG Officer",
    "SAS": "SAS Admin",
    "STUDENT": "Student",
}

ATTENDANCE_STATES = ("AUTO", "OPEN", "CLOSED")


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.String(32), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=True)
    role = db.Column(db.String(10), nullable=False, default="CLUB")
    organization_name = db.Column(db.String(120), nullable=True)
    avatar_url = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # ---- Student registration profile (populated on sign-up) ----
    age = db.Column(db.Integer, nullable=True)
    birthday = db.Column(db.Date, nullable=True)
    place_of_birth = db.Column(db.String(200), nullable=True)
    face_photo_path = db.Column(db.String(255), nullable=True)
    id_front_path = db.Column(db.String(255), nullable=True)
    id_back_path = db.Column(db.String(255), nullable=True)
    cor_file_path = db.Column(db.String(255), nullable=True)

    organized_events = db.relationship(
        "Event", backref="organizer", lazy=True, foreign_keys="Event.organizer_id"
    )

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return bool(self.password_hash) and check_password_hash(self.password_hash, pw)

    @property
    def initials(self):
        parts = self.full_name.split()
        return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper() if parts else "?"

    @property
    def role_label(self):
        return ROLE_LABELS.get(self.role, self.role)

    @property
    def is_student(self) -> bool:
        return self.role == "STUDENT"


class Event(db.Model):
    __tablename__ = "events"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    organizer_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    venue = db.Column(db.String(200))
    event_date = db.Column(db.Date)
    end_date = db.Column(db.Date, nullable=True)
    start_time = db.Column(db.Time)
    end_time = db.Column(db.Time)
    target_audience = db.Column(db.String(200))

    category = db.Column(db.String(50), nullable=True)
    expected_count = db.Column(db.Integer, default=0)
    attachments_json = db.Column(db.Text, default="[]")

    budget = db.Column(db.Numeric(10, 2), default=0)
    status = db.Column(db.String(20), default="PENDING_SSG")
    remarks = db.Column(db.Text)
    qr_token = db.Column(db.String(64), unique=True, default=lambda: uuid.uuid4().hex)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    attendance_open_at = db.Column(db.DateTime, nullable=True)
    attendance_close_at = db.Column(db.DateTime, nullable=True)
    attendance_state = db.Column(db.String(10), default="AUTO")
    geofence_lat = db.Column(db.Float, nullable=True)
    geofence_lng = db.Column(db.Float, nullable=True)
    geofence_radius_m = db.Column(db.Integer, default=100)
    geofence_label = db.Column(db.String(120), nullable=True)

    attendance_logs = db.relationship(
        "AttendanceLog", backref="event", cascade="all, delete-orphan", lazy=True
    )
    registrations = db.relationship(
        "EventRegistration", backref="event", cascade="all, delete-orphan", lazy=True
    )
    sub_events = db.relationship(
        "EventSubEvent", backref="event", cascade="all, delete-orphan", lazy=True,
        order_by="EventSubEvent.sub_date, EventSubEvent.start_time",
    )

    @property
    def status_label(self) -> str:
        """Legacy short label (kept for compatibility)."""
        return {
            "PENDING_SSG": "Pending SSG",
            "PENDING_SAS": "Pending SAS",
            "APPROVED": "Approved",
            "REJECTED": "Rejected",
        }.get(self.status, self.status.replace("_", " ").title())

    @property
    def status_display(self) -> str:
        """
        Human-readable status label used across templates.

        - PENDING_SSG → "Pending SSG"     (waiting for SSG action)
        - PENDING_SAS → "Pending SAS"     (SSG endorsed, waiting for SAS)
        - APPROVED    → "Approved by SSG" (final state; SSG is the approver of record)
        - REJECTED    → "Rejected"
        """
        return {
            "PENDING_SSG": "Pending SSG",
            "PENDING_SAS": "Pending SAS",
            "APPROVED": "Approved by SSG",
            "REJECTED": "Rejected",
        }.get(self.status, self.status.replace("_", " ").title())

    @property
    def status_badge(self) -> str:
        return {
            "PENDING_SSG": "pending",
            "PENDING_SAS": "pending",
            "APPROVED": "approved",
            "REJECTED": "rejected",
        }.get(self.status, "neutral")

    @property
    def is_pending(self) -> bool:
        return self.status in ("PENDING_SSG", "PENDING_SAS")

    @property
    def effective_end_date(self):
        return self.end_date or self.event_date

    @property
    def is_multi_day(self) -> bool:
        return bool(self.event_date and self.end_date and self.end_date > self.event_date)

    @property
    def total_days(self) -> int:
        if not self.event_date:
            return 0
        end = self.effective_end_date
        return max(1, (end - self.event_date).days + 1)

    @property
    def event_days(self):
        if not self.event_date:
            return []
        end = self.effective_end_date
        days = []
        cur = self.event_date
        while cur <= end:
            days.append(cur)
            cur += timedelta(days=1)
        return days

    def day_index(self, day) -> int:
        if not self.event_date or day is None:
            return 0
        return (day - self.event_date).days + 1

    @property
    def attendance_state_label(self) -> str:
        return {
            "AUTO": "Auto (clock window)",
            "OPEN": "Open (officer override)",
            "CLOSED": "Closed (officer override)",
        }.get((self.attendance_state or "AUTO").upper(), "Auto")

    @property
    def attendance_window_start(self):
        if self.attendance_open_at:
            return self.attendance_open_at
        if self.event_date and self.start_time:
            return datetime.combine(self.event_date, self.start_time)
        return None

    @property
    def attendance_window_end(self):
        if self.attendance_close_at:
            return self.attendance_close_at
        if self.effective_end_date and self.end_time:
            return datetime.combine(self.effective_end_date, self.end_time)
        return None

    @property
    def attendance_is_open(self):
        now = datetime.now()
        today = now.date()
        state = (self.attendance_state or "AUTO").upper()

        if state == "OPEN":
            return True, "Officer opened attendance manually."
        if state == "CLOSED":
            return False, "Officer closed attendance manually."

        has_custom_window = bool(self.attendance_open_at or self.attendance_close_at)
        if not has_custom_window:
            if self.event_date and today < self.event_date:
                return False, (
                    f"Attendance opens on "
                    f"{self.event_date.strftime('%b %d, %Y')}."
                )
            if self.effective_end_date and today > self.effective_end_date:
                return False, (
                    f"Attendance closed on "
                    f"{self.effective_end_date.strftime('%b %d, %Y')}."
                )

        start = self.attendance_window_start
        end = self.attendance_window_end

        if start and now < start:
            return False, f"Attendance opens at {start.strftime('%b %d, %I:%M %p')}."
        if end and now > end:
            return False, f"Attendance closed at {end.strftime('%b %d, %I:%M %p')}."
        return True, "Within attendance window."

    @property
    def attendance_pct(self) -> float:
        logs = list(self.attendance_logs or [])
        total = len(logs)
        if not total:
            return 0.0
        present = sum(1 for l in logs if l.status == "PRESENT")
        return round((present / total) * 100, 1)

    @property
    def attendance_expected_pct(self):
        if not self.expected_count:
            return None
        present = sum(1 for l in self.attendance_logs or [] if l.status == "PRESENT")
        return round((present / max(self.expected_count, 1)) * 100, 1)

    @property
    def attachments(self):
        try:
            return json.loads(self.attachments_json or "[]")
        except (ValueError, TypeError):
            return []

    def set_attachments(self, items):
        self.attachments_json = json.dumps(items or [])


class EventSubEvent(db.Model):
    __tablename__ = "event_sub_events"
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(
        db.Integer, db.ForeignKey("events.id", ondelete="CASCADE"), nullable=False
    )
    title = db.Column(db.String(200), nullable=False)
    venue_name = db.Column(db.String(200), nullable=True)
    sub_date = db.Column(db.Date, nullable=True)
    start_time = db.Column(db.Time, nullable=True)
    end_time = db.Column(db.Time, nullable=True)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    geofence_radius_m = db.Column(db.Integer, default=100)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def display_date(self):
        return self.sub_date or (self.event.event_date if self.event else None)

    @property
    def has_geofence(self) -> bool:
        return self.latitude is not None and self.longitude is not None


class AttendanceLog(db.Model):
    __tablename__ = "attendance_logs"
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    time_in = db.Column(db.DateTime, default=datetime.utcnow)
    time_out = db.Column(db.DateTime, nullable=True)
    status = db.Column(db.String(10), default="PRESENT")
    verified_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)

    attendance_date = db.Column(db.Date, nullable=True)
    sub_event_id = db.Column(db.Integer, db.ForeignKey("event_sub_events.id"), nullable=True)

    face_verified = db.Column(db.Boolean, default=False)
    location_verified = db.Column(db.Boolean, default=False)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    distance_m = db.Column(db.Integer, nullable=True)
    verification_source = db.Column(db.String(20), default="MANUAL")

    student = db.relationship("User", foreign_keys=[student_id])
    verifier = db.relationship("User", foreign_keys=[verified_by])
    sub_event = db.relationship("EventSubEvent", foreign_keys=[sub_event_id])

    __table_args__ = (
        db.UniqueConstraint(
            "event_id", "student_id", "attendance_date",
            name="uq_event_student_day",
        ),
    )

    @property
    def effective_date(self):
        return self.attendance_date or (self.time_in.date() if self.time_in else None)


class EventRegistration(db.Model):
    __tablename__ = "event_registrations"
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    qr_code = db.Column(db.String(64), unique=True, default=lambda: uuid.uuid4().hex)
    status = db.Column(db.String(20), default="REGISTERED")
    registered_at = db.Column(db.DateTime, default=datetime.utcnow)

    student = db.relationship("User", backref="event_registrations")

    __table_args__ = (
        db.UniqueConstraint("event_id", "student_id", name="uq_event_registration"),
    )

    @property
    def is_active(self) -> bool:
        return self.status in ("REGISTERED", "ATTENDED")


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))