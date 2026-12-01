"""Configuration deprecation-warning and environment-guard tests."""

from __future__ import annotations

import warnings

import pytest

from app.config import Config

_ENV_KEYS = (
    "APP_ENV",
    "FLASK_ENV",
    "RAILWAY_ENVIRONMENT",
    "RAILWAY_PROJECT_ID",
    "RENDER",
    "DYNO",
    "FLY_APP_NAME",
    "K_SERVICE",
)


def _clear_env(monkeypatch):
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_environment_name_defaults_to_development(monkeypatch):
    _clear_env(monkeypatch)
    assert Config.environment_name() == "development"
    assert Config.is_production() is False


@pytest.mark.parametrize("marker", ["RAILWAY_ENVIRONMENT", "RENDER", "FLY_APP_NAME"])
def test_platform_marker_fails_closed_without_app_env(monkeypatch, marker):
    """A deploy that forgets APP_ENV must still get the production guards."""
    _clear_env(monkeypatch)
    monkeypatch.setenv(marker, "1")
    assert Config.environment_name() == "production"
    assert Config.is_production() is True


def test_explicit_app_env_wins_over_platform_marker(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "1")
    monkeypatch.setenv("APP_ENV", "staging")
    assert Config.environment_name() == "staging"
    assert Config.is_production() is True


def test_preview_environment_is_not_treated_as_production(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "1")
    monkeypatch.setenv("APP_ENV", "pr-123")
    assert Config.is_production() is False


def test_warn_deprecated_models(monkeypatch):
    monkeypatch.setattr(Config, "OPENAI_MODEL", "gpt-4o-mini")
    monkeypatch.setattr(Config, "TRANSCRIBE_MODEL", "gpt-transcribe")

    with pytest.warns(UserWarning, match="gpt-4o-mini"):
        Config.warn_deprecated_models()


def test_no_warning_for_current_models(monkeypatch):
    monkeypatch.setattr(Config, "OPENAI_MODEL", "gpt-6-luna")
    monkeypatch.setattr(Config, "TRANSCRIBE_MODEL", "gpt-transcribe")

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        Config.warn_deprecated_models()
