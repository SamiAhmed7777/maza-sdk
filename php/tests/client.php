<?php
use MazaPay\Merchant\Client;
require __DIR__ . '/../maza-pay/Client.php';
function check($v) { if (!$v) throw new Exception('Failed assertion'); }
$c = new Client(getenv('MAZAPAY_URL'), getenv('MAZAPAY_MERCHANT_TOKEN'));
if ($argc === 1) {
    foreach (['0','-1','1e3','0.123',1.5,'1.00 ' ] as $bad) {
        try { Client::usd($bad); throw new Exception('Accepted invalid amount'); }
        catch (InvalidArgumentException $e) {}
    }
    $paid = ['chain_mode'=>'rpc','status'=>'paid','paid'=>true,'txid'=>str_repeat('a',64),
        'order_id'=>'synthetic','order_status'=>'settled','confirmations'=>6,'confirmations_required'=>6];
    check(Client::confirmed($paid));
    foreach (['chain_mode'=>'mock','paid'=>false,'order_status'=>'late_paid','confirmations'=>5,
              'txid'=>'bad','confirmations_required'=>0] as $k=>$v) {
        check(!Client::confirmed([$k=>$v]+$paid));
    }
    $r = $c->create('250','Plumbing services','test-1');
    check($r === $c->create('250.00','Plumbing services','test-1'));
    try { $c->create('251','Plumbing services','test-1'); throw new Exception('Conflict missed'); }
    catch (RuntimeException $e) { check($e->getCode() === 409); }
    echo $r['link_id'] . " client\n";
} else {
    $r = $c->get($argv[1]);
    check($r['usd_amount'] === '250.00' && $r['paid'] === ($argv[3] === 'confirmed'));
    check(!Client::confirmed($r));
    echo $argv[3] . "\n";
}
