"""Demo jobs and applications, for showing Veyro without touching real companies.

Demo jobs are stored like other listings (source "demo"), so the apply kit and
the tracker work on them unchanged, but they never appear in real searches.

The demo journey:
1. The user applies by email. The email goes to the demo company inbox
   (DEMO_COMPANY_EMAIL, Veyro's own Gmail), not to a real company.
2. About 30 seconds later the "company" replies: selected for an interview
   (with a date, time, place or online, and the interviewer) or not selected.
3. The reply appears in Veyro's Messages and, when SMTP is set up, is also
   emailed from Veyro's Gmail to the user's own Gmail.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import random
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models import DiscoveredJob, InboxMessage, JobApplication, User, UserProfile
from app.services import mailer

DEMO_SOURCE = "demo"
DEMO_URL_PREFIX = "https://demo.veyro.app/jobs/"
REPLY_DELAY_SECONDS = 30
IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class DemoJob:
    slug: str
    title: str
    company: str
    location: str
    salary: tuple  # yearly INR (min, max)
    skills: tuple
    description: str
    outcome: str  # "accepted" (selected for interview) or "rejected"
    interviewer: str
    office: str  # interview address; "" means the interview is online
    reply: str = ""  # the rejection text


DEMO_JOBS: List[DemoJob] = [
    DemoJob(
        "brightpath-support", "Customer Support Executive (Tamil, Malayalam, English)",
        "BrightPath Services", "Kochi, Kerala, India", (300000, 420000), ("Communication",),
        "Answer customer calls and chats in Tamil, Malayalam, Hindi and English. Freshers "
        "welcome; good spoken communication needed. Day shift, 5 days a week.",
        "accepted", "Priya Nair, HR Manager",
        "BrightPath Services, 3rd Floor, Infopark Phase 1, Kakkanad, Kochi, Kerala 682042",
    ),
    DemoJob(
        "nimbus-python-intern", "Python Developer Intern", "Nimbus Labs",
        "Bengaluru, Karnataka, India", (180000, 240000), ("Python", "Django", "SQL"),
        "6-month internship building REST APIs with Python and Django. Students in their "
        "final years are welcome. Knowledge of SQL and Git is a plus.",
        "accepted", "Arjun Rao, Engineering Lead", "",
    ),
    DemoJob(
        "lingua-translator", "Hindi-English Translator", "LinguaBridge",
        "Remote, India", (240000, 360000), ("Communication",),
        "Translate product guides and support articles between Hindi and English. "
        "Must write clearly in both languages. Work from home.",
        "rejected", "Neha Sharma, Recruiter", "",
        "We have decided to move forward with candidates who have more professional "
        "translation experience. We will keep your profile for future openings.",
    ),
    DemoJob(
        "skyline-frontoffice", "Front Office Executive", "Skyline Hotels",
        "Chennai, Tamil Nadu, India", (216000, 300000), ("Communication",),
        "Greet guests, handle check-in and check-out, and answer phone calls. Fluency in "
        "English and Tamil required; Hindi is a plus.",
        "rejected", "Karthik Subramanian, Front Office Manager", "",
        "The position has now been filled. We will keep your resume on file for future openings.",
    ),
    DemoJob(
        "datawise-analyst", "Junior Data Analyst", "DataWise Analytics",
        "Hyderabad, Telangana, India", (360000, 480000), ("Python", "SQL", "Excel"),
        "Prepare reports and dashboards with SQL, Excel and Python. 0-1 years of experience. "
        "Good communication to explain findings to clients.",
        "accepted", "Sneha Reddy, Analytics Manager",
        "DataWise Analytics, 5th Floor, Cyber Towers, HITEC City, Hyderabad, Telangana 500081",
    ),
]

_BY_URL: Dict[str, DemoJob] = {f"{DEMO_URL_PREFIX}{job.slug}": job for job in DEMO_JOBS}
_TIMES = [(10, 0), (11, 30), (14, 0), (15, 30)]


def is_demo_url(url: Optional[str]) -> bool:
    return bool(url) and url in _BY_URL


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _description(job: DemoJob) -> str:
    to = mailer.demo_company_email()
    how = f"Apply by email to {to}." if to else "Apply by email to the hiring team."
    return f"{job.description}\n\n{how} (Demo job: the company's reply is simulated.)"


def ensure_demo_jobs(db: Session) -> List[DiscoveredJob]:
    """Store (or refresh) the demo listings and return them in order."""
    now = _now()
    rows: List[DiscoveredJob] = []
    for index, job in enumerate(DEMO_JOBS):
        url = f"{DEMO_URL_PREFIX}{job.slug}"
        row = db.query(DiscoveredJob).filter(DiscoveredJob.source_url == url).first()
        if row is None:
            row = DiscoveredJob(source=DEMO_SOURCE, source_url=url, dedupe_key=f"demo:{job.slug}")
            db.add(row)
        row.title = job.title
        row.company = job.company
        row.location = job.location
        row.work_mode = "remote" if job.location.lower().startswith("remote") else None
        row.required_skills_json = json.dumps(list(job.skills))
        row.description = _description(job)
        # Keep demo jobs fresh, so the stale-listing cleanup never removes them.
        row.posted_at = now - timedelta(days=index + 1)
        row.retrieved_at = now
        row.salary_min, row.salary_max = job.salary
        row.salary_currency = "INR"
        rows.append(row)
    db.commit()
    for row in rows:
        db.refresh(row)
    return rows


def schedule_reply(record: JobApplication) -> None:
    """A demo application just sent by email: the company 'replies' shortly."""
    if record.is_demo and record.status == "applied" and record.applied_via == "email":
        record.reply_due_at = _now() + timedelta(seconds=REPLY_DELAY_SECONDS)


def _interview_slot(seed: int, start: datetime) -> datetime:
    """A weekday 3-9 days ahead at a business hour, India time."""
    rng = random.Random(seed)
    day = (start.astimezone(IST) + timedelta(days=rng.randint(3, 9))).date()
    while day.weekday() >= 5:
        day += timedelta(days=1)
    hour, minute = rng.choice(_TIMES)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST).astimezone(timezone.utc)


def format_interview_time(when: datetime) -> str:
    local = when.astimezone(IST)
    return local.strftime("%A, %d %B %Y at %I:%M %p IST").replace(" 0", " ")


def _candidate_name(db: Session, user_id: int) -> str:
    profile = db.query(UserProfile).filter(UserProfile.user_id == user_id).first()
    user = db.get(User, user_id)
    return (profile and profile.name) or (user and user.name) or "Candidate"


def _reply_text(db: Session, record: JobApplication, job: DemoJob) -> tuple:
    """(subject, body) of the company's reply; fills in the interview on acceptance."""
    name = _candidate_name(db, record.user_id)
    interviewer_name = job.interviewer.split(",")[0]
    if job.outcome == "accepted":
        when = _interview_slot(record.id or 0, _now())
        record.status = "accepted"
        record.interview_at = when
        record.interview_mode = "in_person" if job.office else "online"
        record.interview_place = job.office or "Online video call (the joining link is sent a day before)"
        record.interviewer_name = job.interviewer
        record.interviewer_email = mailer.demo_company_email() or None
        mode_line = (
            f"Venue: {job.office}" if job.office
            else "Mode: Online video call. The joining link will be emailed a day before."
        )
        subject = f"Selected for interview: {record.title} at {record.company}"
        body = (
            f"Dear {name},\n\n"
            f"Thank you for applying for the {record.title} role at {record.company}. "
            "We liked your application and are happy to invite you to an interview.\n\n"
            f"Date and time: {format_interview_time(when)}\n"
            f"{mode_line}\n"
            f"Interviewer: {job.interviewer}"
            + (f" ({record.interviewer_email})" if record.interviewer_email else "")
            + "\n\nPlease reply to this email to confirm that you can attend, and bring a copy "
            "of your resume.\n\n"
            f"Best regards,\n{interviewer_name}\n{record.company}\n\n"
            "(Demo message from Veyro AI.)"
        )
    else:
        record.status = "rejected"
        subject = f"Your application for {record.title} at {record.company}"
        body = (
            f"Dear {name},\n\nThank you for applying for the {record.title} role at "
            f"{record.company}. {job.reply}\n\nWe wish you the best in your search.\n\n"
            f"Regards,\n{interviewer_name}\n{record.company}\n\n(Demo message from Veyro AI.)"
        )
    return subject, body


