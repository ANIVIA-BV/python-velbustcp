PRIORITY_HIGH = 0xF8
PRIORITY_FIRMWARE = 0xF9
PRIORITY_LOW = 0xFB
PRIORITY_THIRDPARTY = 0xFA
PRIORITIES = [PRIORITY_FIRMWARE, PRIORITY_HIGH, PRIORITY_LOW, PRIORITY_THIRDPARTY]

COMMAND_BUS_OFF = 0x09
COMMAND_BUS_ACTIVE = 0x0A
COMMAND_BUS_BUFFERFULL = 0x0B
COMMAND_BUS_BUFFERREADY = 0x0C
COMMAND_INTERFACE_STATUS_REQUEST = 0x0E
COMMAND_SENSOR_TEMPERATURE_REQUEST = 0xE5
TEMPERATURE_AUTOSEND_NO_CHANGE = 0x00
COMMAND_MODULE_TYPE = 0xFF

TEMPERATURE_MODULE_TYPES = frozenset({
    # Modules with a TemperatureChannel and support for the E5/E6 messages.
    0x0C, 0x0E, 0x1E, 0x1F, 0x20, 0x21, 0x23, 0x25, 0x28, 0x2C, 0x2D, 0x31,
    0x34, 0x35, 0x36, 0x37, 0x38, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x47,
    0x4F, 0x50, 0x51, 0x52, 0x53, 0x54, 0x55, 0x56, 0x57, 0x59, 0x5C, 0x5D, 0x5F,
})

MAX_BUFFER_LENGTH = 292  # 292 full-sized velbus-packets (14 bytes), so 4096 bytes.

# Magic packet numbers
STX = 0x0F
ETX = 0x04
LENGTH_MASK = 0x0F
RTR_FLAG = 0x40
HEADER_LENGTH = 4       # Header: [STX, priority, address, RTR+data length]
MAX_DATA_AMOUNT = 8     # Maximum amount of data bytes in a packet
MIN_PACKET_LENGTH = 6   # Smallest possible packet: [STX, priority, address, RTR+data length, CRC, ETC]

# Serial
SEND_DELAY = 0.05  # The minimum required time between consecutive bus writes, in seconds
READ_DELAY = 0.01
DEFAULT_TEMPERATURE_POLL_INTERVAL_SECONDS = 300
TEMPERATURE_DISCOVERY_SCAN_DELAY = 0.1  # Seconds between address probes.
PRODUCT_IDS = ['VID:PID=10CF:0B1B', 'VID:PID=10CF:0516', 'VID:PID=10CF:0517', 'VID:PID=10CF:0518', 'VID:PID=10CF:0B1C']
