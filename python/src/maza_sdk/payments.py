import hmac
import json
from dataclasses import dataclass
from datetime import datetime, timezone

from .errors import MazaValidationError, MazaWebhookVerificationError
from .http import HttpClient
from .money import format_sats_to_maza, normalize_usd, parse_maza_to_sats
from .paths import encode_path_segment


def _usd_text(value) -> str:
    if value is None or value == "":
        return ""
    try:
        return normalize_usd(str(value))
    except Exception:
        return str(value)


def _maza_text(value) -> str:
    if value is None or value == "":
        return ""
    try:
        return format_sats_to_maza(parse_maza_to_sats(str(value)))
    except Exception:
        return str(value)


def _timestamp_text(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
    return str(value)


def _fingerprint(payload) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


@dataclass
class Payment:
    id: str
    usd_amount: str
    maza_amount: str
    rate: str
    rate_source: str
    address: str
    status: str
    reference: str
    vendor_id: str
    txid: str | None
    confirmations: int | None
    created_at: str | None
    expires_at: str | None
    chain_mode: str | None
    raw: dict

    @classmethod
    def from_raw(cls, raw: dict) -> "Payment":
        return cls(
            id=str(raw.get("id", "")),
            usd_amount=_usd_text(raw.get("usd_amount", "")),
            maza_amount=_maza_text(raw.get("maza_amount", "")),
            rate=str(raw.get("rate", "")),
            rate_source=str(raw.get("rate_source", "")),
            address=str(raw.get("address", "")),
            status=str(raw.get("status", "")),
            reference=str(raw.get("ref", "")),
            vendor_id=str(raw.get("vendor_id", "")),
            txid=None if raw.get("txid") is None else str(raw.get("txid")),
            confirmations=(
                None if raw.get("confirmations") is None else int(raw["confirmations"])
            ),
            created_at=_timestamp_text(raw.get("created_at", raw.get("created_ts"))),
            expires_at=_timestamp_text(raw.get("expires_at", raw.get("expires_ts"))),
            chain_mode=None if raw.get("chain_mode") is None else str(raw["chain_mode"]),
            raw=raw,
        )


@dataclass
class PaymentLink:
    link_id: str
    pay_url: str
    usd_amount: str
    memo: str
    status: str
    order_id: str | None
    created_at: str | None
    expires_at: str | None
    raw: dict

    @classmethod
    def from_raw(cls, raw: dict) -> "PaymentLink":
        return cls(
            link_id=str(raw.get("link_id", "")),
            pay_url=str(raw.get("pay_url", "")),
            usd_amount=_usd_text(raw.get("usd_amount", "")),
            memo=str(raw.get("memo", "")),
            status=str(raw.get("status", "")),
            order_id=None if raw.get("order_id") is None else str(raw["order_id"]),
            created_at=None if raw.get("created_at") is None else str(raw["created_at"]),
            expires_at=None if raw.get("expires_at") is None else str(raw["expires_at"]),
            raw=raw,
        )


@dataclass
class CreatedPaymentLink:
    link: PaymentLink
    created: bool


@dataclass
class MazaWebhookEvent:
    service: str
    event: str
    kind: str | None
    order_id: str
    status: str
    address: str
    usd_amount: str
    maza_amount: str
    received: float | None
    confirmations_required: int | None
    txid: str | None
    timestamp: float | None
    raw: dict


class PaymentsApi:
    def __init__(self, http: HttpClient):
        self.http = http
        self._idempotency_cache: dict[str, tuple[str, Payment | Exception]] = {}

    def create(
        self,
        usd_amount: str,
        reference: str | None = None,
        vendor_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> Payment:
        body = {"usd_amount": normalize_usd(usd_amount)}
        if reference is not None:
            body["ref"] = reference
        if vendor_id is not None:
            body["vendor_id"] = vendor_id
        fingerprint = _fingerprint(body)
        if idempotency_key and idempotency_key in self._idempotency_cache:
            stored_fingerprint, outcome = self._idempotency_cache[idempotency_key]
            if stored_fingerprint != fingerprint:
                raise MazaValidationError(
                    "idempotency key was already used for a different payment"
                )
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        try:
            raw = self.http.request("POST", "/orders", body=body)
            payment = Payment.from_raw(raw)
        except Exception as exc:
            if idempotency_key:
                self._idempotency_cache[idempotency_key] = (fingerprint, exc)
            raise
        if idempotency_key:
            self._idempotency_cache[idempotency_key] = (fingerprint, payment)
        return payment

    def get(self, payment_id: str) -> Payment:
        if not payment_id:
            raise MazaValidationError("payment id is required")
        return Payment.from_raw(self.http.request("GET", f"/orders/{encode_path_segment(payment_id)}"))

    def list(self, kind: str = "in", status: str | None = None, limit: int = 50) -> list[Payment]:
        from urllib.parse import urlencode
        query = {"format": "json", "kind": kind, "limit": str(limit)}
        if status:
            query["status"] = status
        raw = self.http.request("GET", f"/admin?{urlencode(query)}", auth=True)
        return [Payment.from_raw(item) for item in raw.get("orders", [])]


class PaymentLinksApi:
    def __init__(self, http: HttpClient):
        self.http = http
        self._idempotency_fingerprints: dict[str, str] = {}

    def create(
        self,
        usd_amount: str,
        memo: str | None = None,
        idempotency_key: str | None = None,
    ) -> CreatedPaymentLink:
        body = {"usd_amount": normalize_usd(usd_amount)}
        if memo is not None:
            body["memo"] = memo
        if idempotency_key is not None:
            body["idempotency_key"] = idempotency_key
        fingerprint = _fingerprint(body)
        if idempotency_key is not None:
            previous = self._idempotency_fingerprints.get(idempotency_key)
            if previous is not None and previous != fingerprint:
                raise MazaValidationError(
                    "idempotency key was already used for a different payment link"
                )
            self._idempotency_fingerprints[idempotency_key] = fingerprint
        status, raw = self.http.request_with_status(
            "POST",
            "/links",
            body=body,
            auth=True,
        )
        link = PaymentLink.from_raw(raw)
        if idempotency_key is not None and (
            link.usd_amount != body["usd_amount"]
            or link.memo != body.get("memo", "")
        ):
            raise MazaValidationError(
                "idempotency key was already used for a different payment link"
            )
        return CreatedPaymentLink(link, created=status == 201)

    def list(self) -> list[PaymentLink]:
        raw = self.http.request("GET", "/links", auth=True)
        return [PaymentLink.from_raw(item) for item in raw.get("links", [])]

    def deactivate(self, link_id: str) -> dict:
        if not link_id:
            raise MazaValidationError("payment link id is required")
        return self.http.request(
            "POST",
            f"/links/{encode_path_segment(link_id)}/deactivate",
            body={},
            auth=True,
        )


class CheckoutApi:
    def __init__(self, http: HttpClient):
        self.http = http

    def create(self, link_id: str) -> Payment:
        if not link_id:
            raise MazaValidationError("payment link id is required")
        raw = self.http.request(
            "POST",
            f"/pay/{encode_path_segment(link_id)}/checkout",
            body={},
            auth=False,
        )
        return Payment.from_raw(raw)


class WebhooksApi:
    @staticmethod
    def _header(headers, name: str):
        if hasattr(headers, "get") and not isinstance(headers, dict):
            return headers.get(name)
        wanted = name.lower()
        for key, value in headers.items():
            if key.lower() == wanted:
                return value
        return None

    def verify(self, payload, headers, token: str) -> MazaWebhookEvent:
        authorization = self._header(headers, "authorization")
        try:
            provided = str(authorization).encode("ascii")
            expected = f"Bearer {token}".encode("ascii")
        except UnicodeEncodeError as exc:
            raise MazaWebhookVerificationError("webhook bearer token mismatch") from exc
        if not authorization or not hmac.compare_digest(provided, expected):
            raise MazaWebhookVerificationError("webhook bearer token mismatch")
        if isinstance(payload, str):
            try:
                raw = json.loads(payload)
            except ValueError as exc:
                raise MazaWebhookVerificationError("webhook payload is not valid JSON") from exc
        else:
            raw = payload
        if not isinstance(raw, dict) or raw.get("service") != "mazapay":
            raise MazaWebhookVerificationError("webhook is not from MazaPay")
        if raw.get("event") not in ("deposit_detected", "deposit_confirmed"):
            raise MazaWebhookVerificationError("unknown MazaPay webhook event")
        return MazaWebhookEvent(
            service="mazapay",
            event=str(raw.get("event")),
            kind=None if raw.get("kind") is None else str(raw.get("kind")),
            order_id=str(raw.get("order_id", "")),
            status=str(raw.get("status", "")),
            address=str(raw.get("address", "")),
            usd_amount=str(raw.get("usd_amount", "")),
            maza_amount=str(raw.get("maza_amount", "")),
            received=None if raw.get("received") is None else float(raw["received"]),
            confirmations_required=(
                None if raw.get("confirmations_required") is None
                else int(raw["confirmations_required"])
            ),
            txid=None if raw.get("txid") is None else str(raw["txid"]),
            timestamp=None if raw.get("ts") is None else float(raw["ts"]),
            raw=raw,
        )


class MazaPay:
    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        timeout: float = 15.0,
        retries: int = 2,
        transport=None,
        follow_redirects: bool = False,
        allow_insecure_http: bool = False,
    ):
        http = HttpClient(
            base_url=base_url,
            token=token,
            timeout=timeout,
            retries=retries,
            transport=transport,
            follow_redirects=follow_redirects,
            allow_insecure_http=allow_insecure_http,
        )
        self.payments = PaymentsApi(http)
        self.payment_links = PaymentLinksApi(http)
        self.checkout = CheckoutApi(http)
        self.webhooks = WebhooksApi()
