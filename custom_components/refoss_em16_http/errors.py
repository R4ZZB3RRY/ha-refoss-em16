"""Errors raised while talking to an EM16."""

from __future__ import annotations


class EM16Error(Exception):
    """Base error for the EM16 HTTP API."""


class EM16ConnectionError(EM16Error):
    """The device could not be reached, or the connection dropped."""


class EM16ResponseError(EM16Error):
    """The device answered, but the body was not a usable EM16 reply."""
