"""Local notification senders.

The SMS and push providers are simulated: a send is written to the log. The
real provider is one more class with the same ``send`` method.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class LoggingSender:
    def __init__(self, channel: str) -> None:
        self.channel = channel

    def send(self, recipient: str, body: str) -> None:
        logger.info("[%s] to %s: %s", self.channel, recipient, body)
