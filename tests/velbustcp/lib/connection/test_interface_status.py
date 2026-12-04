import asyncio

import pytest

from velbustcp.lib.connection.bridge import Bridge
from velbustcp.lib.connection.serial.bus import Bus
from velbustcp.lib.connection.tcp.network import Network
from velbustcp.lib.connection.tcp.networkmanager import NetworkManager
from velbustcp.lib.settings.network import NetworkSettings
from velbustcp.lib.settings.serial import SerialSettings
from velbustcp.lib.signals import on_client_close


STATUS_REQUEST = bytes.fromhex("0f f8 00 01 0e ea 04")
BUS_ACTIVE = bytes.fromhex("0f f8 00 01 0a ee 04")


@pytest.mark.parametrize(
    ("listener_options", "reply", "expected_query"),
    [
        ({"request_interface_status": True}, BUS_ACTIVE, True),
        ({"request_interface_status": True}, None, True),
        ({}, BUS_ACTIVE, False),
        ({"request_interface_status": True, "relay": False}, BUS_ACTIVE, False),
    ],
)
async def test_interface_status_after_authorization(mocker, listener_options, reply, expected_query):
    loop = asyncio.get_running_loop()
    serial_ready = asyncio.Event()
    client_closed = asyncio.Event()
    listening = loop.create_future()
    serial_writes = asyncio.Queue()

    def handle_close(sender):
        client_closed.set()

    async def open_serial(loop, protocol_factory, **settings):
        transport = mocker.Mock()
        protocol = protocol_factory()
        protocol.connection_made(transport)

        def write(data):
            serial_writes.put_nowait(bytes(data))
            if reply is not None:
                loop.call_soon(protocol.data_received, reply)

        transport.write.side_effect = write
        serial_ready.set()
        return transport, protocol

    start_server = asyncio.start_server

    async def open_server(*args, **kwargs):
        server = await start_server(*args, **kwargs)
        listening.set_result(server.sockets[0].getsockname()[1])
        return server

    mocker.patch("serial_asyncio_fast.create_serial_connection", side_effect=open_serial)
    mocker.patch("asyncio.start_server", side_effect=open_server)
    serial_options = SerialSettings.parse({
        "autodiscover": False,
        "port": "simulated",
        "temperature_polling": {"autodiscover": False},
    })
    options = NetworkSettings.parse({
        "host": "127.0.0.1",
        "port": 0,
        "auth": True,
        "auth_key": "test-key",
        **listener_options,
    })
    bus = Bus(serial_options)
    manager = NetworkManager()
    manager.add_network(Network(options, bus.request_interface_status))
    bridge = Bridge(bus, manager)
    task = asyncio.create_task(bridge.start())
    with on_client_close.connected_to(handle_close):
        try:
            port = await asyncio.wait_for(listening, 2)
            await asyncio.wait_for(serial_ready.wait(), 2)
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(b"wrong-key")
            await writer.drain()
            assert await asyncio.wait_for(reader.read(), 2) == b""
            writer.close()
            await writer.wait_closed()
            await asyncio.wait_for(client_closed.wait(), 2)
            assert serial_writes.empty()

            client_closed.clear()
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            try:
                writer.write(b"test-key")
                await writer.drain()
                if expected_query:
                    assert await asyncio.wait_for(serial_writes.get(), 2) == STATUS_REQUEST
                if expected_query and reply is not None:
                    assert await asyncio.wait_for(reader.readexactly(len(reply)), 2) == reply
                else:
                    with pytest.raises(asyncio.TimeoutError):
                        await asyncio.wait_for(reader.read(1), 0.15)
                assert serial_writes.empty()
            finally:
                writer.close()
                await writer.wait_closed()
            await asyncio.wait_for(client_closed.wait(), 2)
        finally:
            await bridge.stop()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
