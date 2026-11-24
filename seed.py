from datetime import datetime, date, time, timedelta
from extensions import db
from models import User, Event, AttendanceLog


def init_db(app):
    with app.app_context():
        db.create_all()
        if User.query.count() == 0:
            seed_db()


def seed_db():
    print("Seeding...")

    users = [
        User(school_id="ADMIN-001", full_name="Alex Morgan", email="alex.morgan@school.edu",
             role="SAS", organization_name="Student Affairs & Services"),
        User(school_id="SSG-001", full_name="Juan Cruz", email="juan.cruz@school.edu",
             role="SSG", organization_name="Supreme Student Government"),
        User(school_id="CLUB-001", full_name="Nadia Rahman", email="nadia.rahman@school.edu",
             role="CLUB", organization_name="Robotics Club"),
        User(school_id="CLUB-002", full_name="Daniel Wong", email="daniel.wong@school.edu",
             role="CLUB", organization_name="Cultural Society"),
        User(school_id="CLUB-003", full_name="Priya Selvam", email="priya.selvam@school.edu",
             role="CLUB", organization_name="Sports Council"),
        User(school_id="CLUB-004", full_name="Amir Hakim", email="amir.hakim@school.edu",
             role="CLUB", organization_name="Tech Innovators"),
        User(school_id="2024-0001", full_name="Ana Lopez", email="ana.lopez@school.edu",
             role="CLUB", organization_name="Robotics Club"),
        User(school_id="2024-0002", full_name="Mark Villanueva", email="mark.villanueva@school.edu",
             role="CLUB", organization_name="Cultural Society"),
        User(school_id="2024-0003", full_name="Sofia Reyes", email="sofia.reyes@school.edu",
             role="CLUB", organization_name="Sports Council"),
    ]
    for u in users:
        u.set_password("password123")
        db.session.add(u)
    db.session.commit()

    sas, ssg, club1, club2, club3, club4, stu1, stu2, stu3 = users
    today = date.today()

    events = [
        Event(title="National Robotics Championship — travel grant", organizer_id=club1.id,
              venue="Main Arena, Block C", event_date=today + timedelta(days=17),
              start_time=time(9, 0), end_time=time(17, 0), budget=4800,
              target_audience="Robotics Club", status="PENDING_SSG"),
        Event(title="Cultural Night 2025 — venue & catering", organizer_id=club2.id,
              venue="Auditorium", event_date=today + timedelta(days=34),
              start_time=time(19, 0), end_time=time(22, 0), budget=9200,
              target_audience="All students", status="PENDING_SSG"),
        Event(title="Inter-faculty futsal league registration", organizer_id=club3.id,
              venue="Sports Complex", event_date=today + timedelta(days=42),
              start_time=time(14, 0), end_time=time(18, 0), budget=2100,
              target_audience="All faculties", status="PENDING_SSG"),
        Event(title="Hackathon 36-hour venue extension", organizer_id=club4.id,
              venue="Engineering Labs", event_date=today + timedelta(days=56),
              start_time=time(8, 0), end_time=time(20, 0), budget=1450,
              target_audience="CS students", status="PENDING_SAS",
              remarks="Endorsed by SSG."),
        Event(title="National Robotics Championship", organizer_id=club1.id,
              venue="Main Arena, Block C", event_date=today + timedelta(days=12),
              start_time=time(9, 0), end_time=time(17, 0), budget=4800,
              target_audience="All students", status="APPROVED"),
        Event(title="Leadership Workshop", organizer_id=ssg.id,
              venue="Seminar Hall 2", event_date=today + timedelta(days=2),
              start_time=time(14, 0), end_time=time(17, 0), budget=800,
              target_audience="Officers", status="APPROVED"),
        Event(title="Community Clean-Up Day", organizer_id=club1.id,
              venue="Meet at Gate 2", event_date=today + timedelta(days=6),
              start_time=time(8, 0), end_time=time(12, 0), budget=980,
              target_audience="Volunteers", status="APPROVED"),
        Event(title="Design Thinking Bootcamp", organizer_id=ssg.id,
              venue="Function Hall", event_date=today - timedelta(days=6),
              start_time=time(9, 0), end_time=time(16, 0), budget=3200,
              target_audience="All students", status="APPROVED"),
        Event(title="Blood Donation Drive", organizer_id=club2.id,
              venue="Gymnasium", event_date=today - timedelta(days=13),
              start_time=time(8, 0), end_time=time(15, 0), budget=1500,
              target_audience="All students", status="APPROVED"),
        Event(title="Career Fair 2025", organizer_id=ssg.id,
              venue="Covered Court", event_date=today - timedelta(days=21),
              start_time=time(9, 0), end_time=time(17, 0), budget=5600,
              target_audience="All students", status="APPROVED"),
        Event(title="Esports Tournament", organizer_id=club4.id,
              venue="Computer Lab 3", event_date=today - timedelta(days=2),
              start_time=time(10, 0), end_time=time(17, 0), budget=2200,
              target_audience="Gamers", status="REJECTED",
              remarks="Venue conflict with scheduled exams."),
    ]
    db.session.add_all(events)
    db.session.commit()

    approved = [e for e in events if e.status == "APPROVED"]
    students = [stu1, stu2, stu3]
    for ev in approved:
        for i, s in enumerate(students):
            base = datetime.combine(ev.event_date, ev.start_time) + timedelta(minutes=i * 5)
            db.session.add(AttendanceLog(
                event_id=ev.id, student_id=s.id, time_in=base,
                status="LATE" if i > 2 else "PRESENT", verified_by=ev.organizer_id,
            ))
    db.session.commit()
    print(f"Seeded {len(users)} users, {len(events)} events, "
          f"{AttendanceLog.query.count()} attendance records.")
    print("Demo: ADMIN-001 / SSG-001 / CLUB-001 (password123)")