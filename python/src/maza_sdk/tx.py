import hashlib
import hmac
from dataclasses import dataclass
from typing import Callable, Sequence

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

from .address import hash160
from .errors import MazaValidationError

DUST_THRESHOLD_SATS = 546
MAX_FEE_SATS = 10_000_000
FALLBACK_FEE_RATE_PER_K = 10_000
MIN_FEE_RATE_PER_K = 1_000
MAX_STANDARD_TX_SIZE = 100_000
MAX_MONEY_SATS = 240_000_000_000_000_000
CURVE_ORDER = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141


@dataclass
class TxInput:
    txid: str
    vout: int
    script_pubkey: bytes
    value_sats: int
    sequence: int = 0xFFFFFFFF
    key_index: int | None = None
    key_chain: int | None = None


@dataclass
class TxOutput:
    value_sats: int
    script_pubkey: bytes


@dataclass
class SignedTransaction:
    raw_hex: str
    txid: str
    inputs: list[TxInput]
    outputs: list[TxOutput]
    fee_sats: int


@dataclass
class ParsedInput:
    txid: str
    vout: int
    script_sig: bytes
    sequence: int


@dataclass
class ParsedOutput:
    value_sats: int
    script_pubkey: bytes


@dataclass
class ParsedTransaction:
    txid: str
    version: int
    inputs: list[ParsedInput]
    outputs: list[ParsedOutput]
    locktime: int
    size: int


def sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def _reverse(data: bytes) -> bytes:
    return data[::-1]


def _u32(value: int) -> bytes:
    if not isinstance(value, int) or value < 0 or value > 0xFFFFFFFF:
        raise MazaValidationError("u32 out of range")
    return value.to_bytes(4, "little")


def _u64(value: int) -> bytes:
    if value < 0 or value > 0xFFFFFFFFFFFFFFFF:
        raise MazaValidationError("u64 out of range")
    return value.to_bytes(8, "little")


def _varint(value: int) -> bytes:
    if value < 0:
        raise MazaValidationError("varint out of range")
    if value < 0xFD:
        return bytes([value])
    if value <= 0xFFFF:
        return b"\xfd" + value.to_bytes(2, "little")
    if value <= 0xFFFFFFFF:
        return b"\xfe" + value.to_bytes(4, "little")
    return b"\xff" + value.to_bytes(8, "little")


def _read_varint(data: bytes, offset: int) -> tuple[int, int]:
    if offset >= len(data):
        raise MazaValidationError("truncated varint")
    prefix = data[offset]
    if prefix < 0xFD:
        return prefix, offset + 1
    if prefix == 0xFD:
        if offset + 3 > len(data):
            raise MazaValidationError("truncated varint")
        return int.from_bytes(data[offset + 1:offset + 3], "little"), offset + 3
    if prefix == 0xFE:
        if offset + 5 > len(data):
            raise MazaValidationError("truncated varint")
        return int.from_bytes(data[offset + 1:offset + 5], "little"), offset + 5
    if offset + 9 > len(data):
        raise MazaValidationError("truncated varint")
    return int.from_bytes(data[offset + 1:offset + 9], "little"), offset + 9


def _varbytes(data: bytes) -> bytes:
    return _varint(len(data)) + data


def _coerce_input(value) -> TxInput:
    if isinstance(value, TxInput):
        return value
    return TxInput(
        txid=str(value["txid"]),
        vout=int(value["vout"]),
        script_pubkey=bytes(value["script_pubkey"]),
        value_sats=int(value["value_sats"]),
        sequence=int(value.get("sequence", 0xFFFFFFFF)),
        key_index=value.get("key_index"),
        key_chain=value.get("key_chain"),
    )


def _coerce_output(value) -> TxOutput:
    if isinstance(value, TxOutput):
        return value
    return TxOutput(
        value_sats=int(value["value_sats"]),
        script_pubkey=bytes(value["script_pubkey"]),
    )


def _validate_txid(txid: str) -> bytes:
    try:
        raw = bytes.fromhex(txid)
    except ValueError as exc:
        raise MazaValidationError("invalid txid") from exc
    if len(raw) != 32:
        raise MazaValidationError("txid must be 32 bytes")
    return raw


