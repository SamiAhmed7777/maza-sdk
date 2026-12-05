from dataclasses import dataclass

from .errors import MazaValidationError


@dataclass(frozen=True)
class Network:
    id: str
    pubkey_version: int
    script_version: int
    wif_version: int
    bech32_hrp: str
    coin_type: int


MAINNET = Network("main", 50, 9, 224, "maza", 13)
TESTNET = Network("test", 88, 188, 239, "tmaza", 13)


def network_by_id(network_id: str) -> Network:
    if network_id == MAINNET.id:
        return MAINNET
    if network_id == TESTNET.id:
        return TESTNET
    raise MazaValidationError(f"unknown MAZA network: {network_id}")
