import re
from dataclasses import dataclass
from urllib.parse import quote, unquote

from .address import is_valid_address
from .errors import MazaValidationError
from .money import format_sats_to_maza, parse_maza_to_sats
from .networks import MAINNET, Network


@dataclass(frozen=True)
class ParsedMazaUri:
    address: str
    amount_maza: str | None = None
    label: str | None = None
    message: str | None = None


def _normalize_uri_amount(value: str) -> str:
    if value.startswith("."):
        value = "0" + value
    if value.endswith("."):
        value = value + "0"
    if not re.fullmatch(r"(0|[1-9]\d*)(?:\.\d{1,8})?", value):
        raise MazaValidationError("URI amount must be unsigned decimal MAZA")
    return value


def build_maza_uri(
    address: str,
    amount_maza: str | None = None,
    label: str | None = None,
    message: str | None = None,
    network: Network = MAINNET,
) -> str:
    if not is_valid_address(address, network):
        raise MazaValidationError("invalid MAZA address")
    params = []
    if amount_maza is not None:
        sats = parse_maza_to_sats(_normalize_uri_amount(amount_maza))
        if sats <= 0:
            raise MazaValidationError("URI amount must be greater than zero")
        params.append(f"amount={quote(format_sats_to_maza(sats), safe='')}")
    if label is not None:
        params.append(f"label={quote(label, safe='')}")
    if message is not None:
        params.append(f"message={quote(message, safe='')}")
    return f"maza:{address}" + (f"?{'&'.join(params)}" if params else "")


def parse_maza_uri(uri: str, network: Network = MAINNET) -> ParsedMazaUri:
    if not isinstance(uri, str) or not uri.startswith("maza:"):
        raise MazaValidationError("URI must start with maza:")
    without_scheme = uri[len("maza:"):]
    if without_scheme.startswith("//"):
        without_scheme = without_scheme[2:]
    address, separator, query = without_scheme.partition("?")
    if not is_valid_address(address, network):
        raise MazaValidationError("URI contains an invalid MAZA address")
    result = ParsedMazaUri(address=address)
    if not separator:
        return result

    seen = set()
    for pair in query.split("&"):
        if not pair:
            continue
        raw_key, equals, raw_value = pair.partition("=")
        try:
            key = unquote(raw_key, errors="strict")
            value = unquote(raw_value if equals else "", errors="strict")
        except Exception as exc:
            raise MazaValidationError("URI contains malformed percent encoding") from exc
        if key in seen:
            raise MazaValidationError(f"URI repeats the {key} parameter")
        seen.add(key)
        if key == "amount":
            sats = parse_maza_to_sats(_normalize_uri_amount(value))
            if sats <= 0:
                raise MazaValidationError("URI amount must be greater than zero")
            result = ParsedMazaUri(
                address=result.address,
                amount_maza=format_sats_to_maza(sats),
                label=result.label,
                message=result.message,
            )
        elif key == "label":
            result = ParsedMazaUri(
                address=result.address,
                amount_maza=result.amount_maza,
                label=value,
                message=result.message,
            )
        elif key == "message":
            result = ParsedMazaUri(
                address=result.address,
                amount_maza=result.amount_maza,
                label=result.label,
                message=value,
            )
    return result
