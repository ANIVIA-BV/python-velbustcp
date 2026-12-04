# python-velbustcp

![Tests](https://github.com/velbus/python-velbustcp/actions/workflows/tests.yaml/badge.svg)

Python application that bridges a Velbus installation with TCP

For VelbusLink clients that wait for initial bus traffic, set
`"request_interface_status": true` on the connection with `"relay": true`.
After authorization, the gateway asks the serial interface for its status and
relays the actual response. This option is disabled by default.
