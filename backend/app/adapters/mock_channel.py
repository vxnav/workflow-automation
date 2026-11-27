"""
adapters/mock_channel.py - a FAKE message sender.

It stands in for a real service (email, Slack, SMS). It just prints a log line
and remembers what was "sent" in a list, so our tests can check
"was the message delivered exactly once?".

To use a real service later, we only replace this one file. The rest of the
system does not change. That is the point of keeping it in `adapters/`.
"""

import logging

logger = logging.getLogger(__name__)

# Everything "delivered" so far (used by tests to count deliveries).
SENT: list[dict] = []


def send(recipient: str, body: str) -> None:
    SENT.append({"recipient": recipient, "body": body})
    logger.info("MESSAGE to %s: %s", recipient, body)
