"""Route helpers shared by the blueprints."""

from __future__ import annotations

from typing import Any

from flask import current_app, jsonify, request

from ..storage import UploadError


def json_body() -> dict[str, Any]:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def media_id_from(data: dict[str, Any]) -> str:
    media_id = data.get("media_id")
    store = current_app.extensions["mial_media"]
    if not store.is_valid_id(media_id):
        raise UploadError("Ficheiro não encontrado. Envie novamente a partitura.", 404)
    if store.get_meta(media_id) is None:
        raise UploadError("Ficheiro não encontrado ou expirado. Envie novamente a partitura.", 404)
    return media_id


def score_for(media_id: str) -> Any:
    scores = current_app.extensions["mial_scores"]
    try:
        return scores.get(media_id)
    except UploadError as exc:
        raise UploadError(exc.message, exc.status_code) from exc
    except ValueError as exc:
        raise UploadError(str(exc), 400) from exc


def error_response(message: str, status_code: int = 400):
    return jsonify({"error": message}), status_code
