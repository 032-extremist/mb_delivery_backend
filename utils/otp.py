import random
import string


def generate_otp(length=6):
    """Returns a random numeric OTP string of the given length."""
    return "".join(random.choices(string.digits, k=length))
