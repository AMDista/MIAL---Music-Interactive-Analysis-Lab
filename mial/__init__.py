"""MIAL — Music Interactive Analysis Lab (application factory)."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from flask import Flask, jsonify, request

from .analyses import AnalysisStore
from .config import ConfigStore, DEFAULTS_PATH, PROJECT_ROOT, resolve_instance_dir
from .score import ScoreCache
from .storage import MediaStore, UploadError

__version__ = "1.1.0"

MAX_UPLOAD_BYTES = 60 * 1024 * 1024


def create_app(instance_dir: Path | str | None = None, *, testing: bool = False) -> Flask:
    app = Flask(
        __name__,
        template_folder=str(PROJECT_ROOT / "templates"),
        static_folder=str(PROJECT_ROOT / "static"),
    )
    app.config.update(
        MAX_CONTENT_LENGTH=MAX_UPLOAD_BYTES,
        TESTING=testing,
    )
    app.json.ensure_ascii = False

    if not testing and not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logger = logging.getLogger(__name__)

    instance = Path(instance_dir) if instance_dir is not None else resolve_instance_dir()
    instance.mkdir(parents=True, exist_ok=True)
    config = ConfigStore(instance / "config.json", DEFAULTS_PATH)
    store = MediaStore(
        instance / "uploads",
        ttl_seconds=_env_int("MIAL_UPLOAD_TTL_SECONDS", 24 * 3600),
        max_bytes=_env_int("MIAL_MAX_UPLOAD_MB", 50) * 1024 * 1024,
    )
    scores = ScoreCache(
        store,
        ttl_seconds=_env_int("MIAL_SCORE_CACHE_SECONDS", 3600),
        max_entries=_env_int("MIAL_SCORE_CACHE_ENTRIES", 16),
    )
    try:
        store.cleanup_expired()
        analyses = AnalysisStore(instance / "analyses")
        analyses.cleanup_orphans(store.list_ids())
    except OSError as exc:  # pragma: no cover - defensive
        logger.warning("Upload cleanup failed: %s", exc)
        analyses = AnalysisStore(instance / "analyses")

    app.extensions["mial_config"] = config
    app.extensions["mial_media"] = store
    app.extensions["mial_scores"] = scores
    app.extensions["mial_analyses"] = analyses

    from .routes.analysis import bp as analysis_bp
    from .routes.harmony import bp as harmony_bp
    from .routes.media import bp as media_bp
    from .routes.settings import bp as settings_bp

    app.register_blueprint(settings_bp)
    app.register_blueprint(media_bp)
    app.register_blueprint(analysis_bp)
    app.register_blueprint(harmony_bp)

    @app.errorhandler(UploadError)
    def _handle_upload_error(error: UploadError):
        return jsonify({"error": error.message}), error.status_code

    @app.errorhandler(413)
    def _handle_too_large(_error):
        return jsonify({"error": f"Ficheiro demasiado grande (limite: {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)"}), 413

    @app.errorhandler(404)
    def _handle_not_found(_error):
        if request.path.startswith("/api/") or request.path in ("/upload", "/analyze"):
            return jsonify({"error": "Not found"}), 404
        return "Not found", 404

    @app.errorhandler(500)
    def _handle_server_error(_error):  # pragma: no cover - defensive
        return jsonify({"error": "Internal server error"}), 500

    @app.after_request
    def _security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    logger.info("MIAL %s ready — instance dir: %s", __version__, instance)
    return app


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default
