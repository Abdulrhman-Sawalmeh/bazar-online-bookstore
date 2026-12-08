"""Flask application factory for the independent order service."""

import os
import sqlite3

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

from .catalog_client import CatalogClient
from .db import initialize, list_orders
from .purchase import PurchaseError, purchase


def create_app(db_path=None, catalog=None):
    app = Flask(__name__)
    app.config["DATABASE"] = str(
        db_path if db_path is not None else os.getenv("ORDER_DB_PATH", "data/orders.db")
    )
    initialize(app.config["DATABASE"])
    if catalog is None:
        catalog = CatalogClient(
            os.getenv("CATALOG_URL", "http://127.0.0.1:5001"),
            float(os.getenv("HTTP_TIMEOUT", "5")),
        )

    @app.route("/purchase/<int:item_id>", methods=["POST", "PUT"])
    def buy(item_id):
        if not 1 <= item_id <= 2**63 - 1:
            raise PurchaseError("not_found", 404)
        result = purchase(app.config["DATABASE"], catalog, item_id)
        app.logger.info("%s (order_id=%s)", result["message"], result["order_id"])
        return jsonify(result)

    @app.get("/orders")
    def orders():
        return jsonify(list_orders(app.config["DATABASE"]))

    @app.get("/health")
    def health():
        return jsonify(status="ok", service="order")

    @app.errorhandler(PurchaseError)
    def purchase_error(error):
        body = {"status": "fail" if error.status < 500 else "error", "reason": error.reason}
        if error.order_id:
            body["order_id"] = error.order_id
        app.logger.warning("Purchase failed: %s order_id=%s", error.reason, error.order_id)
        return jsonify(body), error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(status="error", reason=error.name.lower().replace(" ", "_")), error.code

    @app.errorhandler(sqlite3.Error)
    def storage_error(error):
        app.logger.exception("Order database operation failed")
        return jsonify(status="error", reason="database_error"), 503

    return app
