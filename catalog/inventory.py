"""Validated, atomic inventory changes."""

from .db import connect

MAX_INTEGER = 2**63 - 1


class InventoryError(Exception):
    def __init__(self, reason, status):
        super().__init__(reason)
        self.reason = reason
        self.status = status


def validate_update(payload):
    if not isinstance(payload, dict) or not payload:
        raise InventoryError("expected_update_object", 400)
    if set(payload) - {"quantity_delta", "price"}:
        raise InventoryError("unknown_update_field", 400)
    if "quantity_delta" in payload:
        delta = payload["quantity_delta"]
        if type(delta) is not int or not -MAX_INTEGER <= delta <= MAX_INTEGER:
            raise InventoryError("invalid_quantity_delta", 400)
    if "price" in payload:
        price = payload["price"]
        if type(price) is not int or not 0 <= price <= MAX_INTEGER:
            raise InventoryError("invalid_price", 400)
    return payload


def update_book(db_path, item_id, payload):
    update = validate_update(payload)
    with connect(db_path) as connection:
        # Acquire the write lock before reading stock, preventing lost updates.
        connection.execute("BEGIN IMMEDIATE")
        try:
            row = connection.execute(
                "SELECT * FROM books WHERE id = ?", (item_id,)
            ).fetchone()
            if row is None:
                raise InventoryError("not_found", 404)
            quantity = row["quantity"] + update.get("quantity_delta", 0)
            if quantity < 0:
                raise InventoryError("out_of_stock", 409)
            if quantity > MAX_INTEGER:
                raise InventoryError("quantity_overflow", 400)
            price = update.get("price", row["price"])
            connection.execute(
                "UPDATE books SET quantity = ?, price = ? WHERE id = ?",
                (quantity, price, item_id),
            )
            result = dict(row)
            result.update(quantity=quantity, price=price)
            connection.commit()
            return result
        except Exception:
            connection.rollback()
            raise
