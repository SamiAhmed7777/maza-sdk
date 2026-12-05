import json
import unittest

from maza_sdk.errors import (
    MazaApiError,
    MazaAuthError,
    MazaValidationError,
    MazaWebhookVerificationError,
)
from maza_sdk.http import HttpResponse
from maza_sdk.payments import MazaPay


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append({"method": method, "url": url, "headers": headers, "body": json.loads(body) if body else None})
        status, payload = self.responses.pop(0)
        return HttpResponse(status=status, headers={}, body=json.dumps(payload).encode())


ORDER = {
    "id": "ord_123",
    "usd_amount": "25.00",
    "maza_amount": "123.45678900",
    "rate": "0.20202020",
    "rate_source": "test",
    "address": "MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE",
    "status": "awaiting",
    "ref": "order-1",
    "vendor_id": "",
    "created_at": "2026-01-01T00:00:00Z",
    "expires_at": "2026-01-01T00:15:00Z",
    "chain_mode": "mock",
}


class PaymentTests(unittest.TestCase):
    def test_create_order(self):
        transport = FakeTransport([(201, ORDER)])
        pay = MazaPay(base_url="https://pay.example/", token="secret", transport=transport)
        payment = pay.payments.create(usd_amount="25", reference="order-1")
        call = transport.calls[0]
        self.assertEqual(call["url"], "https://pay.example/orders")
        self.assertEqual(call["method"], "POST")
        self.assertNotIn("authorization", {k.lower() for k in call["headers"]})
        self.assertEqual(call["body"], {"usd_amount": "25.00", "ref": "order-1"})
        self.assertEqual(payment.id, "ord_123")
        self.assertEqual(payment.usd_amount, "25.00")
        self.assertEqual(payment.maza_amount, "123.45678900")
        self.assertEqual(payment.status, "awaiting")

    def test_get_order(self):
        transport = FakeTransport([(200, ORDER)])
        pay = MazaPay(base_url="https://pay.example", transport=transport)
        payment = pay.payments.get("ord_123")
        self.assertEqual(transport.calls[0]["url"], "https://pay.example/orders/ord_123")
        self.assertEqual(payment.address, ORDER["address"])

    def test_create_payment_link(self):
        link = {
            "link_id": "lnk_1",
            "pay_url": "https://pay.example/pay/lnk_1",
            "usd_amount": "25.00",
            "memo": "invoice",
            "status": "active",
            "order_id": None,
            "created_at": "2026-01-01T00:00:00Z",
            "expires_at": "2026-01-01T00:15:00Z",
        }
        transport = FakeTransport([(201, link)])
        pay = MazaPay(base_url="https://pay.example", token="t", transport=transport)
        created = pay.payment_links.create(
            usd_amount="25",
            memo="invoice",
            idempotency_key="idem-1",
        )
        self.assertEqual(transport.calls[0]["body"], {
            "usd_amount": "25.00",
            "memo": "invoice",
            "idempotency_key": "idem-1",
        })
        self.assertEqual(
            transport.calls[0]["headers"].get("authorization"),
            "Bearer t",
        )
        self.assertTrue(created.created)
        self.assertEqual(created.link.pay_url, link["pay_url"])

    def test_webhook_verification(self):
        pay = MazaPay(base_url="https://pay.example", transport=FakeTransport([]))
        payload = {
            "service": "mazapay",
            "event": "deposit_confirmed",
            "order_id": "ord_123",
            "status": "paid",
            "txid": "ab" * 32,
            "received": 123.456789,
        }
        event = pay.webhooks.verify(
            payload=payload,
            headers={"authorization": "Bearer hook-secret"},
            token="hook-secret",
        )
        self.assertEqual(event.event, "deposit_confirmed")
        self.assertEqual(event.order_id, "ord_123")
        with self.assertRaises(ValueError):
            pay.webhooks.verify(
                payload=payload,
                headers={"authorization": "Bearer wrong"},
                token="hook-secret",
            )

    def test_error_mapping(self):
        transport = FakeTransport([(401, {"error": "unauthorized"})])
        pay = MazaPay(base_url="https://pay.example", token="bad", transport=transport)
        with self.assertRaises(MazaAuthError):
            pay.payments.get("ord_123")

        transport = FakeTransport([(400, {"error": "bad amount"})])
        pay = MazaPay(base_url="https://pay.example", transport=transport)
        with self.assertRaises(MazaApiError):
            pay.payments.create(usd_amount="25")

    def test_non_ascii_webhook_authorization_is_rejected(self):
        pay = MazaPay(base_url="https://pay.example", transport=FakeTransport([]))
        payload = {
            "service": "mazapay",
            "event": "deposit_confirmed",
            "order_id": "ord_123",
        }
        with self.assertRaises(MazaWebhookVerificationError):
            pay.webhooks.verify(
                payload=payload,
                headers={"authorization": "Bearer é"},
                token="secret",
            )

    def test_no_post_retry(self):
        transport = FakeTransport([(500, {"error": "boom"})])
        pay = MazaPay(base_url="https://pay.example", transport=transport, retries=3)
        with self.assertRaises(MazaApiError):
            pay.payments.create(usd_amount="25")
        self.assertEqual(len(transport.calls), 1)

    def test_idempotency_key_payload_mismatch(self):
        transport = FakeTransport([(201, ORDER)])
        pay = MazaPay(base_url="https://pay.example", transport=transport)
        pay.payments.create(usd_amount="25", idempotency_key="same-key")
        with self.assertRaisesRegex(MazaValidationError, "different payment"):
            pay.payments.create(usd_amount="5", idempotency_key="same-key")
        self.assertEqual(len(transport.calls), 1)

    def test_payment_link_server_replay_mismatch(self):
        link = {
            "link_id": "lnk_1",
            "pay_url": "https://pay.example/pay/lnk_1",
            "usd_amount": "25.00",
            "memo": "invoice",
            "status": "active",
            "order_id": None,
            "created_at": "2026-01-01T00:00:00Z",
            "expires_at": "2026-01-01T00:15:00Z",
        }
        transport = FakeTransport([(200, link)])
        pay = MazaPay(base_url="https://pay.example", token="t", transport=transport)
        with self.assertRaisesRegex(MazaValidationError, "different payment link"):
            pay.payment_links.create(
                usd_amount="5",
                memo="invoice",
                idempotency_key="server-collision",
            )
        self.assertEqual(len(transport.calls), 1)

    def test_path_segments_are_encoded(self):
        transport = FakeTransport([
            (200, ORDER),
            (200, ORDER),
            (200, ORDER),
            (200, {"status": "deactivated"}),
        ])
        pay = MazaPay(base_url="https://pay.example", token="t", transport=transport)
        pay.payments.get("a/b?c#d")
        pay.payments.get("..")
        pay.checkout.create("x/y")
        pay.payment_links.deactivate("x/y")
        self.assertEqual(
            transport.calls[0]["url"],
            "https://pay.example/orders/a%2Fb%3Fc%23d",
        )
        self.assertEqual(
            transport.calls[1]["url"],
            "https://pay.example/orders/%2E%2E",
        )
        self.assertEqual(
            transport.calls[2]["url"],
            "https://pay.example/pay/x%2Fy/checkout",
        )
        self.assertEqual(
            transport.calls[3]["url"],
            "https://pay.example/links/x%2Fy/deactivate",
        )


if __name__ == "__main__":
    unittest.main()
