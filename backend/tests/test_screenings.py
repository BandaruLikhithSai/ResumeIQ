import unittest
from unittest.mock import patch

from flask_jwt_extended import create_access_token

from app import create_app, db
from app.config import Config
from app.models import (
    Analysis,
    Job,
    Resume,
    Screening,
    SimulationResult,
    SkillGap,
    SkillMatch,
    User,
)
from app.schema import upgrade_screening_schema


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = "test-secret"
    JWT_SECRET_KEY = "test-jwt-secret-that-is-long-enough"


class ScreeningTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()
        self.client = self.app.test_client()

        self.owner = User(
            email="owner@example.com",
            password_hash="unused",
            full_name="Owner",
            role="recruiter",
        )
        self.other = User(
            email="other@example.com",
            password_hash="unused",
            full_name="Other",
            role="recruiter",
        )
        self.candidate = User(
            email="candidate@example.com",
            password_hash="unused",
            full_name="Candidate",
            role="candidate",
        )
        db.session.add_all([self.owner, self.other, self.candidate])
        db.session.flush()
        self.owner_headers = self._headers(self.owner)
        self.other_headers = self._headers(self.other)
        self.candidate_headers = self._headers(self.candidate)

        self.resume = Resume(
            user_id=self.owner.id,
            filename="candidate.pdf",
            candidate_name="Test Candidate",
            extraction_status="done",
            raw_text="Python developer",
        )
        self.candidate_resume = Resume(
            user_id=self.candidate.id,
            filename="candidate-user.pdf",
        )
        self.first_job = Job(
            user_id=self.owner.id,
            title="Backend Engineer",
            raw_text="Backend job description",
            extraction_status="done",
        )
        self.second_job = Job(
            user_id=self.owner.id,
            title="Data Engineer",
            raw_text="Data job description",
            extraction_status="done",
        )
        db.session.add_all([
            self.resume,
            self.candidate_resume,
            self.first_job,
            self.second_job,
        ])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.app_context.pop()

    @staticmethod
    def _headers(user):
        token = create_access_token(identity=str(user.id))
        return {"Authorization": f"Bearer {token}"}

    def _create_screening(self, job, headers=None, run_name=None):
        return self.client.post(
            "/api/recruiter/screenings",
            json={"job_id": job.id, "run_name": run_name},
            headers=headers or self.owner_headers,
        )

    @staticmethod
    def _matching_result(score):
        return {
            "overall_score": score,
            "match_label": "Strong Match",
            "match_color": "blue",
            "tfidf_score": score,
            "semantic_score": score,
            "kg_score": score,
            "experience_score": score,
            "weight_tfidf": 0.25,
            "weight_semantic": 0.3,
            "weight_kg": 0.25,
            "weight_experience": 0.2,
            "total_requirements": 1,
            "fully_matched_count": 1,
            "partially_matched_count": 0,
            "transferable_count": 0,
            "missing_count": 0,
            "skill_matches": [],
            "experience_match": {},
            "education_match": {},
        }

    def _run_analysis(self, job, screening_id, score):
        response = self.client.post(
            "/api/analysis/run",
            json={
                "resume_id": self.resume.id,
                "job_id": job.id,
                "screening_id": screening_id,
            },
            headers=self.owner_headers,
        )
        return response

    def test_runs_create_separate_screenings_and_candidate_lists(self):
        first = self._create_screening(self.first_job, run_name="API hiring")
        second = self._create_screening(self.second_job, run_name="Data hiring")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        first_id = first.get_json()["screening"]["id"]
        second_id = second.get_json()["screening"]["id"]
        screening_list = self.client.get(
            "/api/recruiter/screenings",
            headers=self.owner_headers,
        ).get_json()
        self.assertEqual([row["id"] for row in screening_list], [second_id, first_id])

        with patch("app.api.analysis.MatchingEngine") as engine_class, \
                patch("app.api.analysis.generate_explanation") as explanation, \
                patch("app.api.analysis.generate_skill_gaps", return_value=[]):
            engine_class.return_value.run.side_effect = [
                self._matching_result(82),
                self._matching_result(61),
            ]
            explanation.return_value = {
                "strengths": [],
                "weaknesses": [],
                "summary": "Candidate fit summary",
            }
            first_analysis = self._run_analysis(self.first_job, first_id, 82)
            second_analysis = self._run_analysis(self.second_job, second_id, 61)

        self.assertEqual(first_analysis.status_code, 201)
        self.assertEqual(second_analysis.status_code, 201)
        first_results = self.client.get(
            f"/api/recruiter/candidates?screening_id={first_id}",
            headers=self.owner_headers,
        ).get_json()["candidates"]
        second_results = self.client.get(
            f"/api/recruiter/candidates?screening_id={second_id}",
            headers=self.owner_headers,
        ).get_json()["candidates"]

        self.assertEqual(len(first_results), 1)
        self.assertEqual(len(second_results), 1)
        self.assertEqual(first_results[0]["overall_score"], 82)
        self.assertEqual(second_results[0]["overall_score"], 61)
        self.assertNotEqual(first_results[0]["analysis_id"], second_results[0]["analysis_id"])
        detail = self.client.get(
            f"/api/recruiter/screenings/{first_id}",
            headers=self.owner_headers,
        ).get_json()
        self.assertEqual(detail["screening"]["job_title"], self.first_job.title)
        self.assertEqual(detail["screening"]["job_text"], self.first_job.raw_text)
        self.assertEqual(detail["screening"]["candidate_count"], 1)
        self.assertEqual(detail["candidates"][0]["analysis_id"], first_results[0]["analysis_id"])
        mixed = self.client.get(
            "/api/recruiter/compare",
            query_string={
                "analysis_ids": (
                    f"{first_results[0]['analysis_id']},{second_results[0]['analysis_id']}"
                ),
                "screening_id": first_id,
            },
            headers=self.owner_headers,
        )
        self.assertEqual(mixed.status_code, 400)
        self.assertIn("different screenings", mixed.get_json()["error"])

    def test_screening_is_private_and_candidate_role_is_forbidden(self):
        created = self._create_screening(self.first_job)
        screening_id = created.get_json()["screening"]["id"]

        self.assertEqual(self.client.get(
            f"/api/recruiter/screenings/{screening_id}",
            headers=self.other_headers,
        ).status_code, 404)
        self.assertEqual(self.client.delete(
            f"/api/recruiter/screenings/{screening_id}",
            headers=self.other_headers,
        ).status_code, 404)
        self.assertIsNotNone(db.session.get(Screening, screening_id))

        self.assertEqual(self.client.get(
            "/api/recruiter/screenings",
            headers=self.candidate_headers,
        ).status_code, 403)
        self.assertEqual(self.client.post(
            "/api/recruiter/screenings",
            json={},
            headers=self.candidate_headers,
        ).status_code, 403)
        self.assertEqual(self.client.get(
            f"/api/recruiter/screenings/{screening_id}",
            headers=self.candidate_headers,
        ).status_code, 403)
        self.assertEqual(self.client.delete(
            f"/api/recruiter/screenings/{screening_id}",
            headers=self.candidate_headers,
        ).status_code, 403)

    def test_comparison_rejects_different_jobs_inside_legacy_screening(self):
        screening = Screening(
            user_id=self.owner.id,
            name="Legacy screening",
            job_title=self.first_job.title,
            job_text=self.first_job.raw_text,
        )
        db.session.add(screening)
        db.session.flush()
        analyses = [
            Analysis(
                resume_id=self.resume.id,
                job_id=job.id,
                user_id=self.owner.id,
                screening_id=screening.id,
                status="done",
                overall_score=70,
            )
            for job in (self.first_job, self.second_job)
        ]
        db.session.add_all(analyses)
        db.session.commit()

        response = self.client.get(
            "/api/recruiter/compare",
            query_string={
                "analysis_ids": f"{analyses[0].id},{analyses[1].id}",
                "screening_id": screening.id,
            },
            headers=self.owner_headers,
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("different screenings", response.get_json()["error"])

    def test_deleting_screening_removes_candidate_results_and_dependents(self):
        created = self._create_screening(self.first_job)
        screening_id = created.get_json()["screening"]["id"]
        analysis = Analysis(
            resume_id=self.resume.id,
            job_id=self.first_job.id,
            user_id=self.owner.id,
            screening_id=screening_id,
            status="done",
            overall_score=75,
        )
        screening = db.session.get(Screening, screening_id)
        screening.candidate_count = 1
        screening.average_score = 75
        db.session.add(analysis)
        db.session.flush()
        analysis_id = analysis.id
        db.session.add_all([
            SkillMatch(
                analysis_id=analysis_id,
                job_skill="Python",
                match_status="fully_matched",
            ),
            SkillGap(analysis_id=analysis_id, skill="SQL"),
            SimulationResult(analysis_id=analysis_id),
        ])
        db.session.commit()

        response = self.client.delete(
            f"/api/recruiter/screenings/{screening_id}",
            headers=self.owner_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(db.session.get(Screening, screening_id))
        self.assertIsNone(db.session.get(Analysis, analysis_id))
        self.assertEqual(SkillMatch.query.filter_by(analysis_id=analysis_id).count(), 0)
        self.assertEqual(SkillGap.query.filter_by(analysis_id=analysis_id).count(), 0)
        self.assertEqual(SimulationResult.query.filter_by(analysis_id=analysis_id).count(), 0)

    def test_schema_upgrade_assigns_unlinked_analyses_to_legacy_screening(self):
        analysis = Analysis(
            resume_id=self.resume.id,
            job_id=self.first_job.id,
            user_id=self.owner.id,
            status="done",
            overall_score=73,
        )
        db.session.add(analysis)
        db.session.commit()

        upgrade_screening_schema()

        legacy = Screening.query.filter_by(
            user_id=self.owner.id,
            name="Legacy screening",
        ).one()
        self.assertEqual(analysis.screening_id, legacy.id)
        self.assertEqual(legacy.job_title, self.first_job.title)
        self.assertEqual(legacy.job_text, self.first_job.raw_text)
        self.assertEqual(legacy.candidate_count, 1)
        self.assertEqual(legacy.average_score, 73)


if __name__ == "__main__":
    unittest.main()