def _validate_transaction(inputs: Sequence[TxInput], outputs: Sequence[TxOutput]) -> None:
    if not inputs:
        raise MazaValidationError("transaction needs at least one input")
    if not outputs:
        raise MazaValidationError("transaction needs at least one output")
    output_total = 0
    for output in outputs:
        if output.value_sats < 0:
            raise MazaValidationError("negative output value")
        if output.value_sats > MAX_MONEY_SATS:
            raise MazaValidationError("output value exceeds MAX_MONEY")
        output_total += output.value_sats
    if output_total > MAX_MONEY_SATS:
        raise MazaValidationError("output total exceeds MAX_MONEY")
    input_total = 0
    seen_outpoints = set()
    for tx_input in inputs:
        if tx_input.value_sats < 0:
            raise MazaValidationError("negative input value")
        if tx_input.value_sats > MAX_MONEY_SATS:
            raise MazaValidationError("input value exceeds MAX_MONEY")
        input_total += tx_input.value_sats
        _validate_txid(tx_input.txid)
        outpoint = (tx_input.txid.lower(), tx_input.vout)
        if outpoint in seen_outpoints:
            raise MazaValidationError("duplicate transaction input")
        seen_outpoints.add(outpoint)
    if input_total > MAX_MONEY_SATS:
        raise MazaValidationError("input total exceeds MAX_MONEY")
    if output_total > input_total:
        raise MazaValidationError("negative fee")


def sighash_all(
    inputs: Sequence[TxInput],
    outputs: Sequence[TxOutput],
    input_index: int,
    version: int = 1,
    locktime: int = 0,
) -> bytes:
    if input_index < 0 or input_index >= len(inputs):
        raise MazaValidationError("input index out of range")
    chunks = [_u32(version), _varint(len(inputs))]
    for index, tx_input in enumerate(inputs):
        chunks.append(_reverse(_validate_txid(tx_input.txid)))
        chunks.append(_u32(tx_input.vout))
        chunks.append(_varbytes(tx_input.script_pubkey if index == input_index else b""))
        chunks.append(_u32(tx_input.sequence))
    chunks.append(_varint(len(outputs)))
    for output in outputs:
        chunks.append(_u64(output.value_sats))
        chunks.append(_varbytes(output.script_pubkey))
    chunks.append(_u32(locktime))
    chunks.append(_u32(1))
    return sha256(sha256(b"".join(chunks)))


def push_data(data: bytes) -> bytes:
    if len(data) <= 75:
        return bytes([len(data)]) + data
    if len(data) <= 0xFF:
        return b"\x4c" + bytes([len(data)]) + data
    if len(data) <= 0xFFFF:
        return b"\x4d" + len(data).to_bytes(2, "little") + data
    raise MazaValidationError("pushData too large")


def serialize_transaction(
    inputs: Sequence[TxInput],
    outputs: Sequence[TxOutput],
    script_sigs: Sequence[bytes],
    version: int = 1,
    locktime: int = 0,
) -> bytes:
    if len(script_sigs) != len(inputs):
        raise MazaValidationError("one scriptSig per input required")
    chunks = [_u32(version), _varint(len(inputs))]
    for index, tx_input in enumerate(inputs):
        chunks.append(_reverse(_validate_txid(tx_input.txid)))
        chunks.append(_u32(tx_input.vout))
        chunks.append(_varbytes(script_sigs[index]))
        chunks.append(_u32(tx_input.sequence))
    chunks.append(_varint(len(outputs)))
    for output in outputs:
        chunks.append(_u64(output.value_sats))
        chunks.append(_varbytes(output.script_pubkey))
    chunks.append(_u32(locktime))
    return b"".join(chunks)


def txid_of(raw: bytes) -> str:
    return _reverse(sha256(sha256(raw))).hex()


