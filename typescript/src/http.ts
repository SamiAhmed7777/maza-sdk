import JSONbig from "json-bigint";
import {
  MazaApiError,
  MazaAuthError,
  MazaRateLimitError,
  MazaTransportError,
  MazaValidationError,
} from "./errors.js";

// MAZA's MAX_MONEY (2.4e17 sats) exceeds JavaScript's safe-integer range.
// Parse oversized numeric fields as their exact source text, then convert them
// to bigint at the money boundary. Keeping them as strings also avoids
// json-bigint's lossy native-BigInt path for large decimal timestamps.
const json = JSONbig({ storeAsString: true });

export interface HttpClientOptions {
  baseUrl: string;
  token?: string;
  fetch?: typeof fetch;
  timeoutMs?: number;
  retries?: number;
  /** Allow a non-loopback http:// base URL. Defaults to false. */
  allowInsecureHttp?: boolean;
}

export interface RequestOptions {
  method?: "GET" | "POST";
  body?: unknown;
  auth?: boolean;
  headers?: Record<string, string>;
}

export class HttpClient {
  readonly baseUrl: string;
  readonly token: string | undefined;
  readonly timeoutMs: number;
  readonly retries: number;
  private readonly fetchImpl: typeof fetch;

  constructor(options: HttpClientOptions) {
    if (!options.baseUrl || !/^https?:\/\//.test(options.baseUrl)) {
      throw new MazaValidationError("baseUrl must be an http(s) URL");
    }
    let parsed: URL;
    try {
      parsed = new URL(options.baseUrl);
    } catch (error) {
      throw new MazaValidationError("baseUrl must be a valid URL", { cause: error });
    }
    const loopback =
      parsed.hostname === "localhost" ||
      parsed.hostname === "127.0.0.1" ||
      parsed.hostname === "::1" ||
      parsed.hostname === "[::1]";
    if (parsed.protocol === "http:" && !loopback && options.allowInsecureHttp !== true) {
      throw new MazaValidationError(
        "https is required for non-loopback base URLs; set allowInsecureHttp to override",
      );
    }
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.token = options.token;
    this.fetchImpl = options.fetch ?? globalThis.fetch;
    if (!this.fetchImpl) {
      throw new MazaValidationError("fetch is not available; pass a fetch implementation");
    }
    this.timeoutMs = options.timeoutMs ?? 15_000;
    this.retries = options.retries ?? 2;
  }

  async requestWithStatus<T>(
    path: string,
    options: RequestOptions = {},
  ): Promise<{ status: number; body: T }> {
    const method = options.method ?? "GET";
    if (options.auth === true && !this.token) {
      throw new MazaValidationError("this endpoint requires an API token");
    }
    const headers: Record<string, string> = { ...(options.headers ?? {}) };
    if (this.token && options.auth === true) {
      headers.authorization = `Bearer ${this.token}`;
    }
    let body: string | undefined;
    if (options.body !== undefined) {
      headers["content-type"] = "application/json";
      body = JSON.stringify(options.body);
    }
    const url = `${this.baseUrl}${path}`;
    const attempts = method === "GET" ? this.retries + 1 : 1;
    let lastError: unknown;

    for (let attempt = 0; attempt < attempts; attempt++) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), this.timeoutMs);
      try {
        const init: RequestInit = {
          method,
          headers,
          signal: controller.signal,
        };
        if (body !== undefined) init.body = body;
        const response = await this.fetchImpl(url, init);
        const text = await response.text();
        let parsed: unknown = null;
        if (text) {
          try {
            parsed = json.parse(text) as unknown;
          } catch {
            parsed = text;
          }
        }
        if (!response.ok) {
          const error = response.status === 401
            ? new MazaAuthError(response.status, method, path, parsed)
            : response.status === 429
              ? new MazaRateLimitError(
                  response.status,
                  method,
                  path,
                  parsed,
                  response.headers.get("retry-after"),
                )
              : new MazaApiError(response.status, method, path, parsed);
          if (method === "GET" && response.status >= 500 && attempt < attempts - 1) {
            lastError = error;
            continue;
          }
          throw error;
        }
        return { status: response.status, body: parsed as T };
      } catch (error) {
        if (error instanceof MazaApiError) throw error;
        lastError = error;
        if (attempt >= attempts - 1) {
          throw new MazaTransportError(`${method} ${path} transport failed`, { cause: error });
        }
      } finally {
        clearTimeout(timer);
      }
    }
    throw new MazaTransportError(`${method} ${path} failed`, { cause: lastError });
  }

  async request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    const { body } = await this.requestWithStatus<T>(path, options);
    return body;
  }
}
