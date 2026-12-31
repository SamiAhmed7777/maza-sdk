"""Run python3 php/tests/order-race.py LEGACY_ROOT HPOS_ROOT with PHP on PATH.
Use fresh disposable WordPress stores with WooCommerce active, gateway inactive,
USD, loopback home, local environment, cron/mail/external HTTP disabled and
MAZAPAY_DISPOSABLE_STORE=true in wp-config. Enable HPOS datastore caching on HPOS.
"""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


def worker(action, *args):
    return json.loads(subprocess.check_output(
        ['php', str(Path(__file__).with_suffix('.php')), action, case, nonce, *args],
        env=env, timeout=25))


class Mock(BaseHTTPRequestHandler):
    # Adapt TRI #37's two-worker pause to the actual invoice HTTP boundary.
    def do_POST(self):
        assert self.path == '/merchant/invoices'
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        assert data['usd_amount'] == '12.34' and data['chain_mode'] == 'mock'
        oid = data['memo'].split('#')[-1]
        if case not in ('retry', 'save-hook'):
            edits.append(worker('edit', oid))
        requests.append(data)
        self.reply(False)

    def do_GET(self):
        assert self.path == '/merchant/invoices/' + link
        reads.append(True)
        self.reply(True)

    def reply(self, paid):
        receipt = dict(requests[-1], link_id=link, paid=paid, confirmations=6 if paid else 0,
                       confirmations_required=6 if len(requests) == 1 else 1,
                       status='paid' if paid else 'active', order_status='paid' if paid else 'awaiting',
                       order_id='mock', txid='a' * 64)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(receipt).encode())

    def log_message(self, *args):
        pass


if not __debug__ or len(sys.argv) != 3:
    sys.exit(__doc__)
link = 'm' * 22
failures = 0
with HTTPServer(('127.0.0.1', 0), Mock) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = 'http://127.0.0.1:' + str(server.server_port)
    for hpos, root in enumerate(sys.argv[1:]):
        env = dict(os.environ, MAZA_TEST_WP=root, MAZAPAY_URL=url, MAZAPAY_MODE='mock',
                   MAZAPAY_MERCHANT_TOKEN='fixture', NO_PROXY='*', no_proxy='*')
        for case in ('cancel', 'total', 'method', 'key', 'invoice', 'review', 'save-hook', 'retry'):
            nonce = secrets.token_hex(16)
            requests, edits, reads = [], [], []
            oid, result, actual, cache, wc, wp = worker('start')
            assert actual == bool(hpos) and cache == actual
            state = worker('inspect', str(oid))
            if case == 'retry':
                ok = (len(requests) == 2 and requests[0] == requests[1] and len(reads) == 1
                      and result == {'result': 'success', 'redirect': url + '/pay/' + link}
                      and state[0] == 'on-hold' and state[3]['minimum'] == 6
                      and state[4:] == ['yes', True, False])
            elif case == 'save-hook':
                ok = (len(requests) == 1 and result == {'result': 'failure'}
                      and state[0] == 'cancelled' and not state[5] and not state[6])
            else:
                assert len(requests) == len(edits) == 1 and not reads
                ok = result == {'result': 'failure'} and state == edits[0]
            print(wp, wc, 'HPOS' if hpos else 'legacy', case, 'PASS' if ok else 'FAIL',
                  result['result'], state[:3], 'invoice=', bool(state[3]), 'scheduled=', state[5], flush=True)
            failures += int(not ok)
    server.shutdown()
sys.exit(bool(failures))
