class BillerIntegrationError(Exception):
    """Base error for a biller integration failure."""


class BillerProtocolError(BillerIntegrationError):
    """The biller response did not match its documented adapter contract."""


class BillerTransportError(BillerIntegrationError):
    """A biller request failed before a usable response was received."""


class AdapterNotConfigured(BillerIntegrationError):
    """No adapter is registered for the requested biller key."""
