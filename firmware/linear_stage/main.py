"""集成式线轨控制板：电平约定与限位停止顺序。

ENA=GPIO1、DIR=GPIO2、PUL=GPIO3；上电高电平为空闲逻辑0。
上电三路GPIO为高、继电器GPIO8为低，不自动运动。
方向参数0向右（GPIO2高）、1向左（GPIO2低）。
实测GPIO1低允许运动、高用于短时制动，不能对ENA套用通用取反公式。
PUL空闲高，低脉冲宽10us；默认8000Hz，实际电机转速尚未测量。
限位停止：先停止RMT脉冲、PUL恢复高，再将GPIO1置高保持100ms；
随后断开继电器。锁轴期间不得继续发脉冲或长期通电。
"""

import time
from machine import Pin
from esp32 import RMT


PULSES_PER_REV = 3200
MAX_RPM = 300
DEFAULT_FREQUENCY_HZ = MAX_RPM * PULSES_PER_REV // 120
BRAKE_MS = 100

pulse = Pin(3, Pin.OUT, value=1)
direction = Pin(2, Pin.OUT, value=1)
ena = Pin(1, Pin.OUT, value=1)
relay = Pin(8, Pin.OUT, value=0)
left = Pin(4, Pin.IN, pull=None)
home = Pin(5, Pin.IN, pull=None)
right = Pin(6, Pin.IN, pull=None)
enc_a = Pin(44, Pin.IN, pull=None)
enc_b = Pin(7, Pin.IN, pull=None)

encoder_count = 0
encoder_a_edges = 0
encoder_b_edges = 0
encoder_invalid = 0
_encoder_state = (enc_a.value() << 1) | enc_b.value()
_encoder_lut = (0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0)
_stop_requested = False


def _encoder_edge(pin):
    global _encoder_state, encoder_count, encoder_a_edges
    global encoder_b_edges, encoder_invalid
    new = (enc_a.value() << 1) | enc_b.value()
    changed = _encoder_state ^ new
    if changed:
        encoder_count += _encoder_lut[(_encoder_state << 2) | new]
        encoder_a_edges += bool(changed & 2)
        encoder_b_edges += bool(changed & 1)
        encoder_invalid += changed == 3
        _encoder_state = new


enc_a.irq(trigger=Pin.IRQ_RISING | Pin.IRQ_FALLING, handler=_encoder_edge)
enc_b.irq(trigger=Pin.IRQ_RISING | Pin.IRQ_FALLING, handler=_encoder_edge)


def stop():
    global _stop_requested
    _stop_requested = True


def _limit_brake():
    """Called with RMT stopped; keep pulses inactive throughout braking."""
    global _stop_requested
    _stop_requested = True
    pulse.init(Pin.OUT, value=1)
    ena.value(1)
    try:
        time.sleep_ms(BRAKE_MS)
    finally:
        relay.value(0)
        ena.value(1)


def move(pulses, dir=0, frequency_hz=DEFAULT_FREQUENCY_HZ):
    """Finite move; dir=0 is right, dir=1 is left; encoder counts are feedback only."""
    global _stop_requested, _encoder_state
    if dir not in (0, 1) or pulses <= 0:
        raise ValueError('dir must be 0/1 and pulses must be positive')
    if not 50 <= frequency_hz <= DEFAULT_FREQUENCY_HZ:
        raise ValueError('frequency_hz must be 50..8000')
    target_limit = right if dir == 0 else left
    opposite_limit = left if dir == 0 else right
    if target_limit.value() == 0:
        _limit_brake()
        return {'pulses': 0, 'reason': 'limit', 'encoder': encoder_count}
    _stop_requested = False
    _encoder_state = (enc_a.value() << 1) | enc_b.value()
    enc_a.irq(trigger=Pin.IRQ_RISING | Pin.IRQ_FALLING, handler=_encoder_edge)
    enc_b.irq(trigger=Pin.IRQ_RISING | Pin.IRQ_FALLING, handler=_encoder_edge)
    direction.value(1 - dir)
    pulse.value(1)
    ena.value(0)
    relay.value(1)
    rmt = None
    sent = 0
    reason = 'complete'
    opposite_cleared = opposite_limit.value() == 1
    home_seen = home.value() == 0
    start_encoder = encoder_count
    start_invalid = encoder_invalid
    try:
        time.sleep_ms(500)
        start_encoder = encoder_count
        start_invalid = encoder_invalid
        rmt = RMT(0, pin=pulse, clock_div=80, idle_level=1)
        batch_size = max(1, min(8, frequency_hz // 1000))
        while sent < pulses:
            if target_limit.value() == 0:
                reason = 'limit'
                break
            if opposite_limit.value() == 1:
                opposite_cleared = True
            elif opposite_cleared:
                reason = 'opposite_limit'
                break
            if _stop_requested:
                reason = 'stopped'
                break
            home_seen |= home.value() == 0
            batch = min(batch_size, pulses - sent)
            start_hz = min(200, frequency_hz)
            hz = start_hz + (frequency_hz - start_hz) * min(sent, 400) // 400
            period_us = (1000000 + hz // 2) // hz
            rmt.write_pulses((10, period_us - 10) * batch, 0)
            limit_seen = False
            while not rmt.wait_done(timeout=0):
                limit_seen |= target_limit.value() == 0
                home_seen |= home.value() == 0
                if opposite_limit.value() == 1:
                    opposite_cleared = True
                elif opposite_cleared:
                    reason = 'opposite_limit'
                time.sleep_us(50)
            sent += batch
            if limit_seen:
                reason = 'limit'
                break
            if reason == 'opposite_limit':
                break
    finally:
        try:
            if rmt is not None:
                rmt.deinit()
        finally:
            pulse.init(Pin.OUT, value=1)
            try:
                if reason in ('limit', 'opposite_limit'):
                    _limit_brake()
            finally:
                relay.value(0)
                ena.value(1)
    time.sleep_ms(200)
    return {'pulses': sent, 'reason': reason, 'encoder': encoder_count,
            'encoder_delta': encoder_count - start_encoder,
            'encoder_invalid': encoder_invalid - start_invalid,
            'home_seen': home_seen}
