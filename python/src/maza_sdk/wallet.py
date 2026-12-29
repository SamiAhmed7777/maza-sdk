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
    MIN_FEE_RATE_PER_K,
    SignedTransaction,
    TxInput,
    TxOutput,
    estimate_fee_sats,
    estimate_transaction_size,
    parse_transaction,
    sign_transaction,
)


_MAX_BIP32_INDEX = 0x7FFFFFFF


def _validate_path_index(value: int, name: str) -> None:
    # BIP32 reserves the high bit for hardening; never let numeric input
    # select it implicitly or introduce extra path components.
    if type(value) is not int or not 0 <= value <= _MAX_BIP32_INDEX:
        raise MazaValidationError(f"{name} must be an integer from 0 to {_MAX_BIP32_INDEX}")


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
        _validate_path_index(account, "account")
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
        _validate_path_index(account, "account")
        if derivation not in ("bip44", "mazacore"):
            raise MazaValidationError("unknown derivation scheme")
        if not isinstance(seed, (bytes, bytearray)) or not 16 <= len(seed) <= 64:
            raise MazaValidationError("seed must be 16..64 bytes")
        return cls(Bip32Slip10Secp256k1.FromSeed(bytes(seed)), network, account, derivation)

    def _node_at(self, key_chain: int, key_index: int):
        _validate_path_index(self.account, "account")
        _validate_path_index(key_index, "key index")
        _validate_path_index(key_chain, "key chain")
        if self.derivation == "mazacore":
            return self._root.DerivePath(f"m/0'/0'/{key_index}")
        if self.derivation != "bip44":
            raise MazaValidationError("unknown derivation scheme")
        _validate_path_index(self.network.coin_type, "coin type")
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
        if type(count) is not int or not 0 <= count <= _MAX_BIP32_INDEX + 1:
            raise MazaValidationError(f"count must be an integer from 0 to {_MAX_BIP32_INDEX + 1}")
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
        verify_utxos: bool = True,
    ):
        self.wallet = wallet
        self.indexer = indexer
        self.receiving_address_count = receiving_address_count
        self.change_address_count = change_address_count
        for name, count in (
            ("receiving_address_count", receiving_address_count),
            ("change_address_count", change_address_count),
        ):
            if (
                not isinstance(count, int)
                or isinstance(count, bool)
                or count < 0
                or count > 10_000
            ):
                raise MazaValidationError(
                    f"{name} must be an integer from 0 to 10000"
                )
        self.verify_utxos = verify_utxos
        self._send_cache: dict[str, tuple[str, SignedTransaction | Exception]] = {}
        self._send_lock = threading.RLock()
        self._pending_outpoints: set[tuple[str, int]] = set()
        self._verified_outpoints: set[tuple[str, int]] = set()

    @staticmethod
    def _outpoint_key(txid: str, vout: int) -> tuple[str, int]:
        return (txid.lower(), vout)

    def clear_pending_spends(self) -> None:
        with self._send_lock:
            self._pending_outpoints.clear()
            self._verified_outpoints.clear()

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
                if address_snapshot.get("truncated"):
                    raise MazaValidationError(
                        "indexer returned a truncated UTXO set; "
                        "narrow the address window"
                    )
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
        return [
            utxo for utxo in utxos
            if self._outpoint_key(utxo.txid, utxo.vout) not in self._pending_outpoints
        ]

    def get_balance_sats(self) -> int:
        return sum(utxo.value_sats for utxo in self.get_utxos())

    @staticmethod
    def _coerce_utxo(value) -> WalletUtxo:
        if isinstance(value, WalletUtxo):
            _validate_path_index(value.key_index, "key index")
            _validate_path_index(value.key_chain, "key chain")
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
        _validate_path_index(value["key_index"], "key index")
        _validate_path_index(value["key_chain"], "key chain")
        try:
            return WalletUtxo(
                txid=str(value["txid"]),
                vout=int(value["vout"]),
                value_sats=int(value["value_sats"]),
                address=str(value["address"]),
                key_index=value["key_index"],
                key_chain=value["key_chain"],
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
        with self._send_lock:
            return self._create_transaction_locked(
                to_address=to_address,
                amount_maza=amount_maza,
                fee_rate_per_k=fee_rate_per_k,
                utxos=utxos,
                change_key_index=change_key_index,
            )

    def _create_transaction_locked(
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
        if (
            not isinstance(fee_rate_per_k, int)
            or isinstance(fee_rate_per_k, bool)
            or fee_rate_per_k < MIN_FEE_RATE_PER_K
        ):
            raise MazaValidationError("fee rate is below the network minimum")
        if (
            not isinstance(change_key_index, int)
            or isinstance(change_key_index, bool)
            or change_key_index < 0
            or change_key_index >= self.change_address_count
        ):
            raise MazaValidationError("change key index is outside the change window")
        available = [
            utxo
            for utxo in (
                self._coerce_utxo(item)
                for item in (utxos if utxos is not None else self.get_utxos())
            )
            if self._outpoint_key(utxo.txid, utxo.vout)
            not in self._pending_outpoints
        ]
        if not available:
            raise MazaValidationError("no spendable UTXOs")

        fee_guess = estimate_fee_sats(estimate_transaction_size(1, 2), fee_rate_per_k)
        for _ in range(10):
            selected = self._select_utxos(available, amount_sats + fee_guess)
            total = sum(item.value_sats for item in selected)
            for item in selected:
                if self.wallet.get_address(item.key_index, item.key_chain) != item.address:
                    raise MazaValidationError(
                        "UTXO address does not match its key path"
                    )
                if self.verify_utxos:
                    self._verify_utxo(item)
            change_address = self.wallet.get_address(change_key_index, 1)
            payment_script = p2pkh_script_from_address(to_address, self.wallet.network)
            change_script = p2pkh_script_from_address(change_address, self.wallet.network)
            change = total - amount_sats - fee_guess
            outputs = [TxOutput(amount_sats, payment_script)]
            if change >= DUST_THRESHOLD_SATS:
                outputs.append(TxOutput(change, change_script))
            else:
                change = 0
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
            required_fee = estimate_fee_sats(
                len(bytes.fromhex(signed.raw_hex)),
                fee_rate_per_k,
            )
            effective_fee = total - amount_sats - change
            if effective_fee > MAX_FEE_SATS:
                raise MazaValidationError("fee exceeds MazaCore maximum")
            if effective_fee >= required_fee:
                for tx_input in signed.inputs:
                    self._pending_outpoints.add(
                        self._outpoint_key(tx_input.txid, tx_input.vout)
                    )
                return signed
            fee_guess = required_fee
        raise MazaValidationError("fee calculation did not converge")

    def _verify_utxo(self, utxo: WalletUtxo) -> None:
        key = self._outpoint_key(utxo.txid, utxo.vout)
        if key in self._verified_outpoints:
            return
        try:
            raw = self.indexer.get_transaction(utxo.txid)
            parsed = parse_transaction(raw["hex"])
        except Exception as exc:
            raise MazaValidationError(
                f"could not verify UTXO {utxo.txid}:{utxo.vout}"
            ) from exc
        if parsed.txid.lower() != utxo.txid.lower():
            raise MazaValidationError("UTXO txid does not match its raw transaction")
        if utxo.vout < 0 or utxo.vout >= len(parsed.outputs):
            raise MazaValidationError("UTXO vout is out of range")
        output = parsed.outputs[utxo.vout]
        expected_script = p2pkh_script_from_address(
            utxo.address,
            self.wallet.network,
        )
        if (
            output.value_sats != utxo.value_sats
            or output.script_pubkey != expected_script
        ):
            raise MazaValidationError(
                "UTXO value or script does not match its raw transaction"
            )
        self._verified_outpoints.add(key)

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
