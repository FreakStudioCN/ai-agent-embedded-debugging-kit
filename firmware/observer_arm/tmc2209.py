"""V985 single-wire UART setup while the shared driver enable is high."""
import sys
from machine import Pin, UART, mem32
from time import ticks_ms, ticks_diff, sleep_ms, sleep_us

if __name__ != '_t22_ram':
    from t22_config import TMC_IO, IRUN, IHOLD


# ESP32-C3 GPIO6 pad and output matrix, UART1 TX signal 9.
_GPIO6_PAD = 0x6000408C
_GPIO6_OUT = 0x6000456C
_GCONF = 0x00
_IFCNT = 0x02
_IOIN = 0x06
_IHOLD_IRUN = 0x10
_TPWMTHRS = 0x13
_CHOPCONF = 0x6C


def _tmc_crc(data):
    crc = 0
    for byte in data:
        for _ in range(8):
            feedback = (crc >> 7) ^ (byte & 1)
            crc = (crc << 1) & 255
            if feedback:
                crc ^= 7
            byte >>= 1
    return crc


def _tmc_reg(uart, addr, reg, value=None):
    if value is None:
        frame = bytes((5, addr, reg))
    else:
        frame = bytes((5, addr, reg | 0x80)) + value.to_bytes(4, 'big')
    frame += bytes((_tmc_crc(frame),))
    # Allow the driver to release PDN_UART after its reply (four bit times).
    sleep_us(500)
    if uart.write(frame) != len(frame):
        raise OSError('tmc_tx')
    uart.flush()
    # GPIO6 receives our own transmission before the driver reply.
    expected = len(frame) + (8 if value is None else 0)
    started = ticks_ms()
    while uart.any() < expected:
        if ticks_diff(ticks_ms(), started) >= 40:
            raise OSError('tmc_timeout')
        sleep_ms(1)
    if uart.read(len(frame)) != frame:
        raise OSError('tmc_echo')
    if value is not None:
        sleep_ms(1)
        return
    reply = uart.read(8)
    if (not reply or len(reply) != 8 or reply[:3] != bytes((5, 255, reg))
            or _tmc_crc(reply[:7]) != reply[7]):
        raise OSError('tmc_reply')
    return int.from_bytes(reply[3:7], 'big')


def _configure_axis(addr, active):
    """Configure one powered, disabled V985 at standstill. No OTP writes."""
    if sys.implementation._build != 'ESP32_GENERIC_C3' or TMC_IO != 6:
        raise OSError('tmc_board')
    pad = Pin(TMC_IO, Pin.OPEN_DRAIN, Pin.PULL_UP, value=1)
    uart = None
    try:
        uart = UART(1, baudrate=19200, bits=8, parity=None, stop=1,
                    tx=TMC_IO, rx=TMC_IO, timeout=10, timeout_char=3)
        route = mem32[_GPIO6_OUT]
        if route != 9:
            raise OSError('tmc_mux')
        # Pin.init restores GPIO output routing. Reconnect TX with open drain.
        pad.init(Pin.OPEN_DRAIN, Pin.PULL_UP, value=1)
        mem32[_GPIO6_OUT] = route
        sleep_ms(2)
        if not (mem32[_GPIO6_PAD] & 4) or not pad():
            raise OSError('tmc_bus')
        uart.read()
        pins = _tmc_reg(uart, addr, _IOIN)
        if pins >> 24 != 0x21 or (pins & 0x18D) != (addr << 2 | 1):
            raise OSError('tmc_inputs')
        count = _tmc_reg(uart, addr, _IFCNT)
        # PDN_DISABLE, MSTEP_REG_SELECT, StealthChop with SPREAD low.
        gconf = (_tmc_reg(uart, addr, _GCONF) | 0xC0) & ~4
        # MRES=4 (16 microsteps), INTPOL=1 (256), retain chopper timing.
        chop = (_tmc_reg(uart, addr, _CHOPCONF) & ~(15 << 24)) | (0x14 << 24)
        writes = 3
        # Shared EN: TOFF=0 isolates unused axes before enabling the board.
        if not active:
            chop &= ~15
        else:
            # External R110, internal reference, 180 mV range: 0.306/0.153 A RMS.
            gconf &= ~3
            chop |= 1 << 17
            _tmc_reg(uart, addr, _IHOLD_IRUN, (4 << 16) | (IRUN << 8) | IHOLD)
            writes += 1
        _tmc_reg(uart, addr, _GCONF, gconf)
        _tmc_reg(uart, addr, _CHOPCONF, chop)
        _tmc_reg(uart, addr, _TPWMTHRS, 0)
        after = _tmc_reg(uart, addr, _IFCNT)
        g = _tmc_reg(uart, addr, _GCONF)
        c = _tmc_reg(uart, addr, _CHOPCONF)
        if ((after - count) & 255) != writes or g != gconf or c != chop or bool(c & 15) != active:
            raise OSError('tmc_verify')
        return pins, count, after, g, c
    finally:
        try:
            if uart is not None:
                uart.deinit()
        finally:
            pad.init(Pin.IN, Pin.PULL_UP)
