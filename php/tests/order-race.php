<?php
// CLI worker for order-race.py. Only use disposable, local stores with mail disabled.
use Automattic\WooCommerce\Utilities\OrderUtil;
use MazaPay\Merchant\Gateway;

if (PHP_SAPI !== 'cli' || !getenv('MAZA_TEST_WP')) exit(2);
require getenv('MAZA_TEST_WP') . '/wp-load.php';
if (!defined('MAZAPAY_DISPOSABLE_STORE') || MAZAPAY_DISPOSABLE_STORE !== true
    || wp_get_environment_type() !== 'local' || !DISABLE_WP_CRON || !WP_HTTP_BLOCK_EXTERNAL
    || parse_url(home_url(), PHP_URL_HOST) !== '127.0.0.1' || getenv('MAZAPAY_MODE') !== 'mock'
    || !preg_match('~^http://127\.0\.0\.1:[0-9]+$~D', getenv('MAZAPAY_URL'))) exit(3);
add_filter('pre_wp_mail', '__return_true');
require_once __DIR__ . '/../maza-pay/Client.php';
require_once __DIR__ . '/../maza-pay/Gateway.php';
[, $action, $case, $nonce] = $argv;
if ($action === 'start') {
    $o = wc_create_order();
    $o->set_currency('USD');
    $o->set_payment_method('mazapay');
    $o->set_total('12.34');
    $o->set_status('pending');
    $o->update_meta_data('_race_test', $nonce);
    $id = $o->save();
    if ($case === 'save-hook') {
        add_action('woocommerce_order_status_on-hold', static function ($changed) use ($id) {
            if ((int)$changed === $id) {
                (new WC_Order($id))->update_status('cancelled');
            }
        });
    }
    $gateway = new Gateway();
    $gateway->enabled = 'yes';
    $result = $gateway->process_payment($id);
    if ($case === 'retry') {
        $first = (new WC_Order($id))->get_meta('_mazapay_invoice');
        if ($result['result'] !== 'success' || !$first) exit(4);
        $result = $gateway->process_payment($id);
        if ($first !== (new WC_Order($id))->get_meta('_mazapay_invoice')) exit(5);
        Gateway::check($id);
    }
    echo json_encode([$id, $result, OrderUtil::custom_orders_table_usage_is_enabled(),
        OrderUtil::custom_orders_table_datastore_cache_enabled(), WC_VERSION, get_bloginfo('version')]);
    exit;
}
$o = wc_get_order((int)$argv[4]);
if (!$o || $o->get_meta('_race_test') !== $nonce) exit(6);
if ($case === 'lease') {
    $id = $o->get_id();
    $name = "mazapay_busy_$id";
    $value = get_option($name, '');
    $gateway = new Gateway();
    $gateway->enabled = 'yes';
    switch ($action) {
        case 'contend':
            $result = $gateway->process_payment($id);
            Gateway::check($id);
            if (!$value || $result !== ['result' => 'failure'] || get_option($name) !== $value
                || !wp_next_scheduled('mazapay_check', [$id])) exit(8);
            break;
        case 'recover':
            // Age only the synthetic row instead of sleeping for five minutes.
            if (!preg_match('/^[0-9]+:[a-f0-9]{32}$/D', $value)) exit(9);
            update_option($name, (time() - 600) . ':' . explode(':', $value)[1], false);
            if ($gateway->process_payment($id)['result'] !== 'success' || get_option($name)) exit(10);
            break;
        case 'legacy':
            if ($value || !add_option($name, time(), '', false)) exit(11);
            if ($gateway->process_payment($id) !== ['result' => 'failure']) exit(12);
            update_option($name, time() - 600, false);
            Gateway::check($id);
            if (get_option($name)) exit(13);
            break;
        case 'replace':
            if (!$value || !update_option($name, time() . ':' . str_repeat('f', 32), false)) exit(14);
            break;
        case 'verify':
            if (!str_ends_with($value, ':' . str_repeat('f', 32)) || !$o->has_status('pending')
                || $o->get_meta('_mazapay_invoice') || wp_next_scheduled('mazapay_check', [$id])) exit(15);
            break;
        default:
            exit(16);
    }
    echo 'ok';
    exit;
}
if ($action === 'edit') {
    match ($case) {
        'cancel' => $o->set_status('cancelled'),
        'total' => $o->set_total('23.45'),
        'method' => $o->set_payment_method('cod'),
        'key' => $o->set_order_key(wc_generate_order_key()),
        'invoice' => $o->update_meta_data('_mazapay_invoice', ['id' => 'other']),
        'review' => $o->update_meta_data('_mazapay_review', 'yes'),
    };
    if (!$o->save()) exit(7);
}
echo json_encode([$o->get_status(), (string)$o->get_total('edit'), $o->get_payment_method(),
    $o->get_meta('_mazapay_invoice'), $o->get_meta('_mazapay_review'),
    (bool)wp_next_scheduled('mazapay_check', [$o->get_id()]), $o->is_paid()]);
