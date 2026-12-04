import asyncio

from velbustcp.__main__ import Main
from velbustcp.lib.settings import settings


REQUESTS = (
    bytes.fromhex("0f fb 12 01 e5 fe 04"),
    bytes.fromhex("0f fb 2a 01 e5 e6 04"),
)
READINGS = (
    bytes.fromhex("0f fb 12 07 e6 04 40 00 00 00 00 b3 04"),
    bytes.fromhex("0f fb 2a 07 e6 04 00 00 00 00 00 db 04"),
)
REPLIES = dict(zip(REQUESTS, READINGS))
TIMEOUT = 3


async def test_temperature_polling_from_serial_to_tcp(mocker, monkeypatch):
    loop = asyncio.get_running_loop()
    listening = loop.create_future()
    serial_sessions = asyncio.Queue()
    serial_writes = asyncio.Queue()

    async def open_serial(loop, protocol_factory, **options):
        transport = mocker.Mock()
        protocol = protocol_factory()
        protocol.connection_made(transport)

        def write(data):
            request = bytes(data)
            serial_writes.put_nowait(request)
            if request in REPLIES:
                loop.call_soon(protocol.data_received, REPLIES[request])

        transport.write.side_effect = write
        serial_sessions.put_nowait(protocol)
        return transport, protocol

    start_server = asyncio.start_server

    async def open_server(*args, **kwargs):
        server = await start_server(*args, **kwargs)
        listening.set_result(server.sockets[0].getsockname())
        return server

    mocker.patch("serial_asyncio_fast.create_serial_connection", side_effect=open_serial)
    mocker.patch("asyncio.start_server", side_effect=open_server)
    monkeypatch.setattr(settings, "serial_settings", settings.serial_settings)
    monkeypatch.setattr(settings, "network_settings", settings.network_settings)
    settings.validate_and_set_settings({
        "serial": {
            "autodiscover": False,
            "port": "simulated",
            "temperature_polling": {"addresses": ["0x12", "0x2a"], "interval_seconds": 1},
        },
        "connections": [{"host": "127.0.0.1", "port": 0, "auth": True, "auth_key": "test-key"}],
    })

    async def expect_requests():
        for request in REQUESTS:
            assert await asyncio.wait_for(serial_writes.get(), TIMEOUT) == request

    async def expect_readings(reader):
        for reading in READINGS:
            assert await asyncio.wait_for(reader.readexactly(len(reading)), TIMEOUT) == reading

    app = Main()
    task = asyncio.create_task(app.start())
    try:
        address = await asyncio.wait_for(listening, TIMEOUT)
        protocol = await asyncio.wait_for(serial_sessions.get(), TIMEOUT)
        await expect_requests()  # First serial session, before any TCP client.

        reader, writer = await asyncio.open_connection(*address)
        try:
            writer.write(b"test-key")
            await writer.drain()
            await expect_requests()
            await expect_readings(reader)

            await expect_requests()  # No further commands from the TCP client.
            await expect_readings(reader)

            protocol.connection_lost(None)
            await asyncio.wait_for(serial_sessions.get(), TIMEOUT)
            await expect_requests()
            await expect_readings(reader)
        finally:
            writer.close()
            await writer.wait_closed()
    finally:
        await app.stop()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
