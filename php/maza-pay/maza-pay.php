<?php
/**
 * Plugin Name: MazaPay for WooCommerce
 * Description: Hosted USD invoices payable in MAZA.
 * Version: 0.1.0
 * Requires PHP: 8.1
 * Requires Plugins: woocommerce
 * License: MIT
 */
namespace MazaPay\Merchant;
defined('ABSPATH') || exit;
require_once __DIR__ . "/Client.php";
add_action('before_woocommerce_init', static function () {
    $features = \Automattic\WooCommerce\Utilities\FeaturesUtil::class;
    if (class_exists($features)) {
        $features::declare_compatibility('custom_order_tables', __FILE__, true);
        $features::declare_compatibility('cart_checkout_blocks', __FILE__, true);
    }
});

add_filter('woocommerce_payment_gateways', static function ($gateways) {
    require_once __DIR__ . '/Gateway.php';
    $gateways[] = Gateway::class;
    return $gateways;
});

add_action('woocommerce_blocks_loaded', static function () {
    require_once __DIR__ . '/Blocks.php';
    add_action('woocommerce_blocks_payment_method_type_registration', static function ($registry) {
        $registry->register(new Blocks());
    });
});

add_action('mazapay_check', static function ($id) {
    if (class_exists('WC_Payment_Gateway')) {
        require_once __DIR__ . '/Gateway.php';
        Gateway::check((int)$id);
    }
});
