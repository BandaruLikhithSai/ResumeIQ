"""Database schema upgrades for deployments that use db.create_all()."""
from sqlalchemy import inspect, text

from . import db
from .models import Analysis, Job, Screening, User


def upgrade_screening_schema():
    columns = {column["name"] for column in inspect(db.engine).get_columns("analyses")}
    if "screening_id" not in columns:
        with db.engine.begin() as connection:
            connection.execute(text(
                "ALTER TABLE analyses "
                "ADD COLUMN screening_id INTEGER REFERENCES screenings(id)"
            ))

    recruiter_ids = (
        db.session.query(Analysis.user_id)
        .join(User, Analysis.user_id == User.id)
        .filter(User.role == "recruiter", Analysis.screening_id.is_(None))
        .distinct()
        .all()
    )

    for (user_id,) in recruiter_ids:
        legacy = Screening.query.filter_by(
            user_id=user_id,
            name="Legacy screening",
        ).first()
        unassigned = (
            Analysis.query
            .filter_by(user_id=user_id, screening_id=None)
            .order_by(Analysis.created_at.desc())
            .all()
        )
        if not unassigned:
            continue

        if legacy is None:
            job = db.session.get(Job, unassigned[0].job_id)
            legacy = Screening(
                user_id=user_id,
                name="Legacy screening",
                job_title=job.title if job else "Legacy screening",
                job_text=job.raw_text if job else "",
            )
            db.session.add(legacy)
            db.session.flush()

        for analysis in unassigned:
            analysis.screening_id = legacy.id

        completed = Analysis.query.filter_by(
            screening_id=legacy.id,
            status="done",
        ).all()
        legacy.candidate_count = len(completed)
        legacy.average_score = round(
            sum(analysis.overall_score or 0 for analysis in completed) /
            max(len(completed), 1),
            1,
        )

    db.session.commit()
