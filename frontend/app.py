"""Public JSON API for the two-tier bookstore."""

import re
import sqlite3

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

from .config import Settings
from .gateway import Gateway


def create_app(settings=None, gateway=None):
    app = Flask(__name__)
    if gateway is None:
        gateway = Gateway(settings if settings is not None else Settings.from_env())

    def reply(operation, result):
        body, status = result
        app.logger.info("%s -> %d", operation, status)
        return jsonify(body), status

    def valid_id(item_id):
        return 1 <= item_id <= 2**63 - 1

    @app.get("/search/<path:topic>")
    def search(topic):
        return reply("search", gateway.search(topic))

    @app.get("/info/<int:item_id>")
    def info(item_id):
        if not valid_id(item_id):
            return jsonify(status="fail", reason="not_found"), 404
        if isinstance(gateway, Gateway):
            bypass = (request.args.get("cache") == "off"
                      or request.headers.get("X-Cache-Bypass") == "1")
            body, status, disposition = gateway.info_with_cache(item_id, bypass)
            response = jsonify(body)
            response.headers["X-Cache"] = disposition
            app.logger.info("info -> %d cache=%s", status, disposition)
            return response, status
        return reply("info", gateway.info(item_id))

    @app.route("/purchase/<int:item_id>", methods=["POST", "PUT"])
    def purchase(item_id):
        if not valid_id(item_id):
            return jsonify(status="fail", reason="not_found"), 404
        key = request.headers.get("Idempotency-Key")
        result = (gateway.purchase(item_id, request.method, key)
                  if key is not None else gateway.purchase(item_id, request.method))
        return reply("purchase", result)

    @app.get("/cache/stats")
    def cache_stats():
        return jsonify(gateway.cache_stats())

    @app.post("/cache/clear")
    def cache_clear():
        return jsonify(gateway.clear_cache())

    @app.post("/cache/invalidate/<int:item_id>/<phase>")
    def invalidate(item_id, phase):
        data = request.get_json(silent=True)
        token = data.get("token") if isinstance(data, dict) else None
        if (not valid_id(item_id) or phase not in {"begin", "end"}
                or not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{32}", token)):
            return jsonify(status="fail", reason="invalid_fence"), 400
        if not isinstance(gateway, Gateway) or gateway.fences is None:
            return jsonify(status="error", reason="fence_registry_unavailable"), 503
        try:
            state = gateway.fences.change(item_id, token, phase == "begin")
        except ValueError:
            return jsonify(status="fail", reason="fence_token_conflict"), 409
        except sqlite3.Error:
            app.logger.exception("Fence persistence failed")
            return jsonify(status="error", reason="fence_storage_error"), 503
        return jsonify(item_id=item_id, token=token, state=state)

    @app.get("/health")
    def health():
        return jsonify(status="ok", service="frontend")

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(status="error", reason=error.name.lower().replace(" ", "_")), error.code

    return app
