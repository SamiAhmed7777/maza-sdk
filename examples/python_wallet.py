"""Run with the Python package installed: python examples/python_wallet.py.

Sends only when MAZA_SEND_TO and MAZA_SEND_AMOUNT are set.
"""
import os

from maza_sdk import MazaIndexer, Wallet, WalletAccount

wallet, mnemonic = Wallet.create()
print("first address", wallet.get_address(0, 0))
if os.environ.get("MAZA_SHOW_MNEMONIC") == "1":
    print("Back up this mnemonic offline before funding the wallet:")
    print(mnemonic)

indexer = MazaIndexer(
    base_url=os.environ.get("MAZA_INDEXER_URL", "http://127.0.0.1:18711"),
)
account = WalletAccount(wallet=wallet, indexer=indexer)
print("balance (sats)", account.get_balance_sats())

to = os.environ.get("MAZA_SEND_TO")
amount_maza = os.environ.get("MAZA_SEND_AMOUNT")
if to and amount_maza:
    signed = account.create_transaction(to_address=to, amount_maza=amount_maza)
    print("signed", {"txid": signed.txid, "fee_sats": signed.fee_sats})
    print("broadcast", indexer.broadcast(signed.raw_hex)["txid"])
