import logging
import re
from pathlib import Path

from pydantic_settings import BaseSettings

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_ENV_FILE = _PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    postgres_user: str = "govdash"
    postgres_password: str = ""
    postgres_db: str = "govdashboard"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    redis_url: str = "redis://localhost:6379/0"
    redis_password: str = ""
    openstates_api_key: str = ""
    congress_api_key: str = ""
    legiscan_api_key: str = ""
    regulations_gov_api_key: str = ""
    courtlistener_token: str = ""
    sam_gov_api_key: str = ""

    @property
    def database_url(self) -> str:
        return f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"

    @property
    def sync_database_url(self) -> str:
        return f"postgresql://{self.postgres_user}:{self.postgres_password}@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"

    model_config = {"env_file": str(_ENV_FILE), "env_file_encoding": "utf-8"}


settings = Settings()

# ---------------------------------------------------------------------------
# Global log filter that redacts API keys / credentials from log output
# ---------------------------------------------------------------------------

_REDACT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"api_key=[^&\s'\"]+", re.IGNORECASE),
    re.compile(r"SAM-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE),
    re.compile(r"(?<=token=)[^&\s'\"]+", re.IGNORECASE),
    re.compile(r"(?<=apikey=)[^&\s'\"]+", re.IGNORECASE),
]


class SecretRedactingFilter(logging.Filter):
    """Strip API keys and tokens from log messages and exception text."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._redact(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: self._scrub(v) for k, v in record.args.items()}
            elif isinstance(record.args, tuple):
                record.args = tuple(self._scrub(a) for a in record.args)
        if record.exc_text:
            record.exc_text = self._redact(record.exc_text)
        return True

    def _scrub(self, value: object) -> object:
        """Redact secrets from any value while preserving numeric types.

        Strings are redacted directly. Booleans, ints, floats, and ``None``
        are returned unchanged so downstream ``%d`` formatting still works.
        Other objects (e.g. ``httpx.URL``, ``pathlib.Path``) are stringified
        only when they actually contain a secret; otherwise the original
        object is preserved so its ``%r`` / ``%s`` rendering is unchanged.
        """
        if value is None or isinstance(value, (bool, int, float, complex)):
            return value
        if isinstance(value, str):
            return self._redact(value)
        try:
            s = str(value)
        except Exception:
            return value
        redacted = self._redact(s)
        return redacted if redacted != s else value

    @staticmethod
    def _redact(text: str) -> str:
        for pat in _REDACT_PATTERNS:
            text = pat.sub(lambda m: m.group(0).split("=")[0] + "=REDACTED"
                           if "=" in m.group(0) else "REDACTED", text)
        return text


def install_log_redaction() -> None:
    """Attach the redacting filter so records from any logger are scrubbed.

    Logger-level filters do not run on records propagated from child
    loggers; handler-level filters do. We therefore attach the filter to
    every handler currently bound to the root logger (and to the root
    logger itself, which catches direct-emission cases).
    """
    redactor = SecretRedactingFilter()
    root = logging.getLogger()
    if not any(isinstance(f, SecretRedactingFilter) for f in root.filters):
        root.addFilter(redactor)
    for handler in root.handlers:
        if not any(isinstance(f, SecretRedactingFilter) for f in handler.filters):
            handler.addFilter(SecretRedactingFilter())
