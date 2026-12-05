import { sha256 } from "@noble/hashes/sha2.js";
import { MazaValidationError, MazaWebhookVerificationError } from "./errors.js";
import { HttpClient, type HttpClientOptions } from "./http.js";
import { normalizeUsd, formatSatsToMaza, parseMazaToSats } from "./money.js";
import { encodePathSegment } from "./paths.js";

export interface MazaPayOptions extends HttpClientOptions {}

export type PaymentStatus =
  | "awaiting"
  | "paid"
  | "expired"
  | "late_paid"
  | "refunding"
  | "refunded"
  | "pending_send"
  | "sent"
  | "send_uncertain"
  | "send_failed"
  | (string & {});

export interface Payment {
  id: string;
  usdAmount: string;
  mazaAmount: string;
  rate: string;
  rateSource: string;
  address: string;
  status: PaymentStatus;
  reference: string;
  vendorId: string;
  txid: string | null;
  confirmations: number | null;
  createdAt: string | null;
  expiresAt: string | null;
  chainMode: string | null;
  raw: Record<string, unknown>;
}

export interface PaymentLink {
  linkId: string;
  payUrl: string;
  usdAmount: string;
  memo: string;
  status: string;
  orderId: string | null;
  createdAt: string | null;
  expiresAt: string | null;
  raw: Record<string, unknown>;
}

export interface CreatedPaymentLink {
  link: PaymentLink;
  created: boolean;
}

export interface CreatePaymentInput {
  usdAmount: string;
  reference?: string;
  vendorId?: string;
  /** Process-local dedupe only. MazaPay /orders has no server idempotency key. */
  idempotencyKey?: string;
}

export interface CreatePaymentLinkInput {
  usdAmount: string;
  memo?: string;
  idempotencyKey?: string;
}

export interface ListPaymentsOptions {
  kind?: "in" | "out";
  status?: string;
  limit?: number;
}

export interface MazaWebhookEvent {
  service: "mazapay";
  event: "deposit_detected" | "deposit_confirmed" | string;
  kind: string | null;
  orderId: string;
  status: string;
  address: string;
  usdAmount: string;
  mazaAmount: string;
  received: number | null;
  confirmationsRequired: number | null;
  txid: string | null;
  timestamp: number | null;
  raw: Record<string, unknown>;
}

function asRecord(value: unknown): Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new MazaValidationError("expected a JSON object");
  }
  return value as Record<string, unknown>;
}

function text(value: unknown): string {
  return value === undefined || value === null ? "" : String(value);
}

function usdText(value: unknown): string {
  if (value === undefined || value === null || value === "") return "";
  try {
    return normalizeUsd(String(value));
  } catch {
    return String(value);
  }
}

function mazaText(value: unknown): string {
  if (value === undefined || value === null || value === "") return "";
  try {
    return formatSatsToMaza(parseMazaToSats(String(value)));
  } catch {
    return String(value);
  }
}

function nullableText(value: unknown): string | null {
  return value === undefined || value === null ? null : String(value);
}

function nullableNumber(value: unknown): number | null {
  return value === undefined || value === null ? null : Number(value);
}

function timestampText(value: unknown): string | null {
  if (value === undefined || value === null || value === "") return null;
  if (typeof value === "number") return new Date(value * 1000).toISOString();
  if (typeof value === "string" && /^\d+(?:\.\d+)?$/.test(value)) {
    return new Date(Number(value) * 1000).toISOString();
  }
  return String(value);
}

export function mapPayment(raw: Record<string, unknown>): Payment {
  return {
    id: text(raw.id),
    usdAmount: usdText(raw.usd_amount),
    mazaAmount: mazaText(raw.maza_amount),
    rate: text(raw.rate),
    rateSource: text(raw.rate_source),
    address: text(raw.address),
    status: text(raw.status),
    reference: text(raw.ref),
    vendorId: text(raw.vendor_id),
    txid: nullableText(raw.txid),
    confirmations: nullableNumber(raw.confirmations),
    createdAt: timestampText(raw.created_at ?? raw.created_ts),
    expiresAt: timestampText(raw.expires_at ?? raw.expires_ts),
    chainMode: nullableText(raw.chain_mode),
    raw,
  };
}

