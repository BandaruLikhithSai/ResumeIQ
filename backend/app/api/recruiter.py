"""
Recruiter API.
POST /api/recruiter/screenings
GET  /api/recruiter/screenings
GET  /api/recruiter/screenings/:id
DELETE /api/recruiter/screenings/:id
GET  /api/recruiter/candidates
GET  /api/recruiter/compare
PUT  /api/recruiter/candidates/:id/status
DELETE /api/recruiter/candidates/:id
DELETE /api/recruiter/candidates
"""
import json
import logging
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity

from .. import db
from ..models import Analysis, Resume, Job, Screening, User

logger = logging.getLogger(__name__)
recruiter_bp = Blueprint("recruiter", __name__)


def _recruiter_id():
    user_id = int(get_jwt_identity())
    user = db.session.get(User, user_id)
    if not user or user.role != "recruiter":
        return None
    return user_id


def _refresh_screening_metrics(screening_id):
    screening = db.session.get(Screening, screening_id)
    if screening is None:
        return
    completed = Analysis.query.filter_by(
        screening_id=screening_id,
        status="done",
    ).all()
    screening.candidate_count = len(completed)
    screening.average_score = round(
        sum(analysis.overall_score or 0 for analysis in completed) /
        max(len(completed), 1),
        1,
    )


def _candidate_rows(analyses, search=""):
    rows = []
    for analysis in analyses:
        resume = db.session.get(Resume, analysis.resume_id)
        if not resume:
            continue

        candidate_name = resume.candidate_name or f"Candidate #{resume.id}"
        if search and search not in candidate_name.lower():
            continue

        skill_coverage = round(
            (analysis.fully_matched_count + analysis.partially_matched_count * 0.5) /
            max(analysis.total_requirements, 1) * 100, 1
        )

        rows.append({
            "rank": len(rows) + 1,
            "analysis_id": analysis.id,
            "resume_id": resume.id,
            "job_title": analysis.job.title if analysis.job else "Unknown",
            "candidate_name": candidate_name,
            "email": resume.email,
            "overall_score": analysis.overall_score or 0,
            "match_label": analysis.match_label,
            "match_color": analysis.match_color,
            "skill_coverage": skill_coverage,
            "fully_matched": analysis.fully_matched_count,
            "partially_matched": analysis.partially_matched_count,
            "transferable": analysis.transferable_count,
            "missing": analysis.missing_count,
            "total_requirements": analysis.total_requirements,
            "experience_years": round(resume.total_experience_months / 12, 1),
            "skills_count": resume.skills.count(),
            "created_at": analysis.created_at.isoformat(),
        })
    return rows


def _candidate_summary(rows):
    total = len(rows)
    shortlisted = sum(1 for row in rows if row["overall_score"] >= 70)
    needs_review = sum(1 for row in rows if 40 <= row["overall_score"] < 70)
    return {
        "total": total,
        "shortlisted": shortlisted,
        "needs_review": needs_review,
        "not_suitable": total - shortlisted - needs_review,
        "average_score": round(
            sum(row["overall_score"] for row in rows) / max(total, 1),
            1,
        ),
    }


@recruiter_bp.post("/screenings")
@jwt_required()
def create_screening():
    user_id = _recruiter_id()
    if user_id is None:
        return jsonify({"error": "Recruiter access required"}), 403

    data = request.get_json(silent=True) or {}
    job_id = data.get("job_id")
    if type(job_id) is not int or job_id <= 0:
        return jsonify({"error": "job_id is required"}), 400

    job = Job.query.filter_by(id=job_id, user_id=user_id).first_or_404()
    run_name = data.get("run_name")
    if run_name is not None and not isinstance(run_name, str):
        return jsonify({"error": "run_name must be a string"}), 400

    screening = Screening(
        user_id=user_id,
        name=(run_name or "").strip() or job.title,
        job_title=job.title,
        job_text=job.raw_text,
    )
    db.session.add(screening)
    db.session.commit()
    return jsonify({"screening": screening.to_dict()}), 201


