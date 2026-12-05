import json
import threading
from dataclasses import dataclass

from bip_utils import (
    Bip32Slip10Secp256k1,
    Bip39MnemonicGenerator,
    Bip39MnemonicValidator,
    Bip39SeedGenerator,
)

from .address import (
    address_from_public_key,
    p2pkh_script_from_address,
    wif_from_private_key,
)
from .errors import MazaBroadcastError, MazaValidationError
from .money import parse_maza_to_sats
from .networks import MAINNET, Network
from .tx import (
    DUST_THRESHOLD_SATS,
    MAX_FEE_SATS,
    MAX_MONEY_SATS,
    SignedTransaction,
    TxInput,
    TxOutput,
    estimate_fee_sats,
    estimate_transaction_size,
    sign_transaction,
)


@dataclass
class WalletUtxo:
    txid: str
    vout: int
    value_sats: int
    address: str
    key_index: int
    key_chain: int
    height: int | None = None


class Wallet:
    def __init__(self, root, network: Network, account: int, derivation: str):
        self._root = root
        self.network = network
        self.account = account
        self.derivation = derivation

    @classmethod
    def create(cls, network: Network = MAINNET, account: int = 0,
               derivation: str = "bip44") -> tuple["Wallet", str]:
        mnemonic = Bip39MnemonicGenerator().FromWordsNumber(12)
        return cls.from_mnemonic(str(mnemonic), network, account, derivation), str(mnemonic)

    @classmethod
    def from_mnemonic(
        cls,
        mnemonic: str,
        network: Network = MAINNET,
        account: int = 0,
        derivation: str = "bip44",
        passphrase: str = "",
    ) -> "Wallet":
        try:
            Bip39MnemonicValidator().Validate(mnemonic)
        except Exception as exc:
            raise MazaValidationError("invalid BIP39 mnemonic") from exc
        seed = Bip39SeedGenerator(mnemonic).Generate(passphrase)
        return cls.from_seed(seed, network, account, derivation)

    @classmethod
    def from_seed(
        cls,
        seed: bytes,
        network: Network = MAINNET,
        account: int = 0,
        derivation: str = "bip44",
    ) -> "Wallet":
        if not isinstance(account, int) or account < 0:
            raise MazaValidationError("account must be a non-negative integer")
        if derivation not in ("bip44", "mazacore"):
            raise MazaValidationError("unknown derivation scheme")
        if not isinstance(seed, (bytes, bytearray)) or not 16 <= len(seed) <= 64:
            raise MazaValidationError("seed must be 16..64 bytes")
        return cls(Bip32Slip10Secp256k1.FromSeed(bytes(seed)), network, account, derivation)

    def _node_at(self, key_chain: int, key_index: int):
        if not isinstance(key_index, int) or key_index < 0:
            raise MazaValidationError("key index must be a non-negative integer")
        if self.derivation == "mazacore":
            return self._root.DerivePath(f"m/0'/0'/{key_index}")
        if not isinstance(key_chain, int) or key_chain < 0:
            raise MazaValidationError("key chain must be a non-negative integer")
        return self._root.DerivePath(
            f"m/44'/{self.network.coin_type}'/{self.account}'/{key_chain}/{key_index}"
        )

    def get_private_key(self, key_index: int = 0, key_chain: int = 0) -> bytes:
        return self._node_at(key_chain, key_index).PrivateKey().Raw().ToBytes()

    def get_public_key(self, key_index: int = 0, key_chain: int = 0) -> bytes:
        return self._node_at(key_chain, key_index).PublicKey().RawCompressed().ToBytes()

    def get_address(self, key_index: int = 0, key_chain: int = 0) -> str:
        return address_from_public_key(self.get_public_key(key_index, key_chain), self.network)

    def get_wif(self, key_index: int = 0, key_chain: int = 0) -> str:
        return wif_from_private_key(
            self.get_private_key(key_index, key_chain),
            self.network,
            compressed=True,
        )

    def get_receiving_addresses(self, count: int = 20) -> list[str]:
        if not isinstance(count, int) or count < 0:
            raise MazaValidationError("count must be a non-negative integer")
        return [self.get_address(index, 0) for index in range(count)]

    def sign_transaction(self, inputs, outputs) -> SignedTransaction:
        def key_provider(tx_input: TxInput, index: int):
            key_index = tx_input.key_index if tx_input.key_index is not None else index
            key_chain = tx_input.key_chain if tx_input.key_chain is not None else 0
            return (
                self.get_private_key(key_index, key_chain),
                self.get_public_key(key_index, key_chain),
            )

        return sign_transaction(inputs, outputs, key_provider)


