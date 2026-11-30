import pytest

from common.config import ConfigurationError, settings_for


def test_settings_for_reports_all_missing_vars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("IMPALA_HOST", "IMPALA_WRITER_USER", "IMPALA_WRITER_PASSWORD"):
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(ConfigurationError) as exc_info:
        settings_for("seed")

    message = str(exc_info.value)
    assert "IMPALA_HOST" in message
    assert "IMPALA_WRITER_USER" in message
    assert "IMPALA_WRITER_PASSWORD" in message


def test_settings_for_validates_only_requested_component(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("IMPALA_HOST", "impala.example")
    monkeypatch.setenv("IMPALA_WRITER_USER", "writer")
    monkeypatch.setenv("IMPALA_WRITER_PASSWORD", "secret")

    settings = settings_for("seed")

    assert settings.impala_host == "impala.example"
    assert settings.impala_port == 443
