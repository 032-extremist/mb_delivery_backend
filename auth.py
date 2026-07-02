import datetime
import jwt
from functools import wraps
from flask import request, jsonify, g
from config import Config


def issue_token(partner):
    payload = {
        "partner_id": partner["id"],
        "email": partner["email"],
        "role": "delivery_partner",
        "exp": datetime.datetime.utcnow()
        + datetime.timedelta(hours=Config.JWT_EXPIRES_HOURS),
    }
    return jwt.encode(payload, Config.JWT_SECRET, algorithm="HS256")


def delivery_partner_required(view_func):
    """Reads `Authorization: Bearer <token>`, verifies it, stashes partner id on g.partner_id."""
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return jsonify({"error": "Missing or malformed Authorization header"}), 401
        token = auth_header.split(" ", 1)[1]
        try:
            payload = jwt.decode(token, Config.JWT_SECRET, algorithms=["HS256"])
        except jwt.ExpiredSignatureError:
            return jsonify({"error": "Session expired, please log in again"}), 401
        except jwt.InvalidTokenError:
            return jsonify({"error": "Invalid token"}), 401
        g.partner_id = payload["partner_id"]
        return view_func(*args, **kwargs)
    return wrapper


def admin_required(view_func):
    """Placeholder for admin auth. Replace with your real Maggy Bazaar admin
    session/cookie check — currently open so all routes work out of the box."""
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        # TODO: replace with your real admin auth check
        # e.g. check session cookie, verify admin JWT, etc.
        return view_func(*args, **kwargs)
    return wrapper
