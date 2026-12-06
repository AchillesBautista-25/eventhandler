from datetime import datetime, date, time, timedelta

from extensions import db
from models import User, Event, AttendanceLog, EventRegistration


DEMO_PASSWORD = "password123"

DEMO_USERS = [
    ("ADMIN-001", "Alex Morgan",       "alex.morgan@school.edu",      "SAS",     "Student Affairs & Services"),
    ("SSG-001",   "Juan Cruz",         "juan.cruz@school.edu",        "SSG",     "Supreme Student Government"),
    ("CLUB-001",  "Nadia Rahman",      "nadia.rahman@school.edu",     "CLUB",    "Robotics Club"),
    ("CLUB-002",  "Daniel Wong",       "daniel.wong@school.edu",      "CLUB",    "Cultural Society"),
    ("CLUB-003",  "Priya Selvam",      "priya.selvam@school.edu",     "CLUB",    "Sports Council"),
    ("CLUB-004",  "Amir Hakim",        "amir.hakim@school.edu",       "CLUB",    "Tech Innovators"),
    ("2024-0001", "Aria Dela Cruz",    "aria.delacruz@school.edu",    "STUDENT", None),
    ("2024-0002", "Mark Villanueva",   "mark.villanueva@school.edu",  "STUDENT", None),
    ("2024-0003", "Sofia Reyes",       "sofia.reyes@school.edu",      "STUDENT", None),
]


def _migrate_schema():
    """
    Idempotent in-place migration for ALL model additions.

    Runs inside init_db() right after create_all() and BEFORE seed_db(),
    so seed queries never hit a missing column on an existing SQLite DB.

    Fresh DBs: create_all() already creates all columns → all ALTERs are no-ops.
    Existing DBs: adds only the missing columns below.
    """
    from sqlalchemy import text, inspect
    try:
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())

        # ---- users table ----
        if "users" in tables:
            cols = {c["name"] for c in insp.get_columns("users")}
            user_cols = {
                "age": "INTEGER",
                "birthday": "DATE",
                "place_of_birth": "VARCHAR(200)",
                "face_photo_path": "VARCHAR(255)",
                "id_front_path": "VARCHAR(255)",
                "id_back_path": "VARCHAR(255)",
                "cor_file_path": "VARCHAR(255)",
            }
            for name, col_type in user_cols.items():
                if name not in cols:
                    with db.engine.begin() as conn:
                        conn.execute(
                            text(f"ALTER TABLE users ADD COLUMN {name} {col_type}")
                        )

        # ---- events table ----
        if "events" in tables:
            cols = {c["name"] for c in insp.get_columns("events")}
            if "end_date" not in cols:
                with db.engine.begin() as conn:
                    conn.execute(
                        text("ALTER TABLE events ADD COLUMN end_date DATE")
                    )

        # ---- attendance_logs table ----
        if "attendance_logs" in tables:
            cols = {c["name"] for c in insp.get_columns("attendance_logs")}
            if "attendance_date" not in cols:
                with db.engine.begin() as conn:
                    conn.execute(
                        text("ALTER TABLE attendance_logs ADD COLUMN attendance_date DATE")
                    )
            if "sub_event_id" not in cols:
                with db.engine.begin() as conn:
                    conn.execute(
                        text("ALTER TABLE attendance_logs ADD COLUMN sub_event_id INTEGER")
                    )

    except Exception as exc:
        # Never block startup on migration failures — log and continue.
        print(f"[schema-migrate] {exc}")


def init_db(app):
    with app.app_context():
        db.create_all()
        _migrate_schema()   # Runs BEFORE seed_db so seed queries are safe
        seed_db()


def _upsert_user(school_id, full_name, email, role, organization_name, password):
    user = User.query.filter_by(school_id=school_id).first()
    if user is None:
        user = User(school_id=school_id)
        db.session.add(user)
    user.full_name = full_name
    user.email = email
    user.role = role
    user.organization_name = organization_name
    user.set_password(password)
    return user


