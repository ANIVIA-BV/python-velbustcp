import pytest

from velbustcp.lib.settings.settings import SerialSettings


def test_defaults():

    settings = SerialSettings()
    assert settings.autodiscover
    assert settings.temperature_autodiscover
    assert not settings.port
    assert settings.temperature_addresses == ()
    assert settings.temperature_interval_seconds == 300


def test_parse_port():

    settings_dict = dict()
    settings_dict["port"] = "/dev/ttyAMA0"
    settings = SerialSettings.parse(settings_dict)
    assert settings.port == "/dev/ttyAMA0"


def test_parse_autodiscover():

    settings_dict = dict()
    settings_dict["autodiscover"] = "true"
    settings = SerialSettings.parse(settings_dict)
    assert settings.autodiscover


def test_temperature_polling_addresses_and_interval():
    settings = SerialSettings.parse({
        "temperature_polling": {"addresses": ["0x12", 42, "0X2A"], "interval_seconds": 60},
    })
    assert settings.temperature_addresses == (18, 42)
    assert settings.temperature_interval_seconds == 60
    assert not settings.temperature_autodiscover


def test_temperature_polling_uses_default_interval():
    settings = SerialSettings.parse({"temperature_polling": {"addresses": [18]}})
    assert settings.temperature_addresses == (18,)
    assert settings.temperature_interval_seconds == 300


@pytest.mark.parametrize("overrides", [{}, {"temperature_polling": {}}])
def test_temperature_autodiscovery_does_not_require_addresses(overrides):
    settings = SerialSettings.parse({"autodiscover": False, **overrides})
    assert not settings.autodiscover
    assert settings.temperature_autodiscover
    assert settings.temperature_addresses == ()
    assert settings.temperature_interval_seconds == 300


def test_temperature_polling_can_be_disabled():
    settings = SerialSettings.parse({"temperature_polling": {"autodiscover": False}})
    assert not settings.temperature_autodiscover
    assert settings.temperature_addresses == ()


def test_temperature_autodiscovery_can_include_manual_addresses():
    settings = SerialSettings.parse({"temperature_polling": {"autodiscover": True, "addresses": [18]}})
    assert settings.temperature_autodiscover
    assert settings.temperature_addresses == (18,)


@pytest.mark.parametrize("polling", [
    None,
    {"addresses": 18},
    {"addresses": [0]},
    {"addresses": ["0xFF"]},
    {"addresses": ["0xXY"]},
    {"addresses": [True]},
    {"addresses": [18.5]},
    {"interval_seconds": 0},
    {"interval_seconds": True},
    {"interval_seconds": 1.5},
])
def test_rejects_invalid_temperature_polling_settings(polling):
    with pytest.raises(ValueError):
        SerialSettings.parse({"temperature_polling": polling})
