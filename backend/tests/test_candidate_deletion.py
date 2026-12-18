import unittest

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


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = "test-secret"
    JWT_SECRET_KEY = "test-jwt-secret-that-is-long-enough"


class CandidateDeletionTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()
        self.client = self.app.test_client()

        owner = User(
            email="owner@example.com",
            password_hash="unused",
            full_name="Owner",
            role="recruiter",
        )
        other_user = User(
            email="other@example.com",
            password_hash="unused",
            full_name="Other",
            role="recruiter",
        )
        db.session.add_all([owner, other_user])
        db.session.flush()
        token = create_access_token(identity=str(owner.id))
        self.headers = {"Authorization": f"Bearer {token}"}

        resume = Resume(user_id=owner.id, filename="owner.pdf")
        other_resume = Resume(user_id=other_user.id, filename="other.pdf")
        job = Job(user_id=owner.id, title="Engineer", raw_text="Requirements")
        other_job = Job(user_id=other_user.id, title="Other", raw_text="Other requirements")
        db.session.add_all([resume, other_resume, job, other_job])
        db.session.flush()
        self.screening = Screening(
            user_id=owner.id,
            name="Engineering run",
            job_title=job.title,
            job_text=job.raw_text,
            candidate_count=2,
            average_score=70,
        )
        self.other_screening = Screening(
            user_id=other_user.id,
            name="Other run",
            job_title=other_job.title,
            job_text=other_job.raw_text,
            candidate_count=1,
            average_score=55,
        )
        db.session.add_all([self.screening, self.other_screening])
        db.session.flush()

        self.first = Analysis(
            resume_id=resume.id,
            job_id=job.id,
            user_id=owner.id,
            screening_id=self.screening.id,
            status="done",
            overall_score=65,
        )
        self.sibling = Analysis(
            resume_id=resume.id,
            job_id=job.id,
            user_id=owner.id,
            screening_id=self.screening.id,
            status="done",
            overall_score=75,
        )
        self.other = Analysis(
            resume_id=other_resume.id,
            job_id=other_job.id,
            user_id=other_user.id,
            screening_id=self.other_screening.id,
            status="done",
            overall_score=55,
        )
        db.session.add_all([self.first, self.sibling, self.other])
        db.session.flush()
        self.resume_id = resume.id
        self.job_id = job.id
        self.screening_id = self.screening.id
        self.first_id = self.first.id
        self.sibling_id = self.sibling.id
        self.other_id = self.other.id
        db.session.add_all([
            SkillMatch(
                analysis_id=self.first_id,
                job_skill="Python",
                match_status="fully_matched",
            ),
            SkillGap(analysis_id=self.first_id, skill="SQL"),
            SimulationResult(analysis_id=self.first_id),
        ])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.app_context.pop()

    def test_single_delete_removes_analysis_and_dependents_only(self):
        response = self.client.delete(
            f"/api/recruiter/candidates/{self.first_id}?screening_id={self.screening_id}",
            headers=self.headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(db.session.get(Analysis, self.first_id))
        self.assertEqual(db.session.get(Analysis, self.sibling_id).resume_id, self.resume_id)
        self.assertIsNotNone(db.session.get(Analysis, self.other_id))
        self.assertIsNotNone(db.session.get(Resume, self.resume_id))
        self.assertIsNotNone(db.session.get(Job, self.job_id))
        screening = db.session.get(Screening, self.screening_id)
        self.assertEqual(screening.candidate_count, 1)
        self.assertEqual(screening.average_score, 75)
        self.assertEqual(SkillMatch.query.filter_by(analysis_id=self.first_id).count(), 0)
        self.assertEqual(SkillGap.query.filter_by(analysis_id=self.first_id).count(), 0)
        self.assertEqual(SimulationResult.query.filter_by(analysis_id=self.first_id).count(), 0)

    def test_bulk_delete_commits_all_owned_analyses(self):
        response = self.client.delete(
            "/api/recruiter/candidates",
            json={
                "analysis_ids": [self.first_id, self.sibling_id],
                "screening_id": self.screening_id,
            },
            headers=self.headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["deleted_count"], 2)
        self.assertIsNone(db.session.get(Analysis, self.first_id))
        self.assertIsNone(db.session.get(Analysis, self.sibling_id))
        self.assertIsNotNone(db.session.get(Analysis, self.other_id))
        screening = db.session.get(Screening, self.screening_id)
        self.assertEqual(screening.candidate_count, 0)
        self.assertEqual(screening.average_score, 0)

    def test_candidate_list_only_returns_analyses_owned_by_current_user(self):
        response = self.client.get(
            f"/api/recruiter/candidates?screening_id={self.screening_id}",
            headers=self.headers,
        )

        self.assertEqual(response.status_code, 200)
        candidate_ids = {row["analysis_id"] for row in response.get_json()["candidates"]}
        self.assertEqual(candidate_ids, {self.first_id, self.sibling_id})

    def test_bulk_delete_is_atomic_for_missing_or_unowned_ids(self):
        for invalid_id in (999999, self.other_id):
            with self.subTest(invalid_id=invalid_id):
                response = self.client.delete(
                    "/api/recruiter/candidates",
                    json={
                        "analysis_ids": [self.first_id, invalid_id],
                        "screening_id": self.screening_id,
                    },
                    headers=self.headers,
                )

                self.assertEqual(response.status_code, 404)
                self.assertIsNotNone(db.session.get(Analysis, self.first_id))


if __name__ == "__main__":
    unittest.main()