def seed_db():
    print("Seeding...")

    # ---- 1. Users ----
    by_id = {}
    for school_id, full_name, email, role, org in DEMO_USERS:
        by_id[school_id] = _upsert_user(
            school_id, full_name, email, role, org, DEMO_PASSWORD
        )
    db.session.commit()

    ssg    = by_id["SSG-001"]
    club1  = by_id["CLUB-001"]
    club2  = by_id["CLUB-002"]
    club3  = by_id["CLUB-003"]
    club4  = by_id["CLUB-004"]
    stu1   = by_id["2024-0001"]
    stu2   = by_id["2024-0002"]
    stu3   = by_id["2024-0003"]

    # ---- 2. Events ----
    if Event.query.count() == 0:
        today = date.today()

        events = [
            # === DEMO event for today — attendance is OPEN, no geofence ===
            # Officer can flip geofence on via the Attendance Settings page.
            Event(
                title="Science & Innovation Fair",
                organizer_id=ssg.id,
                venue="Main Auditorium",
                event_date=today,
                start_time=time(9, 0), end_time=time(12, 0),
                budget=0, target_audience="All students",
                expected_count=200, category="Academic",
                status="APPROVED",
                attendance_state="OPEN",
                attendance_open_at=datetime.combine(today, time(8, 0)),
                attendance_close_at=datetime.combine(today, time(12, 30)),
                # geofence_lat/lng/radius deliberately unset for easy demo
                geofence_label=None,
            ),

            # Pending approvals
            Event(title="National Robotics Championship — travel grant",
                  organizer_id=club1.id, venue="Main Arena, Block C",
                  event_date=today + timedelta(days=17),
                  start_time=time(9, 0), end_time=time(17, 0),
                  budget=4800, target_audience="Robotics Club",
                  expected_count=50, category="Academic",
                  status="PENDING_SSG"),
            Event(title="Cultural Night 2025 — venue & catering",
                  organizer_id=club2.id, venue="Auditorium",
                  event_date=today + timedelta(days=34),
                  start_time=time(19, 0), end_time=time(22, 0),
                  budget=9200, target_audience="All students",
                  expected_count=300, category="Cultural & Arts",
                  status="PENDING_SSG"),
            Event(title="Inter-faculty futsal league registration",
                  organizer_id=club3.id, venue="Sports Complex",
                  event_date=today + timedelta(days=42),
                  start_time=time(14, 0), end_time=time(18, 0),
                  budget=2100, target_audience="All faculties",
                  expected_count=200, category="Sports & Recreation",
                  status="PENDING_SSG"),
            Event(title="Hackathon 36-hour venue extension",
                  organizer_id=club4.id, venue="Engineering Labs",
                  event_date=today + timedelta(days=56),
                  start_time=time(8, 0), end_time=time(20, 0),
                  budget=1450, target_audience="CS students",
                  expected_count=80, category="Academic",
                  status="PENDING_SAS", remarks="Endorsed by SSG."),

            # Upcoming approved events
            Event(title="Intramurals: Basketball Finals",
                  organizer_id=club3.id, venue="Gymnasium",
                  event_date=today + timedelta(days=2),
                  start_time=time(13, 30), end_time=time(17, 0),
                  budget=2100, target_audience="All students",
                  expected_count=150, category="Sports & Recreation",
                  status="APPROVED"),
            Event(title="Arts & Music Festival",
                  organizer_id=club2.id, venue="Covered Court",
                  event_date=today + timedelta(days=6),
                  start_time=time(15, 0), end_time=time(19, 0),
                  budget=3400, target_audience="All students",
                  expected_count=200, category="Cultural & Arts",
                  status="APPROVED"),

            # Geofenced upcoming event (used in geofence demo)
            Event(
                title="Robotics Club: Build Day",
                organizer_id=club1.id, venue="Tech Lab",
                event_date=today + timedelta(days=8),
                start_time=time(14, 0), end_time=time(17, 0),
                budget=1800, target_audience="Robotics Club",
                expected_count=30, category="Academic",
                status="APPROVED",
                geofence_lat=13.2236, geofence_lng=120.5957,
                geofence_radius_m=500,
                geofence_label="OMSC Main Campus — Tech Lab",
            ),

            # Past approved events (attendance history)
            Event(title="Leadership Summit 2025",
                  organizer_id=ssg.id, venue="Gymnasium",
                  event_date=today - timedelta(days=12),
                  start_time=time(9, 0), end_time=time(16, 0),
                  budget=3200, target_audience="All students",
                  expected_count=120, category="Leadership Training",
                  status="APPROVED"),
            Event(title="Career & College Orientation",
                  organizer_id=ssg.id, venue="AV Room 2",
                  event_date=today - timedelta(days=20),
                  start_time=time(9, 0), end_time=time(12, 0),
                  budget=1500, target_audience="All students",
                  expected_count=100, category="Academic",
                  status="APPROVED"),

            # Rejected
            Event(title="Esports Tournament",
                  organizer_id=club4.id, venue="Computer Lab 3",
                  event_date=today - timedelta(days=2),
                  start_time=time(10, 0), end_time=time(17, 0),
                  budget=2200, target_audience="Gamers",
                  expected_count=60, category="Sports & Recreation",
                  status="REJECTED",
                  remarks="Venue conflict with scheduled exams."),
        ]
        db.session.add_all(events)
        db.session.commit()

    # ---- 3. Registrations ----
    if EventRegistration.query.count() == 0:
        today = date.today()
        approved = Event.query.filter_by(status="APPROVED").all()

        upcoming_approved = [e for e in approved
                             if e.event_date and e.event_date >= today]
        past_approved = [e for e in approved
                         if e.event_date and e.event_date < today]

        for stu in (stu1, stu2, stu3):
            for ev in upcoming_approved[:3]:
                db.session.add(EventRegistration(
                    event_id=ev.id, student_id=stu.id, status="REGISTERED",
                ))
            for ev in past_approved[:2]:
                db.session.add(EventRegistration(
                    event_id=ev.id, student_id=stu.id, status="ATTENDED",
                ))
        db.session.commit()

    # ---- 4. Attendance logs (seeded as OFFICER check-ins) ----
    if AttendanceLog.query.count() == 0:
        today = date.today()
        past_approved = [
            e for e in Event.query.filter_by(status="APPROVED").all()
            if e.event_date and e.event_date < today
        ]
        students = [stu1, stu2, stu3]
        for ev in past_approved:
            if not ev.start_time:
                continue
            for i, s in enumerate(students):
                base = (
                    datetime.combine(ev.event_date, ev.start_time)
                    + timedelta(minutes=i * 5)
                )
                db.session.add(AttendanceLog(
                    event_id=ev.id, student_id=s.id, time_in=base,
                    attendance_date=ev.event_date,
                    status="LATE" if i > 2 else "PRESENT",
                    verified_by=ev.organizer_id,
                    verification_source="OFFICER",
                    face_verified=False,
                    location_verified=False,
                ))
        db.session.commit()

    print(
        f"Seeded {User.query.count()} users, {Event.query.count()} events, "
        f"{EventRegistration.query.count()} registrations, "
        f"{AttendanceLog.query.count()} attendance records."
    )
    print(f"Demo credentials (password: {DEMO_PASSWORD}):")
    print("  SAS     →  ADMIN-001  (Alex Morgan)")
    print("  SSG     →  SSG-001    (Juan Cruz)")
    print("  CLUB    →  CLUB-001   (Nadia Rahman)")
    print("  STUDENT →  2024-0001  (Aria Dela Cruz)")


if __name__ == "__main__":
    from flask import Flask
    from config import Config
    from extensions import login_manager, oauth

    app = Flask(__name__)
    app.config.from_object(Config)
    db.init_app(app)
    login_manager.init_app(app)
    try:
        oauth.init_app(app)
    except Exception:
        pass

    with app.app_context():
        db.create_all()
        _migrate_schema()
        seed_db()