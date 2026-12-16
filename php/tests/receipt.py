"""Exercise WooCommerce completion over local TLS without a node or a wallet."""
import json
import os
import ssl
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

class Receipt(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        assert self.path == '/merchant/invoices' and body['chain_mode'] == 'rpc'
        self.server.receipt = dict(body, link_id='a'*22, status='active', order_status=None,
            order_id=None, confirmations_required=6, confirmations=0, paid=False, txid=None,
            pay_url='https://ignored.invalid/')
        self.reply()

    def do_GET(self):
        assert self.path == '/merchant/invoices/' + 'a'*22
        self.reply()

    def reply(self):
        assert self.headers['Authorization'] == 'Bearer synthetic-only'
        data = json.dumps(self.server.receipt).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

with tempfile.TemporaryDirectory() as tmp, HTTPServer(('127.0.0.1', 0), Receipt) as server:
    cert, key = tmp + '/cert', tmp + '/key'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                    '-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1',
                    '-keyout',key,'-out',cert], check=True, stderr=subprocess.DEVNULL)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = dict(os.environ, MAZAPAY_URL=f'https://127.0.0.1:{server.server_port}',
               MAZAPAY_MERCHANT_TOKEN='synthetic-only', MAZAPAY_MODE='rpc')
    def woo(*args):
        return subprocess.check_output([os.getenv('PHP_BIN','php'), '-d', 'curl.cainfo='+cert,
            str(Path(__file__).with_name('woo.php')), *args], env=env, text=True).strip().splitlines()[-1]
    for scenario in ('complete', 'changed'):
        link, ref = woo().split()
        server.receipt.update(order_status='awaiting', confirmations=5, order_id='example')
        assert woo(link, ref, 'pending') == 'pending'
        server.receipt.update(paid=True, status='paid', order_status='paid', confirmations=6, txid='b'*64)
        if scenario == 'changed':
            server.receipt.update(usd_amount='249.99')
        assert woo(link, ref, scenario) == scenario
    server.shutdown()
    print('Synthetic completion and amount mismatch passed')
