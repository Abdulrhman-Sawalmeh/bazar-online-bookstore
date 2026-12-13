"""Flask application factory for the independent catalog service."""

import os
import sqlite3

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

from .db import initialize
from .inventory import InventoryError, MAX_INTEGER, update_book
from .queries import get_book, search_books
from .replica import CatalogReplica
from .replica_config import ReplicaSettings


def create_app(db_path=None, include_lab2=None, replica_settings=None):
    app = Flask(__name__)
    app.config["DATABASE"] = str(
        db_path if db_path is not None else os.getenv("CATALOG_DB_PATH", "data/catalog.db")
    )
    if include_lab2 is None:
        include_lab2 = os.getenv("CATALOG_LAB2", "false").lower() in {"1", "true", "yes"}
    initialize(app.config["DATABASE"], include_lab2=include_lab2)

    settings = replica_settings if replica_settings is not None else ReplicaSettings.from_env()
    replica = CatalogReplica(app.config["DATABASE"], settings) if settings.role != "standalone" else None

    def database():
        return app.config["DATABASE"]

    def check_item_id(item_id):
        if not 1 <= item_id <= MAX_INTEGER:
            raise InventoryError("not_found", 404)

    @app.get("/search/<path:topic>")
    def search(topic):
        results = replica.search(topic) if replica else search_books(database(), topic)
        app.logger.info("Search topic=%r matches=%d", topic, len(results))
        return jsonify(results)

    @app.get("/info/<int:item_id>")
    def info(item_id):
        check_item_id(item_id)
        book = replica.info(item_id) if replica else get_book(database(), item_id)
        if book is None:
            raise InventoryError("not_found", 404)
        app.logger.info("Read item=%d", item_id)
        return jsonify(book)

    @app.route("/update/<int:item_id>", methods=["POST", "PUT"])
    def update(item_id):
        check_item_id(item_id)
        payload = request.get_json(silent=True)
        book = (replica.update(item_id, payload, request.headers.get("X-Mutation-ID"))
                if replica else update_book(database(), item_id, payload))
        app.logger.info("Updated item=%d quantity=%d price=%d", item_id, book["quantity"], book["price"])
        return jsonify(book)

    @app.get("/replica/state")
    def replica_state():
        if replica is None:
            raise InventoryError("replication_disabled", 404)
        return jsonify(replica.state())

    @app.post("/replica/snapshot")
    def replica_snapshot():
        if replica is None:
            raise InventoryError("replication_disabled", 404)
        return jsonify(replica.receive(request.get_json(silent=True)))

    @app.post("/replica/reconcile")
    def reconcile():
        if replica is None:
            raise InventoryError("replication_disabled", 404)
        return jsonify(replica.reconcile())

    @app.get("/health")
    def health():
        return jsonify(status="ok", service="catalog")

    @app.errorhandler(InventoryError)
    def inventory_error(error):
        return jsonify(status="fail", reason=error.reason), error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(status="error", reason=error.name.lower().replace(" ", "_")), error.code

    @app.errorhandler(sqlite3.Error)
    def storage_error(error):
        app.logger.exception("Catalog database operation failed")
        return jsonify(status="error", reason="database_error"), 500

    return app
