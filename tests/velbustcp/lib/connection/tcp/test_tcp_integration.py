import asyncio
import shutil
import ssl
import subprocess
from contextlib import asynccontextmanager

import pytest

from velbustcp.lib.connection.tcp.network import Network
from velbustcp.lib.connection.tcp.networkmanager import NetworkManager
from velbustcp.lib.settings.network import NetworkSettings
from velbustcp.lib.signals import on_client_close, on_tcp_receive


SCAN = bytes.fromhex("0f fb 06 40 b0 04")
OTHER_SCAN = bytes.fromhex("0f fb 07 40 af 04")
BUS_ACTIVE = bytes.fromhex("0f f8 00 01 0a ee 04")
BAD_CHECKSUM = bytes.fromhex("0f fb 06 40 b1 04")
TIMEOUT = 3


@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    openssl = shutil.which("openssl")
    if not openssl:
        pytest.skip("OpenSSL CLI is required to generate a disposable TLS certificate")
    directory = tmp_path_factory.mktemp("tcp-tls")
    cert = directory / "cert.pem"
    key = directory / "key.pem"
    config = directory / "openssl.cnf"
    config.write_text(
        "[req]\nprompt = no\ndistinguished_name = dn\nx509_extensions = extensions\n"
        "[dn]\nCN = localhost\n[extensions]\nsubjectAltName = DNS:localhost\n"
    )
    subprocess.run(
        [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-config", str(config), "-out", str(cert), "-keyout", str(key)],
        check=True, capture_output=True, timeout=15,
    )
    return {"ssl": True, "cert": str(cert), "pk": str(key)}


@pytest.fixture
async def start_listener(monkeypatch):
    start_server = asyncio.start_server
    ready = asyncio.Queue()
    listeners = []
    handlers = set()

    async def open_listener(callback, *args, **kwargs):
        async def track_client(reader, writer):
            task = asyncio.current_task()
            handlers.add(task)
            try:
                await callback(reader, writer)
            finally:
                handlers.remove(task)

        server = await start_server(track_client, *args, **kwargs)
        ready.put_nowait(server.sockets[0].getsockname())
        return server

    monkeypatch.setattr(asyncio, "start_server", open_listener)

    async def start(options=None, request_interface_status=None, *, request_temperatures=None):
        settings = NetworkSettings.parse({"host": "127.0.0.1", "port": 0, **(options or {})})
        network = Network(
            settings,
            request_interface_status=request_interface_status,
            request_temperatures=request_temperatures,
        )
        task = asyncio.create_task(network.start())
        listeners.append((network, task))
        address = await asyncio.wait_for(ready.get(), TIMEOUT)
        return network, address

    try:
        yield start
    finally:
        try:
            if handlers:
                await asyncio.wait_for(asyncio.gather(*handlers), TIMEOUT)
        finally:
            for network, task in listeners:
                try:
                    await asyncio.wait_for(network.stop(), TIMEOUT)
                finally:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)


@asynccontextmanager
async def connect(address, **kwargs):
    reader, writer = await asyncio.wait_for(asyncio.open_connection(*address, **kwargs), TIMEOUT)
    try:
        yield reader, writer
    finally:
        writer.close()
        await asyncio.wait_for(writer.wait_closed(), TIMEOUT)


async def send(writer, data):
    writer.write(data)
    await asyncio.wait_for(writer.drain(), TIMEOUT)


async def receive(reader, expected):
    assert await asyncio.wait_for(reader.readexactly(len(expected)), TIMEOUT) == expected


@pytest.mark.parametrize("version", [ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3])
async def test_tls_versions_authentication_and_status_reply(start_listener, certificate, version):
    if version == ssl.TLSVersion.TLSv1_3 and not ssl.HAS_TLSv1_3:
        pytest.skip("Python's SSL library does not support TLS 1.3")

    async def answer_status_request():
        await network.send(bytearray(BUS_ACTIVE))

    network, address = await start_listener(
        {**certificate, "auth": True, "auth_key": "test-key", "request_interface_status": True},
        request_interface_status=answer_status_request,
    )
    context = ssl.create_default_context(cafile=certificate["cert"])
    context.minimum_version = context.maximum_version = version
    frames = asyncio.Queue()

    def received(client, packet):
        frames.put_nowait(bytes(packet))

    with on_tcp_receive.connected_to(received):
        async with connect(address, ssl=context, server_hostname="localhost") as (reader, writer):
            expected_version = {ssl.TLSVersion.TLSv1_2: "TLSv1.2", ssl.TLSVersion.TLSv1_3: "TLSv1.3"}
            assert writer.get_extra_info("ssl_object").version() == expected_version[version]
            await send(writer, b"test-key\r\n")
            await receive(reader, BUS_ACTIVE)
            await send(writer, SCAN)
            assert await asyncio.wait_for(frames.get(), TIMEOUT) == SCAN


