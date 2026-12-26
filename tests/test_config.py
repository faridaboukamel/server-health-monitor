import pytest
from pydantic import ValidationError

from monitor.config import load_config

SITE = {"name": "Site", "type": "http", "url": "https://example.com/"}


def test_shipped_config_is_valid():
    assert len(load_config("config.yml").monitors) == 5


def test_monitor_settings_override_the_defaults(make_config):
    config = make_config(
        SITE, {"name": "CPU", "type": "cpu", "interval_seconds": 60}, interval_seconds=10
    )
    assert [m.interval_seconds for m in config.monitors] == [10, 60]


@pytest.mark.parametrize(
    "change",
    [
        {"url": "file:///etc/passwd"},
        {"url": "https://user:secret@example.com/"},
        {"url": "example.com"},
        {"max_respons_ms": 5},  # a typo must not be ignored
        {"type": "ping"},
        {"failure_threshold": 0},
        {"name": "Site\nBcc: someone@example.com"},
    ],
)
def test_bad_monitors_are_rejected(make_config, change):
    with pytest.raises(ValidationError):
        make_config(SITE | change)


def test_duplicate_names_are_rejected(make_config):
    with pytest.raises(ValidationError, match="unique"):
        make_config(SITE, SITE)
