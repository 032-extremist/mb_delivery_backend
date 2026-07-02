import datetime
from flask import Blueprint, request, jsonify, g
from werkzeug.security import check_password_hash

from db import query
from auth import issue_token, delivery_partner_required
from utils.otp import generate_otp
from status_flow import can_partner_set_status, can_cancel

delivery_bp = Blueprint("delivery", __name__, url_prefix="/api/delivery")


# ---------------------------------------------------------------- helpers
def _order_items(order_id):
    rows = query(
        """SELECT p.name AS product_name, oi.quantity, oi.price
           FROM order_items oi
           JOIN products p ON p.id = oi.product_id
           WHERE oi.order_id = %s""",
        (order_id,),
        fetchall=True,
    ) or []
    for r in rows:
        r["price"] = float(r["price"])
    return rows


def _serialize_order(order):
    shipping = query(
        "SELECT full_name, phone, county, town, address, drop_station FROM shipping_details WHERE order_id = %s",
        (order["id"],),
        fetchone=True,
    ) or {}
    customer = query(
        "SELECT first_name, last_name, email, phone FROM users WHERE id = %s",
        (order["user_id"],),
        fetchone=True,
    ) or {}

    customer_name = (
        f"{customer.get('first_name', '')} {customer.get('last_name', '')}".strip()
        or shipping.get("full_name")
        or "—"
    )
    address_parts = [
        shipping.get("address"),
        shipping.get("town"),
        shipping.get("county"),
    ]
    address = ", ".join(p for p in address_parts if p) or "No address on file"
    drop_station = shipping.get("drop_station") or None

    return {
        "id": order["id"],
        "status": order["status"],
        "customer_name": customer_name,
        "customer_phone": shipping.get("phone") or customer.get("phone") or "—",
        "address": address,
        "drop_station": drop_station,
        "created_at": order["created_at"].isoformat() if order.get("created_at") else None,
        "items": _order_items(order["id"]),
    }


def _log_status(order_id, status, changed_by, note=None):
    query(
        """INSERT INTO order_status_history (order_id, status, changed_by, note)
           VALUES (%s, %s, %s, %s)""",
        (order_id, status, changed_by, note),
        commit=True,
    )


# ---------------------------------------------------------------- routes
@delivery_bp.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Email and password are required"}), 400

    partner = query(
        "SELECT * FROM delivery_partners WHERE email = %s", (email,), fetchone=True
    )
    if not partner or not check_password_hash(partner["password_hash"], password):
        return jsonify({"error": "Incorrect email or password"}), 401

    if partner["status"] != "active":
        return jsonify({"error": "This account has been deactivated. Contact admin."}), 403

    token = issue_token(partner)
    return jsonify(
        {
            "token": token,
            "partner": {
                "id": partner["id"],
                "full_name": partner["full_name"],
                "email": partner["email"],
                "vehicle_type": partner["vehicle_type"],
            },
        }
    )


@delivery_bp.route("/orders/active", methods=["GET"])
@delivery_partner_required
def active_orders():
    orders = query(
        """SELECT * FROM orders
           WHERE delivery_partner_id = %s
             AND status NOT IN ('delivered', 'cancelled')
           ORDER BY created_at DESC""",
        (g.partner_id,),
        fetchall=True,
    ) or []
    return jsonify([_serialize_order(o) for o in orders])


@delivery_bp.route("/orders/completed", methods=["GET"])
@delivery_partner_required
def completed_orders():
    orders = query(
        """SELECT * FROM orders
           WHERE delivery_partner_id = %s
             AND status IN ('delivered', 'cancelled')
           ORDER BY created_at DESC""",
        (g.partner_id,),
        fetchall=True,
    ) or []
    return jsonify([_serialize_order(o) for o in orders])


@delivery_bp.route("/orders/<int:order_id>/status", methods=["PATCH"])
@delivery_partner_required
def update_status(order_id):
    """Moves assigned -> packed -> out_for_delivery.
    'delivered' goes through /deliver because it requires OTP."""
    data = request.get_json(silent=True) or {}
    new_status = data.get("status")

    order = query(
        "SELECT * FROM orders WHERE id = %s AND delivery_partner_id = %s",
        (order_id, g.partner_id),
        fetchone=True,
    )
    if not order:
        return jsonify({"error": "Order not found"}), 404

    if not can_partner_set_status(order["status"], new_status):
        return jsonify({
            "error": f"Cannot move order from '{order['status']}' to '{new_status}'"
        }), 400

    if new_status == "out_for_delivery":
        otp = generate_otp()
        query(
            """UPDATE orders
               SET status = %s, delivery_otp = %s, otp_generated_at = NOW()
               WHERE id = %s""",
            (new_status, otp, order_id),
            commit=True,
        )
        # OTP is NOT returned here — it is visible only to the customer on
        # their own order tracking page (customer_routes.py).
    else:
        query(
            "UPDATE orders SET status = %s WHERE id = %s",
            (new_status, order_id),
            commit=True,
        )

    _log_status(order_id, new_status, "delivery_partner")
    return jsonify({"ok": True, "status": new_status})


@delivery_bp.route("/orders/<int:order_id>/deliver", methods=["POST"])
@delivery_partner_required
def deliver(order_id):
    """Final step: partner enters the 6-digit OTP the customer read off their
    tracking page. Only marks delivered if it matches."""
    data = request.get_json(silent=True) or {}
    submitted_otp = (data.get("otp") or "").strip()

    order = query(
        "SELECT * FROM orders WHERE id = %s AND delivery_partner_id = %s",
        (order_id, g.partner_id),
        fetchone=True,
    )
    if not order:
        return jsonify({"error": "Order not found"}), 404

    if order["status"] != "out_for_delivery":
        return jsonify({"error": "Order is not out for delivery yet"}), 400

    if not submitted_otp or submitted_otp != order["delivery_otp"]:
        return jsonify({"error": "Incorrect OTP. Ask the customer to check their order page."}), 400

    query(
        """UPDATE orders
           SET status = 'delivered', otp_verified_at = NOW()
           WHERE id = %s""",
        (order_id,),
        commit=True,
    )
    _log_status(order_id, "delivered", "delivery_partner")
    return jsonify({"ok": True, "status": "delivered"})


@delivery_bp.route("/orders/<int:order_id>/cancel", methods=["POST"])
@delivery_partner_required
def cancel_order(order_id):
    data = request.get_json(silent=True) or {}
    reason = (data.get("reason") or "").strip() or None

    order = query(
        "SELECT * FROM orders WHERE id = %s AND delivery_partner_id = %s",
        (order_id, g.partner_id),
        fetchone=True,
    )
    if not order:
        return jsonify({"error": "Order not found"}), 404

    if not can_cancel(order["status"]):
        return jsonify({"error": "This order can no longer be cancelled"}), 400

    query(
        "UPDATE orders SET status = 'cancelled' WHERE id = %s", (order_id,), commit=True
    )
    _log_status(order_id, "cancelled", "delivery_partner", note=reason)
    return jsonify({"ok": True, "status": "cancelled"})
