from dataclasses import dataclass
from typing import Any

from .errors import MazaValidationError
from .http import HttpClient
from .paths import encode_path_segment


@dataclass
class Health:
    ok: bool
    height: int
    chain: str
    txs_indexed: int
    crawler_progress_age_s: float | None


@dataclass
class AddressHistoryEntry:
    txid: str
    height: int
    time: int
    value_sats: int
    direction: str


@dataclass
class AddressSummary:
    address: str
    balance_sats: int
    tx_count: int
    truncated: bool
    txs: list[AddressHistoryEntry]


@dataclass
class Utxo:
    txid: str
    vout: int
    value_sats: int
    height: int | None = None


class MazaIndexer:
    def __init__(
        self,
        base_url: str,
        timeout: float = 15.0,
        retries: int = 2,
        transport=None,
        follow_redirects: bool = False,
        allow_insecure_http: bool = False,
    ):
        self.http = HttpClient(
            base_url=base_url,
            timeout=timeout,
            retries=retries,
            transport=transport,
            follow_redirects=follow_redirects,
            allow_insecure_http=allow_insecure_http,
        )
        self.base_url = self.http.base_url

    def health(self) -> Health:
        raw = self.http.request("GET", "/health")
        return Health(
            ok=bool(raw["ok"]),
            height=int(raw["height"]),
            chain=str(raw["chain"]),
            txs_indexed=int(raw["txs_indexed"]),
            crawler_progress_age_s=(
                None if raw.get("crawler_progress_age_s") is None
                else float(raw["crawler_progress_age_s"])
            ),
        )

    def get_address(self, address: str) -> AddressSummary:
        raw = self.http.request("GET", f"/api/v0/address/{encode_path_segment(address)}")
        return AddressSummary(
            address=str(raw["address"]),
            balance_sats=int(raw["balance_sats"]),
            tx_count=int(raw["tx_count"]),
            truncated=bool(raw["truncated"]),
            txs=[
                AddressHistoryEntry(
                    txid=str(item["txid"]),
                    height=int(item["height"]),
                    time=int(item["time"]),
                    value_sats=int(item["value_sats"]),
                    direction=str(item["direction"]),
                )
                for item in raw.get("txs", [])
            ],
        )

    def get_utxos(self, address: str) -> list[Utxo]:
        raw = self.http.request("GET", f"/api/v1/utxos/{encode_path_segment(address)}")
        return [
            Utxo(
                txid=str(item["txid"]),
                vout=int(item["vout"]),
                value_sats=int(item["value_sats"]),
                height=item.get("height"),
            )
            for item in raw.get("utxos", [])
        ]

    def get_wallet(self, addresses: list[str]) -> dict[str, Any]:
        if not addresses or len(addresses) > 100:
            raise MazaValidationError("get_wallet requires 1..100 addresses")
        return self.http.request(
            "POST",
            "/api/v1/wallet",
            body={"addresses": addresses},
        )

    def get_transaction(self, txid: str) -> dict[str, Any]:
        return self.http.request("GET", f"/api/v0/tx/{encode_path_segment(txid)}")

    def get_block(self, height_or_hash) -> dict[str, Any]:
        return self.http.request("GET", f"/api/v0/block/{encode_path_segment(height_or_hash)}")

    def get_proof(self, height: int, txid: str) -> dict[str, Any]:
        return self.http.request("GET", f"/api/v0/proof/{encode_path_segment(height)}/{encode_path_segment(txid)}")

    def search(self, query: str) -> dict[str, Any]:
        from urllib.parse import quote
        return self.http.request("GET", f"/api/v0/search?q={quote(query, safe='')}")

    def get_stats(self) -> dict[str, Any]:
        return self.http.request("GET", "/api/v0/stats")

    def broadcast(self, raw_hex: str) -> dict[str, str]:
        if len(raw_hex) % 2 or not raw_hex or any(
            ch not in "0123456789abcdefABCDEF" for ch in raw_hex
        ):
            raise MazaValidationError("raw transaction must be hex")
        return self.http.request(
            "POST",
            "/api/v1/broadcast",
            body={"hex": raw_hex},
        )

    def qr_url(self, address: str, amount_maza: str | None = None) -> str:
        from urllib.parse import urlencode
        base = f"{self.base_url}/api/v1/qr/{encode_path_segment(address)}"
        return base if amount_maza is None else f"{base}?{urlencode({'amount': amount_maza})}"