@recruiter_bp.get("/screenings")
@jwt_required()
def list_screenings():
    user_id = _recruiter_id()
    if user_id is None:
        return jsonify({"error": "Recruiter access required"}), 403

    screenings = (
        Screening.query
        .filter_by(user_id=user_id)
        .order_by(Screening.created_at.desc(), Screening.id.desc())
        .all()
    )
    return jsonify([{
        "id": screening.id,
        "name": screening.name,
        "job_title": screening.job_title,
        "count": screening.candidate_count,
        "average": screening.average_score,
        "created_at": screening.created_at.isoformat(),
    } for screening in screenings])


@recruiter_bp.get("/screenings/<int:screening_id>")
@jwt_required()
def get_screening(screening_id):
    user_id = _recruiter_id()
    if user_id is None:
        return jsonify({"error": "Recruiter access required"}), 403
    screening = Screening.query.filter_by(
        id=screening_id,
        user_id=user_id,
    ).first_or_404()
    analyses = (
        Analysis.query
        .filter_by(user_id=user_id, screening_id=screening.id, status="done")
        .order_by(Analysis.overall_score.desc())
        .all()
    )
    rows = _candidate_rows(analyses)
    return jsonify({
        "screening": screening.to_dict(),
        "candidates": rows,
        "summary": _candidate_summary(rows),
    })


@recruiter_bp.delete("/screenings/<int:screening_id>")
@jwt_required()
def delete_screening(screening_id):
    user_id = _recruiter_id()
    if user_id is None:
        return jsonify({"error": "Recruiter access required"}), 403
    screening = Screening.query.filter_by(
        id=screening_id,
        user_id=user_id,
    ).first_or_404()
    db.session.delete(screening)
    db.session.commit()
    return jsonify({"message": "Screening deleted"})


@recruiter_bp.get("/candidates")
@jwt_required()
def list_candidates():
    user_id = _recruiter_id()
    if user_id is None:
        return jsonify({"error": "Recruiter access required"}), 403
    screening_id = request.args.get("screening_id", type=int)
    if not screening_id:
        return jsonify({"error": "screening_id is required"}), 400
    min_score = request.args.get("min_score", type=float, default=0)
    search = request.args.get("search", "").lower()

    screening = Screening.query.filter_by(
        id=screening_id,
        user_id=user_id,
    ).first_or_404()
    query = Analysis.query.filter_by(
        status="done",
        user_id=user_id,
        screening_id=screening.id,
    )
    if min_score:
        query = query.filter(Analysis.overall_score >= min_score)

    analyses = query.order_by(Analysis.overall_score.desc()).all()
    rows = _candidate_rows(analyses, search)

    return jsonify({
        "candidates": rows,
        "summary": _candidate_summary(rows),
    })


@recruiter_bp.get("/compare")
@jwt_required()
def compare_candidates():
    user_id = _recruiter_id()
    if user_id is None:
        return jsonify({"error": "Recruiter access required"}), 403
    screening_id = request.args.get("screening_id", type=int)
    if not screening_id:
        return jsonify({"error": "screening_id is required"}), 400
    screening = Screening.query.filter_by(
        id=screening_id,
        user_id=user_id,
    ).first_or_404()

    ids_param = request.args.get("analysis_ids", "")
    try:
        ids = [int(x.strip()) for x in ids_param.split(",") if x.strip()]
    except ValueError:
        return jsonify({"error": "analysis_ids must be comma-separated integers"}), 400

    if len(ids) < 2:
        return jsonify({"error": "Provide at least 2 analysis IDs"}), 400

    analyses = Analysis.query.filter(
        Analysis.id.in_(ids[:4]),
        Analysis.user_id == user_id,
        Analysis.status == "done",
    ).all()

    if len(analyses) < 2:
        return jsonify({"error": "Could not find at least 2 valid analyses for the given IDs"}), 404
    if (
        any(analysis.screening_id != screening.id for analysis in analyses)
        or len({analysis.job_id for analysis in analyses}) != 1
    ):
        return jsonify({
            "error": "Candidates from different screenings/JDs are not comparable."
        }), 400

    try:
        skill_match_maps = {}
        comparison = []

        for analysis in analyses:
            resume = Resume.query.get(analysis.resume_id)
            sm_map = {sm.job_skill: sm.match_status for sm in analysis.skill_matches.all()}
            skill_match_maps[analysis.id] = sm_map

            comparison.append({
                "analysis_id": analysis.id,
                "candidate_name": resume.candidate_name if resume else f"Candidate #{analysis.resume_id}",
                "overall_score": round(analysis.overall_score or 0, 1),
                "match_label": analysis.match_label or "",
                "component_scores": {
                    "tfidf":           round(analysis.tfidf_score or 0, 1),
                    "semantic":        round(analysis.semantic_score or 0, 1),
                    "knowledge_graph": round(analysis.kg_score or 0, 1),
                    "experience":      round(analysis.experience_score or 0, 1),
                },
                "counts": {
                    "fully_matched":     analysis.fully_matched_count or 0,
                    "partially_matched": analysis.partially_matched_count or 0,
                    "transferable":      analysis.transferable_count or 0,
                    "missing":           analysis.missing_count or 0,
                },
                "strengths": json.loads(analysis.strengths_json) if analysis.strengths_json else [],
            })

        job = Job.query.get(analyses[0].job_id)
        all_requirements = [s.normalized_skill for s in job.skills.all()] if job else []

        matrix = []
        for req in all_requirements:
            row = {"requirement": req}
            for analysis in analyses:
                row[str(analysis.id)] = skill_match_maps[analysis.id].get(req, "missing")
            matrix.append(row)

        return jsonify({
            "candidates": comparison,
            "requirement_matrix": matrix,
            "job_title": screening.job_title,
            "screening_id": screening.id,
        })

    except Exception as exc:
        logger.exception("Comparison failed for IDs %s", ids)
        return jsonify({"error": f"Comparison failed: {str(exc)}"}), 500