@pytest.mark.parametrize("trust_certificate", [False, True], ids=["untrusted", "hostname-mismatch"])
async def test_tls_rejects_bad_certificate_without_starting_client(start_listener, certificate, trust_certificate):
    started = asyncio.Event()

    async def status_request():
        started.set()

    _, address = await start_listener(
        {**certificate, "request_interface_status": True},
        request_interface_status=status_request,
    )
    hostname = "wrong.invalid" if trust_certificate else "localhost"
    context = ssl.create_default_context(cafile=certificate["cert"] if trust_certificate else None)
    with pytest.raises(ssl.SSLCertVerificationError):
        async with connect(address, ssl=context, server_hostname=hostname):
            pytest.fail("The client accepted a certificate it should reject")
    assert not started.is_set()

    context = ssl.create_default_context(cafile=certificate["cert"])
    async with connect(address, ssl=context, server_hostname="localhost"):
        await asyncio.wait_for(started.wait(), TIMEOUT)


@pytest.mark.parametrize("attempt", [b"wrong-key", b"\xff"], ids=["wrong", "invalid-utf8"])
async def test_bad_authentication_closes_socket_without_publishing_packets(start_listener, attempt):
    requested = asyncio.Event()
    packets = asyncio.Queue()

    async def status_request():
        requested.set()

    def received(client, packet):
        packets.put_nowait(packet)

    _, address = await start_listener(
        {"auth": True, "auth_key": "test-key", "request_interface_status": True},
        request_interface_status=status_request,
    )
    with on_tcp_receive.connected_to(received):
        async with connect(address) as (reader, writer):
            await send(writer, attempt)
            assert await asyncio.wait_for(reader.read(1), TIMEOUT) == b""
    assert packets.empty()
    assert not requested.is_set()


@pytest.mark.parametrize(("relay", "key", "expected"), [
    (True, b"wrong-key", False),
    (False, b"test-key", False),
    (True, b"test-key", True),
])
async def test_temperature_request_requires_an_authorized_relay_client(start_listener, relay, key, expected):
    requested = asyncio.Event()

    async def request_temperatures():
        requested.set()
        await network.send(bytearray(BUS_ACTIVE))

    network, address = await start_listener(
        {"relay": relay, "auth": True, "auth_key": "test-key"},
        request_temperatures=request_temperatures,
    )
    async with connect(address) as (reader, writer):
        await send(writer, key)
        if expected:
            await receive(reader, BUS_ACTIVE)
        else:
            writer.write_eof()
            assert await asyncio.wait_for(reader.read(), TIMEOUT) == b""
        assert requested.is_set() == expected


async def test_fragmented_frame_and_invalid_frame_recovery(start_listener):
    _, address = await start_listener()
    packets = asyncio.Queue()

    def received(client, packet):
        packets.put_nowait(bytes(packet))

    with on_tcp_receive.connected_to(received):
        async with connect(address) as (_, writer):
            # The first complete frame is a barrier: the next frame is still incomplete.
            await send(writer, OTHER_SCAN + SCAN[:3])
            assert await asyncio.wait_for(packets.get(), TIMEOUT) == OTHER_SCAN
            assert packets.empty()
            await send(writer, SCAN[3:] + BAD_CHECKSUM + OTHER_SCAN)
            assert await asyncio.wait_for(packets.get(), TIMEOUT) == SCAN
            assert await asyncio.wait_for(packets.get(), TIMEOUT) == OTHER_SCAN
            assert packets.empty()


@pytest.mark.parametrize("framing", [
    pytest.param("split", marks=pytest.mark.xfail(
        strict=True, raises=AssertionError, reason="Authentication rejects the first partial read",
    )),
    pytest.param("combined", marks=pytest.mark.xfail(
        strict=True, raises=asyncio.IncompleteReadError, reason="Authentication consumes the first Velbus frame with the key",
    )),
])
async def test_authentication_handles_stream_boundaries(start_listener, framing):
    async def status_request():
        await network.send(bytearray(BUS_ACTIVE))

    network, address = await start_listener(
        {"auth": True, "auth_key": "test-key", "request_interface_status": True},
        request_interface_status=status_request,
    )
    packets = asyncio.Queue()

    def received(client, packet):
        packets.put_nowait(bytes(packet))

    with on_tcp_receive.connected_to(received):
        async with connect(address) as (reader, writer):
            if framing == "split":
                await send(writer, b"test-")
                try:
                    data = await asyncio.wait_for(reader.read(1), 0.15)
                except asyncio.TimeoutError:
                    pass
                else:
                    assert data != b"", "Server closed before receiving the rest of the key"
                    pytest.fail("Server sent data before receiving the rest of the key")
                await send(writer, b"key")
                await receive(reader, BUS_ACTIVE)
                await send(writer, SCAN)
            else:
                await send(writer, b"test-key" + SCAN)
                await receive(reader, BUS_ACTIVE)
            assert await asyncio.wait_for(packets.get(), TIMEOUT) == SCAN


