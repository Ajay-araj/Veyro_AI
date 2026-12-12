"""Searching by several job titles, direct apply links, and scoring by the user's own words."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database import Base, bind_user  # noqa: E402
from app.services import fit_scorer  # noqa: E402
from app.services.job_discovery import JobDiscoveryService  # noqa: E402
from app.services.job_schemas import (  # noqa: E402
    JobRecommendationsRequest,
    JobSearchRequest,
    NormalizedJobListing,
    SourceStatusInfo,
)
from app.services.job_recommender import _preferences_text  # noqa: E402
from app.services.job_sources import JobSourceAdapter, _best_apply_link  # noqa: E402


def _listing(title: str, source: str, n: int) -> NormalizedJobListing:
    return NormalizedJobListing(
        title=title, company=f"{source} Co {n}", location="India", description=title,
        source_name=source, source_url=f"https://{source}.example/{title.replace(' ', '-')}/{n}",
        retrieved_at="2026-12-08T00:00:00+00:00",
    )


class FakeSource(JobSourceAdapter):
    permitted_api_available = True
    requires_credentials = False

    def __init__(self, name: str) -> None:
        self.name = name
        self.display_name = name
        self.queries = []

    def describe_status(self, criteria=None):
        return SourceStatusInfo(
            source_name=self.name, display_name=self.name, status="ok",
            permitted_api_available=True, requires_credentials=False, message="ok",
        )

    def search(self, criteria):
        self.queries.append(criteria.role)
        jobs = [_listing(criteria.role, self.name, i) for i in range(2)]
        status = self.describe_status()
        status.jobs_retrieved = len(jobs)
        return jobs, status


class TestSearchByTitles(unittest.TestCase):
    def _search(self, request):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(bind=engine)
        db = bind_user(sessionmaker(bind=engine)(), 1)
        jsearch, jooble = FakeSource("jsearch"), FakeSource("jooble")
        try:
            response, *_ = JobDiscoveryService(sources=[jooble, jsearch]).search_jobs(db, request)
        finally:
            db.close()
        return response, jsearch, jooble

    def test_every_title_is_searched_and_counted_once_per_source(self):
        response, jsearch, _ = self._search(JobSearchRequest(
            role="customer support executive",
            extra_roles=["translator", "bilingual voice process"],
            location="India", limit=30,
        ))
        self.assertEqual(sorted(jsearch.queries),
                         ["bilingual voice process", "customer support executive", "translator"])
        self.assertEqual(len(response.source_statuses), 2)
        self.assertEqual({s.jobs_retrieved for s in response.source_statuses}, {6})
        self.assertEqual(response.total_results, 12)

    def test_jooble_only_fills_in_after_the_other_sources(self):
        response, *_ = self._search(JobSearchRequest(role="translator", location="India", limit=3))
        self.assertEqual([j.source_name for j in response.jobs], ["jsearch", "jsearch", "jooble"])


class TestApplyLink(unittest.TestCase):
    def test_prefers_employer_then_linkedin_over_aggregators(self):
        item = {
            "job_apply_link": "https://jooble.org/x",
            "apply_options": [
                {"publisher": "Jooble", "apply_link": "https://jooble.org/x", "is_direct": False},
                {"publisher": "LinkedIn", "apply_link": "https://linkedin.com/jobs/1", "is_direct": False},
                {"publisher": "Acme Careers", "apply_link": "https://acme.com/careers/1", "is_direct": True},
            ],
        }
        self.assertEqual(_best_apply_link(item), ("https://acme.com/careers/1", "Acme Careers"))
        item["apply_options"].pop()
        self.assertEqual(_best_apply_link(item)[1], "LinkedIn")

    def test_falls_back_to_the_main_link(self):
        item = {"job_apply_link": "https://naukri.com/1", "job_publisher": "Naukri"}
        self.assertEqual(_best_apply_link(item), ("https://naukri.com/1", "Naukri"))


class TestScoringByOwnWords(unittest.TestCase):
    def test_jobs_are_scored_without_a_resume_when_the_user_described_themselves(self):
        request = JobRecommendationsRequest(
            role="translator", about_candidate="Fluent in English, Hindi, Tamil and Malayalam."
        )
        prefs = _preferences_text(request)
        self.assertIn("In their own words: Fluent in English", prefs)

        from app.services.job_schemas import JobRecommendationItem, MatchScoreBreakdown

        item = JobRecommendationItem(
            job=_listing("Tamil translator", "jsearch", 1), match_score=10.0,
            score_breakdown=MatchScoreBreakdown.model_construct(),
            recommendation_reason="r", scoring_method="deterministic",
        )
        seen = {}

        def fake_json(ai, prompt, system_instruction):
            seen["prompt"] = prompt
            return {"scores": [{"i": 0, "score": 4.6, "summary": "Uses all four languages."}]}, None

        with patch.object(fit_scorer, "generate_structured_json", side_effect=fake_json):
            used = fit_scorer.score_fit(object(), None, prefs, [item])
        self.assertTrue(used)
        self.assertEqual(item.fit_score, 4.6)
        self.assertIn("(not used for this search)", seen["prompt"])

    def test_no_resume_and_no_description_keeps_deterministic_scores(self):
        self.assertFalse(fit_scorer.score_fit(object(), None, "Target role: x", []))


if __name__ == "__main__":
    unittest.main()


class TestJobspipe(unittest.TestCase):
    def _source(self, replies):
        from unittest.mock import MagicMock

        from app.services.job_sources import JobspipeJobSource

        session = MagicMock()
        responses = []
        for status, data in replies:
            r = MagicMock()
            r.status_code = status
            r.json.return_value = {"data": data}
            responses.append(r)
        session.post.side_effect = responses
        return JobspipeJobSource(api_key="jp_live_x", page_size=20, session=session), session

    def test_parses_jobs_and_prefers_the_employer_link(self):
        from app.services.job_sources import JobSearchCriteria

        job = {
            "job_title": "Customer Support Executive - Tamil", "company": "Acme",
            "location": "Chennai, India", "remote": False, "date_posted": "2026-12-01",
            "description": "Speak Tamil and English.", "url": "https://linkedin.com/jobs/1",
            "final_url": "https://acme.com/apply/1", "min_annual_salary": 240000,
            "max_annual_salary": 300000, "salary_currency": "INR",
            "sources": [{"provider": "indeed", "url": "https://in.indeed.com/1"}],
        }
        source, session = self._source([(200, [job])])
        jobs, status = source.search(JobSearchCriteria(role="customer support executive", location="India"))
        body = session.post.call_args.kwargs["json"]
        self.assertEqual(body["job_country_code_or"], ["IN"])
        self.assertIn("customer support", body["job_title_or"])
        self.assertNotIn("job_location_or", body)  # all of India
        self.assertEqual(status.jobs_retrieved, 1)
        self.assertEqual(jobs[0].source_url, "https://acme.com/apply/1")
        self.assertEqual(jobs[0].source_name, "jobspipe:indeed")
        self.assertEqual((jobs[0].salary_min, jobs[0].salary_currency), (240000, "INR"))

    def test_city_with_no_jobs_widens_to_the_country(self):
        from app.services.job_sources import JobSearchCriteria

        source, session = self._source([(200, []), (200, [{"job_title": "Translator", "url": "https://x.example/1"}])])
        jobs, _ = source.search(JobSearchCriteria(role="translator", location="Kochi"))
        first, second = (c.kwargs["json"] for c in session.post.call_args_list)
        self.assertEqual(first["job_location_or"], ["Kochi"])
        self.assertNotIn("job_location_or", second)
        self.assertEqual(len(jobs), 1)

    def test_out_of_credits_is_reported(self):
        from app.services.job_sources import JobSearchCriteria

        source, _ = self._source([(402, [])])
        jobs, status = source.search(JobSearchCriteria(role="translator"))
        self.assertEqual(jobs, [])
        self.assertIn("credits", status.message)


class TestCareerjet(unittest.TestCase):
    def _source(self, status, payload):
        from unittest.mock import MagicMock

        from app.services.job_sources import CareerjetJobSource

        session = MagicMock()
        session.get.return_value.status_code = status
        session.get.return_value.json.return_value = payload
        return CareerjetJobSource(api_key="k", locale="en_IN", session=session), session

    def test_parses_jobs_and_sends_who_the_search_is_for(self):
        from app.services.job_sources import JobSearchCriteria

        source, session = self._source(200, {"type": "JOBS", "hits": 1, "jobs": [{
            "title": "Tamil Voice Process", "company": "Acme", "locations": "Chennai",
            "date": "Wed, 02 Dec 2026 10:00:00 GMT", "description": "Fluent <b>Tamil</b>.",
            "url": "https://jobviewtrack.com/x", "salary_min": 20000, "salary_max": 25000,
            "salary_type": "M", "salary_currency_code": "INR",
        }]})
        jobs, status = source.search(JobSearchCriteria(
            role="voice process", location="India", client_ip="1.2.3.4", client_agent="UA"))
        kwargs = session.get.call_args.kwargs
        self.assertEqual(kwargs["auth"], ("k", ""))
        self.assertEqual((kwargs["params"]["user_ip"], kwargs["params"]["user_agent"]), ("1.2.3.4", "UA"))
        self.assertNotIn("location", kwargs["params"])  # all of India
        self.assertEqual(status.jobs_retrieved, 1)
        job = jobs[0]
        self.assertEqual((job.salary_min, job.salary_max), (240000, 300000))
        self.assertTrue(job.posted_date.startswith("2026-12-02"))

    def test_explains_an_unregistered_server_address(self):
        from app.services.job_sources import JobSearchCriteria

        source, _ = self._source(403, {"error": "Unauthorized access from IP 9.9.9.9", "type": "ERROR"})
        jobs, status = source.search(JobSearchCriteria(role="translator"))
        self.assertEqual(jobs, [])
        self.assertIn("9.9.9.9", status.message)
        self.assertIn("publisher account", status.message)


class TestClientInfo(unittest.TestCase):
    def test_middleware_records_the_visitor(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from app.client_info import ClientInfoMiddleware, current_client

        app = FastAPI()
        app.add_middleware(ClientInfoMiddleware)

        @app.get("/who")
        def who():  # a sync route, run in a thread like the real ones
            return list(current_client.get())

        with TestClient(app) as client:
            got = client.get("/who", headers={"X-Forwarded-For": "5.6.7.8, 10.0.0.1", "User-Agent": "Browser/1"})
        self.assertEqual(got.json(), ["5.6.7.8", "Browser/1"])


class TestJobsVersusInternships(unittest.TestCase):
    def test_listings_are_labelled(self):
        from app.services.job_schemas import classify_employment

        self.assertEqual(classify_employment("Python Developer Intern"), "internship")
        self.assertEqual(classify_employment("Summer Internship - Marketing"), "internship")
        self.assertEqual(classify_employment("Trainee", "Monthly stipend of Rs 10,000"), "internship")
        self.assertEqual(classify_employment("Customer Support Executive"), "job")
        self.assertEqual(classify_employment("Internal Auditor"), "job")  # 'internal' is not 'intern'
        self.assertEqual(_listing("Data Analyst Intern", "jsearch", 1).employment_type, "internship")

    def test_asking_for_jobs_leaves_internships_out_and_the_reverse(self):
        from app.services.job_discovery import _matches_filters
        from app.services.job_sources import JobSearchCriteria

        intern, job = _listing("Python Intern", "x", 1), _listing("Python Developer", "x", 2)
        jobs_only = JobSearchCriteria(role="python", job_type="job")
        interns_only = JobSearchCriteria(role="python", job_type="internship")
        both = JobSearchCriteria(role="python")
        self.assertEqual([_matches_filters(j, jobs_only) for j in (intern, job)], [False, True])
        self.assertEqual([_matches_filters(j, interns_only) for j in (intern, job)], [True, False])
        self.assertEqual([_matches_filters(j, both) for j in (intern, job)], [True, True])
        # The older way of asking (experience level "intern") still means internships.
        self.assertFalse(_matches_filters(job, JobSearchCriteria(role="python", experience_level="intern")))

    def test_sources_are_asked_for_the_right_type(self):
        from unittest.mock import MagicMock

        from app.services.job_sources import JobSearchCriteria, JobspipeJobSource, JSearchJobSource

        session = MagicMock()
        session.get.return_value.status_code = 200
        session.get.return_value.json.return_value = {"data": []}
        JSearchJobSource(api_key="ak_x", session=session).search(JobSearchCriteria(role="python", job_type="job"))
        self.assertEqual(session.get.call_args.kwargs["params"]["employment_types"], "FULLTIME,PARTTIME,CONTRACTOR")
        JSearchJobSource(api_key="ak_x", session=session).search(JobSearchCriteria(role="python", job_type="internship"))
        params = session.get.call_args.kwargs["params"]
        self.assertEqual(params["employment_types"], "INTERN")
        self.assertIn("internship", params["query"])

        pipe = MagicMock()
        pipe.post.return_value.status_code = 200
        pipe.post.return_value.json.return_value = {"data": []}
        JobspipeJobSource(api_key="jp", page_size=5, session=pipe).search(JobSearchCriteria(role="python", job_type="job"))
        self.assertIn("intern", pipe.post.call_args.kwargs["json"]["job_title_not"])

    def test_a_saved_intern_level_does_not_turn_a_job_search_into_internships(self):
        from app.services.agent_tools import _experience_for

        self.assertIsNone(_experience_for("job", "intern"))
        self.assertEqual(_experience_for("internship", "intern"), "intern")
        self.assertEqual(_experience_for("job", "fresher"), "fresher")


class TestBatchedSave(unittest.TestCase):
    def test_saves_in_one_go_without_duplicates(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(bind=engine)
        db = bind_user(sessionmaker(bind=engine)(), 1)
        service = JobDiscoveryService(sources=[])
        a = _listing("Support Executive", "jsearch", 1)
        same_job_other_board = a.model_copy(update={"source_url": "https://other.example/x", "source_name": "jooble"})
        b = _listing("Translator", "jsearch", 2)

        first = service._persist_listings(db, [a, same_job_other_board, b])
        self.assertEqual(len(first), 3)
        self.assertEqual(first[0].id, first[1].id)  # same title+company -> one stored job
        self.assertNotEqual(first[0].id, first[2].id)
        self.assertTrue(all(j.id for j in first))

        updated = a.model_copy(update={"description": "New text"})
        again = service._persist_listings(db, [updated, b])
        self.assertEqual([j.id for j in again], [first[0].id, first[2].id])  # updated, not duplicated
        self.assertEqual(again[0].description, "New text")
        from app.models import DiscoveredJob
        self.assertEqual(db.query(DiscoveredJob).count(), 2)
        db.close()
