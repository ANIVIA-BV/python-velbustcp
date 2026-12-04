import asyncio
import logging
from typing import Dict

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
        self.__module_types: Dict[int, int] = {}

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
        self.__module_types.clear()
        writer = self.__writer = WriterThread(self.__transport)
        self.__connected = True
        self.__logger.info("Serial connection active on port %s", self.__port)

        tasks = []
        if self.__options.temperature_addresses or self.__options.temperature_autodiscover:
            tasks.append(asyncio.create_task(self.__poll_temperatures(writer)))
        if self.__options.temperature_autodiscover:
            tasks.append(asyncio.create_task(self.__scan_temperature_modules(writer)))
        try:
            await writer.run()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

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
        if self.is_active():
            await self.__queue_request(self.__writer, consts.PRIORITY_HIGH, 0x00, 0x01, bytes([consts.COMMAND_INTERFACE_STATUS_REQUEST]))

    async def request_temperatures(self) -> None:
        """Ask the configured and discovered modules for a reading."""
        if not self.is_active():
            return

        writer = self.__writer
        addresses = dict.fromkeys(self.__options.temperature_addresses)
        for address, module_type in self.__module_types.items():
            if module_type in consts.TEMPERATURE_MODULE_TYPES:
                addresses[address] = None
        for address in addresses:
            await self.__request_temperature(writer, address)

    async def __poll_temperatures(self, writer: WriterThread) -> None:
        """Start each serial session with a reading and refresh it periodically."""
        while writer.alive:
            await self.request_temperatures()
            await asyncio.sleep(self.__options.temperature_interval_seconds)

    async def __request_temperature(self, writer: WriterThread, address: int) -> None:
        data = bytes([consts.COMMAND_SENSOR_TEMPERATURE_REQUEST, consts.TEMPERATURE_AUTOSEND_NO_CHANGE])
        await self.__queue_request(writer, consts.PRIORITY_LOW, address, len(data), data)

    async def __queue_request(self, writer: WriterThread, priority: int, address: int, flags: int, data: bytes = b"") -> None:
        packet = bytearray([consts.STX, priority, address, flags, *data])
        packet.extend([PacketParser.checksum(packet), consts.ETX])
        await writer.queue(packet, relay=False)

    async def __scan_temperature_modules(self, writer: WriterThread) -> None:
        """Probe each unknown module address once per serial connection."""
        for address in range(1, 0xFF):
            if not writer.alive:
                return
            if address in self.__module_types:
                continue
            await self.__queue_request(writer, consts.PRIORITY_LOW, address, consts.RTR_FLAG)
            await asyncio.sleep(consts.TEMPERATURE_DISCOVERY_SCAN_DELAY)

    def __record_module_type(self, packet: bytearray) -> None:
        address = packet[2]
        flags = packet[3]
        if not 1 <= address < 0xFF or flags & consts.RTR_FLAG or (flags & consts.LENGTH_MASK) < 2:
            return
        if packet[4] != consts.COMMAND_MODULE_TYPE:
            return

        module_type = packet[5]
        previous_type = self.__module_types.get(address)
        self.__module_types[address] = module_type
        if (
            previous_type not in consts.TEMPERATURE_MODULE_TYPES
            and module_type in consts.TEMPERATURE_MODULE_TYPES
            and address not in self.__options.temperature_addresses
        ):
            self.__logger.info("Discovered temperature module at 0x%02X (type 0x%02X)", address, module_type)
            asyncio.create_task(self.__request_temperature(self.__writer, address))

    def handle_on_bus_receive(self, sender, **kwargs):
        old_state = self.__bus_status.alive
        packet = kwargs["packet"]
        if self.__options.temperature_autodiscover and self.is_active() and sender is self.__protocol:
            self.__record_module_type(packet)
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
