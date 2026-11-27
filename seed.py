from datetime import datetime, date, time, timedelta

from extensions import db
from models import User, Event, AttendanceLog


# ---------------------------------------------------------------------------
# Demo accounts — shared password for every role (capstone convenience)
# ---------------------------------------------------------------------------
DEMO_PASSWORD = "password123"

# Order matters for the printed summary: SAS, SSG, then CLUB.
DEMO_USERS = [
    # (school_id,   full_name,          email,                         role,   organization_name)
    ("ADMIN-001",  "Alex Morgan",       "alex.morgan@school.edu",      "SAS",  "Student Affairs & Services"),
    ("SSG-001",    "Juan Cruz",         "juan.cruz@school.edu",        "SSG",  "Supreme Student Government"),
    ("CLUB-001",   "Nadia Rahman",      "nadia.rahman@school.edu",     "CLUB", "Robotics Club"),
    ("CLUB-002",   "Daniel Wong",       "daniel.wong@school.edu",      "CLUB", "Cultural Society"),
    ("CLUB-003",   "Priya Selvam",      "priya.selvam@school.edu",     "CLUB", "Sports Council"),
    ("CLUB-004",   "Amir Hakim",        "amir.hakim@school.edu",       "CLUB", "Tech Innovators"),
    ("2024-0001",  "Ana Lopez",         "ana.lopez@school.edu",        "CLUB", "Robotics Club"),
    ("2024-0002",  "Mark Villanueva",   "mark.villanueva@school.edu",  "CLUB", "Cultural Society"),
    ("2024-0003",  "Sofia Reyes",       "sofia.reyes@school.edu",      "CLUB", "Sports Council"),
]


# ---------------------------------------------------------------------------
# Boot hook — runs on every Flask startup, idempotent
# ---------------------------------------------------------------------------
def init_db(app):
    with app.app_context():
        db.create_all()
        # Idempotent: upserts demo users, only seeds events/attendance if empty.
        seed_db()


