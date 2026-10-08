"""Masking personal numbers in text that leaves the worker's own records (Day 21).

A worker can type anything: their phone number, Aadhaar, a UPI id for the refund. The
Orchestrator needs the text, but two places don't, and they are where text goes past the worker:
the live "agents thinking" view (trace.py), which an operator watches, and the server logs.
Both pass through `redact()` first.

The patterns are tuned so that over-masking is the cheap mistake. Missing an Aadhaar number in
a log is a leak; masking an order number in the live view only hides a number nobody needed.
Amounts, dates and times (₹1,250.50, 2026-10-08, 12:30) never match: every pattern needs 10 or
more digits in one number, or an @, or the PAN letter shape.
"""

import logging
import re

PATTERNS = [
    # e-mail and UPI ids (name@okaxis): the same shape, both personal.
    ("[email/UPI]", re.compile(r"[\w.+-]{2,}@[\w-]{2,}(?:\.[\w-]+)*")),
    # PAN: 5 letters, 4 digits, 1 letter.
    ("[PAN]", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    # Aadhaar as printed (1234 5678 9012) and card numbers in groups of 4 (13–19 digits).
    ("[number]", re.compile(r"(?<!\d)\d{4}(?:[ -]\d{4}){2,3}(?:[ -]\d{1,3})?(?!\d)")),
    # Indian mobiles: +91 / 0 / none, then 10 digits starting 6–9, optionally split 5+5.
    ("[phone]", re.compile(r"(?<![\d+])(?:\+?91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?!\d)")),
    # Any other run of 10+ digits: Aadhaar without spaces, account numbers, international phones.
    ("[number]", re.compile(r"\+?(?<!\d)\d{10,}(?!\d)")),
]


def redact(text: str) -> str:
    for label, pattern in PATTERNS:
        text = pattern.sub(label, text)
    return text


def redact_value(value):
    """Strings anywhere inside lists and dicts, for a trace step's data."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list | tuple):
        return [redact_value(v) for v in value]
    if isinstance(value, dict):
        return {k: redact_value(v) for k, v in value.items()}
    return value


class RedactingFilter(logging.Filter):
    """Masks the message and any traceback of every record a handler writes. A traceback can
    carry a worker's text (a validation error quotes its input), so it is formatted and masked here.
    The arguments are masked one by one rather than merged into the message: uvicorn's access
    formatter reads them as a tuple (address, method, path...)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.args, dict):
            record.args = redact_value(record.args)
        if record.exc_info:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


def install(*logger_names: str) -> None:
    """Add the filter to every handler of these loggers (root when none are named)."""
    for name in logger_names or ("",):
        for handler in logging.getLogger(name or None).handlers:
            if not any(isinstance(f, RedactingFilter) for f in handler.filters):
                handler.addFilter(RedactingFilter())