export function mapPaymentLink(raw: Record<string, unknown>): PaymentLink {
  return {
    linkId: text(raw.link_id),
    payUrl: text(raw.pay_url),
    usdAmount: usdText(raw.usd_amount),
    memo: text(raw.memo),
    status: text(raw.status),
    orderId: nullableText(raw.order_id),
    createdAt: nullableText(raw.created_at),
    expiresAt: nullableText(raw.expires_at),
    raw,
  };
}

class PaymentsApi {
  private readonly idempotencyCache = new Map<
    string,
    { fingerprint: string; promise: Promise<Payment> }
  >();

  constructor(private readonly http: HttpClient) {}

  async create(input: CreatePaymentInput): Promise<Payment> {
    const body: Record<string, unknown> = { usd_amount: normalizeUsd(input.usdAmount) };
    if (input.reference !== undefined) body.ref = input.reference;
    if (input.vendorId !== undefined) body.vendor_id = input.vendorId;
    const fingerprint = JSON.stringify(body);
    if (input.idempotencyKey) {
      const cached = this.idempotencyCache.get(input.idempotencyKey);
      if (cached) {
        if (cached.fingerprint !== fingerprint) {
          throw new MazaValidationError(
            "idempotency key was already used for a different payment",
          );
        }
        return cached.promise;
      }
    }
    const request = this.http.request<Record<string, unknown>>("/orders", {
      method: "POST",
      body,
    }).then(mapPayment);
    if (input.idempotencyKey) {
      this.idempotencyCache.set(input.idempotencyKey, { fingerprint, promise: request });
    }
    return request;
  }

  async get(id: string): Promise<Payment> {
    if (!id) throw new MazaValidationError("payment id is required");
    const raw = await this.http.request<Record<string, unknown>>(
      `/orders/${encodePathSegment(id)}`,
    );
    return mapPayment(raw);
  }

  async list(options: ListPaymentsOptions = {}): Promise<Payment[]> {
    const params = new URLSearchParams({
      format: "json",
      kind: options.kind ?? "in",
      limit: String(options.limit ?? 50),
    });
    if (options.status) params.set("status", options.status);
    const raw = await this.http.request<{ orders?: Record<string, unknown>[] }>(
      `/admin?${params.toString()}`,
      { auth: true },
    );
    return (raw.orders ?? []).map(mapPayment);
  }
}

class PaymentLinksApi {
  private readonly idempotencyFingerprints = new Map<string, string>();

  constructor(private readonly http: HttpClient) {}

  async create(input: CreatePaymentLinkInput): Promise<CreatedPaymentLink> {
    const body: Record<string, unknown> = { usd_amount: normalizeUsd(input.usdAmount) };
    if (input.memo !== undefined) body.memo = input.memo;
    if (input.idempotencyKey !== undefined) body.idempotency_key = input.idempotencyKey;
    const fingerprint = JSON.stringify(body);
    if (input.idempotencyKey !== undefined) {
      const previous = this.idempotencyFingerprints.get(input.idempotencyKey);
      if (previous !== undefined && previous !== fingerprint) {
        throw new MazaValidationError(
          "idempotency key was already used for a different payment link",
        );
      }
      this.idempotencyFingerprints.set(input.idempotencyKey, fingerprint);
    }
    const { status, body: raw } = await this.http.requestWithStatus<Record<string, unknown>>(
      "/links",
      { method: "POST", body, auth: true },
    );
    const link = mapPaymentLink(raw);
    if (
      input.idempotencyKey !== undefined &&
      (link.usdAmount !== normalizeUsd(input.usdAmount) ||
        link.memo !== (input.memo ?? ""))
    ) {
      throw new MazaValidationError(
        "idempotency key was already used for a different payment link",
      );
    }
    return { link, created: status === 201 };
  }

