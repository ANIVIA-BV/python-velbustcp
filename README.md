# python-velbustcp

![Tests and container image](https://github.com/ANIVIA-BV/python-velbustcp/actions/workflows/tests.yaml/badge.svg)

Python application that bridges a Velbus installation with TCP

For VelbusLink clients that wait for initial bus traffic, set
`"request_interface_status": true` on the connection with `"relay": true`.
After authorization, the gateway asks the serial interface for its status and
relays the actual response. This option is disabled by default.

## Temperature polling

The bridge automatically discovers temperature modules and refreshes their
readings every five minutes. No `temperature_polling` section is required.
To change the interval, add this to your settings file:

```json
{
  "serial": {
    "temperature_polling": {
      "interval_seconds": 600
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
reporting settings untouched. To disable temperature polling, set
`"temperature_polling": {"autodiscover": false}` under `serial` and omit `addresses`.

## Docker image

GitHub Actions runs the tests and builds the image for Linux `amd64`, `arm64`
and `arm/v7` (including 32-bit Raspberry Pi OS on supported models). Successful
pushes to `master` publish `latest` and a tag with the full commit SHA:

```bash
docker pull ghcr.io/anivia-bv/python-velbustcp:latest
```

To use it in your local `compose.yaml`, set `image` to
`ghcr.io/anivia-bv/python-velbustcp:latest` and remove the `build` block. Keep
your device mapping and config mount, then run `docker compose pull` followed
by `docker compose up -d`. If the GHCR package is private, sign in with a
GitHub token that has `read:packages` and access to the package.
