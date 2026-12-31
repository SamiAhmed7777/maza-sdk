"""Run like order-race.py on the same two disposable installations."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from queue import Queue


def command(action, *args):
    return ['php', str(Path(__file__).with_name('order-race.php')), action, 'lease', nonce, *args]


def worker(action, oid):
    assert subprocess.check_output(command(action, oid), env=env, timeout=20) == b'ok'


class Mock(BaseHTTPRequestHandler):
    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        assert self.path == '/merchant/invoices' and data['chain_mode'] == 'mock'
        posts.put(data)
        if not resume.wait(10):
            return
        if drop.is_set():
            return
        self.reply(data)

    def do_GET(self):
        assert self.path == '/merchant/invoices/' + link
        reads.put(self.path)
        self.reply(original)

    def reply(self, data):
        receipt = dict(data, link_id=link, paid=False, confirmations=0,
                       confirmations_required=6, status='active', order_status='awaiting')
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(receipt).encode())

    def log_message(self, *args):
        pass


if not __debug__ or len(sys.argv) != 3:
    sys.exit(__doc__)
link = 'l' * 22
with HTTPServer(('127.0.0.1', 0), Mock) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for storage, root in zip(('legacy', 'HPOS'), sys.argv[1:]):
        env = dict(os.environ, MAZA_TEST_WP=root, MAZAPAY_MODE='mock', NO_PROXY='*', no_proxy='*',
                   MAZAPAY_URL=f'http://127.0.0.1:{server.server_port}', MAZAPAY_MERCHANT_TOKEN='fixture')
        for crash in (True, False):
            posts, reads = Queue(), Queue()
            resume, drop = threading.Event(), threading.Event()
            nonce = secrets.token_hex(16)
            proc = subprocess.Popen(command('start'), env=env, stdout=subprocess.PIPE)
            try:
                original = posts.get(timeout=20)
                oid = original['memo'].split('#')[-1]
                if crash:
                    proc.kill()
                    assert proc.wait(timeout=5) < 0
                    drop.set()
                    resume.set()
                    worker('contend', oid)
                    assert posts.empty() and reads.empty()
                    drop.clear()
                    worker('recover', oid)
                    assert posts.get_nowait() == original
                    worker('legacy', oid)
                    assert reads.qsize() == 1
                    print('PASS', storage, 'crash, contention, cron retry, idempotent recovery and legacy lock', flush=True)
                else:
                    worker('replace', oid)
                    resume.set()
                    result = json.loads(proc.communicate(timeout=20)[0])
                    assert proc.returncode == 0 and result[1] == {'result': 'failure'}
                    worker('verify', oid)
                    print('PASS', storage, 'late worker cannot save, redirect or release successor', flush=True)
                assert posts.empty()
            finally:
                resume.set()
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    server.shutdown()