@recruiter_bp.put("/candidates/<int:analysis_id>/status")
@jwt_required()
def update_candidate_status(analysis_id):
    user_id = _recruiter_id()
    if user_id is None:
        return jsonify({"error": "Recruiter access required"}), 403
    data = request.get_json()
    new_label = (data or {}).get("label", "").strip()
    if not new_label:
        return jsonify({"error": "label is required"}), 400

    analysis = Analysis.query.filter_by(id=analysis_id, user_id=user_id).first_or_404()
    analysis.match_label = new_label
    db.session.commit()
    return jsonify({"message": "Status updated", "label": new_label})


@recruiter_bp.delete("/candidates/<int:analysis_id>")
@jwt_required()
def delete_candidate(analysis_id):
    user_id = _recruiter_id()
    if user_id is None:
        return jsonify({"error": "Recruiter access required"}), 403
    screening_id = request.args.get("screening_id", type=int)
    if not screening_id:
        return jsonify({"error": "screening_id is required"}), 400
    Screening.query.filter_by(id=screening_id, user_id=user_id).first_or_404()
    analysis = Analysis.query.filter_by(
        id=analysis_id,
        user_id=user_id,
        screening_id=screening_id,
    ).first_or_404()

    db.session.delete(analysis)
    _refresh_screening_metrics(screening_id)
    db.session.commit()
    return jsonify({"message": "Candidate deleted"})


@recruiter_bp.delete("/candidates")
@jwt_required()
def delete_candidates():
    user_id = _recruiter_id()
    if user_id is None:
        return jsonify({"error": "Recruiter access required"}), 403
    data = request.get_json(silent=True)
    analysis_ids = data.get("analysis_ids") if isinstance(data, dict) else None
    if (
        not isinstance(analysis_ids, list)
        or not analysis_ids
        or any(type(analysis_id) is not int or analysis_id <= 0 for analysis_id in analysis_ids)
    ):
        return jsonify({"error": "analysis_ids must be a non-empty list of positive integers"}), 400
    screening_id = data.get("screening_id")
    if type(screening_id) is not int or screening_id <= 0:
        return jsonify({"error": "screening_id is required"}), 400
    Screening.query.filter_by(id=screening_id, user_id=user_id).first_or_404()

    unique_ids = set(analysis_ids)
    analyses = Analysis.query.filter(
        Analysis.user_id == user_id,
        Analysis.screening_id == screening_id,
        Analysis.id.in_(unique_ids),
    ).all()
    if len(analyses) != len(unique_ids):
        return jsonify({"error": "One or more candidates could not be found"}), 404

    for analysis in analyses:
        db.session.delete(analysis)
    _refresh_screening_metrics(screening_id)
    db.session.commit()
    return jsonify({"message": "Candidates deleted", "deleted_count": len(analyses)})
