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
import re
from typing import Dict, List, Optional, Sequence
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

# More demo jobs across common kinds of work (tech, trades, BPO, office).
DEMO_JOBS += [
    DemoJob(
        "orbit-system-engineer", "System Engineer (Linux & Networking)", "Orbit Infotech",
        "Pune, Maharashtra, India", (420000, 600000), ("Linux", "Networking", "Shell"),
        "Look after Linux servers, user accounts, backups and office networks. Handle tickets and "
        "keep systems patched. 0-2 years; CCNA or RHCSA is a plus.",
        "accepted", "Rahul Kulkarni, IT Infrastructure Manager",
        "Orbit Infotech, 4th Floor, Magarpatta Cybercity, Hadapsar, Pune, Maharashtra 411013",
    ),
    DemoJob(
        "zenith-computer-operator", "Computer Operator & Data Entry", "Zenith Logistics",
        "Coimbatore, Tamil Nadu, India", (168000, 216000), ("MS Excel", "Typing"),
        "Enter shipment details, keep Excel registers up to date and prepare daily reports. "
        "Typing speed of 30+ words per minute. Freshers welcome; Tamil and English needed.",
        "accepted", "Lakshmi Narayanan, Office Manager",
        "Zenith Logistics, 2nd Floor, Avinashi Road, Peelamedu, Coimbatore, Tamil Nadu 641004",
    ),
    DemoJob(
        "voltline-electrician", "Electrician (Industrial & Building Maintenance)", "VoltLine Facility Services",
        "Thrissur, Kerala, India", (240000, 330000), ("Electrical wiring",),
        "Install and repair wiring, panels and motors at client sites. ITI in Electrical with a "
        "valid wireman licence. 1-3 years of experience; overtime paid.",
        "accepted", "Joseph Varghese, Maintenance Supervisor",
        "VoltLine Facility Services, Shoranur Road, Thiruvambady, Thrissur, Kerala 680022",
    ),
    DemoJob(
        "pixelcraft-web-designer", "Web Designer (Figma, HTML, CSS)", "PixelCraft Studio",
        "Remote, India", (300000, 420000), ("Figma", "HTML", "CSS"),
        "Design landing pages and small business websites in Figma and build them in HTML and CSS. "
        "Share a portfolio link. Freshers with good samples are welcome.",
        "rejected", "Meera Joshi, Design Lead", "",
        "We have chosen a candidate with more client website work in their portfolio. Please apply "
        "again once you have a few more live sites to show.",
    ),
    DemoJob(
        "brightbyte-frontend", "Frontend Developer (React)", "BrightByte Technologies",
        "Bengaluru, Karnataka, India", (480000, 720000), ("React", "JavaScript", "CSS"),
        "Build responsive screens in React and TypeScript, connect REST APIs and fix UI bugs. "
        "0-2 years of experience; a GitHub profile with projects helps.",
        "accepted", "Vikram Shetty, Engineering Manager", "",
    ),
    DemoJob(
        "stackforge-mern", "MERN Stack Developer", "StackForge Labs",
        "Kochi, Kerala, India", (420000, 660000), ("MongoDB", "Express", "React", "Node.js"),
        "Build full-stack features with MongoDB, Express, React and Node.js, write REST APIs and "
        "deploy to the cloud. Freshers with a full-stack project are welcome.",
        "accepted", "Anjali Menon, Tech Lead",
        "StackForge Labs, Thejaswini Building, Technopark Phase 1, Kochi, Kerala 682030",
    ),
    DemoJob(
        "corebridge-java", "Java Developer (Spring Boot)", "CoreBridge Software",
        "Hyderabad, Telangana, India", (500000, 800000), ("Java", "Spring Boot", "SQL"),
        "Develop backend services in Java and Spring Boot with MySQL. Write unit tests and review "
        "code. 0-2 years of experience; good OOP and SQL basics required.",
        "rejected", "Srinivas Rao, Senior Engineering Manager", "",
        "We are looking for someone with more hands-on Spring Boot experience for this opening. "
        "We will keep your resume for upcoming fresher roles.",
    ),
    DemoJob(
        "callnest-bpo-voice", "BPO Voice Process (Hindi & English)", "CallNest Solutions",
        "Noida, Uttar Pradesh, India", (216000, 300000), ("Communication",),
        "Answer inbound customer calls for a telecom client in Hindi and English. Rotational "
        "shifts with cab facility. Freshers and graduates welcome.",
        "accepted", "Pooja Verma, HR Executive",
        "CallNest Solutions, Tower B, Sector 62, Noida, Uttar Pradesh 201309",
    ),
    DemoJob(
        "datanest-bpo-nonvoice", "BPO Non-Voice (Chat & Email Support)", "DataNest Services",
        "Mohali, Punjab, India", (192000, 264000), ("Communication", "Typing"),
        "Reply to customer chats and emails for an e-commerce client. Good written English and "
        "typing speed. Day shift, 5 days a week.",
        "rejected", "Harpreet Kaur, Team Leader", "",
        "All seats in this batch are now filled. We will contact you when the next batch opens.",
    ),
    DemoJob(
        "finpoint-accounts", "Accounts Executive (Tally & GST)", "FinPoint Associates",
        "Chennai, Tamil Nadu, India", (240000, 360000), ("Tally", "GST", "MS Excel"),
        "Handle billing, GST returns, bank reconciliation and vouchers in Tally. B.Com graduates "
        "with Tally knowledge preferred.",
        "accepted", "Ramesh Iyer, Finance Manager",
        "FinPoint Associates, 3rd Floor, Anna Salai, Teynampet, Chennai, Tamil Nadu 600018",
    ),
    DemoJob(
        "cloudrise-it-support", "IT Support Engineer (Desktop & Network)", "CloudRise IT Services",
        "Ahmedabad, Gujarat, India", (264000, 384000), ("Windows", "Networking"),
        "Set up laptops, fix Windows and printer issues, manage Wi-Fi and help users on call. "
        "Diploma or degree in IT; freshers welcome.",
        "accepted", "Nirav Patel, IT Manager",
        "CloudRise IT Services, Sindhu Bhavan Road, Bodakdev, Ahmedabad, Gujarat 380054",
    ),
]

