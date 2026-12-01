"""Schema validation tests."""

import pytest
from pydantic import ValidationError

from app.schemas import ApplicationCreate, DurationLiteral, KeyCreate


def test_application_name_validation() -> None:
    assert ApplicationCreate(name="My App").name == "My App"
    with pytest.raises(ValidationError):
        ApplicationCreate(name="")
    with pytest.raises(ValidationError):
        ApplicationCreate(name="x" * 101)


def test_duration_literal_values() -> None:
    allowed = set(DurationLiteral.__args__)
    assert allowed == {"1d", "7d", "30d", "90d", "365d", "lifetime"}


def test_key_validation() -> None:
    key = KeyCreate(application_id="app_abc", duration="lifetime", device_limit=3)
    assert key.expires_at if hasattr(key, "expires_at") else key.duration == "lifetime"
    with pytest.raises(ValidationError):
        KeyCreate(application_id="app_abc", duration="10d")
    assert KeyCreate(application_id="app_abc", device_limit=0).device_limit == 0
    with pytest.raises(ValidationError):
        KeyCreate(application_id="app_abc", device_limit=-1)
