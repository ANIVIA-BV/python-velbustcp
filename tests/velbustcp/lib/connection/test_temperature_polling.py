import asyncio

from velbustcp.__main__ import Main
from velbustcp.lib import consts
from velbustcp.lib.connection.serial.bus import Bus
from velbustcp.lib.settings import settings
from velbustcp.lib.settings.serial import SerialSettings
from velbustcp.lib.signals import on_bus_send


REQUESTS = (
    bytes.fromhex("0f fb 12 02 e5 00 fd 04"),
    bytes.fromhex("0f fb 2a 02 e5 00 e5 04"),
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


async def test_discovers_temperature_modules_and_only_scans_once(mocker, monkeypatch):
    writes = asyncio.Queue()
    # 0x2A is known from another client's scan; 0x0D and 0x0E answer our own probes.
    passive_response = bytes.fromhex("0f fb 2a 08 ff 51 00 01 00 19 18 00 42 04")
    temperature_response = bytes.fromhex("0f fb 0d 08 ff 4f 00 02 00 19 18 00 60 04")
    relay_response = bytes.fromhex("0f fb 0e 04 ff 02 19 18 b2 04")
    temperature_requests = {
        bytes.fromhex("0f fb 0d 02 e5 00 02 04"),
        bytes.fromhex("0f fb 2a 02 e5 00 e5 04"),
    }

    async def open_serial(loop, protocol_factory, **options):
        transport = mocker.Mock()
        protocol = protocol_factory()
        protocol.connection_made(transport)

        def write(data):
            writes.put_nowait(bytes(data))
            if data[3] != 0x40:
                return
            if data[2] == 1:
                protocol.data_received(passive_response)
            if data[2] == 0x0D:
                protocol.data_received(temperature_response + temperature_response)
            if data[2] == 0x0E:
                protocol.data_received(relay_response)

        transport.write.side_effect = write
        return transport, protocol

    mocker.patch("serial_asyncio_fast.create_serial_connection", side_effect=open_serial)
    monkeypatch.setattr(consts, "TEMPERATURE_DISCOVERY_SCAN_DELAY", 0)
    monkeypatch.setattr(consts, "SEND_DELAY", 0)
    monkeypatch.setattr(SerialSettings, "temperature_interval_seconds", 1)
    bus = Bus(SerialSettings.parse({
        "autodiscover": False,
        "port": "simulated",
    }))
    relayed = mocker.Mock()
    with on_bus_send.connected_to(relayed):
        task = asyncio.create_task(bus.ensure())
        try:
            first_round = set()
            scanned = []
            while len(scanned) < 253 or first_round != temperature_requests:
                packet = await asyncio.wait_for(writes.get(), TIMEOUT)
                if packet[3] == 0x40:
                    scanned.append(packet[2])
                    assert len(scanned) <= 253
                else:
                    assert packet in temperature_requests and packet not in first_round
                    first_round.add(packet)
            assert scanned == [address for address in range(1, 0xFF) if address != 0x2A]

            next_round = {await asyncio.wait_for(writes.get(), TIMEOUT) for _ in temperature_requests}
            assert next_round == temperature_requests
            assert writes.empty()
            relayed.assert_not_called()
        finally:
            await bus.stop()
            await asyncio.wait_for(task, TIMEOUT)
