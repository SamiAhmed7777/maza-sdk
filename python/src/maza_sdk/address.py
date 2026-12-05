import hashlib
from dataclasses import dataclass

from bip_utils.base58 import Base58Decoder, Base58Encoder

from .errors import MazaValidationError
from .networks import MAINNET, Network


def sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def hash160(data: bytes) -> bytes:
    return hashlib.new("ripemd160", sha256(data)).digest()


def base58check_encode(payload: bytes) -> str:
    return Base58Encoder.CheckEncode(payload)


def base58check_decode(value: str) -> bytes:
    try:
        return Base58Decoder.CheckDecode(value)
    except Exception as exc:
        raise MazaValidationError("invalid base58check value") from exc


def address_from_public_key(public_key: bytes, network: Network = MAINNET) -> str:
    if len(public_key) not in (33, 65):
        raise MazaValidationError("public key must be compressed or uncompressed")
    return base58check_encode(bytes([network.pubkey_version]) + hash160(public_key))


@dataclass(frozen=True)
class DecodedAddress:
    version: int
    hash: bytes


def decode_address(address: str, network: Network = MAINNET) -> DecodedAddress:
    payload = base58check_decode(address)
    if len(payload) != 21:
        raise MazaValidationError("MAZA address payload must be 21 bytes")
    if payload[0] not in (network.pubkey_version, network.script_version):
        raise MazaValidationError("address version does not match the selected network")
    return DecodedAddress(payload[0], payload[1:])


def is_valid_address(address: str, network: Network = MAINNET) -> bool:
    try:
        decode_address(address, network)
        return True
    except Exception:
        return False


def p2pkh_script_from_hash(hash160_bytes: bytes) -> bytes:
    if len(hash160_bytes) != 20:
        raise MazaValidationError("hash160 must be 20 bytes")
    return b"\x76\xa9\x14" + hash160_bytes + b"\x88\xac"


def p2pkh_script_from_address(address: str, network: Network = MAINNET) -> bytes:
    decoded = decode_address(address, network)
    if decoded.version != network.pubkey_version:
        raise MazaValidationError("address is not a P2PKH address")
    return p2pkh_script_from_hash(decoded.hash)


def wif_from_private_key(private_key: bytes, network: Network = MAINNET, compressed: bool = True) -> str:
    if len(private_key) != 32:
        raise MazaValidationError("private key must be 32 bytes")
    suffix = b"\x01" if compressed else b""
    return base58check_encode(bytes([network.wif_version]) + private_key + suffix)


@dataclass(frozen=True)
class DecodedWif:
    private_key: bytes
    compressed: bool


def private_key_from_wif(wif: str, network: Network = MAINNET) -> DecodedWif:
    payload = base58check_decode(wif)
    if len(payload) not in (33, 34):
        raise MazaValidationError("invalid WIF payload length")
    if payload[0] != network.wif_version:
        raise MazaValidationError("WIF version does not match the selected network")
    compressed = len(payload) == 34
    if compressed and payload[33] != 1:
        raise MazaValidationError("invalid WIF compression marker")
    return DecodedWif(payload[1:33], compressed)
