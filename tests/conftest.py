import pytest

from monitor.config import Config
from monitor.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "test.db")


@pytest.fixture
def make_config():
    def make(*monitors, **settings):
        return Config.model_validate({"settings": settings, "monitors": list(monitors)})

    return make


@pytest.fixture(autouse=True)
def no_real_alerts(monkeypatch):
    for key in ("SLACK_WEBHOOK_URL", "SMTP_HOST", "ALERT_EMAIL_FROM", "ALERT_EMAIL_TO"):
        monkeypatch.delenv(key, raising=False)
