"""Run against a disposable loopback MazaPay instance only."""
import os
import subprocess
from pathlib import Path
import test_paylinks as fixture
from mazapay import config

case = fixture.TestPaymentLinks
case.setUpClass()
try:
    buyer = case()
    buyer.setUp()
    config.MERCHANT_TOKEN = "invoice-only"
    env = dict(os.environ, MAZAPAY_URL=f"http://127.0.0.1:{case.port}",
               MAZAPAY_MODE="mock", MAZAPAY_MERCHANT_TOKEN=config.MERCHANT_TOKEN)
    def run(script, *args):
        result = subprocess.check_output([os.getenv('PHP_BIN', 'php'),
            str(Path(__file__).with_name(script + '.php')), *args], env=env, text=True)
        return result.strip().splitlines()[-1]

    for script in (['client', 'woo'] if env.get('WP_TEST_ROOT') else ['client']):
        link, ref = run(script).split()
        _, order = buyer._req('POST', '/pay/' + link + '/checkout', {}, None)
        _, duplicate = buyer._req('POST', '/pay/' + link + '/checkout', {}, None)
        assert duplicate['id'] == order['id']
        assert run(script, link, ref, 'pending') == 'pending'
        buyer._req('POST', '/orders/' + order['id'] + '/simulate_payment', {})
        buyer._req('POST', '/watch', {})
        assert run(script, link, ref, 'confirmed') == 'confirmed'
        print(script, 'passed')
finally:
    case.tearDownClass()
