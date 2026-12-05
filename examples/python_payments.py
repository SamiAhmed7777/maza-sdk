"""Run with the Python package installed: python examples/python_payments.py."""
import os
import time

from maza_sdk import MazaPay

pay = MazaPay(
    base_url=os.environ.get("MAZAPAY_URL", "http://127.0.0.1:8443"),
    token=os.environ.get("MAZAPAY_TOKEN"),
)
payment = pay.payments.create(
    usd_amount="25.00",
    reference=f"example-{int(time.time())}",
)
print("payment", {
    "id": payment.id,
    "status": payment.status,
    "usd_amount": payment.usd_amount,
    "maza_amount": payment.maza_amount,
    "address": payment.address,
})

link = pay.payment_links.create(
    usd_amount="25.00",
    memo="SDK example",
    idempotency_key=f"example-link-{int(time.time())}",
)
print("payment link", link.link.pay_url)
