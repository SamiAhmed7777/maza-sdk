import re

from .errors import MazaValidationError

SATS_PER_MAZA = 100_000_000
_MAZA_RE = re.compile(r"^(0|[1-9]\d*)(?:\.(\d{1,8}))?$")
_USD_RE = re.compile(r"^(0|[1-9]\d*)(?:\.(\d{1,2}))?$")


def parse_maza_to_sats(amount: str) -> int:
    if not isinstance(amount, str):
        raise TypeError("MAZA amount must be a decimal string")
    match = _MAZA_RE.fullmatch(amount)
    if not match:
        raise MazaValidationError(f"invalid MAZA amount: {amount!r}")
    whole = int(match.group(1))
    fraction = (match.group(2) or "").ljust(8, "0")
    return whole * SATS_PER_MAZA + int(fraction or "0")


def format_sats_to_maza(sats: int) -> str:
    if not isinstance(sats, int) or isinstance(sats, bool):
        raise TypeError("satoshis must be an integer")
    if sats < 0:
        raise MazaValidationError("satoshis cannot be negative")
    whole, fraction = divmod(sats, SATS_PER_MAZA)
    return f"{whole}.{fraction:08d}"


def normalize_usd(amount: str) -> str:
    if not isinstance(amount, str):
        raise TypeError("USD amount must be a decimal string")
    match = _USD_RE.fullmatch(amount)
    if not match:
        raise MazaValidationError(f"invalid USD amount: {amount!r}")
    whole = match.group(1)
    fraction = (match.group(2) or "").ljust(2, "0")
    if int(whole) == 0 and int(fraction) == 0:
        raise MazaValidationError("USD amount must be greater than zero")
    return f"{whole}.{fraction}"


def assert_positive_sats(sats: int, field: str = "amount") -> int:
    if sats <= 0:
        raise MazaValidationError(f"{field} must be greater than zero")
    return sats