  async list(): Promise<PaymentLink[]> {
    const raw = await this.http.request<{ links?: Record<string, unknown>[] }>("/links", {
      auth: true,
    });
    return (raw.links ?? []).map(mapPaymentLink);
  }

  async deactivate(id: string): Promise<{ status: string }> {
    if (!id) throw new MazaValidationError("payment link id is required");
    return this.http.request<{ status: string }>(
      `/links/${encodePathSegment(id)}/deactivate`,
      { method: "POST", body: {}, auth: true },
    );
  }
}

class CheckoutApi {
  constructor(private readonly http: HttpClient) {}

  async create(linkId: string): Promise<Payment> {
    if (!linkId) throw new MazaValidationError("payment link id is required");
    const raw = await this.http.request<Record<string, unknown>>(
      `/pay/${encodePathSegment(linkId)}/checkout`,
      { method: "POST", body: {}, auth: false },
    );
    return mapPayment(raw);
  }
}

function headerValue(headers: Record<string, string> | Headers, name: string): string | null {
  if (headers instanceof Headers) return headers.get(name);
  const wanted = name.toLowerCase();
  for (const [key, value] of Object.entries(headers)) {
    if (key.toLowerCase() === wanted) return value;
  }
  return null;
}

function constantTimeEqual(a: string, b: string): boolean {
  const encoder = new TextEncoder();
  const left = sha256(encoder.encode(a));
  const right = sha256(encoder.encode(b));
  let difference = a.length ^ b.length;
  for (let index = 0; index < left.length; index++) {
    difference |= left[index]! ^ right[index]!;
  }
  return difference === 0;
}

export class WebhooksApi {
  verify(input: {
    payload: string | Record<string, unknown>;
    headers: Record<string, string> | Headers;
    token: string;
  }): MazaWebhookEvent {
    const authorization = headerValue(input.headers, "authorization");
    if (!authorization || !constantTimeEqual(authorization, `Bearer ${input.token}`)) {
      throw new MazaWebhookVerificationError("webhook bearer token mismatch");
    }
    let raw: Record<string, unknown>;
    if (typeof input.payload === "string") {
      try {
        raw = asRecord(JSON.parse(input.payload));
      } catch (error) {
        throw new MazaWebhookVerificationError("webhook payload is not valid JSON", {
          cause: error,
        });
      }
    } else {
      raw = asRecord(input.payload);
    }
    if (raw.service !== "mazapay") {
      throw new MazaWebhookVerificationError("webhook is not from MazaPay");
    }
    if (raw.event !== "deposit_detected" && raw.event !== "deposit_confirmed") {
      throw new MazaWebhookVerificationError("unknown MazaPay webhook event");
    }
    return {
      service: "mazapay",
      event: String(raw.event),
      kind: nullableText(raw.kind),
      orderId: text(raw.order_id),
      status: text(raw.status),
      address: text(raw.address),
      usdAmount: text(raw.usd_amount),
      mazaAmount: text(raw.maza_amount),
      received: nullableNumber(raw.received),
      confirmationsRequired: nullableNumber(raw.confirmations_required),
      txid: nullableText(raw.txid),
      timestamp: nullableNumber(raw.ts),
      raw,
    };
  }
}

export class MazaPay {
  readonly payments: PaymentsApi;
  readonly paymentLinks: PaymentLinksApi;
  readonly checkout: CheckoutApi;
  readonly webhooks: WebhooksApi;

  constructor(options: MazaPayOptions) {
    const http = new HttpClient(options);
    this.payments = new PaymentsApi(http);
    this.paymentLinks = new PaymentLinksApi(http);
    this.checkout = new CheckoutApi(http);
    this.webhooks = new WebhooksApi();
  }
}
