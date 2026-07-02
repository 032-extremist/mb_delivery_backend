import random
import string


def generate_temp_password(length=12):
    """Generates a random temporary password for a delivery partner reset."""
    chars = string.ascii_letters + string.digits
    return "".join(random.choices(chars, k=length))
