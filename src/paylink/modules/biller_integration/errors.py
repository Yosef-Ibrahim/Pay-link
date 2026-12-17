class BillerIntegrationError(Exception):
    """Base error for a biller integration failure."""


class BillerProtocolError(BillerIntegrationError):
    """The biller response did not match its documented adapter contract.

    ``status_code`` carries the HTTP answer when there was one, so the retry
    policy can tell a 503 (worth another attempt) from a 422 (not worth one).
    """

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class BillerTransportError(BillerIntegrationError):
    """A biller request failed before a usable response was received.

    The request may or may not have reached the biller, so retrying it is only
    safe when the operation is read-only or the biller contract is idempotent.
    """


class BillerUnavailableError(BillerTransportError):
    """The connection could not be opened: the request never reached the biller.

    Safe to retry for every operation, a payment included.
    """


class AdapterNotConfigured(BillerIntegrationError):
    """No adapter is registered for the requested biller key."""
