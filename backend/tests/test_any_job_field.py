"""Searches for any kind of work: the right jobs, or an honest "we don't have it"."""

import json
import re
import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, bind_user
from app.models import Resume
from app.services import demo_data
from app.services.agent_tools import (
    AgentToolContext,
    DiscoverJobsArgs,
    _run_discover_jobs,
    summarize_job_results,
)
from app.services.ai_provider import AIResponse, AIService
from app.services.job_discovery import JobDiscoveryService
from app.services.job_schemas import NormalizedJobListing, SourceStatusInfo
from app.services.role_match import DESCRIPTION, NONE, SIMILAR, TITLE, role_relevance, searchable_roles


def _job(title, description="A job.", salary=None):
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower())
    return NormalizedJobListing(
        title=title, company=f"{title} Co", location="Chennai, India", description=description,
        source_name="fake", source_url=f"https://jobs.example/{slug}",
        retrieved_at="2026-12-13T00:00:00+00:00", salary_max=salary,
    )


class _Feed:
    name = display_name = "fake"
    permitted_api_available = True
    requires_credentials = False

    def __init__(self, jobs, status="ok"):
        self.jobs, self.status = jobs, status

    def search(self, criteria):
        return list(self.jobs), SourceStatusInfo(
            source_name="fake", display_name="fake", status=self.status,
            permitted_api_available=True, requires_credentials=False, message="",
        )


class _BrokenAI(AIService):
    def __init__(self):
        pass

    def generate(self, *args, **kwargs):
        raise RuntimeError("AI down")


class _JudgeAI(AIService):
    """Says which of the listed jobs are the searched work."""

    def __init__(self, yes):
        self.yes, self.prompts = yes, []

    def generate(self, prompt, *args, **kwargs):
        self.prompts.append(prompt)
        titles = re.findall(r"^\[(\d+)\] (.+)$", prompt, re.M)
        scores = [{"i": int(i), "score": 4.5, "match": t in self.yes, "summary": "ok"} for i, t in titles]
        return AIResponse(text=json.dumps({"scores": scores}), provider="fake", model="fake")


class TestRoleRelevance(unittest.TestCase):
    def test_title_names_the_work_in_any_field(self):
        for role, title in [
            ("hotel management", "Hotel Operations Manager"),
            ("hotel management", "Trainer - Hospitality"),
            ("shipping jobs", "Shipment Coordinator"),
            ("nurse", "Nursing Officer"),
            ("electrician", "Electrical Technician"),
            ("accountant", "Accounts Executive"),
            ("full stack developer", "Full-Stack Engineer"),
        ]:
            self.assertEqual(role_relevance([role], title), TITLE, (role, title))

    def test_unrelated_jobs_do_not_match(self):
        self.assertEqual(role_relevance(["hotel management"], "Python Developer", "Build APIs."), NONE)
        self.assertEqual(role_relevance(["hotel management"], "IT Project Manager", "Lead teams."), NONE)
        # The word is there, but it is not a shipping job.
        self.assertEqual(role_relevance(["shipping"], "Web Developer", "Enjoy shipping features."), DESCRIPTION)
        self.assertEqual(role_relevance(["shipping"], "Software Engineer - Shipping"), DESCRIPTION)

    def test_same_line_of_work(self):
        self.assertEqual(role_relevance(["python developer"], "Backend Engineer", "Python and SQL."), SIMILAR)

    def test_any_job_is_not_a_kind_of_work(self):
        self.assertEqual(searchable_roles(["any job", "", "fresher jobs"]), [])