def _deliver(db: Session, record: JobApplication, *, send_email: bool) -> InboxMessage:
    job = _BY_URL.get(record.source_url)
    if job is None:
        job = DEMO_JOBS[3]  # unknown demo listing: a polite "no"
    subject, body = _reply_text(db, record, job)
    now = _now()
    record.notes = body.split("\n\n")[1] if "\n\n" in body else body
    record.reply_due_at = None
    record.updated_at = now
    user = db.get(User, record.user_id)
    emailed = bool(send_email and user and user.email) and mailer.send_email(
        user.email, subject, body,
        from_name=f"{job.interviewer.split(',')[0]} ({record.company})",
        reply_to=mailer.demo_company_email() or None,
    )
    message = InboxMessage(
        user_id=record.user_id,
        application_id=record.id,
        direction="in",
        kind="interview" if record.status == "accepted" else "reply",
        sender_name=f"{job.interviewer.split(',')[0]} · {record.company}",
        sender_email=mailer.demo_company_email() or None,
        recipient_email=user.email if user else None,
        subject=subject,
        body=body,
        is_demo=True,
        emailed=emailed,
        created_at=now,
    )
    db.add(message)
    return message


def deliver_due_replies(db: Session, *, send_email: bool = True) -> int:
    """Send the company's reply for each demo application whose time has come."""
    due = (
        db.query(JobApplication)
        .filter(
            JobApplication.is_demo.is_(True),
            JobApplication.status == "applied",
            JobApplication.reply_due_at.isnot(None),
            JobApplication.reply_due_at <= _now(),
        )
        .all()
    )
    delivered = 0
    for record in due:
        # Claim it first, so two checks at the same moment can't both reply.
        claimed = db.execute(
            update(JobApplication)
            .where(JobApplication.id == record.id, JobApplication.reply_due_at.isnot(None))
            .values(reply_due_at=None)
            .execution_options(synchronize_session=False)
        ).rowcount
        if claimed:
            _deliver(db, record, send_email=send_email)
            delivered += 1
    if due:
        db.commit()
    return delivered


