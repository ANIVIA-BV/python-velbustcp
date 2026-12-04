import asyncio
from contextlib import suppress
import logging

import serial_asyncio_fast

from velbustcp.lib import consts
from velbustcp.lib.packet.handlers.busstatus import BusStatus
from velbustcp.lib.packet.packetparser import PacketParser
from velbustcp.lib.settings.serial import SerialSettings
from velbustcp.lib.connection.serial.factory import set_serial_settings, find_port
from velbustcp.lib.connection.serial.serialprotocol import VelbusSerialProtocol
from velbustcp.lib.connection.serial.writerthread import WriterThread
from velbustcp.lib.signals import on_bus_receive, on_bus_fault


class Bus:
    def __init__(self, options: SerialSettings):
        """Initialises a bus connection."""
        self.__logger = logging.getLogger("__main__." + __name__)
        self.__options = options
        self.__bus_status: BusStatus = BusStatus()
        self.__do_reconnect: bool = False
        self.__connected: bool = False

        on_bus_receive.connect(self.handle_on_bus_receive)
        on_bus_fault.connect(self.handle_on_bus_fault)

    async def __reconnect(self):
        """Reconnects until active."""
        self.__logger.info("Attempting to connect")
        while self.__do_reconnect and not self.is_active():
            try:
                await self.__start()
            except Exception:
                self.__logger.exception("Couldn't create bus connection, waiting 5 seconds")
                await asyncio.sleep(5)

    def is_active(self) -> bool:
        """Returns whether or not the serial connection is active."""
        return self.__connected

    async def ensure(self):
        """Ensures that a connection with the bus is established."""
        if self.is_active() or self.__do_reconnect:
            return
        self.__do_reconnect = True
        await self.__reconnect()

    async def __start(self):
        """Starts up the serial communication if the serial connection is not yet active."""
        if self.is_active():
            return

        self.__port = find_port(options=self.__options)
        if not self.__port:
            raise ValueError("Couldn't find a port to open communication on")

        settings = set_serial_settings()
        self.__transport, self.__protocol = await serial_asyncio_fast.create_serial_connection(
            asyncio.get_event_loop(), VelbusSerialProtocol, url=self.__port, **settings
        )
        self.__connected = True

        writer = self.__writer = WriterThread(self.__transport)
        self.__logger.info("Serial connection active on port %s", self.__port)

        if not self.__options.temperature_addresses:
            await writer.run()
            return

        poll_task = asyncio.create_task(self.__poll_temperatures(writer))
        try:
            await writer.run()
        finally:
            poll_task.cancel()
            with suppress(asyncio.CancelledError):
                await poll_task

    async def stop(self):
        """Stops the serial communication if the serial connection is active."""
        self.__do_reconnect = False
        if not self.is_active():
            return

        self.__logger.info("Stopping serial connection")
        self.__connected = False

        if self.__transport:
            self.__transport.close()

        if self.__writer:
            await self.__writer.close()

    async def send(self, packet: bytearray):
        """Queues a packet to be sent on the serial connection."""
        if self.is_active():
            await self.__writer.queue(packet)

    async def request_interface_status(self) -> None:
        """Ask the serial interface for its current bus status without echoing the request."""
        await self.__queue_read_request(consts.PRIORITY_HIGH, 0x00, consts.COMMAND_INTERFACE_STATUS_REQUEST)

    async def request_temperatures(self) -> None:
        """Ask the configured modules for a reading without changing their reporting settings."""
        for address in self.__options.temperature_addresses:
            await self.__queue_read_request(consts.PRIORITY_LOW, address, consts.COMMAND_SENSOR_TEMPERATURE_REQUEST)

    async def __poll_temperatures(self, writer: WriterThread) -> None:
        """Start each serial session with a reading and refresh it periodically."""
        while writer.alive:
            await self.request_temperatures()
            await asyncio.sleep(self.__options.temperature_interval_seconds)

    async def __queue_read_request(self, priority: int, address: int, command: int) -> None:
        if not self.is_active():
            return

        packet = bytearray([consts.STX, priority, address, 0x01, command])
        packet.extend([PacketParser.checksum(packet), consts.ETX])
        await self.__writer.queue(packet, relay=False)

    def handle_on_bus_receive(self, sender, **kwargs):
        old_state = self.__bus_status.alive
        packet = kwargs["packet"]
        self.__bus_status.receive_packet(packet)

        if old_state == self.__bus_status.alive:
            return

        if self.__bus_status.active:
            self.__writer.unlock()
        else:
            self.__writer.lock()

    async def on_reconnection(self):
        await self.stop()
        await self.ensure()

    def handle_on_bus_fault(self, sender, **kwargs):
        if self.__do_reconnect and self.is_active():
            asyncio.create_task(self.on_reconnection())
