import pytest

from agilesim.config import DEFAULT_JWT_SECRET, Settings, get_settings
from agilesim.main import create_app


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_default_secret_is_refused_outside_development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGILESIM_APP_ENV", "production")
    monkeypatch.delenv("AGILESIM_JWT_SECRET", raising=False)

    with pytest.raises(RuntimeError, match="AGILESIM_JWT_SECRET"):
        create_app()


def test_custom_secret_is_accepted_outside_development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGILESIM_APP_ENV", "production")
    monkeypatch.setenv("AGILESIM_JWT_SECRET", DEFAULT_JWT_SECRET + "-changed")

    assert create_app().title == "AgileSim API"


def test_administrators_are_listed_by_email_without_case_or_spaces() -> None:
    settings = Settings(admin_emails=" Admin@Example.com , second@example.org,")

    assert settings.is_admin("admin@example.com")
    assert settings.is_admin(" SECOND@example.org")
    assert not settings.is_admin("other@example.com")
    assert not Settings(admin_emails="").is_admin("admin@example.com")  # nobody by default