# ---------------------------------------------------------------------------
# Upsert helper — create if missing, otherwise update in place
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Main seeder
# ---------------------------------------------------------------------------
def seed_db():
    print("Seeding...")

    # ---------- 1. Users (idempotent upsert) ----------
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

    # ---------- 2. Events (only if empty — preserves manual edits) ----------
    if Event.query.count() == 0:
        today = date.today()
        events = [
            # Pending approvals
            Event(title="National Robotics Championship — travel grant",
                  organizer_id=club1.id,
                  venue="Main Arena, Block C",
                  event_date=today + timedelta(days=17),
                  start_time=time(9, 0), end_time=time(17, 0),
                  budget=4800, target_audience="Robotics Club",
                  expected_count=50, category="Academic",
                  status="PENDING_SSG"),

            Event(title="Cultural Night 2025 — venue & catering",
                  organizer_id=club2.id,
                  venue="Auditorium",
                  event_date=today + timedelta(days=34),
                  start_time=time(19, 0), end_time=time(22, 0),
                  budget=9200, target_audience="All students",
                  expected_count=300, category="Cultural & Arts",
                  status="PENDING_SSG"),

            Event(title="Inter-faculty futsal league registration",
                  organizer_id=club3.id,
                  venue="Sports Complex",
                  event_date=today + timedelta(days=42),
                  start_time=time(14, 0), end_time=time(18, 0),
                  budget=2100, target_audience="All faculties",
                  expected_count=200, category="Sports & Recreation",
                  status="PENDING_SSG"),

            Event(title="Hackathon 36-hour venue extension",
                  organizer_id=club4.id,
                  venue="Engineering Labs",
                  event_date=today + timedelta(days=56),
                  start_time=time(8, 0), end_time=time(20, 0),
                  budget=1450, target_audience="CS students",
                  expected_count=80, category="Academic",
                  status="PENDING_SAS", remarks="Endorsed by SSG."),

            # Approved / upcoming
            Event(title="National Robotics Championship",
                  organizer_id=club1.id,
                  venue="Main Arena, Block C",
                  event_date=today + timedelta(days=12),
                  start_time=time(9, 0), end_time=time(17, 0),
                  budget=4800, target_audience="All students",
                  expected_count=60, category="Academic",
                  status="APPROVED"),

            Event(title="Leadership Workshop",
                  organizer_id=ssg.id,
                  venue="Seminar Hall 2",
                  event_date=today + timedelta(days=2),
                  start_time=time(14, 0), end_time=time(17, 0),
                  budget=800, target_audience="Officers",
                  expected_count=40, category="Leadership Training",
                  status="APPROVED"),

            Event(title="Community Clean-Up Day",
                  organizer_id=club1.id,
                  venue="Meet at Gate 2",
                  event_date=today + timedelta(days=6),
                  start_time=time(8, 0), end_time=time(12, 0),
                  budget=980, target_audience="Volunteers",
                  expected_count=100, category="Community Outreach",
                  status="APPROVED"),

            # Approved / completed (past dates → SSG "Completed" bucket)
            Event(title="Design Thinking Bootcamp",
                  organizer_id=ssg.id,
                  venue="Function Hall",
                  event_date=today - timedelta(days=6),
                  start_time=time(9, 0), end_time=time(16, 0),
                  budget=3200, target_audience="All students",
                  expected_count=80, category="Academic",
                  status="APPROVED"),

            Event(title="Blood Donation Drive",
                  organizer_id=club2.id,
                  venue="Gymnasium",
                  event_date=today - timedelta(days=13),
                  start_time=time(8, 0), end_time=time(15, 0),
                  budget=1500, target_audience="All students",
                  expected_count=150, category="Health & Wellness",
                  status="APPROVED"),

            Event(title="Career Fair 2025",
                  organizer_id=ssg.id,
                  venue="Covered Court",
                  event_date=today - timedelta(days=21),
                  start_time=time(9, 0), end_time=time(17, 0),
                  budget=5600, target_audience="All students",
                  expected_count=400, category="Academic",
                  status="APPROVED"),

            # Rejected
            Event(title="Esports Tournament",
                  organizer_id=club4.id,
                  venue="Computer Lab 3",
                  event_date=today - timedelta(days=2),
                  start_time=time(10, 0), end_time=time(17, 0),
                  budget=2200, target_audience="Gamers",
                  expected_count=60, category="Sports & Recreation",
                  status="REJECTED",
                  remarks="Venue conflict with scheduled exams."),
        ]
        db.session.add_all(events)
        db.session.commit()

    # ---------- 3. Attendance (only if empty) ----------
    if AttendanceLog.query.count() == 0:
        approved = Event.query.filter_by(status="APPROVED").all()
        students = [stu1, stu2, stu3]
        for ev in approved:
            if not ev.event_date or not ev.start_time:
                continue
            for i, s in enumerate(students):
                base = (
                    datetime.combine(ev.event_date, ev.start_time)
                    + timedelta(minutes=i * 5)
                )
                db.session.add(AttendanceLog(
                    event_id=ev.id,
                    student_id=s.id,
                    time_in=base,
                    status="LATE" if i > 2 else "PRESENT",
                    verified_by=ev.organizer_id,
                ))
        db.session.commit()

    # ---------- Summary ----------
    print(
        f"Seeded {User.query.count()} users, {Event.query.count()} events, "
        f"{AttendanceLog.query.count()} attendance records."
    )
    print(f"Demo credentials (password: {DEMO_PASSWORD}):")
    print("  SAS  →  ADMIN-001  (Alex Morgan)")
    print("  SSG  →  SSG-001    (Juan Cruz)")
    print("  CLUB →  CLUB-001   (Nadia Rahman)")


# ---------------------------------------------------------------------------
# Standalone entrypoint — `python seed.py`
# ---------------------------------------------------------------------------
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
        # Seeding doesn't need OAuth; ignore if it isn't configured.
        pass

    with app.app_context():
        db.create_all()
        seed_db()