class TestSearchAnyField(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(bind=self.engine)
        self.db = bind_user(Session(self.engine), 1)
        # A developer's resume must not decide what a hotel search shows.
        self.db.add(Resume(filename="cv.pdf", extracted_text="Python, Django, React, SQL, Docker"))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _search(self, jobs, ai=None, feed_status="ok", exclude=(), **args):
        ctx = AgentToolContext(
            db=self.db, ai_service=ai or _BrokenAI(), default_resume_id=1,
            job_discovery_service=JobDiscoveryService([_Feed(jobs, feed_status)]),
            exclude_job_urls=list(exclude),
        )
        data, _, _ = _run_discover_jobs(ctx, DiscoverJobsArgs(**args))
        shown = [r["job"]["title"] for r in data["recommendations"] + data["more_jobs"]]
        return data, shown

    def test_hotel_search_shows_hotel_jobs_for_a_developer(self):
        jobs = [_job("Hotel Operations Manager"), _job("Python Developer"), _job("IT Project Manager")]
        data, shown = self._search(jobs, role="hotel management")
        self.assertEqual(shown, ["Hotel Operations Manager"])
        self.assertEqual(data["hidden_counts"], {"not_relevant": 2})

    def test_expected_tech_salary_does_not_hide_other_work(self):
        from app.services.workspace import get_profile

        get_profile(self.db)
        from app.models import UserProfile

        profile = self.db.query(UserProfile).first()
        if profile is None:
            profile = UserProfile()
            self.db.add(profile)
        profile.expected_monthly_salary = 100000
        self.db.commit()
        _, shown = self._search([_job("Hotel Receptionist", salary=240000)], role="hotel")
        self.assertEqual(shown, ["Hotel Receptionist"])

    def test_ai_decides_the_unclear_ones(self):
        jobs = [_job("Rooms Division Head"), _job("Hotel Booking App Developer")]
        ai = _JudgeAI(yes={"Rooms Division Head"})
        _, shown = self._search(jobs, ai=ai, role="hotel management")
        self.assertEqual(shown, ["Rooms Division Head"])
        self.assertIn("Work searched for: hotel management", ai.prompts[0])

    def test_says_sorry_instead_of_showing_random_jobs(self):
        data, shown = self._search([_job("Python Developer"), _job("Java Developer")], role="lighthouse keeper")
        self.assertEqual(shown, [])
        self.assertEqual(data["demo_jobs"], [])
        reply = summarize_job_results(data)
        self.assertIn("Sorry, we don't have any lighthouse keeper jobs", reply)

    def test_job_sites_down_is_not_reported_as_no_jobs(self):
        data, _ = self._search([], feed_status="unavailable", role="shipping")
        self.assertIn("couldn't reach the job sites", summarize_job_results(data))

    def test_asking_for_more_when_all_were_shown(self):
        job = _job("Hotel Manager")
        data, _ = self._search([job], role="hotel management", exclude=[job.source_url])
        self.assertIn("no more new hotel management jobs", summarize_job_results(data))

    def test_python_search_still_uses_the_resume(self):
        data, shown = self._search(
            [_job("Python Developer", "Python, Django"), _job("Hotel Manager")], role="python developer"
        )
        self.assertEqual(shown, ["Python Developer"])
        self.assertEqual(data["resume_id"], 1)

    def test_demo_jobs_only_for_the_same_work(self):
        rows = demo_data.demo_jobs_for_search(self.db, "electrician", roles=["electrician"])
        self.assertEqual([r.title for r in rows], ["Electrician (Industrial & Building Maintenance)"])
        self.assertEqual(demo_data.demo_jobs_for_search(self.db, "x", roles=["lighthouse keeper"]), [])

    def test_demo_jobs_are_the_title_asked_for(self):
        for role, title in [
            ("python developer", "Python Developer"),
            ("hotel management", "Hotel Management Executive"),
            ("java developer", "Java Developer (Spring Boot)"),
            ("nurse", "Staff Nurse"),
            ("shipping", "Shipping & Logistics Executive"),
            ("teacher", "School Teacher (Maths & Science)"),
        ]:
            rows = demo_data.demo_jobs_for_search(
                self.db, role, job_type="job", roles=[role, "software engineer", "backend developer"]
            )
            self.assertEqual([r.title for r in rows], [title])
        bpo = demo_data.demo_jobs_for_search(self.db, "bpo", job_type="job", roles=["bpo executive"])
        self.assertTrue(bpo and all("BPO" in r.title for r in bpo))

    def test_the_title_asked_for_comes_first(self):
        _, shown = self._search(
            [_job("Front Office Executive"), _job("Hotel Manager")],
            roles=["hotel management", "front office executive"],
        )
        self.assertEqual(shown, ["Hotel Manager", "Front Office Executive"])


if __name__ == "__main__":
    unittest.main()
