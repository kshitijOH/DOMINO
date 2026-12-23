import os
from pathlib import Path

from dotenv import dotenv_values
from pydantic import Field, SecretStr

from .schemas.evidence import Record, Text


class Settings(Record):
    api_key: SecretStr | None = Field(default=None, repr=False, exclude=True)
    model: Text | None = None


def load_settings() -> Settings:
    path = Path(__file__).resolve().parents[1] / ".env"
    local = dotenv_values(path, interpolate=False) if path.is_file() else {}

    def read(name):
        return (os.getenv(name, local.get(name)) or "").strip() or None

    key = read("GEMINI_API_KEY")
    return Settings(api_key=SecretStr(key) if key else None, model=read("GEMINI_MODEL"))
