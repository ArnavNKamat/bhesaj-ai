"""Read-only Central AI Assistant API endpoints."""

from flask import Blueprint, g, jsonify, request

from database.db import get_db
from services.access_control import login_required
from services.assistant_service import (
    MAX_QUESTION_LENGTH,
    AssistantBadRequestError,
    AssistantScopeError,
    answer_question,
    get_suggested_questions,
    resolve_assistant_scope,
)

bp = Blueprint("assistant", __name__)


@bp.route("/api/assistant/suggestions", methods=["GET"])
@login_required
def api_suggestions():
    """Return role- and scope-appropriate suggested questions for the assistant panel."""
    db = get_db()
    requested_fac = request.args.get("facility_id")
    try:
        scoped_fac_id, scope_label, _ = resolve_assistant_scope(
            db, g.user, requested_facility_id=requested_fac
        )
    except AssistantScopeError as exc:
        return jsonify(error=str(exc)), 403
    except AssistantBadRequestError as exc:
        return jsonify(error=str(exc)), 400

    return jsonify(
        suggested_questions=get_suggested_questions(g.user, scope_label=scope_label),
        scope_label=scope_label,
        facility_id=scoped_fac_id,
    )


@bp.route("/api/assistant/ask", methods=["POST"])
@login_required
def api_ask():
    """Answer a question using verified Python intelligence with optional LLM phrasing."""
    if request.is_json:
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error="Invalid JSON payload."), 400
    else:
        payload = request.form

    raw_question = payload.get("question")
    if raw_question is None:
        return jsonify(error="Please enter a question."), 400
    if not isinstance(raw_question, str):
        return jsonify(error="Question must be a non-empty text string."), 400

    question = raw_question.strip()
    if not question:
        return jsonify(error="Please enter a question."), 400
    if len(question) > MAX_QUESTION_LENGTH:
        return jsonify(
            error=f"Question must be {MAX_QUESTION_LENGTH} characters or fewer."
        ), 400

    db = get_db()
    requested_fac = payload.get("facility_id")
    try:
        scoped_fac_id, _, _ = resolve_assistant_scope(
            db, g.user, requested_facility_id=requested_fac
        )
    except AssistantScopeError as exc:
        return jsonify(error=str(exc)), 403
    except AssistantBadRequestError as exc:
        return jsonify(error=str(exc)), 400

    raw_history = payload.get("history") if isinstance(payload, dict) else None
    history = []
    if isinstance(raw_history, list):
        for item in raw_history[-8:]:
            if not isinstance(item, dict):
                continue
            role = "assistant" if str(item.get("role")) == "assistant" else "user"
            content = str(item.get("content") or "").strip()[:400]
            if content:
                history.append({"role": role, "content": content})

    result = answer_question(db, g.user, question, facility_id=scoped_fac_id, history=history)
    return jsonify(result), 200
