import { describe, expect, it } from "vitest";
import { MazaApiError, MazaAuthError, MazaPay } from "../src/index.js";

type Call = { url: string; method: string; headers: Record<string, string>; body: unknown };

function fakeFetch(responses: Array<{ status: number; body: unknown }>) {
  const calls: Call[] = [];
  const fetchImpl = async (url: string | URL | Request, init?: RequestInit): Promise<Response> => {
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({
      url: String(url),
      method: init?.method ?? "GET",
      headers: Object.fromEntries(new Headers(init?.headers).entries()),
      body,
    });
    const next = responses.shift();
    if (!next) throw new Error("no fake response left");
    return new Response(JSON.stringify(next.body), {
      status: next.status,
      headers: { "Content-Type": "application/json" },
    });
  };
  return { calls, fetchImpl: fetchImpl as typeof fetch };
}

const order = {
  id: "ord_123",
  usd_amount: "25.00",
  maza_amount: "123.45678900",
  rate: "0.20202020",
  rate_source: "test",
  address: "MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE",
  status: "awaiting",
  ref: "order-1",
  vendor_id: "",
  created_at: "2026-01-01T00:00:00Z",
  expires_at: "2026-01-01T00:15:00Z",
  chain_mode: "mock",
};

describe("MazaPay", () => {
  it("creates an order with snake_case wire fields and maps the response", async () => {
    const { calls, fetchImpl } = fakeFetch([{ status: 201, body: order }]);
    const pay = new MazaPay({ baseUrl: "https://pay.example/", token: "secret", fetch: fetchImpl });
    const payment = await pay.payments.create({ usdAmount: "25", reference: "order-1" });
    expect(calls[0]!.url).toBe("https://pay.example/orders");
    expect(calls[0]!.method).toBe("POST");
    expect(calls[0]!.headers.authorization).toBeUndefined();
    expect(calls[0]!.body).toEqual({ usd_amount: "25.00", ref: "order-1" });
    expect(payment.id).toBe("ord_123");
    expect(payment.usdAmount).toBe("25.00");
    expect(payment.mazaAmount).toBe("123.45678900");
    expect(payment.status).toBe("awaiting");
  });

  it("gets an order by id", async () => {
    const { calls, fetchImpl } = fakeFetch([{ status: 200, body: order }]);
    const pay = new MazaPay({ baseUrl: "https://pay.example", fetch: fetchImpl });
    const payment = await pay.payments.get("ord_123");
    expect(calls[0]!.url).toBe("https://pay.example/orders/ord_123");
    expect(payment.address).toBe(order.address);
  });

  it("preserves exact large amounts and normalizes decimal timestamps", async () => {
    const body = {
      ...order,
      usd_amount: 25.0,
      maza_amount: 123456789012345.67,
      created_at: null,
      created_ts: 1796441894.1992774,
    };
    const { fetchImpl } = fakeFetch([{ status: 200, body }]);
    const pay = new MazaPay({ baseUrl: "https://pay.example", fetch: fetchImpl });
    const payment = await pay.payments.get("ord_123");
    expect(payment.usdAmount).toBe("25.00");
    expect(payment.mazaAmount).toBe("123456789012345.67000000");
    expect(payment.createdAt).toBe(new Date(1796441894.1992774 * 1000).toISOString());
  });

  it("creates payment links with idempotency keys", async () => {
    const link = {
      link_id: "lnk_1",
      pay_url: "https://pay.example/pay/lnk_1",
      usd_amount: "25.00",
      memo: "invoice",
      status: "active",
      order_id: null,
      created_at: "2026-01-01T00:00:00Z",
      expires_at: "2026-01-01T00:15:00Z",
    };
    const { calls, fetchImpl } = fakeFetch([{ status: 201, body: link }]);
    const pay = new MazaPay({ baseUrl: "https://pay.example", token: "t", fetch: fetchImpl });
    const created = await pay.paymentLinks.create({
      usdAmount: "25",
      memo: "invoice",
      idempotencyKey: "idem-1",
    });
    expect(calls[0]!.body).toEqual({
      usd_amount: "25.00",
      memo: "invoice",
      idempotency_key: "idem-1",
    });
    expect(calls[0]!.headers.authorization).toBe("Bearer t");
    expect(created.created).toBe(true);
    expect(created.link.payUrl).toBe(link.pay_url);
  });

  it("verifies bearer-authenticated MazaPay webhooks", async () => {
    const pay = new MazaPay({ baseUrl: "https://pay.example", fetch: (async () => new Response("{}")) as typeof fetch });
    const payload = {
      service: "mazapay",
      event: "deposit_confirmed",
      order_id: "ord_123",
      status: "paid",
      txid: "ab".repeat(32),
      received: 123.456789,
    };
    const event = pay.webhooks.verify({
      payload,
      headers: { authorization: "Bearer hook-secret" },
      token: "hook-secret",
    });
    expect(event.event).toBe("deposit_confirmed");
    expect(event.orderId).toBe("ord_123");
    expect(() => pay.webhooks.verify({
      payload,
      headers: { authorization: "Bearer wrong" },
      token: "hook-secret",
    })).toThrow();
  });

  it("maps auth and API errors", async () => {
    const auth = fakeFetch([{ status: 401, body: { error: "unauthorized" } }]);
    const pay = new MazaPay({ baseUrl: "https://pay.example", token: "bad", fetch: auth.fetchImpl });
    await expect(pay.payments.get("ord_123")).rejects.toBeInstanceOf(MazaAuthError);

    const bad = fakeFetch([{ status: 400, body: { error: "usd_amount must be a decimal string" } }]);
    const pay2 = new MazaPay({ baseUrl: "https://pay.example", fetch: bad.fetchImpl });
    await expect(pay2.payments.create({ usdAmount: "25" })).rejects.toBeInstanceOf(MazaApiError);
  });

  it("does not retry a POST that may have created an order", async () => {
    const { calls, fetchImpl } = fakeFetch([{ status: 500, body: { error: "boom" } }]);
    const pay = new MazaPay({ baseUrl: "https://pay.example", fetch: fetchImpl, retries: 3 });
    await expect(pay.payments.create({ usdAmount: "25" })).rejects.toBeInstanceOf(MazaApiError);
    expect(calls).toHaveLength(1);
  });

  it("rejects idempotency-key reuse with a different payload", async () => {
    const { calls, fetchImpl } = fakeFetch([{ status: 201, body: order }]);
    const pay = new MazaPay({ baseUrl: "https://pay.example", fetch: fetchImpl });
    await pay.payments.create({ usdAmount: "25", idempotencyKey: "same-key" });
    await expect(pay.payments.create({ usdAmount: "5", idempotencyKey: "same-key" }))
      .rejects.toThrow(/different payment/);
    expect(calls).toHaveLength(1);
  });

  it("rejects a server replay that belongs to a different payment link", async () => {
    const link = {
      link_id: "lnk_1",
      pay_url: "https://pay.example/pay/lnk_1",
      usd_amount: "25.00",
      memo: "invoice",
      status: "active",
      order_id: null,
      created_at: "2026-01-01T00:00:00Z",
      expires_at: "2026-01-01T00:15:00Z",
    };
    const { calls, fetchImpl } = fakeFetch([{ status: 200, body: link }]);
    const pay = new MazaPay({ baseUrl: "https://pay.example", token: "t", fetch: fetchImpl });
    await expect(pay.paymentLinks.create({
      usdAmount: "5",
      memo: "invoice",
      idempotencyKey: "server-collision",
    })).rejects.toThrow(/different payment link/);
    expect(calls).toHaveLength(1);
  });

  it("encodes path segments so ids cannot rewrite the request path", async () => {
    const { calls, fetchImpl } = fakeFetch([
      { status: 200, body: order },
      { status: 200, body: order },
      { status: 200, body: order },
      { status: 200, body: { status: "deactivated" } },
    ]);
    const pay = new MazaPay({ baseUrl: "https://pay.example", token: "t", fetch: fetchImpl });
    await pay.payments.get("a/b?c#d");
    await pay.payments.get("..");
    await pay.checkout.create("x/y");
    await pay.paymentLinks.deactivate("x/y");
    expect(calls[0]!.url).toBe("https://pay.example/orders/a%2Fb%3Fc%23d");
    expect(calls[1]!.url).toBe("https://pay.example/orders/%2E%2E");
    expect(calls[2]!.url).toBe("https://pay.example/pay/x%2Fy/checkout");
    expect(calls[3]!.url).toBe("https://pay.example/links/x%2Fy/deactivate");
  });
});
