"""환경변수 기반 설정."""
import os
from dataclasses import dataclass, field


def _cors() -> str | list[str]:
    raw = os.environ.get("CORS_ORIGINS", "*")
    return "*" if raw.strip() == "*" else [o.strip() for o in raw.split(",") if o.strip()]


@dataclass(frozen=True)
class Settings:
    cors_origins: str | list[str] = field(default_factory=_cors)