# Demo jobs for more kinds of work, so most searches have a matching one to try.
DEMO_JOBS += [
    DemoJob(
        "pyworks-python-developer", "Python Developer", "PyWorks Technologies",
        "Bengaluru, Karnataka, India", (420000, 660000), ("Python", "Django", "SQL"),
        "Build and maintain web backends in Python and Django, write REST APIs and SQL queries. "
        "0-2 years of experience; a project on GitHub helps.",
        "accepted", "Nikhil Bhat, Engineering Manager", "",
    ),
    DemoJob(
        "palmgrove-hotel-management", "Hotel Management Executive", "Palm Grove Hotels",
        "Kochi, Kerala, India", (240000, 360000), ("Hospitality", "Communication"),
        "Support daily hotel operations: guest service, housekeeping checks and restaurant "
        "bookings. BHM or diploma in hotel management; freshers welcome.",
        "accepted", "Thomas Kurian, General Manager",
        "Palm Grove Hotels, Marine Drive, Kochi, Kerala 682031",
    ),
    DemoJob(
        "saffron-chef", "Commis Chef / Cook", "Saffron Table Restaurants",
        "Hyderabad, Telangana, India", (204000, 300000), ("Cooking", "Food safety"),
        "Prepare ingredients, cook South Indian and tandoor dishes and keep the kitchen clean. "
        "Freshers with a culinary certificate are welcome.",
        "accepted", "Imran Khan, Head Chef",
        "Saffron Table, Road No. 12, Banjara Hills, Hyderabad, Telangana 500034",
    ),
    DemoJob(
        "bluewave-shipping", "Shipping & Logistics Executive", "BlueWave Freight",
        "Chennai, Tamil Nadu, India", (264000, 384000), ("Documentation", "MS Excel"),
        "Prepare shipping documents, track containers and coordinate with customs agents and "
        "transporters. Graduates welcome; basic Excel needed.",
        "accepted", "Suresh Babu, Operations Manager",
        "BlueWave Freight, Rajaji Salai, George Town, Chennai, Tamil Nadu 600001",
    ),
    DemoJob(
        "carewell-nurse", "Staff Nurse", "CareWell Hospital",
        "Coimbatore, Tamil Nadu, India", (240000, 360000), ("Patient care",),
        "Care for inpatients, give medicines and keep patient records. GNM or B.Sc Nursing with "
        "a valid council registration.",
        "accepted", "Dr. Kavitha Raman, Nursing Superintendent",
        "CareWell Hospital, Sathy Road, Ganapathy, Coimbatore, Tamil Nadu 641006",
    ),
    DemoJob(
        "brightminds-teacher", "School Teacher (Maths & Science)", "BrightMinds Public School",
        "Mysuru, Karnataka, India", (240000, 372000), ("Teaching", "Communication"),
        "Teach Maths and Science to classes 6 to 8 in English. B.Sc with B.Ed preferred.",
        "rejected", "Latha Murthy, Principal", "",
        "We have chosen a candidate with more classroom experience for this year. "
        "We will contact you if another post opens.",
    ),
    DemoJob(
        "swiftgo-driver", "Delivery Driver", "SwiftGo Couriers",
        "Bengaluru, Karnataka, India", (216000, 300000), ("Driving licence",),
        "Deliver parcels across the city by van or two-wheeler. Valid driving licence and a "
        "smartphone needed. Fuel and incentives paid.",
        "accepted", "Manjunath Gowda, Hub Supervisor",
        "SwiftGo Couriers, 80 Feet Road, Koramangala, Bengaluru, Karnataka 560034",
    ),
    DemoJob(
        "growthlane-sales", "Sales Executive", "GrowthLane Retail",
        "Mumbai, Maharashtra, India", (252000, 420000), ("Sales", "Communication"),
        "Meet shop owners, explain products and close orders. Freshers welcome; salary plus "
        "monthly incentives.",
        "accepted", "Farhan Shaikh, Area Sales Manager",
        "GrowthLane Retail, SV Road, Andheri West, Mumbai, Maharashtra 400058",
    ),
    DemoJob(
        "buzzloop-marketing", "Digital Marketing Executive", "BuzzLoop Media",
        "Remote, India", (276000, 420000), ("SEO", "Social media"),
        "Run social media pages, write posts and track ads and SEO results for small businesses.",
        "accepted", "Ritika Malhotra, Marketing Lead", "",
    ),
    DemoJob(
        "peoplefirst-hr", "HR Recruiter", "PeopleFirst Consulting",
        "Pune, Maharashtra, India", (240000, 360000), ("Recruitment", "Communication"),
        "Source candidates, screen them by phone and arrange interviews. Any graduate; good "
        "spoken English and Hindi.",
        "accepted", "Sonal Deshpande, HR Manager",
        "PeopleFirst Consulting, FC Road, Shivajinagar, Pune, Maharashtra 411005",
    ),
    DemoJob(
        "ironbridge-mechanical", "Mechanical Engineer (Maintenance)", "IronBridge Industries",
        "Coimbatore, Tamil Nadu, India", (300000, 450000), ("AutoCAD", "Maintenance"),
        "Maintain pumps and production machines, plan servicing and read AutoCAD drawings. "
        "Diploma or B.E. Mechanical; freshers welcome.",
        "accepted", "Senthil Kumar, Plant Head",
        "IronBridge Industries, SIDCO Estate, Kurichi, Coimbatore, Tamil Nadu 641021",
    ),
    DemoJob(
        "stonepeak-civil", "Civil Site Engineer", "StonePeak Constructions",
        "Thiruvananthapuram, Kerala, India", (288000, 420000), ("AutoCAD", "Site supervision"),
        "Supervise site work, check measurements and keep daily progress reports. Diploma or "
        "B.Tech Civil.",
        "rejected", "Harikrishnan Nair, Project Manager", "",
        "This site position has now been filled. We will keep your resume for our next project.",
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
    # One lookup for all of them: a query per job is slow on a hosted database.
    stored = {
        row.source_url: row
        for row in db.query(DiscoveredJob).filter(DiscoveredJob.source_url.in_(list(_BY_URL))).all()
    }
    for index, job in enumerate(DEMO_JOBS):
        url = f"{DEMO_URL_PREFIX}{job.slug}"
        row = stored.get(url)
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
    # Reload them together (a commit expires every row).
    order = {url: i for i, url in enumerate(_BY_URL)}
    fresh = db.query(DiscoveredJob).filter(DiscoveredJob.source_url.in_(list(order))).all()
    return sorted(fresh, key=lambda row: order[row.source_url])


_WORD = re.compile(r"[a-z]+")


def demo_jobs_for_search(
    db: Session,
    search_words: str,
    job_type: Optional[str] = None,
    limit: int = 3,
    roles: Sequence[str] = (),
) -> List[DiscoveredJob]:
    """The demo jobs closest to what the person searched for, for a 'Demo jobs' section.

    job_type "job" leaves demo internships out, "internship" keeps only them.
    With roles (the job titles searched for, the person's own words first), only
    demo jobs titled as that work are returned: "python developer" brings the
    Python Developer, not every software job. When nothing matches the list is
    empty: never unrelated jobs.
    """
    from app.services.job_schemas import classify_employment
    from app.services.role_match import SIMILAR, role_relevance, searchable_roles

    rows = ensure_demo_jobs(db)
    if job_type in ("job", "internship"):
        rows = [r for r in rows if classify_employment(r.title, r.description) == job_type]
    roles = searchable_roles(roles)
    if roles:
        chosen: List[DiscoveredJob] = []
        for role in roles:
            levels = {r.id: role_relevance([role], r.title, r.required_skills_json) for r in rows}
            best = max(levels.values(), default=0)
            if best >= SIMILAR:
                chosen = [r for r in rows if levels[r.id] == best]
                break
        rows = chosen
    wanted = {w for w in _WORD.findall((search_words or "").lower()) if len(w) > 2}

    def overlap(row: DiscoveredJob) -> int:
        words = set(_WORD.findall(f"{row.title} {row.description} {row.required_skills_json}".lower()))
        return len(wanted & words)

    ranked = sorted(enumerate(rows), key=lambda pair: (-overlap(pair[1]), pair[0]))
    return [row for _, row in ranked if roles or overlap(row) > 0][:limit]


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
