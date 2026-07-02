from flask import Blueprint, request, jsonify
from werkzeug.security import generate_password_hash

from db import query
from auth import admin_required
from status_flow import can_cancel, can_admin_set_status
from utils.passwords import generate_temp_password

admin_bp = Blueprint("admin_delivery", __name__, url_prefix="/api/admin/delivery")


def _log_status(order_id, status, changed_by="admin", note=None):
    query(
        """INSERT INTO order_status_history (order_id, status, changed_by, note)
           VALUES (%s, %s, %s, %s)""",
        (order_id, status, changed_by, note),
        commit=True,
    )


# ─────────────────────────────────────────── delivery partners
@admin_bp.route("/partners", methods=["GET"])
@admin_required
def list_partners():
    partners = query(
        """SELECT id, full_name, email, phone, vehicle_type, status, created_at
           FROM delivery_partners ORDER BY created_at DESC""",
        fetchall=True,
    ) or []
    for p in partners:
        p["created_at"] = p["created_at"].isoformat() if p["created_at"] else None
    return jsonify(partners)


@admin_bp.route("/partners", methods=["POST"])
@admin_required
def create_partner():
    data = request.get_json(silent=True) or {}
    full_name    = (data.get("full_name") or "").strip()
    email        = (data.get("email") or "").strip().lower()
    password     = data.get("password") or ""
    phone        = (data.get("phone") or "").strip()
    vehicle_type = data.get("vehicle_type") or "bike"

    if not all([full_name, email, password, phone]):
        return jsonify({"error": "full_name, email, password and phone are required"}), 400

    existing = query(
        "SELECT id FROM delivery_partners WHERE email = %s", (email,), fetchone=True
    )
    if existing:
        return jsonify({"error": "A partner with this email already exists"}), 409

    partner_id = query(
        """INSERT INTO delivery_partners (full_name, email, password_hash, phone, vehicle_type)
           VALUES (%s, %s, %s, %s, %s)
           RETURNING id""",
        (full_name, email, generate_password_hash(password), phone, vehicle_type),
        commit=True,
    )
    return jsonify({"ok": True, "id": partner_id}), 201


@admin_bp.route("/partners/<int:partner_id>/status", methods=["PATCH"])
@admin_required
def set_partner_status(partner_id):
    data = request.get_json(silent=True) or {}
    new_status = data.get("status")
    if new_status not in ("active", "inactive"):
        return jsonify({"error": "status must be 'active' or 'inactive'"}), 400

    query(
        "UPDATE delivery_partners SET status = %s WHERE id = %s",
        (new_status, partner_id),
        commit=True,
    )
    return jsonify({"ok": True, "status": new_status})


@admin_bp.route("/partners/<int:partner_id>/reset-password", methods=["POST"])
@admin_required
def reset_partner_password(partner_id):
    """Generates a new temporary password. Shown once to admin, then gone."""
    partner = query(
        "SELECT id FROM delivery_partners WHERE id = %s", (partner_id,), fetchone=True
    )
    if not partner:
        return jsonify({"error": "Partner not found"}), 404

    new_password = generate_temp_password()
    query(
        "UPDATE delivery_partners SET password_hash = %s WHERE id = %s",
        (generate_password_hash(new_password), partner_id),
        commit=True,
    )
    return jsonify({"ok": True, "temporary_password": new_password})


