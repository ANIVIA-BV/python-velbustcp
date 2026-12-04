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
      "interval_seconds": 300
    }
  }
}
```

With no `addresses` list, discovery is enabled by default. The bridge builds
the list from module type responses on your bus and probes unknown addresses
once at serial startup or reconnect. The scan can take about 30 seconds on an
idle bus. Known temperature-capable modules are polled as soon as they are
found. Later polling rounds do not rescan the bus.

To select modules manually, omit `autodiscover` and set
`"addresses": ["0x12", "0x2A"]` using the **module addresses** in VelbusLink.
Addresses can be hexadecimal strings with a `0x` prefix or decimal numbers.
Set `"autodiscover": true` alongside `addresses` to combine both modes, for
example to include a module type that the bridge does not yet recognize.

The bridge refreshes known readings when a relay client connects and is
authorized, and at the configured interval. Keep `"relay": true` on the TCP
connection used by Home Assistant. The requests leave setpoints and automatic
reporting settings untouched. Polling is disabled unless discovery is enabled
or addresses are supplied. The default interval is five minutes.
