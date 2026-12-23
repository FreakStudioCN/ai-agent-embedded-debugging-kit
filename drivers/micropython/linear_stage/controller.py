"""XIAO ESP32S3集成式滑台控制板。

GPIO1=ENA、GPIO2=DIR、GPIO3=PUL，上电均高；GPIO8继电器默认断开。
ENA实际低电平允许运动，高电平用于短时制动，不能统一取反。
dir=0右（GPIO2高）、dir=1左（GPIO2低）；PUL空闲高、低脉冲10us。
限位后先结束脉冲输出，再制动100ms，最后断开继电器。
输入外部上拉、触发低；编码器计数尚未标定为毫米位置。
三路接近开关下降沿中断锁存事件，主循环执行限位停机及制动。
发脉冲期间编码器计数连续200ms不变时停机，检测时长可配置。
"""

import time


DEFAULT_FREQUENCY_HZ = 8000
BRAKE_MS = 100
ENCODER_FILTER_NS = 1000
LIMIT_RELEASE_MS = 10
# 第一套线轨，16 细分。仅用于离开限位和整段运动的传感器检查。
RELEASE_PULSES = 1600
MID_CHECK_PULSES = 120000
REVERSE_COUNTS = 8
# 2026-12-21 第一套线轨，右端为零。中位两侧的进入沿不同。
MID_COUNTS = (83900, 75700)
LEFT_COUNTS = 142800