def _rfc6979_nonces(private_key: bytes, digest: bytes):
    """RFC 6979 deterministic nonce stream for HMAC-SHA256."""
    x = private_key
    v = b"\x01" * 32
    k = b"\x00" * 32
    k = hmac.new(k, v + b"\x00" + x + digest, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    k = hmac.new(k, v + b"\x01" + x + digest, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    while True:
        v = hmac.new(k, v, hashlib.sha256).digest()
        candidate = int.from_bytes(v, "big")
        if 1 <= candidate < CURVE_ORDER:
            yield candidate
        k = hmac.new(k, v + b"\x00", hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()


def _sign_digest(digest: bytes, private_key: bytes) -> bytes:
    if len(private_key) != 32:
        raise MazaValidationError("private key must be 32 bytes")
    secret = int.from_bytes(private_key, "big")
    if not 1 <= secret < CURVE_ORDER:
        raise MazaValidationError("private key out of range")
    z = int.from_bytes(digest, "big")
    for nonce in _rfc6979_nonces(private_key, digest):
        point = ec.derive_private_key(nonce, ec.SECP256K1()).public_key().public_numbers()
        r = point.x % CURVE_ORDER
        if r == 0:
            continue
        s = (pow(nonce, -1, CURVE_ORDER) * (z + r * secret)) % CURVE_ORDER
        if s == 0:
            continue
        if s > CURVE_ORDER // 2:
            s = CURVE_ORDER - s
        return utils.encode_dss_signature(r, s)
    raise MazaValidationError("could not sign transaction")


def sign_transaction(
    inputs: Sequence[TxInput | dict],
    outputs: Sequence[TxOutput | dict],
    key_provider: Callable[[TxInput, int], tuple[bytes, bytes]],
    version: int = 1,
    locktime: int = 0,
) -> SignedTransaction:
    tx_inputs = [_coerce_input(value) for value in inputs]
    tx_outputs = [_coerce_output(value) for value in outputs]
    _validate_transaction(tx_inputs, tx_outputs)
    for tx_input in tx_inputs:
        script = tx_input.script_pubkey
        if not (
            len(script) == 25
            and script[0] == 0x76
            and script[1] == 0xA9
            and script[2] == 0x14
            and script[23] == 0x88
            and script[24] == 0xAC
        ):
            raise MazaValidationError("only P2PKH inputs can be signed")
    script_sigs = []
    for index, tx_input in enumerate(tx_inputs):
        private_key, public_key = key_provider(tx_input, index)
        if len(public_key) not in (33, 65):
            raise MazaValidationError("public key must be compressed or uncompressed")
        digest = sighash_all(tx_inputs, tx_outputs, index, version, locktime)
        der = _sign_digest(digest, private_key)
        script_sigs.append(push_data(der + b"\x01") + push_data(public_key))
    raw = serialize_transaction(tx_inputs, tx_outputs, script_sigs, version, locktime)
    if len(raw) > MAX_STANDARD_TX_SIZE:
        raise MazaValidationError("transaction exceeds MAX_STANDARD_TX_SIZE")
    input_total = sum(item.value_sats for item in tx_inputs)
    output_total = sum(item.value_sats for item in tx_outputs)
    return SignedTransaction(
        raw_hex=raw.hex(),
        txid=txid_of(raw),
        inputs=tx_inputs,
        outputs=tx_outputs,
        fee_sats=input_total - output_total,
    )


def parse_transaction(raw_hex: str) -> ParsedTransaction:
    try:
        raw = bytes.fromhex(raw_hex)
    except ValueError as exc:
        raise MazaValidationError("invalid transaction hex") from exc
    offset = 0

    def need(count: int) -> None:
        if offset + count > len(raw):
            raise MazaValidationError("truncated transaction")

    need(4)
    version = int.from_bytes(raw[offset:offset + 4], "little")
    offset += 4
    input_count, offset = _read_varint(raw, offset)
    inputs = []
    for _ in range(input_count):
        need(36)
        txid = _reverse(raw[offset:offset + 32]).hex()
        offset += 32
        vout = int.from_bytes(raw[offset:offset + 4], "little")
        offset += 4
        script_len, offset = _read_varint(raw, offset)
        need(script_len + 4)
        script_sig = raw[offset:offset + script_len]
        offset += script_len
        sequence = int.from_bytes(raw[offset:offset + 4], "little")
        offset += 4
        inputs.append(ParsedInput(txid, vout, script_sig, sequence))
    output_count, offset = _read_varint(raw, offset)
    outputs = []
    for _ in range(output_count):
        need(8)
        value_sats = int.from_bytes(raw[offset:offset + 8], "little")
        offset += 8
        script_len, offset = _read_varint(raw, offset)
        need(script_len)
        script_pubkey = raw[offset:offset + script_len]
        offset += script_len
        outputs.append(ParsedOutput(value_sats, script_pubkey))
    need(4)
    locktime = int.from_bytes(raw[offset:offset + 4], "little")
    offset += 4
    if offset != len(raw):
        raise MazaValidationError("trailing bytes after transaction")
    return ParsedTransaction(txid_of(raw), version, inputs, outputs, locktime, len(raw))


def _read_pushes(script: bytes) -> list[bytes]:
    pushes = []
    offset = 0
    while offset < len(script):
        opcode = script[offset]
        offset += 1
        if 1 <= opcode <= 75:
            length = opcode
        elif opcode == 0x4C:
            if offset + 1 > len(script):
                raise MazaValidationError("truncated pushdata1")
            length = script[offset]
            offset += 1
        elif opcode == 0x4D:
            if offset + 2 > len(script):
                raise MazaValidationError("truncated pushdata2")
            length = int.from_bytes(script[offset:offset + 2], "little")
            offset += 2
        else:
            raise MazaValidationError("non-push opcode in scriptSig")
        if offset + length > len(script):
            raise MazaValidationError("truncated push data")
        pushes.append(script[offset:offset + length])
        offset += length
    return pushes


def verify_input_signature(
    raw_hex: str,
    input_index: int,
    previous_script_pubkey: bytes,
) -> bool:
    try:
        parsed = parse_transaction(raw_hex)
        tx_input = parsed.inputs[input_index]
        pushes = _read_pushes(tx_input.script_sig)
        if len(pushes) != 2:
            return False
        signature_with_type, public_key = pushes
        if len(signature_with_type) < 2 or signature_with_type[-1] != 1:
            return False
        if len(previous_script_pubkey) != 25 \
                or previous_script_pubkey[:3] != b"\x76\xa9\x14" \
                or previous_script_pubkey[23:] != b"\x88\xac":
            return False
        if hash160(public_key) != previous_script_pubkey[3:23]:
            return False
        inputs = [
            TxInput(
                txid=item.txid,
                vout=item.vout,
                script_pubkey=previous_script_pubkey if index == input_index else b"",
                value_sats=0,
                sequence=item.sequence,
            )
            for index, item in enumerate(parsed.inputs)
        ]
        outputs = [
            TxOutput(value_sats=item.value_sats, script_pubkey=item.script_pubkey)
            for item in parsed.outputs
        ]
        digest = sighash_all(inputs, outputs, input_index, parsed.version, parsed.locktime)
        public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256K1(), public_key)
        public.verify(
            signature_with_type[:-1],
            digest,
            ec.ECDSA(utils.Prehashed(hashes.SHA256())),
        )
        return True
    except (InvalidSignature, ValueError, IndexError, TypeError):
        return False


def estimate_fee_sats(size_bytes: int, rate_per_k: int = FALLBACK_FEE_RATE_PER_K) -> int:
    if (
        not isinstance(size_bytes, int)
        or isinstance(size_bytes, bool)
        or not isinstance(rate_per_k, int)
        or isinstance(rate_per_k, bool)
    ):
        raise MazaValidationError("fee size and rate must be integers")
    if size_bytes < 0 or size_bytes > MAX_STANDARD_TX_SIZE:
        raise MazaValidationError("transaction size outside standard range")
    if rate_per_k < MIN_FEE_RATE_PER_K:
        raise MazaValidationError("fee rate is below the network minimum")
    return (size_bytes * rate_per_k + 999) // 1000


def estimate_transaction_size(input_count: int, output_count: int) -> int:
    if input_count < 0 or output_count < 0:
        raise MazaValidationError("negative count")
    return 10 + 148 * input_count + 34 * output_count