class WalletAccount:
    def __init__(
        self,
        wallet: Wallet,
        indexer,
        receiving_address_count: int = 20,
        change_address_count: int = 20,
    ):
        self.wallet = wallet
        self.indexer = indexer
        self.receiving_address_count = receiving_address_count
        self.change_address_count = change_address_count
        self._send_cache: dict[str, tuple[str, SignedTransaction | Exception]] = {}
        self._send_lock = threading.Lock()

    def _address_map(self) -> dict[str, tuple[int, int]]:
        addresses = {}
        for index in range(self.receiving_address_count):
            addresses[self.wallet.get_address(index, 0)] = (index, 0)
        for index in range(self.change_address_count):
            addresses[self.wallet.get_address(index, 1)] = (index, 1)
        return addresses

    def get_utxos(self) -> list[WalletUtxo]:
        key_by_address = self._address_map()
        addresses = list(key_by_address)
        utxos = []
        for offset in range(0, len(addresses), 100):
            batch = addresses[offset:offset + 100]
            snapshot = self.indexer.get_wallet(batch)
            for address in batch:
                key_index, key_chain = key_by_address[address]
                address_snapshot = snapshot.get("addresses", {}).get(address, {})
                for item in address_snapshot.get("utxos", []):
                    utxos.append(WalletUtxo(
                        txid=str(item["txid"]),
                        vout=int(item["vout"]),
                        value_sats=int(item["value_sats"]),
                        address=address,
                        key_index=key_index,
                        key_chain=key_chain,
                        height=item.get("height"),
                    ))
        return utxos

    def get_balance_sats(self) -> int:
        return sum(utxo.value_sats for utxo in self.get_utxos())

    @staticmethod
    def _coerce_utxo(value) -> WalletUtxo:
        if isinstance(value, WalletUtxo):
            return value
        if not isinstance(value, dict):
            raise MazaValidationError("UTXO must be a mapping")
        missing = [
            key for key in ("txid", "vout", "value_sats", "address", "key_index", "key_chain")
            if key not in value
        ]
        if missing:
            raise MazaValidationError(
                "UTXO is missing wallet ownership fields; use "
                "WalletAccount.get_utxos() or supply address, key_index, key_chain"
            )
        try:
            return WalletUtxo(
                txid=str(value["txid"]),
                vout=int(value["vout"]),
                value_sats=int(value["value_sats"]),
                address=str(value["address"]),
                key_index=int(value["key_index"]),
                key_chain=int(value["key_chain"]),
                height=value.get("height"),
            )
        except (TypeError, ValueError) as exc:
            raise MazaValidationError("invalid UTXO field") from exc

    @staticmethod
    def _select_utxos(utxos: list[WalletUtxo], target: int) -> list[WalletUtxo]:
        selected = []
        total = 0
        for utxo in sorted(utxos, key=lambda item: item.value_sats, reverse=True):
            selected.append(utxo)
            total += utxo.value_sats
            if total >= target:
                return selected
        raise MazaValidationError("insufficient funds")

    def create_transaction(
        self,
        to_address: str,
        amount_maza: str,
        fee_rate_per_k: int = 10_000,
        utxos=None,
        change_key_index: int = 0,
    ) -> SignedTransaction:
        amount_sats = parse_maza_to_sats(amount_maza)
        if amount_sats <= 0:
            raise MazaValidationError("amount must be greater than zero")
        if amount_sats < DUST_THRESHOLD_SATS:
            raise MazaValidationError("amount is below the P2PKH dust threshold")
        if amount_sats > MAX_MONEY_SATS:
            raise MazaValidationError("amount exceeds MAX_MONEY")
        available = [self._coerce_utxo(item) for item in (utxos if utxos is not None else self.get_utxos())]
        if not available:
            raise MazaValidationError("no spendable UTXOs")

        fee_guess = estimate_fee_sats(estimate_transaction_size(1, 2), fee_rate_per_k)
        for _ in range(6):
            selected = self._select_utxos(available, amount_sats + fee_guess)
            total = sum(item.value_sats for item in selected)
            for item in selected:
                if self.wallet.get_address(item.key_index, item.key_chain) != item.address:
                    raise MazaValidationError(
                        "UTXO address does not match its key path"
                    )
            change_address = self.wallet.get_address(change_key_index, 1)
            payment_script = p2pkh_script_from_address(to_address, self.wallet.network)
            change_script = p2pkh_script_from_address(change_address, self.wallet.network)
            change = total - amount_sats - fee_guess
            outputs = [TxOutput(amount_sats, payment_script)]
            dust_folded = False
            if change >= DUST_THRESHOLD_SATS:
                outputs.append(TxOutput(change, change_script))
            else:
                change = 0
                dust_folded = True
            inputs = [
                TxInput(
                    txid=item.txid,
                    vout=item.vout,
                    script_pubkey=p2pkh_script_from_address(
                        item.address,
                        self.wallet.network,
                    ),
                    value_sats=item.value_sats,
                    key_index=item.key_index,
                    key_chain=item.key_chain,
                )
                for item in selected
            ]
            signed = self.wallet.sign_transaction(inputs, outputs)
            actual_fee = estimate_fee_sats(len(bytes.fromhex(signed.raw_hex)), fee_rate_per_k)
            effective_fee = total - amount_sats - change
            if effective_fee > MAX_FEE_SATS:
                raise MazaValidationError("fee exceeds MazaCore maximum")
            if (dust_folded and effective_fee >= actual_fee) or (
                not dust_folded and effective_fee == actual_fee
            ):
                return signed
            fee_guess = actual_fee
        raise MazaValidationError("fee calculation did not converge")

    def _send_fingerprint(
        self,
        to_address: str,
        amount_maza: str,
        fee_rate_per_k: int,
        utxos,
        change_key_index: int,
    ) -> str:
        utxo_data = None
        if utxos is not None:
            utxo_data = []
            for item in utxos:
                utxo = self._coerce_utxo(item)
                utxo_data.append({
                    "txid": utxo.txid,
                    "vout": utxo.vout,
                    "value_sats": utxo.value_sats,
                    "address": utxo.address,
                    "key_index": utxo.key_index,
                    "key_chain": utxo.key_chain,
                })
        return json.dumps(
            {
                "to_address": to_address,
                "amount_maza": amount_maza,
                "fee_rate_per_k": fee_rate_per_k,
                "change_key_index": change_key_index,
                "utxos": utxo_data,
            },
            sort_keys=True,
            separators=(",", ":"),
        )

    def send(
        self,
        to_address: str,
        amount_maza: str,
        fee_rate_per_k: int = 10_000,
        utxos=None,
        change_key_index: int = 0,
        idempotency_key: str | None = None,
    ) -> SignedTransaction:
        with self._send_lock:
            return self._send_locked(
                to_address=to_address,
                amount_maza=amount_maza,
                fee_rate_per_k=fee_rate_per_k,
                utxos=utxos,
                change_key_index=change_key_index,
                idempotency_key=idempotency_key,
            )

    def _send_locked(
        self,
        to_address: str,
        amount_maza: str,
        fee_rate_per_k: int = 10_000,
        utxos=None,
        change_key_index: int = 0,
        idempotency_key: str | None = None,
    ) -> SignedTransaction:
        if utxos is not None:
            utxos = list(utxos)
        fingerprint = self._send_fingerprint(
            to_address,
            amount_maza,
            fee_rate_per_k,
            utxos,
            change_key_index,
        )
        if idempotency_key and idempotency_key in self._send_cache:
            stored_fingerprint, outcome = self._send_cache[idempotency_key]
            if stored_fingerprint != fingerprint:
                raise MazaValidationError(
                    "idempotency key was already used for a different payment"
                )
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        signed = self.create_transaction(
            to_address=to_address,
            amount_maza=amount_maza,
            fee_rate_per_k=fee_rate_per_k,
            utxos=utxos,
            change_key_index=change_key_index,
        )
        try:
            result = self.indexer.broadcast(signed.raw_hex)
        except Exception as exc:
            if isinstance(exc, MazaBroadcastError):
                if idempotency_key:
                    self._send_cache[idempotency_key] = (fingerprint, exc)
                raise
            wrapped = MazaBroadcastError(signed.txid, signed.raw_hex, str(exc))
            if idempotency_key:
                self._send_cache[idempotency_key] = (fingerprint, wrapped)
            raise wrapped from exc
        if result.get("txid") != signed.txid:
            wrapped = MazaBroadcastError(
                signed.txid,
                signed.raw_hex,
                f"indexer returned {result.get('txid')}",
            )
            if idempotency_key:
                self._send_cache[idempotency_key] = (fingerprint, wrapped)
            raise wrapped
        if idempotency_key:
            self._send_cache[idempotency_key] = (fingerprint, signed)
        return signed
