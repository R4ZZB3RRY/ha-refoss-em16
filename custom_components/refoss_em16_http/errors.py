"""Errors raised while talking to an EM16."""

from __future__ import annotations


class EM16Error(Exception):
    """Base error for the EM16 HTTP API."""


class EM16ConnectionError(EM16Error):
    """The device could not be reached, or the connection dropped."""


class EM16ResponseError(EM16Error):
    """The device answered, but the body was not a usable EM16 reply."""


def describe_exception(err: BaseException) -> str:
    """Return the exception type and message, including its cause chain."""
    parts: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = err
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        text = str(current).strip() or repr(current)
        parts.append(f"{type(current).__name__}: {text}")
        current = current.__cause__
    return "; caused by ".join(parts)