class LinearStage:
    """move() blocks; start_move() requires frequent update() calls.

    Importing does not configure GPIO. Construction leaves motor power off.
    update() returns True while busy; stop() stops before returning.
    """

    def __init__(self, encoder_timeout_ms=200):
        if type(encoder_timeout_ms) is not int or encoder_timeout_ms <= 0:
            raise ValueError('encoder_timeout_ms must be a positive integer')
        from machine import Encoder, Pin
        from esp32 import RMT

        self._Pin = Pin
        self._RMT = RMT
        self.encoder_timeout_ms = encoder_timeout_ms
        self.relay = Pin(8, Pin.OUT, value=0)
        self.pulse = Pin(3, Pin.OUT, value=1)
        self.direction = Pin(2, Pin.OUT, value=1)
        self.ena = Pin(1, Pin.OUT, value=1)
        self.left = Pin(4, Pin.IN, pull=None)
        self.home = Pin(5, Pin.IN, pull=None)
        self.right = Pin(6, Pin.IN, pull=None)
        self.enc_a = Pin(44, Pin.IN, pull=None)
        self.enc_b = Pin(7, Pin.IN, pull=None)
        self._state = 'idle'
        self._reason = None
        self._rmt = None
        self._active = False
        self._active_pulses = 0
        self._sent = 0
        self._requested = 0
        self._dir = 0
        self._frequency_hz = DEFAULT_FREQUENCY_HZ
        self._start_encoder = 0
        self._home_seen = False
        self._zero = None
        self._homing = False
        self._mid_count = None
        self._end_count = None
        self._limit_event = None
        self._irq_pins = (self.left, self.home, self.right)
        self._encoder = Encoder(0, self.enc_a, self.enc_b, phases=4,
                                filter_ns=ENCODER_FILTER_NS)
        try:
            for pin in self._irq_pins:
                pin.irq(trigger=Pin.IRQ_FALLING, handler=self._proximity_edge)
        except BaseException:
            self.deinit()
            raise

    @property
    def busy(self):
        return self._state in ('starting', 'running')

    @property
    def encoder_count(self):
        return self._encoder.value()

    def _proximity_edge(self, pin):
        if not self.busy:
            return
        if pin is self.home:
            if not self._home_seen:
                self._mid_count = self.encoder_count
            self._home_seen = True
        elif pin is self._target_limit:
            if self._limit_event is None:
                self._limit_event = 'limit'
            if self._end_count is None:
                self._end_count = self.encoder_count
        else:
            self._opposite_edge()

    def _opposite_edge(self):
        # Only a limit already active at departure can bounce on release.
        now = time.ticks_ms()
        if (self._opposite_cleared or self._state != 'running' or
                (self._release_since is not None and
                 time.ticks_diff(now, self._release_since) >= LIMIT_RELEASE_MS)):
            self._limit_event = 'opposite_limit'
        else:
            self._release_since = None
            if self._bounce_since is None:
                self._bounce_since = now

    def _check_release(self):
        if self._limit_event:
            return
        high = self._opposite_limit.value()
        if self._opposite_cleared:
            if not high:
                self._limit_event = 'opposite_limit'
            return
        now = time.ticks_ms()
        if self._bounce_since is not None:
            elapsed = time.ticks_diff(now, self._bounce_since)
            if elapsed >= 2 * LIMIT_RELEASE_MS or (not high and elapsed >= LIMIT_RELEASE_MS):
                self._limit_event = 'opposite_limit'
                return
        since = self._release_since
        if high:
            if since is None:
                self._release_since = now
            elif time.ticks_diff(now, since) >= LIMIT_RELEASE_MS and self._release_since == since:
                self._opposite_cleared = True
                self._bounce_since = None
        elif since is not None:
            self._opposite_edge()

    def read_inputs(self):
        """Return active flags after board input level conversion."""
        return {'left': self.left.value() == 0,
                'home': self.home.value() == 0,
                'right': self.right.value() == 0}

    def get_status(self):
        count = self.encoder_count
        zero = self._zero
        mid = self._mid_count
        end = self._end_count
        return {'state': self._state, 'busy': self.busy,
                'homing': self._homing, 'homed': zero is not None,
                'position': None if zero is None else count - zero,
                'mid_encoder': mid, 'limit_encoder': end,
                'mid_error': None if zero is None or mid is None else
                mid - zero - MID_COUNTS[self._dir],
                'limit_error': None if zero is None or end is None else
                end - zero - (LEFT_COUNTS if self._dir else 0),
                'reason': self._limit_event or self._reason, 'pulses': self._sent,
                'requested_pulses': self._requested,
                'pending_pulses': self._active_pulses,
                'dir': self._dir, 'frequency_hz': self._frequency_hz,
                'encoder_timeout_ms': self.encoder_timeout_ms,
                'encoder': count, 'encoder_delta': count - self._start_encoder,
                'encoder_filter_ns': ENCODER_FILTER_NS,
                # PCNT does not report individual edges or invalid transitions.
                'encoder_a_edges': None, 'encoder_b_edges': None,
                'encoder_invalid': None,
                'home_seen': self._home_seen, 'inputs': self.read_inputs(),
                'relay_on': self.relay.value() == 1}

    def reset_encoder(self, value=0):
        """Set a count reference while idle; this does not perform homing."""
        if self.busy:
            raise RuntimeError('stage is moving')
        if type(value) is not int:
            raise ValueError('encoder value must be an integer')
        self._encoder.value(value)
        self._start_encoder = value
        self._zero = None
        self._mid_count = self._end_count = None

    def seek_zero(self, pulses, report=None):
        """Approach the motor end from a released switch, at most pulses steps."""
        if self.busy or self._state == 'closed':
            raise RuntimeError('stage is moving or closed')
        self._zero = None
        if not self.right.value():
            raise RuntimeError('release right limit before homing')
        self._homing = True
        try:
            result = self.move(pulses, 0, 1000, report)
            if (result['state'] == 'limit' and self._sent and
                    self._end_count is not None and self._end_count < self._start_encoder):
                for i in range(LIMIT_RELEASE_MS + 1):
                    if self.right.value() or not self.left.value() or not self.home.value():
                        break
                    if i == LIMIT_RELEASE_MS:
                        self._zero = self.encoder_count
                    else:
                        time.sleep_ms(1)
            if self._zero is None and result['state'] in ('limit', 'complete'):
                self._state = self._reason = 'homing_failed'
        finally:
            self._homing = False
        return self.get_status()

    def start_move(self, pulses, dir=0, frequency_hz=DEFAULT_FREQUENCY_HZ):
        if self.busy or self._state == 'closed':
            raise RuntimeError('stage is moving or closed')
        if type(pulses) is not int or pulses <= 0 or dir not in (0, 1):
            raise ValueError('positive integer pulses and dir=0/1 required')
        if type(frequency_hz) is not int or not 50 <= frequency_hz <= 8000:
            raise ValueError('frequency_hz must be 50..8000')
        self._requested = pulses
        self._sent = 0
        self._dir = dir
        self._frequency_hz = frequency_hz
        self._reason = None
        self._start_encoder = self.encoder_count
        self._target_limit = self.right if dir == 0 else self.left
        self._opposite_limit = self.left if dir == 0 else self.right
        self._opposite_cleared = self._opposite_limit.value() == 1
        self._from_limit = not self._opposite_cleared
        self._release_since = None
        self._bounce_since = None
        self._limit_event = None
        self._mid_count = self._end_count = None
        self._home_seen = self.home.value() == 0
        at_target = not self._target_limit.value()
        if self._from_limit + self._home_seen + at_target > 1:
            self._finish('sensor_conflict')
            return self.get_status()
        if at_target:
            self._finish('limit')
            return self.get_status()
        try:
            self.direction.value(1 - dir)
            self.pulse.value(1)
            self.ena.value(0)
            self.relay.value(1)
            self._ready_at = time.ticks_add(time.ticks_ms(), 500)
            self._state = 'starting'
            return self.get_status()
        except BaseException:
            self._finish('error')
            raise

    def update(self):
        """Service one finite RMT batch without waiting for its completion."""
        if not self.busy:
            return False
        try:
            if not self._home_seen and self.home.value() == 0:
                self._proximity_edge(self.home)
            if self._target_limit.value() == 0:
                self._proximity_edge(self._target_limit)
            self._check_release()
            if self._state == 'running' and self._reason is None:
                now = time.ticks_ms()
                count = self.encoder_count
                advance = count - self._furthest if self._dir else self._furthest - count
                if advance > 0:
                    self._furthest = count
                elif advance < -REVERSE_COUNTS:
                    self._reason = 'encoder_reversed'
                if count != self._last_encoder:
                    self._last_encoder = count
                    self._encoder_changed_at = now
                elif time.ticks_diff(now, self._encoder_changed_at) >= self.encoder_timeout_ms:
                    self._reason = 'encoder_stalled'
            if self._active:
                if not self._rmt.wait_done(timeout=0):
                    if time.ticks_diff(time.ticks_ms(), self._batch_started_at) >= 50:
                        self._finish('rmt_timeout')
                        return False
                    return True
                self._sent += self._active_pulses
                self._active_pulses = 0
                self._active = False
            if self._reason is None:
                if ((not self._opposite_cleared and self._home_seen) or
                        (self._limit_event == 'limit' and (
                            not self._opposite_limit.value() or not self.home.value()))):
                    self._reason = 'sensor_conflict'
                elif not self._opposite_cleared and self._sent >= RELEASE_PULSES:
                    self._reason = 'release_timeout'
                elif self._from_limit and not self._home_seen and (
                        self._sent >= MID_CHECK_PULSES or self._limit_event == 'limit'):
                    self._reason = 'middle_missing'
            if self._limit_event or self._reason is not None:
                self._finish(self._reason)
                return False
            if self._bounce_since is not None:
                return True
            if self._sent == self._requested:
                self._finish('complete')
                return False
            if self._state == 'starting':
                if time.ticks_diff(time.ticks_ms(), self._ready_at) < 0:
                    return True
                self._start_encoder = self.encoder_count
                self._rmt = self._RMT(0, pin=self.pulse, clock_div=80, idle_level=1)
                self._last_encoder = self._start_encoder
                self._furthest = self._start_encoder
                self._encoder_changed_at = time.ticks_ms()
                self._state = 'running'
            start_hz = min(200, self._frequency_hz)
            hz = start_hz + (self._frequency_hz - start_hz) * min(self._sent, 400) // 400
            batch = min(max(1, min(8, hz // 1000)), self._requested - self._sent)
            if not self._opposite_cleared:
                batch = min(batch, RELEASE_PULSES - self._sent)
            period_us = (1000000 + hz // 2) // hz
            if self._limit_event or self._reason is not None:
                self._finish(self._reason)
                return False
            if self._bounce_since is not None:
                return True
            self._active_pulses = batch
            self._active = True
            self._batch_started_at = time.ticks_ms()
            self._rmt.write_pulses((10, period_us - 10) * batch, 0)
            return True
        except BaseException:
            self._finish('error')
            raise

    def _finish(self, reason):
        brake = False
        try:
            self._state = 'stopping'
            brake = self._limit_event is not None or reason in ('limit', 'opposite_limit')
            if reason in (None, 'complete', 'limit') and self._limit_event:
                reason = self._limit_event
            self._state = reason
            if reason not in ('complete', 'limit'):
                self._zero = None
            self._reason = reason
            self._limit_event = None
            if reason in ('rmt_timeout', 'error'):
                self.relay.value(0)
            if self._rmt is not None:
                self._rmt.deinit()
        finally:
            self._rmt = None
            self._active = False
            self._active_pulses = 0
            try:
                self.pulse.init(self._Pin.OUT, value=1)
                self.ena.value(1)
                if brake and reason not in ('error', 'rmt_timeout') and self.relay.value():
                    time.sleep_ms(BRAKE_MS)
            finally:
                self.relay.value(0)

    def stop(self):
        """Stop new pulses, finish the pending batch, then power off."""
        if self.busy:
            if self._reason is None:
                self._reason = 'stopped'
            try:
                while self.update():
                    time.sleep_us(50)
            finally:
                if self.busy:
                    self._finish('stopped')
        return self.get_status()

    def move(self, pulses, dir=0, frequency_hz=DEFAULT_FREQUENCY_HZ, report=None):
        """Blocking move; returned counts are feedback, not millimetres."""
        if self.busy:
            raise RuntimeError('stage is moving or closed')
        try:
            self.start_move(pulses, dir, frequency_hz)
            last = time.ticks_ms()
            mid = None
            while self.update():
                if (report is not None and not self._limit_event and
                        (self._mid_count != mid or time.ticks_diff(time.ticks_ms(), last) >= 1000)):
                    mid = self._mid_count
                    report(self.get_status())
                    last = time.ticks_ms()
                time.sleep_us(50)
        except BaseException:
            if self.busy:
                self._finish('error')
            raise
        return self.get_status()

    def deinit(self):
        if self._state == 'closed':
            return
        try:
            if self.busy:
                self.stop()
        finally:
            self._state = 'closed'
            try:
                for pin in self._irq_pins:
                    pin.irq(handler=None)
            finally:
                self._encoder.deinit()
