export class MazaError extends Error {
  constructor(message: string, options?: ErrorOptions) {
    super(message, options);
    this.name = new.target.name;
  }
}

export class MazaValidationError extends MazaError {}

export class MazaApiError extends MazaError {
  readonly status: number;
  readonly body: unknown;
  readonly method: string;
  readonly path: string;

  constructor(status: number, method: string, path: string, body: unknown) {
    const detail = typeof body === "object" && body !== null && "error" in body
      ? String((body as { error: unknown }).error)
      : `HTTP ${status}`;
    super(`${method} ${path} failed: ${detail}`);
    this.status = status;
    this.body = body;
    this.method = method;
    this.path = path;
  }
}

export class MazaAuthError extends MazaApiError {}

export class MazaRateLimitError extends MazaApiError {
  readonly retryAfter: string | null;

  constructor(status: number, method: string, path: string, body: unknown, retryAfter: string | null) {
    super(status, method, path, body);
    this.retryAfter = retryAfter;
  }
}

export class MazaTransportError extends MazaError {}

export class MazaBroadcastError extends MazaError {
  readonly txid: string;
  readonly rawHex: string;

  constructor(txid: string, rawHex: string, options?: ErrorOptions) {
    super(`broadcast outcome unknown for ${txid}; do not resubmit blindly`, options);
    this.txid = txid;
    this.rawHex = rawHex;
  }
}

export class MazaWebhookVerificationError extends MazaError {}
