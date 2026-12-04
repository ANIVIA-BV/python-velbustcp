# python-velbustcp

![Tests](https://github.com/velbus/python-velbustcp/actions/workflows/tests.yaml/badge.svg)

Python application that bridges a Velbus installation with TCP

For VelbusLink clients that wait for initial bus traffic, set
`"request_interface_status": true` on the connection with `"relay": true`.
After authorization, the gateway asks the serial interface for its status and
relays the actual response. This option is disabled by default.

## Temperature polling

To refresh temperature readings in Home Assistant, add `temperature_polling`
to the `serial` section of your settings file:

```json
{
  "serial": {
    "temperature_polling": {
      "addresses": ["0x12", "0x2A"],
      "interval_seconds": 300
    }
  }
}
```

Replace the example addresses with the **module addresses** shown in VelbusLink.
Addresses can be hexadecimal strings with a `0x` prefix or decimal numbers.
Keep `"relay": true` on the TCP connection used by Home Assistant.

The bridge requests a reading when the serial bus starts or reconnects, when
a relay client connects and is authorized, and then at the configured interval.
The requests leave temperature setpoints and automatic reporting settings
untouched. Polling is disabled by default; if you supply addresses and omit
`interval_seconds`, the interval is five minutes.
