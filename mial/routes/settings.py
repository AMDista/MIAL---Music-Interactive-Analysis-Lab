"""Pages, settings and prompt management."""

from __future__ import annotations

import logging
from typing import Any

from flask import Blueprint, current_app, jsonify, render_template, request

from ..config import SettingsError
from . import error_response

logger = logging.getLogger(__name__)
bp = Blueprint("settings", __name__)


def _config():
    return current_app.extensions["mial_config"]


@bp.route("/")
def index():
    return render_template("index.html")


@bp.route("/settings", methods=["GET"])
def get_settings():
    return jsonify(_config().public_settings())


@bp.route("/settings", methods=["POST"])
def update_settings() -> Any:
    try:
        settings = _config().save(request.get_json(silent=True))
    except SettingsError as exc:
        return error_response(str(exc), 400)
    return jsonify({"status": "success", "settings": settings})


@bp.route("/api/prompts", methods=["GET"])
def get_prompts():
    return jsonify(_config().get_prompts())


@bp.route("/api/prompts", methods=["POST"])
def update_prompts() -> Any:
    try:
        prompts = _config().save_prompts(request.get_json(silent=True))
    except SettingsError as exc:
        return error_response(str(exc), 400)
    return jsonify({"status": "success", "message": "Prompts updated successfully", "prompts": prompts})
