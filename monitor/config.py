"""Load config.yml and reject anything that is misspelled or out of range."""

from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Settings(Strict):
    interval_seconds: float = Field(30, ge=1)
    timeout_seconds: float = Field(5, gt=0, le=60)
    failure_threshold: int = Field(3, ge=1)
    recovery_threshold: int = Field(2, ge=1)
    retention_days: int = Field(30, ge=1)


class BaseMonitor(Strict):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[^\r\n]+$")
    # These fall back to the values in `settings` when left out.
    interval_seconds: float | None = Field(None, ge=1)
    timeout_seconds: float | None = Field(None, gt=0, le=60)
    failure_threshold: int | None = Field(None, ge=1)
    recovery_threshold: int | None = Field(None, ge=1)


class HttpMonitor(BaseMonitor):
    type: Literal["http"]
    url: str
    expected_status: int = Field(200, ge=100, le=599)
    max_response_ms: float = Field(2000, gt=0)

    @field_validator("url")
    @classmethod
    def check_url(cls, url: str) -> str:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("url must start with http:// or https:// and name a host")
        if parts.username or parts.password:
            raise ValueError("url must not contain a username or password")
        return url

    @property
    def target(self) -> str:
        return self.url

    @property
    def limit(self) -> float:
        return self.max_response_ms


class TlsMonitor(BaseMonitor):
    type: Literal["tls"]
    host: str = Field(min_length=1)
    port: int = Field(443, ge=1, le=65535)
    min_days: float = Field(14, ge=0)
    ca_file: str | None = None

    @property
    def target(self) -> str:
        return f"{self.host}:{self.port}"

    @property
    def limit(self) -> float:
        return self.min_days


class PercentMonitor(BaseMonitor):
    max_percent: float = Field(90, gt=0, le=100)

    @property
    def target(self) -> str:
        return "this server"

    @property
    def limit(self) -> float:
        return self.max_percent


class DiskMonitor(PercentMonitor):
    type: Literal["disk"]
    path: str = "/"

    @property
    def target(self) -> str:
        return self.path


class MemoryMonitor(PercentMonitor):
    type: Literal["memory"]


class CpuMonitor(PercentMonitor):
    type: Literal["cpu"]


Monitor = Annotated[
    HttpMonitor | TlsMonitor | DiskMonitor | MemoryMonitor | CpuMonitor,
    Field(discriminator="type"),
]

UNITS = {"http": "ms", "tls": "days", "disk": "%", "memory": "%", "cpu": "%"}


class Config(Strict):
    settings: Settings = Settings()
    monitors: list[Monitor] = Field(min_length=1)

    @model_validator(mode="after")
    def finish(self):
        names = [m.name for m in self.monitors]
        if len(names) != len(set(names)):
            raise ValueError("monitor names must be unique")
        for monitor in self.monitors:
            for key in BaseMonitor.model_fields.keys() - {"name"}:
                if getattr(monitor, key) is None:
                    setattr(monitor, key, getattr(self.settings, key))
        return self


def load_config(path: str | Path) -> Config:
    return Config.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
