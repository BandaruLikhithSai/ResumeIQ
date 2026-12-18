from datetime import datetime
from .. import db


class Screening(db.Model):
    __tablename__ = "screenings"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    name = db.Column(db.String(255), nullable=False)
    job_title = db.Column(db.String(255), nullable=False)
    job_text = db.Column(db.Text, nullable=False)
    candidate_count = db.Column(db.Integer, nullable=False, default=0)
    average_score = db.Column(db.Float, nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    analyses = db.relationship(
        "Analysis",
        back_populates="screening",
        cascade="all, delete-orphan",
    )

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "job_title": self.job_title,
            "job_text": self.job_text,
            "candidate_count": self.candidate_count,
            "average_score": self.average_score,
            "created_at": self.created_at.isoformat(),
        }
