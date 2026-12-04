from typing import Any, Dict, Tuple

from velbustcp.lib.consts import DEFAULT_TEMPERATURE_POLL_INTERVAL_SECONDS
from velbustcp.lib.util.util import str2bool


class SerialSettings():

    port: str = ""
    autodiscover: bool = True
    temperature_autodiscover: bool = False
    temperature_addresses: Tuple[int, ...] = ()
    temperature_interval_seconds: int = DEFAULT_TEMPERATURE_POLL_INTERVAL_SECONDS

    @staticmethod
    def parse(settings_dict: Dict[str, Any]) -> "SerialSettings":
        settings = SerialSettings()

        # Port
        if "port" in settings_dict:
            settings.port = settings_dict["port"]

        # Autodiscover
        if "autodiscover" in settings_dict:
            settings.autodiscover = str2bool(settings_dict["autodiscover"])

        if "temperature_polling" in settings_dict:
            polling = settings_dict["temperature_polling"]
            if not isinstance(polling, dict):
                raise ValueError("temperature_polling must be an object")

            settings.temperature_autodiscover = str2bool(polling.get("autodiscover", "addresses" not in polling))

            interval = polling.get("interval_seconds", settings.temperature_interval_seconds)
            if type(interval) is not int or interval < 1:
                raise ValueError("temperature_polling.interval_seconds must be a positive integer")

            addresses = polling.get("addresses", [])
            if not isinstance(addresses, list):
                raise ValueError("temperature_polling.addresses must be a list of Velbus module addresses")
            module_addresses = []
            for address in addresses:
                if isinstance(address, str) and address.lower().startswith("0x"):
                    address = int(address, 16)
                if type(address) is not int or not 1 <= address <= 0xFE:
                    raise ValueError("Temperature polling addresses must be between 0x01 and 0xFE")
                module_addresses.append(address)
            settings.temperature_addresses = tuple(dict.fromkeys(module_addresses))
            settings.temperature_interval_seconds = interval

        return settings