# ─────────────────────────────────────────── orders
@admin_bp.route("/orders", methods=["GET"])
@admin_required
def list_orders():
    """All orders with customer info, shipping, items, and assigned partner."""
    orders = query(
        """SELECT o.id, o.user_id, o.status, o.created_at,
                  o.delivery_partner_id,
                  dp.full_name AS partner_name,
                  dp.phone     AS partner_phone,
                  u.first_name, u.last_name, u.email AS user_email
           FROM orders o
           LEFT JOIN delivery_partners dp ON dp.id = o.delivery_partner_id
           LEFT JOIN users u ON u.id = o.user_id
           ORDER BY o.created_at DESC""",
        fetchall=True,
    ) or []

    result = []
    for o in orders:
        # fetch items
        items = query(
            """SELECT p.name, oi.quantity, oi.price
               FROM order_items oi
               JOIN products p ON p.id = oi.product_id
               WHERE oi.order_id = %s""",
            (o["id"],),
            fetchall=True,
        ) or []
        products_str = ", ".join(
            f"{i['name']} x{i['quantity']}" for i in items
        )
        total = sum(float(i["price"]) * i["quantity"] for i in items)

        # fetch shipping
        shipping = query(
            "SELECT full_name, phone, town, county FROM shipping_details WHERE order_id = %s",
            (o["id"],),
            fetchone=True,
        ) or {}

        result.append({
            "id": o["id"],
            "user_id": o["user_id"],
            "user_name": f"{o['first_name']} {o['last_name']}".strip() or o["user_email"],
            "products": products_str,
            "total": total,
            "status": o["status"],
            "created_at": o["created_at"].isoformat() if o["created_at"] else None,
            "delivery_partner_id": o["delivery_partner_id"],
            "partner_name": o["partner_name"],
            "partner_phone": o["partner_phone"],
            "shipping_name": shipping.get("full_name"),
            "shipping_phone": shipping.get("phone"),
            "shipping_location": f"{shipping.get('town', '')}, {shipping.get('county', '')}".strip(", "),
        })

    return jsonify(result)


@admin_bp.route("/orders/<int:order_id>/confirm", methods=["PATCH"])
@admin_required
def confirm_order(order_id):
    order = query("SELECT * FROM orders WHERE id = %s", (order_id,), fetchone=True)
    if not order:
        return jsonify({"error": "Order not found"}), 404
    if not can_admin_set_status(order["status"], "confirmed"):
        return jsonify({"error": f"Cannot confirm an order with status '{order['status']}'"}), 400

    query("UPDATE orders SET status = 'confirmed' WHERE id = %s", (order_id,), commit=True)
    _log_status(order_id, "confirmed")
    return jsonify({"ok": True, "status": "confirmed"})


@admin_bp.route("/orders/<int:order_id>/assign", methods=["PATCH"])
@admin_required
def assign_order(order_id):
    data = request.get_json(silent=True) or {}
    partner_id = data.get("partner_id")

    order = query("SELECT * FROM orders WHERE id = %s", (order_id,), fetchone=True)
    if not order:
        return jsonify({"error": "Order not found"}), 404

    if not can_admin_set_status(order["status"], "assigned"):
        return jsonify({
            "error": f"Order must be confirmed before assigning. Current status: '{order['status']}'"
        }), 400

    partner = query(
        "SELECT * FROM delivery_partners WHERE id = %s AND status = 'active'",
        (partner_id,),
        fetchone=True,
    )
    if not partner:
        return jsonify({"error": "Delivery partner not found or inactive"}), 404

    query(
        "UPDATE orders SET status = 'assigned', delivery_partner_id = %s WHERE id = %s",
        (partner_id, order_id),
        commit=True,
    )
    _log_status(order_id, "assigned", note=f"Assigned to {partner['full_name']}")
    return jsonify({"ok": True, "status": "assigned"})


@admin_bp.route("/orders/<int:order_id>/cancel", methods=["POST"])
@admin_required
def cancel_order(order_id):
    order = query("SELECT * FROM orders WHERE id = %s", (order_id,), fetchone=True)
    if not order:
        return jsonify({"error": "Order not found"}), 404
    if not can_cancel(order["status"]):
        return jsonify({"error": "This order can no longer be cancelled"}), 400

    query("UPDATE orders SET status = 'cancelled' WHERE id = %s", (order_id,), commit=True)
    _log_status(order_id, "cancelled")
    return jsonify({"ok": True, "status": "cancelled"})
