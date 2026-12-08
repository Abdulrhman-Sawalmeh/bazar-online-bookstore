"""Purchase workflow; catalog owns the atomic stock decrement."""

import sqlite3

from .catalog_client import CatalogError
from .db import begin_order, finish_order


class PurchaseError(Exception):
    def __init__(self, reason, status, order_id=None):
        super().__init__(reason)
        self.reason = reason
        self.status = status
        self.order_id = order_id


def purchase(db_path, catalog, item_id):
    try:
        book = catalog.info(item_id)
    except CatalogError as error:
        raise PurchaseError(error.reason, error.status) from error

    if book["quantity"] == 0:
        raise PurchaseError("out_of_stock", 409)

    # Persist intent first: a storage failure must not trigger a stock decrement.
    order_id = begin_order(db_path, item_id, book["title"], book["price"])
    try:
        updated = catalog.decrement(item_id)
    except CatalogError as error:
        try:
            finish_order(db_path, order_id, "uncertain" if error.uncertain else "rejected")
        except sqlite3.Error as exc:
            raise PurchaseError("order_state_uncertain", 503, order_id) from exc
        reason = "purchase_outcome_uncertain" if error.uncertain else error.reason
        raise PurchaseError(reason, error.status, order_id) from error

    # The actual write response supplies the price at the moment stock was changed.
    try:
        finish_order(db_path, order_id, "completed", updated["price"])
    except sqlite3.Error as exc:
        # Keep the pending record for reconciliation; automatic compensation is unsafe.
        raise PurchaseError("order_state_uncertain", 503, order_id) from exc

    return {
        "status": "success",
        "order_id": order_id,
        "item_id": item_id,
        "message": f"bought book {book['title']}",
        "price": updated["price"],
    }
