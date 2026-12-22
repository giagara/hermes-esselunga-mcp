"""Exception types and secret redaction."""

from __future__ import annotations

from collections.abc import Iterable

SESSION_EXPIRED_MESSAGE = (
    "Sessione Esselunga scaduta o assente. Accedi di nuovo a spesaonline.esselunga.it "
    'dal browser spuntando "Ricordami", poi riesporta i cookie (Cookie-Editor, '
    "formato JSON) nel file di sessione configurato (ESSELUNGA_SESSION_FILE)."
)

REDACTED = "[REDACTED]"
_MIN_SECRET_LEN = 6


class EsselungaError(Exception):
    """Base error. Messages are always safe to show (redacted)."""


class ForbiddenEndpointError(EsselungaError):
    """The requested endpoint is not in the allow-list (e.g. checkout)."""


class EsselungaAPIError(EsselungaError):
    """The site answered with an error."""

    def __init__(self, message: str, *, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


class SessionError(EsselungaError):
    """Base class for session problems."""


class SessionExpiredError(SessionError):
    """The login session is missing/expired and could not be renewed silently."""

    def __init__(self, message: str = SESSION_EXPIRED_MESSAGE) -> None:
        super().__init__(message)


class SessionFileError(SessionError):
    """The session file exists but cannot be parsed."""


def redact(text: str, secrets: Iterable[str]) -> str:
    """Replace every secret (cookie values, tokens) occurring in ``text``."""
    # Longest first so that a secret containing another is fully masked.
    for secret in sorted(
        {s for s in secrets if s and len(s) >= _MIN_SECRET_LEN}, key=len, reverse=True
    ):
        text = text.replace(secret, REDACTED)
    return text
