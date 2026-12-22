"""
adapters/mock_channel.py - a FAKE message sender.

It stands in for a real service (email, Slack, SMS). It just prints a log line
and remembers what was "sent" in a list, so our tests can check
"was the message delivered exactly once?".

Real services (Stripe, email providers...) accept an "idempotency key": a
label for the request. If the same label arrives twice, they do the work only
once. This fake channel does the same, which closes the gap where the app
crashes AFTER sending but BEFORE writing "sent" in its own database.

To use a real service later, we only replace this one file. The rest of the
system does not change. That is the point of keeping it in `adapters/`.
"""

import logging

logger = logging.getLogger(__name__)

# Everything "delivered" so far (used by tests to count deliveries).
SENT: list[dict] = []

# The labels (idempotency keys) we have already delivered.
# A set is a list that cannot hold the same item twice, and checking
# "have I seen this?" is instant.
_SEEN_KEYS: set[str] = set()


def send(key: str, recipient: str, body: str) -> None:
    # Same key as before? Then this message was already delivered. Do nothing.
    if key in _SEEN_KEYS:
        logger.info("Skipped duplicate message (key %s)", key)
        return

    # Remember the key and deliver the message.
    _SEEN_KEYS.add(key)
    SENT.append({"recipient": recipient, "body": body})
    logger.info("MESSAGE to %s: %s", recipient, body)
