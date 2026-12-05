class MazaError(Exception):
    """Base error for the MAZA SDK."""


class MazaValidationError(MazaError, ValueError):
    """Invalid caller input or unsafe local operation."""


class MazaApiError(MazaError):
    def __init__(self, status: int, method: str, path: str, body):
        self.status = status
        self.method = method
        self.path = path
        self.body = body
        detail = body.get("error") if isinstance(body, dict) else None
        super().__init__(f"{method} {path} failed: {detail or f'HTTP {status}'}")


class MazaAuthError(MazaApiError):
    pass


class MazaRateLimitError(MazaApiError):
    def __init__(self, status: int, method: str, path: str, body, retry_after=None):
        super().__init__(status, method, path, body)
        self.retry_after = retry_after


class MazaTransportError(MazaError):
    pass


class MazaBroadcastError(MazaError):
    def __init__(self, txid: str, raw_hex: str, message: str = ""):
        self.txid = txid
        self.raw_hex = raw_hex
        super().__init__(message or f"broadcast outcome unknown for {txid}; do not resubmit blindly")


class MazaWebhookVerificationError(MazaError, ValueError):
    pass
