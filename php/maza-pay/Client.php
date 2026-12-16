<?php
declare(strict_types=1);
namespace MazaPay\Merchant;

use InvalidArgumentException;
use RuntimeException;

final class Client {
    public function __construct(
        public readonly string $origin,
        private readonly string $token,
        public readonly string $mode = 'mock'
    ) {
        $https = preg_match('~^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?$~D', $origin);
        $local = $mode === 'mock' && preg_match('~^http://127\.0\.0\.1(:[0-9]{1,5})?$~D', $origin);
        if ((!$https && !$local) || !filter_var($origin, FILTER_VALIDATE_URL)
            || !in_array($mode, ['mock','rpc'], true) || !preg_match('/^[!-~]+$/D', $token)
            || !function_exists('curl_init')) {
            throw new InvalidArgumentException('Check MazaPay configuration and PHP cURL.');
        }
    }

    public function __debugInfo(): array {
        return ['origin' => $this->origin, 'mode' => $this->mode];
    }

    public static function usd(mixed $amount): string {
        if (!is_string($amount) || !preg_match('/^(0|[1-9][0-9]{0,11})(?:\.([0-9]{1,2}))?$/D', $amount, $m)
            || !preg_match('/[1-9]/', $amount)) {
            throw new InvalidArgumentException('Expected a positive USD decimal string.');
        }
        return $m[1] . '.' . str_pad($m[2] ?? '', 2, '0');
    }

    public function create(mixed $amount, string $memo, string $key): array {
        if (!preg_match('/^[A-Za-z0-9_.:-]{1,100}$/D', $key) || !preg_match('/^.{0,200}$/uD', $memo)) {
            throw new InvalidArgumentException('Invalid memo or invoice key.');
        }
        $usd = self::usd($amount);
        $invoice = $this->request('', ['usd_amount' => $usd, 'memo' => $memo,
            'idempotency_key' => $key, 'chain_mode' => $this->mode]);
        if ($invoice['usd_amount'] !== $usd || ($invoice['memo'] ?? null) !== $memo) {
            throw new RuntimeException('Invoice terms changed.');
        }
        return $invoice;
    }

    public function get(string $id): array {
        self::validateId($id);
        return $this->request($id);
    }

    private static function validateId(mixed $id): void {
        if (!is_string($id) || !preg_match('/^[a-zA-Z0-9_-]{22}$/D', $id)) {
            throw new InvalidArgumentException('Invalid invoice ID.');
        }
    }

    private function request(string $id, ?array $body = null): array {
        $ch = curl_init($this->origin . '/merchant/invoices' . ($id === '' ? '' : '/' . $id));
        curl_setopt_array($ch, [
            CURLOPT_HTTPHEADER => ['Authorization: Bearer ' . $this->token, 'Content-Type: application/json'],
            CURLOPT_TIMEOUT => 12, CURLOPT_CONNECTTIMEOUT => 4, CURLOPT_FOLLOWLOCATION => false,
            CURLOPT_RETURNTRANSFER => true, CURLOPT_SSL_VERIFYPEER => true, CURLOPT_SSL_VERIFYHOST => 2,
        ]);
        if ($body !== null) {
            curl_setopt($ch, CURLOPT_POSTFIELDS, json_encode($body, JSON_THROW_ON_ERROR));
        }
        $raw = curl_exec($ch);
        $code = curl_getinfo($ch, CURLINFO_HTTP_CODE);
        if (!is_string($raw) || !in_array($code, [200,201], true)) {
            throw new RuntimeException('MazaPay request failed.', $code);
        }
        $r = json_decode($raw, true, 16, JSON_THROW_ON_ERROR);
        self::validateId($r['link_id'] ?? null);
        if (($id !== '' && $id !== $r['link_id']) || ($r['chain_mode'] ?? null) !== $this->mode
            || self::usd($r['usd_amount'] ?? null) !== $r['usd_amount']
            || !is_bool($r['paid'] ?? null) || !is_int($r['confirmations'] ?? null) || $r['confirmations'] < 0
            || !is_int($r['confirmations_required'] ?? null) || $r['confirmations_required'] < 1
            || !in_array($r['status'] ?? '', ['active','expired','deactivated','paid'], true)
            || ($r['paid'] && !self::confirmed($r, $this->mode))) {
            throw new RuntimeException('Inconsistent invoice receipt.');
        }
        $r['pay_url'] = $this->origin . '/pay/' . $r['link_id'];
        return $r;
    }

    public static function confirmed(array $r, string $mode = 'rpc'): bool {
        return ($r['chain_mode'] ?? null) === $mode && ($r['paid'] ?? null) === true
            && ($r['status'] ?? null) === 'paid'
            && in_array($r['order_status'] ?? null, ['paid','settled'], true)
            && is_string($r['order_id'] ?? null) && $r['order_id'] !== ''
            && is_int($r['confirmations_required'] ?? null) && $r['confirmations_required'] >= 1
            && is_int($r['confirmations'] ?? null) && $r['confirmations'] >= $r['confirmations_required']
            && is_string($r['txid'] ?? null) && $r['txid'] !== ''
            && ($mode === 'mock' || ($mode === 'rpc' && preg_match('/^[a-f0-9]{64}$/iD', $r['txid'])));
    }
}
