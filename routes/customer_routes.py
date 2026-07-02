from flask import Blueprint, request, jsonify

from db import query

customer_bp = Blueprint("customer_orders", __name__, url_prefix="/api/customer")


def _current_customer_id():
    """Returns the logged-in customer's user id, or None.

    Maggy Bazaar's login currently stores `userEmail` in localStorage and
    passes it as a header. We look up the user by email here.

    Once you add proper session/JWT auth to the customer site, replace
    this function with your real auth check.
    """
    email = request.headers.get("X-Customer-Email", "").strip().lower()
    if not email:
        return None
    row = query("SELECT id FROM users WHERE email = %s", (email,), fetchone=True)
    return row["id"] if row else None


@customer_bp.route("/orders", methods=["GET"])
def get_orders():
    """Returns all orders for the logged-in customer, including delivery status,
    OTP (only while out for delivery), and status history."""
    customer_id = _current_customer_id()
    if not customer_id:
        return jsonify({"error": "Not authenticated"}), 401

    orders = query(
        """SELECT o.id, o.status, o.created_at,
                  dp.full_name AS partner_name,
                  dp.phone     AS partner_phone
           FROM orders o
           LEFT JOIN delivery_partners dp ON dp.id = o.delivery_partner_id
           WHERE o.user_id = %s
           ORDER BY o.created_at DESC""",
        (customer_id,),
        fetchall=True,
    ) or []

    result = []
    for o in orders:
        items = query(
            """SELECT p.name, p.image, oi.quantity, oi.price
               FROM order_items oi
               JOIN products p ON p.id = oi.product_id
               WHERE oi.order_id = %s""",
            (o["id"],),
            fetchall=True,
        ) or []

        history = query(
            """SELECT status, changed_by, note, created_at
               FROM order_status_history
               WHERE order_id = %s ORDER BY created_at ASC""",
            (o["id"],),
            fetchall=True,
        ) or []

        order_data = {
            "id": o["id"],
            "status": o["status"],
            "created_at": o["created_at"].isoformat() if o["created_at"] else None,
            "partner_name": o["partner_name"],
            "partner_phone": o["partner_phone"],
            "items": [
                {"name": i["name"], "image": i["image"], "quantity": i["quantity"], "price": float(i["price"])}
                for i in items
            ],
            "history": [
                {
                    "status": h["status"],
                    "changed_by": h["changed_by"],
                    "note": h["note"],
                    "at": h["created_at"].isoformat() if h["created_at"] else None,
                }
                for h in history
            ],
        }

        # The OTP is only ever shown to the customer while their order is
        # actively out for delivery — never before, never after.
        if o["status"] == "out_for_delivery":
            otp_row = query(
                "SELECT delivery_otp FROM orders WHERE id = %s", (o["id"],), fetchone=True
            )
            if otp_row:
                order_data["delivery_otp"] = otp_row["delivery_otp"]

        result.append(order_data)

    return jsonify(result)


@customer_bp.route("/orders/<int:order_id>", methods=["GET"])
def get_order_tracking(order_id):
    """Single order tracking view — used when customer clicks into one order."""
    customer_id = _current_customer_id()
    if not customer_id:
        return jsonify({"error": "Not authenticated"}), 401

    order = query(
        """SELECT o.*, dp.full_name AS partner_name, dp.phone AS partner_phone
           FROM orders o
           LEFT JOIN delivery_partners dp ON dp.id = o.delivery_partner_id
           WHERE o.id = %s AND o.user_id = %s""",
        (order_id, customer_id),
        fetchone=True,
    )
    if not order:
        return jsonify({"error": "Order not found"}), 404

    history = query(
        """SELECT status, changed_by, note, created_at
           FROM order_status_history
           WHERE order_id = %s ORDER BY created_at ASC""",
        (order_id,),
        fetchall=True,
    ) or []

    items = query(
        """SELECT p.name, p.image, oi.quantity, oi.price
           FROM order_items oi
           JOIN products p ON p.id = oi.product_id
           WHERE oi.order_id = %s""",
        (order_id,),
        fetchall=True,
    ) or []

    response = {
        "id": order["id"],
        "status": order["status"],
        "created_at": order["created_at"].isoformat() if order["created_at"] else None,
        "partner_name": order["partner_name"],
        "partner_phone": order["partner_phone"],
        "items": [
            {"name": i["name"], "image": i["image"], "quantity": i["quantity"], "price": float(i["price"])}
            for i in items
        ],
        "history": [
            {
                "status": h["status"],
                "at": h["created_at"].isoformat() if h["created_at"] else None,
            }
            for h in history
        ],
    }

    if order["status"] == "out_for_delivery":
        response["delivery_otp"] = order["delivery_otp"]

    return jsonify(response)
