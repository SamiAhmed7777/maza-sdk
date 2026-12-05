"""MAZA Payments and Wallet SDK.

Money is represented as integer satoshis internally and decimal strings on
the wire. Private keys stay local to the Wallet object.
"""

from .address import (
    DecodedAddress,
    DecodedWif,
    address_from_public_key,
    base58check_decode,
    base58check_encode,
    decode_address,
    hash160,
    is_valid_address,
    p2pkh_script_from_address,
    p2pkh_script_from_hash,
    private_key_from_wif,
    wif_from_private_key,
)
from .errors import (
    MazaApiError,
    MazaAuthError,
    MazaBroadcastError,
    MazaError,
    MazaRateLimitError,
    MazaTransportError,
    MazaValidationError,
    MazaWebhookVerificationError,
)
from .indexer import MazaIndexer
from .money import SATS_PER_MAZA, format_sats_to_maza, normalize_usd, parse_maza_to_sats
from .networks import MAINNET, TESTNET, Network, network_by_id
from .payments import MazaPay, MazaWebhookEvent, Payment, PaymentLink
from .tx import (
    DUST_THRESHOLD_SATS,
    MAX_FEE_SATS,
    ParsedTransaction,
    SignedTransaction,
    TxInput,
    TxOutput,
    estimate_fee_sats,
    estimate_transaction_size,
    parse_transaction,
    serialize_transaction,
    sighash_all,
    txid_of,
    verify_input_signature,
)
from .uri import ParsedMazaUri, build_maza_uri, parse_maza_uri
from .wallet import Wallet, WalletAccount, WalletUtxo

__all__ = [
    "DUST_THRESHOLD_SATS",
    "MAINNET",
    "MAX_FEE_SATS",
    "SATS_PER_MAZA",
    "TESTNET",
    "DecodedAddress",
    "DecodedWif",
    "MazaApiError",
    "MazaAuthError",
    "MazaBroadcastError",
    "MazaError",
    "MazaIndexer",
    "MazaPay",
    "MazaRateLimitError",
    "MazaTransportError",
    "MazaValidationError",
    "MazaWebhookEvent",
    "MazaWebhookVerificationError",
    "Network",
    "ParsedMazaUri",
    "ParsedTransaction",
    "Payment",
    "PaymentLink",
    "SignedTransaction",
    "TxInput",
    "TxOutput",
    "Wallet",
    "WalletAccount",
    "WalletUtxo",
    "address_from_public_key",
    "base58check_decode",
    "base58check_encode",
    "build_maza_uri",
    "decode_address",
    "estimate_fee_sats",
    "estimate_transaction_size",
    "format_sats_to_maza",
    "hash160",
    "is_valid_address",
    "network_by_id",
    "normalize_usd",
    "p2pkh_script_from_address",
    "p2pkh_script_from_hash",
    "parse_maza_to_sats",
    "parse_maza_uri",
    "parse_transaction",
    "private_key_from_wif",
    "serialize_transaction",
    "sighash_all",
    "txid_of",
    "verify_input_signature",
    "wif_from_private_key",
]