def seed_demo_applications(db: Session, user_id: int) -> int:
    """Sample applications at every stage, for the tracker. Returns how many were added."""
    jobs = {row.source_url: row for row in ensure_demo_jobs(db)}
    now = _now()
    plan = [
        ("nimbus-python-intern", "accepted", "email", 3),
        ("skyline-frontoffice", "rejected", "email", 2),
        ("datawise-analyst", "interview", "link", 1),
        ("lingua-translator", "applied", "email", 0),
    ]
    added = 0
    for slug, status, via, days_ago in plan:
        url = f"{DEMO_URL_PREFIX}{slug}"
        if db.query(JobApplication).filter(JobApplication.source_url == url).first():
            continue
        row = jobs[url]
        when = now - timedelta(days=days_ago)
        record = JobApplication(
            user_id=user_id, job_id=row.id, title=row.title, company=row.company,
            location=row.location, source=DEMO_SOURCE, source_url=url, status="applied",
            is_demo=True, applied_via=via, created_at=when, updated_at=when,
            contact_email=mailer.demo_company_email() or None,
            cover_letter=(
                f"Dear {row.company} hiring team,\n\nI would like to apply for the "
                f"{row.title} role. (Sample cover letter for the demo.)"
            ),
        )
        db.add(record)
        db.flush()  # gives the record its id, used for the interview date
        if status in ("accepted", "rejected"):
            # Already answered: the reply is in Messages (no email for samples).
            message = _deliver(db, record, send_email=False)
            message.created_at = record.updated_at = when + timedelta(hours=5)
            message.is_read = True
        elif status == "interview":
            record.status = "interview"
        else:
            # Still waiting: its reply arrives during the demo.
            record.reply_due_at = now + timedelta(seconds=REPLY_DELAY_SECONDS)
        added += 1
    db.commit()
    return added


def clear_demo_applications(db: Session) -> int:
    db.query(InboxMessage).filter(InboxMessage.is_demo.is_(True)).delete(synchronize_session=False)
    removed = db.query(JobApplication).filter(JobApplication.is_demo.is_(True)).delete(
        synchronize_session=False
    )
    db.commit()
    return removed
