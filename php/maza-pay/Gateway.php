<?php
namespace MazaPay\Merchant;

defined('ABSPATH') || exit;

final class Gateway extends \WC_Payment_Gateway {
    public function __construct() {
        $this->id = 'mazapay';
        $this->method_title = $this->title = 'MazaCoin (MAZA)';
        $this->method_description = 'MazaPay hosted checkout for USD orders. Configure the server environment first.';
        $this->description = 'Pay on the hosted MazaPay page. Wait for blockchain confirmation.';
        $this->form_fields = ['enabled' => ['title' => 'Enable MazaPay', 'type' => 'checkbox', 'default' => 'no']];
        $this->init_settings();
        $this->enabled = $this->get_option('enabled', 'no');
        add_action('woocommerce_update_options_payment_gateways_mazapay', [$this, 'process_admin_options']);
    }

    private static function client(): Client {
        $mode = getenv('MAZAPAY_MODE') ?: 'mock';
        if ($mode === 'mock' && wp_get_environment_type() === 'production') {
            throw new \RuntimeException('Mock checkout disabled in production.');
        }
        return new Client((string)getenv('MAZAPAY_URL'), (string)getenv('MAZAPAY_MERCHANT_TOKEN'), $mode);
    }

    public function is_available() {
        try {
            self::client();
            return get_woocommerce_currency() === 'USD' && parent::is_available();
        } catch (\Throwable $e) {
            return false;
        }
    }

    private static function terms($order, Client $client): array {
        if ($order->get_currency() !== 'USD' || $order->get_payment_method() !== 'mazapay'
            || !$order->get_order_key()) {
            throw new \RuntimeException('Order unavailable.');
        }
        $key = hash('sha256', home_url() . '|' . $order->get_id() . '|' . $order->get_order_key());
        $usd = Client::usd((string)$order->get_total('edit'));
        $binding = hash('sha256', implode('|', [$client->origin, $client->mode, $key, $usd]));
        return [$key, $usd, $binding];
    }

    private static function fresh_order($order): \WC_Order {
        $id = $order->get_id();
        // Bypass the factory cache and evict only this order's legacy and HPOS data.
        wp_cache_delete($id, 'posts');
        wp_cache_delete($id, 'post_meta');
        $store = $order->get_data_store();
        if (method_exists($store, 'has_callable') && $store->has_callable('clear_cached_data')) {
            $store->clear_cached_data([$id]);
        }
        $fresh = new \WC_Order($id);
        $fresh->read_meta_data(true);
        return $fresh;
    }

    private function checkout_order($order, string $binding, $invoice, array $statuses): \WC_Order {
        $fresh = self::fresh_order($order);
        if (!$this->is_available() || !$fresh->has_status($statuses)
            || $fresh->get_meta('_mazapay_review')
            || $fresh->get_meta('_mazapay_invoice') !== $invoice
            || self::terms($fresh, self::client())[2] !== $binding) {
            throw new \RuntimeException('Order changed during checkout.');
        }
        return $fresh;
    }

    private static function schedule(int $id): void {
        if (!wp_next_scheduled('mazapay_check', [$id])
            && !wp_schedule_single_event(time() + 60, 'mazapay_check', [$id])) {
            throw new \RuntimeException('Could not schedule verification.');
        }
    }

    public function process_payment($order_id) {
        $id = (int)$order_id;
        $lock = "mazapay_busy_$id";
        if (!add_option($lock, time(), '', false)) {
            return ['result' => 'failure'];
        }
        try {
            $order = wc_get_order($id);
            $eligible = ['pending', 'on-hold', 'failed'];
            if (!$this->is_available() || !$order || !$order->has_status($eligible)
                || $order->get_meta('_mazapay_review')) {
                throw new \RuntimeException();
            }
            $client = self::client();
            [$key, $usd, $binding] = self::terms($order, $client);
            $previous = $order->get_meta('_mazapay_invoice');
            if ($previous && $previous['binding'] !== $binding) {
                throw new \RuntimeException();
            }
            $r = $client->create($usd, "WooCommerce order #$id", $key);
            if (($previous && $previous['id'] !== $r['link_id']) || $r['status'] !== 'active'
                || !in_array($r['order_status'] ?? null, [null, 'awaiting'], true)) {
                throw new \RuntimeException();
            }
            // Another writer can edit the order while create() waits. Never reprice its response.
            $order = $this->checkout_order($order, $binding, $previous, $eligible);
            $invoice = $previous ?: [
                'id' => $r['link_id'], 'binding' => $binding, 'until' => time() + 2 * DAY_IN_SECONDS,
                'minimum' => $r['confirmations_required'],
            ];
            $order->update_meta_data('_mazapay_invoice', $invoice);
            $order->set_status('on-hold');
            if (!$order->save()) {
                throw new \RuntimeException('Order save failed.');
            }
            // Save hooks may also change the order before the customer receives a URL.
            $this->checkout_order($order, $binding, $invoice, ['on-hold']);
            self::schedule($id);
            return ['result' => 'success', 'redirect' => $r['pay_url']];
        } catch (\Throwable $e) {
            wc_add_notice('MazaPay checkout unavailable. Contact the store before paying.', 'error');
            return ['result' => 'failure'];
        } finally {
            delete_option($lock);
        }
    }

    public static function check(int $id): void {
        $lock = "mazapay_busy_$id";
        if (!add_option($lock, time(), '', false)) {
            self::schedule($id);
            return;
        }
        try {
            $order = wc_get_order($id);
            if (!$order || !$order->has_status('on-hold') || $order->get_payment_method() !== 'mazapay'
                || !($saved = $order->get_meta('_mazapay_invoice')) || $order->get_meta('_mazapay_review')) {
                return;
            }
            if (time() < $saved['until']) {
                try {
                    $client = self::client();
                    [, $usd, $binding] = self::terms($order, $client);
                    $r = $client->get($saved['id']);
                    // Reload failures must not let verification use the pre-request snapshot.
                    $order = self::fresh_order($order);
                } catch (\Throwable $e) {
                    self::schedule($id);
                    return;
                }
                if (!$order->has_status('on-hold') || $order->get_payment_method() !== 'mazapay'
                    || $order->get_meta('_mazapay_review')) {
                    return;
                }
                if ($saved === $order->get_meta('_mazapay_invoice') && $saved['binding'] === $binding
                    && self::terms($order, $client)[2] === $binding && $r['usd_amount'] === $usd
                    && ($r['memo'] ?? null) === "WooCommerce order #$id") {
                    if (Client::confirmed($r) && $r['confirmations'] >= $saved['minimum']) {
                        if (!$order->payment_complete($r['txid'])) {
                            self::schedule($id);
                        }
                        return;
                    }
                    if ($r['status'] === 'active' && in_array($r['order_status'] ?? null, [null,'awaiting'], true)) {
                        self::schedule($id);
                        return;
                    }
                }
            }
            $order->update_meta_data('_mazapay_review', 'yes');
            $order->save();
            $order->add_order_note('MazaPay requires manual review. Check for simulation, expiry or changed terms before fulfillment.');
        } finally {
            delete_option($lock);
        }
    }
}