async def test_relay_waits_for_authentication(start_listener, caplog):
    ready = asyncio.Event()

    async def status_request():
        ready.set()

    network, address = await start_listener(
        {"auth": True, "auth_key": "test-key", "request_interface_status": True},
        request_interface_status=status_request,
    )
    caplog.set_level("INFO", logger="__main__.velbustcp.lib.connection.tcp.client")
    async with connect(address) as (reader, writer):
        peer = writer.get_extra_info("sockname")
        # A barrier client proves the first connection is registered before testing its relay.
        async with connect(address) as (_, barrier):
            await send(barrier, b"test-key")
            await asyncio.wait_for(ready.wait(), TIMEOUT)
            assert f"Starting client connection for {peer}" in caplog.messages
            ready.clear()
            await network.send(bytearray(SCAN))
            await send(writer, b"test-key")
            await asyncio.wait_for(ready.wait(), TIMEOUT)
            await network.send(bytearray(BUS_ACTIVE))
            await receive(reader, BUS_ACTIVE)


async def test_echo_suppression_and_peer_disconnect(start_listener):
    network, address = await start_listener()
    packets = asyncio.Queue()
    closed = asyncio.Queue()

    def received(client, packet):
        packets.put_nowait((client.address(), bytes(packet)))

    def disconnected(client):
        closed.put_nowait(client.address())

    with on_tcp_receive.connected_to(received), on_client_close.connected_to(disconnected):
        async with connect(address) as (origin_reader, origin):
            async with connect(address) as (peer_reader, peer):
                origin_address = origin.get_extra_info("sockname")
                peer_address = peer.get_extra_info("sockname")
                await send(origin, SCAN)
                await send(peer, OTHER_SCAN)
                assert {await asyncio.wait_for(packets.get(), TIMEOUT) for _ in range(2)} == {
                    (origin_address, SCAN), (peer_address, OTHER_SCAN),
                }
                await network.send(bytearray(SCAN))
                await receive(peer_reader, SCAN)
                await network.send(bytearray(BUS_ACTIVE))
                await receive(origin_reader, BUS_ACTIVE)
                await receive(peer_reader, BUS_ACTIVE)
                await network.send(bytearray(SCAN))
                await receive(origin_reader, SCAN)
                await receive(peer_reader, SCAN)
            assert await asyncio.wait_for(closed.get(), TIMEOUT) == peer_address
            await network.send(bytearray(BUS_ACTIVE))
            await receive(origin_reader, BUS_ACTIVE)
        assert await asyncio.wait_for(closed.get(), TIMEOUT) == origin_address
        assert closed.empty()


async def test_broadcast_across_listeners_respects_relay(start_listener):
    relay, relay_address = await start_listener()
    ingress_only, ingress_address = await start_listener({"relay": False})
    manager = NetworkManager()
    manager.add_network(relay)
    manager.add_network(ingress_only)
    packets = asyncio.Queue()

    def received(client, packet):
        packets.put_nowait(bytes(packet))

    with on_tcp_receive.connected_to(received):
        async with connect(relay_address) as (reader, writer):
            async with connect(ingress_address) as (ingress_reader, ingress_writer):
                await send(writer, OTHER_SCAN)
                assert await asyncio.wait_for(packets.get(), TIMEOUT) == OTHER_SCAN
                await send(ingress_writer, SCAN)
                assert await asyncio.wait_for(packets.get(), TIMEOUT) == SCAN
                await manager.send(bytearray(BUS_ACTIVE))
                await receive(reader, BUS_ACTIVE)
                with pytest.raises(asyncio.TimeoutError):
                    await asyncio.wait_for(ingress_reader.read(1), 0.15)


async def test_bind_failure_does_not_activate_listener():
    async with await asyncio.start_server(lambda reader, writer: writer.close(), "127.0.0.1", 0) as occupied:
        host, port = occupied.sockets[0].getsockname()
        network = Network(NetworkSettings.parse({"host": host, "port": port}))
        with pytest.raises(OSError):
            await network.start()
        assert not network.is_active()


async def test_stopped_listener_refuses_new_connections(start_listener):
    network, address = await start_listener()
    async with connect(address):
        assert network.is_active()
    await asyncio.wait_for(network.stop(), TIMEOUT)
    assert not network.is_active()
    with pytest.raises(ConnectionRefusedError):
        async with connect(address):
            pytest.fail("The stopped listener accepted a new connection")
