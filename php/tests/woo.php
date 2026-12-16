<?php
if (!preg_match('~^https?://127\.0\.0\.1:[0-9]+$~D', getenv('MAZAPAY_URL'))) {
    throw new Exception('Only use disposable mock servers');
}
require getenv('WP_TEST_ROOT') . '/wp-load.php';
add_filter('pre_wp_mail', '__return_true');
function verify($v) { if (!$v) throw new Exception('Failed WooCommerce assertion'); }
verify(wp_get_environment_type() === 'local');
if ($argc === 1) {
    update_option('woocommerce_mazapay_settings', ['enabled'=>'yes']);
    $gateway = WC()->payment_gateways()->payment_gateways()['mazapay'];
    $gateway->enabled = 'yes';
    $order = wc_create_order();
    $order->set_currency('USD');
    $order->set_total('250.00');
    $order->set_payment_method($gateway);
    $id = $order->save();
    $result = $gateway->process_payment($id);
    verify($result['result'] === 'success');
    verify($result === $gateway->process_payment($id));
    $link = wc_get_order($id)->get_meta('_mazapay_invoice')['id'];
    verify($result['redirect'] === getenv('MAZAPAY_URL') . '/pay/' . $link);
    verify(wp_next_scheduled('mazapay_check', [$id]));
    echo "$link $id\n";
} else {
    $id = (int)$argv[2];
    wp_clear_scheduled_hook('mazapay_check', [$id]);
    do_action('mazapay_check', $id);
    $order = wc_get_order($id);
    if ($argv[3] === 'complete') {
        verify($order->is_paid() && $order->get_transaction_id() === str_repeat('b', 64));
        do_action('mazapay_check', $id);
        verify(!wp_next_scheduled('mazapay_check', [$id]));
        echo "complete\n";
        exit;
    }
    verify($order->has_status('on-hold') && !$order->is_paid());
    verify((bool)$order->get_meta('_mazapay_review') === ($argv[3] !== 'pending'));
    verify((bool)wp_next_scheduled('mazapay_check', [$id]) === ($argv[3] === 'pending'));
    echo $argv[3] . "\n";
}
