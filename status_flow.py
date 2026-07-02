"""
Single source of truth for the order status flow.

    processing -> confirmed -> assigned -> packed -> out_for_delivery -> delivered
                                       \\-> cancelled (from any non-final status)

Note: your existing orders table uses 'processing' as the initial status,
so we treat 'processing' and 'placed' as equivalent here.
"""

FINAL_STATUSES = {"delivered", "cancelled"}

# Transitions the delivery partner can make (without OTP).
# Key = new status, Value = required current status.
PARTNER_TRANSITIONS = {
    "packed": "assigned",
    "out_for_delivery": "packed",
    # "delivered" is handled separately via /deliver because it needs OTP
}

# Transitions the admin can make.
ADMIN_TRANSITIONS = {
    "confirmed": {"processing", "placed"},
    "assigned": {"confirmed"},
}


def can_partner_set_status(current_status, new_status):
    required_current = PARTNER_TRANSITIONS.get(new_status)
    return required_current is not None and current_status == required_current


def can_admin_set_status(current_status, new_status):
    allowed_from = ADMIN_TRANSITIONS.get(new_status, set())
    return current_status in allowed_from


def can_cancel(current_status):
    return current_status not in FINAL_STATUSES
