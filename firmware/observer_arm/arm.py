"""Observer arm V1.0. Copy as arm.py and call arm.serve() from USB REPL."""

import math
import select
import sys
from time import ticks_us, ticks_ms, ticks_diff, sleep_ms, sleep_us
from machine import Pin, PWM, UART, mem32

# 2026-12-10 U1 pad nets. Leave locked until the assembled board is checked.
CONFIRMED = False
STEP = (20, 7, 1)
DIR = (21, 9, 2)
LIMIT = (4, 3, 0)  # NC to ground
EN_N = 8
RELAY = 10
SERVO = 5
TMC_IO = 6  # A7-A9 to P4, 1.53k pull-up and 338 ohm series.
TMC_ADDR = (0, 1, 2)  # X/Y/Z via MS1 and MS2
# Each entry: (positive DIR level, min step, max step, max Hz).
# Unloaded X only, relative to a manual zero. DIR high defines positive here.
AXES = ((1, -16, 16, 20), None, None)
X_IRUN = 9
X_IHOLD = 4
# Per-axis seek: (signed step budget, timeout ms). Start at a known position.
HOME_DIR = (1, -1, -1)  # X upper, Y lower, Z base, positive DIR high
HOME_BACKOFF = 256
RESET_STEPS = (1020, 1900, 3640)
HOME_HZ = 125
SEEK = tuple((HOME_DIR[i] * max(3200, RESET_STEPS[i] + HOME_BACKOFF), 210000)
             for i in range(3))
# community_robot_arm v0.81 belt geometry. Verify dimensions, signed DIR
# levels and microsteps per output revolution before allowing G0/G1.
CALIBRATED = False
LOWER_MM, UPPER_MM, TOOL_MM = 120.0, 120.0, 54.0
REV_STEPS = (14400, 14400, 14400)
HOME_XYZ = (0.0, UPPER_MM + TOOL_MM, LOWER_MM)
# (frequency Hz, minimum us, maximum us, open us, close us)
GRIP = (50, 1000, 1500, 1500, 1000)
POWER_DELAY_MS = None  # measured VMOT settling time
START_HZ = 20
MAX_HZ = 200  # software ceiling for bring-up, not a motor rating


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


def _configure_axis(addr):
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
        if addr == TMC_ADDR[0]:
            # External R110, internal reference, 180 mV range: 0.306/0.153 A RMS.
            gconf &= ~3
            chop |= 1 << 17
            _tmc_reg(uart, addr, _IHOLD_IRUN, (4 << 16) | (X_IRUN << 8) | X_IHOLD)
            writes += 1
        _tmc_reg(uart, addr, _GCONF, gconf)
        _tmc_reg(uart, addr, _CHOPCONF, chop)
        _tmc_reg(uart, addr, _TPWMTHRS, 0)
        after = _tmc_reg(uart, addr, _IFCNT)
        g = _tmc_reg(uart, addr, _GCONF)
        c = _tmc_reg(uart, addr, _CHOPCONF)
        if ((after - count) & 255) != writes or g != gconf or c != chop:
            raise OSError('tmc_verify')
        return pins, count, after, g, c
    finally:
        try:
            if uart is not None:
                uart.deinit()
        finally:
            pad.init(Pin.IN, Pin.PULL_UP)


class BadNumber(Exception):
    pass


def _integer(token):
    try:
        return int(token)
    except ValueError:
        raise BadNumber


def inverse_kinematics(x, y, z):
    """Front elbow branch, relative X upper, Y lower, Z base steps."""
    a, b = LOWER_MM, UPPER_MM
    reach = math.sqrt(x*x + y*y) - TOOL_MM
    d2 = reach*reach + z*z
    elbow = (a*a + b*b - d2) / (2*a*b)
    if not (y >= 0 and reach > 0 and -140 <= z <= a + 30
            and -0.774944489 <= elbow <= 0.791436948):
        raise ValueError('workspace')
    low = math.atan2(reach, z) - math.acos((a*a + d2 - b*b) / (2*a*math.sqrt(d2)))
    angles = (low + math.pi / 2 - math.acos(elbow), low, math.atan2(x, y))
    return tuple(round(angles[i] * REV_STEPS[i] / (2 * math.pi)) for i in range(3))


def _target(line, start, feed):
    values = list(start) + [feed]
    seen = 0
    while line:
        axis = 'XYZF'.find(line[0])
        if axis < 0 or seen & (1 << axis):
            raise BadNumber
        seen |= 1 << axis
        end = 1
        while end < len(line) and line[end] in '+-0123456789.':
            end += 1
        try:
            value = float(line[1:end])
        except (ValueError, OverflowError):
            raise BadNumber
        if not -1000 <= value <= 1000:
            raise BadNumber
        values[axis] = value
        line = line[end:].lstrip()
    if not seen & 7 or not 5 <= values[3] <= 200:
        raise BadNumber
    return tuple(values[:3]), values[3]


class Arm:
    def __init__(self):
        self.confirmed = CONFIRMED is True
        self.state = 'stopped' if self.confirmed else 'locked'
        self.enabled = False
        self.pos = [None] * 3
        self.trip = self.live = 0
        self.job = self.rmt = self.pwm = None
        self.channel = -1
        self.pending = False
        self.seek = -1
        self.xyz = None
        self.feed = 5.0
        self.home_axis = -1
        self.home_mask = 0
        self.held_mask = 0
        self.home_timeout = 0
        self.coordinated = False
        self.reason = ''
        if self.confirmed:
            self.en = Pin(EN_N, Pin.OUT, value=1)
            self.power = Pin(RELAY, Pin.OUT, value=0)
            self.steps = [Pin(n, Pin.OUT, value=0) for n in STEP]
            self.dirs = [Pin(n, Pin.OUT, value=0) for n in DIR]
            self.servo = Pin(SERVO, Pin.OUT, value=0)
            self.inputs = [Pin(n, Pin.IN, Pin.PULL_UP) for n in LIMIT]
            for pin in self.inputs:
                pin.irq(self._edge, Pin.IRQ_RISING)
            self._limits()

    def _edge(self, pin):
        for i in range(3):
            if self.inputs[i] is pin:
                self.trip |= 1 << i

    def _limits(self):
        live = 0
        for i in range(3):
            if self.inputs[i].value():
                live |= 1 << i
        self.live = live
        self.trip |= live
        if self.home_axis >= 0:
            if self.held_mask & ~live:
                self._off('home_contact_lost')
                return
            if not (self.trip & ~self.home_mask):
                return
        if self.trip and self.state != 'fault':
            # An open wire is indistinguishable from reaching a switch.
            self._off('seek_contact_unverified' if self.seek >= 0 and
                      self.trip == 1 << self.seek else 'limit_or_wire')

    def _release_rmt(self):
        if self.rmt is not None:
            self.rmt.deinit()
            self.rmt = None
            self.steps[self.channel].init(Pin.OUT, value=0)
            self.channel = -1

    def _grip_off(self):
        if self.pwm is not None:
            self.pwm.deinit()
            self.pwm = None
            self.servo.init(Pin.OUT, value=0)

    def _off(self, reason=''):
        self.home_mask = self.held_mask = 0
        self.xyz = None
        self.home_axis = -1
        self.coordinated = False
        self.reason = reason
        self.state = 'fault' if reason else 'stopped'
        self.job = None
        self.seek = -1
        self.enabled = self.pending = False
        if self.confirmed:
            self.en(1)
            self.power(0)
            for i in range(3):
                self.pos[i] = None
            try:
                self._grip_off()
            finally:
                self._release_rmt()

    def _enable(self):
        if self.enabled:
            return 'ok'
        if type(POWER_DELAY_MS) is not int or not 0 < POWER_DELAY_MS <= 1000:
            return 'error power_config'
        from esp32 import RMT
        self.driver = RMT
        self.config_index = 0
        self.power(1)
        self.started = ticks_ms()
        self.job = 'power'
        self.state = 'busy'
        return 'accepted'

    def _grip(self, cmd):
        if GRIP is None:
            return 'error grip_config'
        hz, low, high, opened, closed = GRIP
        if cmd in ('M3', 'M5'):
            us = closed if cmd == 'M3' else opened
        else:
            us = _integer(cmd.split()[1])
        if not (hz > 0 and 0 < low <= us <= high and high * hz < 1000000):
            return 'error pulse'
        duty = (us * hz * 65535 + 500000) // 1000000
        if self.pwm is None:
            self.pwm = PWM(self.servo, freq=hz, duty_u16=duty)
        else:
            self.pwm.duty_u16(duty)
        return 'ok'

    def _start_path(self, job):
        self.job = job
        self.coordinated = True
        self.started = ticks_ms()
        self.skip = 0
        self.state = 'busy'
        return 'accepted'

    def _home(self):
        return self._start_home(RESET_STEPS, True)

    def home_switches(self, reset_steps=None):
        """Keep signed distances from contact for the calibration console."""
        return self._start_home(reset_steps, False)

    def _start_home(self, reset_steps, reference):
        if not self.confirmed or not self.enabled or self.state == 'fault':
            return 'error disabled'
        if self.job is not None:
            return 'error busy'
        hz = HOME_HZ if reset_steps is not None else 100
        if not all(AXES) or any(axis[0] != 1 or axis[3] < hz for axis in AXES):
            return 'error axis_config'
        if reset_steps is not None:
            reset_steps = tuple(reset_steps)
            if len(reset_steps) != 3 or any(type(n) is not int or n < 1 for n in reset_steps):
                return 'error reset_steps'
        for i in range(3):
            distance = reset_steps[i] if reset_steps else HOME_BACKOFF
            if not AXES[i][1] <= -HOME_DIR[i] * distance <= AXES[i][2]:
                return 'error travel'
        self._limits()
        if self.trip:
            return 'error limit'
        self.xyz = None
        self.pos = [None] * 3
        return self._start_path(self._home_steps(not reference, reset_steps))

    def _home_steps(self, switches_only=False, reset_steps=None):
        if reset_steps:
            # WEMOS G28: alternate Y/X until both switches are held.
            yield from self._seek_group((1, 0), HOME_HZ)
            yield from self._leave_switch(1, reset_steps[1], HOME_HZ)
            yield from self._leave_switch(0, reset_steps[0], HOME_HZ)
            yield from self._seek_group((2,), HOME_HZ)
            yield from self._leave_switch(2, reset_steps[2], HOME_HZ)
            if not switches_only:
                self.pos = [0, 0, 0]
                if CALIBRATED:
                    self.xyz = HOME_XYZ
            return
        # Manual calibration only.
        for i in (1, 0, 2):
            yield from self._seek_group((i,))
            yield from self._leave_switch(i, HOME_BACKOFF)

    def _seek_group(self, axes, hz=100):
        self.started = ticks_ms()
        self.home_timeout = sum(max(60000, abs(SEEK[j][0]) * (1000 // hz + 5)) for j in axes)
        self.approach = True
        self.home_mask = 0
        self.held_mask = 0
        self.home_axis = axes[0]
        remaining = {j: abs(SEEK[j][0]) for j in axes}
        half = (500000 + hz - 1) // hz
        group = sum(1 << j for j in axes)
        while self.held_mask != group:
            for i in axes:
                bit = 1 << i
                if self.held_mask & bit:
                    continue
                self.home_axis = i
                sign = 1 if SEEK[i][0] > 0 else -1
                if not self.trip & bit:
                    if not remaining[i]:
                        raise ValueError('home_distance')
                    self.home_mask |= bit
                    remaining[i] -= 1
                    yield i, sign, half
                if not self.trip & bit:
                    continue
                edge = ticks_ms()
                contact = None
                while ticks_diff(ticks_ms(), edge) < 150:
                    if not self.live & bit:
                        contact = None
                    elif contact is None:
                        contact = ticks_ms()
                    elif ticks_diff(ticks_ms(), contact) >= 20:
                        break
                    yield None
                else:
                    raise ValueError('home_contact')
                self.held_mask |= bit
                self.pos[i] = 0

    def _leave_switch(self, i, distance, cap=START_HZ):
        bit = 1 << i
        self.home_axis = i
        self.started = ticks_ms()
        self.home_timeout = 2000 + 65 * distance
        self.approach = False
        self.held_mask &= ~bit
        sign = -1 if SEEK[i][0] > 0 else 1
        release_at = 0
        for k in range(distance):
            if self.home_mask & bit:
                if not self.live & bit:
                    release_at = k
                    self.home_mask &= ~bit
                    self.trip &= ~bit
                elif k >= HOME_BACKOFF:
                    raise ValueError('home_wire')
            # Release slowly, then ramp up without adding any offset steps.
            rate = START_HZ
            if not self.home_mask & bit:
                rate = min(cap, START_HZ + 2 * min(k - release_at, distance - k - 1))
            yield i, sign, 500000 // rate
        if self.live & bit:
            raise ValueError('home_wire')
        if self.home_mask & bit:
            self.home_mask &= ~bit
            self.trip &= ~bit
        released = ticks_ms()
        while ticks_diff(ticks_ms(), released) < 20:
            yield None
        if not self.home_mask:
            self.home_axis = -1

    def _line(self, fields):
        if not self.enabled or not CALIBRATED or self.xyz is None:
            return 'error home_required'
        target, feed = _target(fields, self.xyz, self.feed)
        return self._start_path(self._segments(target, feed))

    def _segments(self, target, feed):
        # Preflight and replay the same <=1 mm samples without storing a path.
        start = self.xyz
        vector = tuple(target[i] - start[i] for i in range(3))
        length = math.sqrt(sum(n*n for n in vector))
        count = max(1, math.ceil(length))
        previous = self.pos
        peak_us = 500000 / feed
        for execute in (False, True):
            if execute:
                self.xyz = None
            phase = 0.0
            for k in range(1, count + 1):
                point = target if k == count else tuple(
                    start[i] + vector[i] * k / count for i in range(3))
                goal = inverse_kinematics(*point)
                if not execute:
                    for i in range(3):
                        if not AXES[i][1] <= goal[i] <= AXES[i][2]:
                            raise ValueError('joint_limit')
                    # Stretch the entire profile to fit serialized RMT time.
                    if length:
                        cost = sum(abs(goal[i] - previous[i]) * 1000000 / AXES[i][3]
                                   for i in range(3))
                        peak_us = max(peak_us, cost * count / (2 * length))
                    previous = goal
                    yield None
                    continue
                delta = tuple(goal[i] - self.pos[i] for i in range(3))
                # Invert the cosine position curve. F in mm/s is a peak.
                angle = math.acos(1 - 2 * k / count)
                duration = (angle - phase) * length * peak_us
                phase = angle
                pulses = sum(abs(n) for n in delta)
                interval = int(duration / max(1, pulses))
                if not pulses:
                    then = ticks_us()
                    while ticks_diff(ticks_us(), then) < interval:
                        yield None
                else:
                    for i, sign, half in self._plan(delta, MAX_HZ, False):
                        then = ticks_us()
                        yield i, sign, max(half, 500000 // AXES[i][3])
                        while ticks_diff(ticks_us(), then) < interval:
                            yield None
        self.xyz = target
        self.feed = feed

    def _plan(self, delta, hz, ramp=True):
        """Integer step distribution. Serialize coincident steps on a single TX."""
        count = max(abs(n) for n in delta)
        acc = [0, 0, 0]
        for k in range(count):
            rate = hz
            if ramp and hz > START_HZ:
                edge = min(k, count - 1 - k)
                span = hz - START_HZ
                if edge < span:
                    rate = START_HZ + int(span * (1 - math.cos(math.pi * edge / span)) / 2)
            half = 500000 // rate
            for i in range(3):
                acc[i] += abs(delta[i])
                if acc[i] >= count:
                    acc[i] -= count
                    yield i, 1 if delta[i] > 0 else -1, half

    def _move(self, delta, hz, seek=-1):
        if not self.enabled:
            return 'error disabled'
        if not any(delta) or not START_HZ <= hz <= MAX_HZ:
            return 'error steps_or_rate'
        for i, n in enumerate(delta):
            if not n:
                continue
            if AXES[i] is None or self.pos[i] is None:
                return 'error axis_or_reference'
            level, lo, hi, cap = AXES[i]
            if level not in (0, 1) or hz > cap or not lo <= self.pos[i] + n <= hi:
                return 'error travel_or_rate'
        for i, n in enumerate(delta):
            if n:
                self.dirs[i](AXES[i][0] if n > 0 else 1 - AXES[i][0])
        sleep_us(10)
        self.xyz = None
        self.seek = seek
        self.started = ticks_ms()
        self.active = sum(1 << i for i in range(3) if delta[i])
        self.skip = 0
        self.job = self._plan(delta, hz)
        self.state = 'busy'
        return 'accepted'

    def _tick(self):
        if self.confirmed:
            self._limits()
        if self.job is None:
            return
        elapsed = ticks_diff(ticks_ms(), self.started)
        if self.job == 'power':
            if elapsed >= POWER_DELAY_MS:
                if self.config_index < len(TMC_ADDR):
                    axis = self.config_index
                    try:
                        _configure_axis(TMC_ADDR[axis])
                    except OSError as exc:
                        self._off('tmc_%s_%s' % ('XYZ'[axis], exc))
                        return
                    self.config_index += 1
                    return
                self._limits()
                if not self.trip:
                    self.en(0)
                    self.enabled = True
                    self.job = None
                    self.state = 'stopped'
                    return 'ok'
            return
        if self.job == 'wait':
            if elapsed >= self.delay:
                self.job = None
                self.state = 'done' if self.confirmed else 'locked'
                return 'ok'
            return
        if self.home_axis >= 0 and elapsed >= self.home_timeout:
            self._off('home_timeout')
            return
        if self.seek >= 0 and elapsed >= SEEK[self.seek][1]:
            self._off('seek_timeout')
            return
        if self.pending:
            if not self.rmt.wait_done(timeout=0):
                if ticks_diff(ticks_ms(), self.sent) > 100:
                    self._off('rmt_timeout')
                return
            self.pending = False
            if self.pos[self.channel] is not None:
                self.pos[self.channel] += self.sign
        if self.job == 'stop':
            self.job = None
            self.state = 'stopped'
            return 'stopped'
        try:
            pulse = next(self.job)
            if pulse is None:
                return
            i, sign, half = pulse
            if self.skip & (1 << i):
                return
        except ValueError as exc:
            if self.home_axis >= 0 or self.xyz is None:
                self._off(str(exc))
                return
            self.job = None
            self.coordinated = False
            self.state = 'stopped'
            return 'error ' + str(exc)
        except StopIteration:
            if self.seek >= 0:
                self._off('seek_distance')
            else:
                self.state = 'stopped' if self.skip else 'done'
                self.job = None
                if self.coordinated:
                    self.coordinated = False
                    return 'ok'
                return self.state
            return
        if self.coordinated:
            self.dirs[i](AXES[i][0] if sign > 0 else 1 - AXES[i][0])
            sleep_us(10)
        if self.channel != i:
            self._release_rmt()
            self.rmt = self.driver(0, pin=self.steps[i], clock_div=80, idle_level=0)
            self.channel = i
        self._limits()
        if self.job is None:
            return
        if self.trip and (self.home_axis < 0 or (self.approach and self.trip & (1 << i))):
            self._off('limit_during_step')
            return
        self.sign = sign
        self.sent = ticks_ms()
        self.rmt.write_pulses((half, half), 1)
        self.pending = True

    def update(self):
        """Service frequently until completion, including during idle monitoring."""
        try:
            previous = self.state
            result = self._tick()
            if previous != 'fault' and self.state == 'fault':
                return 'error ' + self.reason
            return result
        except BaseException:
            self._off('io')
            raise

    def _dispatch(self, line):
        c = line.strip().upper()
        if c == '?':
            return '%s en=%d steps=%s xyz=%s live=%d limits=%d pwm=%d %s' % (
                self.state, self.enabled, self.pos, self.xyz, self.live, self.trip, self.pwm is not None, self.reason)
        if c == 'ESTOP':
            self._off('estop')
            return 'error estop'
        if c == 'RESET' and self.state == 'fault':
            self._off()
            self.trip = 0
            if self.confirmed:
                self._limits()
            else:
                self.state = 'locked'
            return 'error limit' if self.trip else 'ok'
        if self.state == 'fault':
            return 'error ' + self.reason
        if c == 'M18' and self.confirmed:
            self._off()
            return 'ok'
        if c == 'PWMOFF':
            self._grip_off()
            return 'ok'
        if self.coordinated and c in ('STOP X', 'STOP Y', 'STOP Z'):
            c = 'STOP'
        if c in ('STOP X', 'STOP Y', 'STOP Z'):
            if self.job is None or self.job in ('wait', 'stop', 'power'):
                return 'error idle'
            i = 'XYZ'.index(c[-1])
            self.skip |= (1 << i) & self.active
            if self.seek != i and self.skip != self.active:
                return 'ok'
            c = 'STOP'
        if c == 'STOP':
            if self.coordinated:
                self.xyz = None
                self.coordinated = False
                if self.home_axis >= 0:
                    self.home_axis = -1
                    self.home_mask = self.held_mask = 0
                    self.pos = [None] * 3
                    if self.trip:
                        self._off('home_interrupted')
                        return 'error home_interrupted'
            if self.job == 'power':
                self.power(0)
            self.seek = -1
            if self.pending:
                self.job = 'stop'
                return 'accepted'
            self.job = None
            self.state = 'stopped' if self.confirmed else 'locked'
            return 'ok'
        if self.job is not None:
            return 'error busy'
        compact = c.replace(' ', '')
        if compact.startswith('G4S'):
            try:
                seconds = float(compact[3:])
            except (ValueError, OverflowError):
                return 'error time'
            if not 0 <= seconds <= 3600:
                return 'error time'
            if not seconds:
                return 'ok'
            self.delay = max(1, int(seconds * 1000))
            self.started = ticks_ms()
            self.job = 'wait'
            self.state = 'busy'
            return 'accepted'
        if not self.confirmed:
            return 'error locked'
        if c == 'M17':
            return self._enable()
        if c == 'G28':
            return self._home()
        if c[:2] in ('G0', 'G1'):
            return self._line(c[2:].strip())
        fields = c.split()
        if c in ('M3', 'M5') or (len(fields) == 2 and fields[0] == 'US'):
            return self._grip(c)
        if len(fields) == 5 and fields[0] == 'MOVE':
            return self._move([_integer(v) for v in fields[1:4]], _integer(fields[4]))
        if len(fields) in (2, 3) and fields[0] in ('REF', 'SEEK'):
            if fields[1] not in ('X', 'Y', 'Z'):
                return 'error axis'
            i = 'XYZ'.index(fields[1])
            if fields[0] == 'REF' and len(fields) == 3:
                value = _integer(fields[2])
                if self.enabled and AXES[i] and AXES[i][1] <= value <= AXES[i][2]:
                    self.xyz = None
                    self.pos[i] = value
                    return 'ok'
                return 'error reference'
            if fields[0] == 'SEEK' and len(fields) == 2 and SEEK[i]:
                delta = [0, 0, 0]
                delta[i], timeout = SEEK[i]
                if type(delta[i]) is int and 0 < timeout <= 60000:
                    return self._move(delta, START_HZ, i)
        return 'error unsupported'

    def command(self, line):
        try:
            if self.confirmed:
                self._limits()
            return self._dispatch(line)
        except BadNumber:
            return 'error number'
        except (ValueError, OverflowError):
            self._off('invalid_value')
            return 'error invalid_value'
        except BaseException:
            self._off('io')
            raise


def serve():
    """USB REPL line mode. Ctrl-C exits with all outputs disabled."""
    poll = select.poll()
    poll.register(sys.stdin, select.POLLIN)
    arm = Arm()
    buf = ''
    try:
        while True:
            if poll.poll(0):
                ch = sys.stdin.read(1)
                if not ch:
                    break
                if ch in '\r\n':
                    if buf:
                        print(arm.command(buf))
                        buf = ''
                elif len(buf) >= 96 or not ' ' <= ch <= '~':
                    arm.command('ESTOP')
                    break
                else:
                    buf += ch
            reply = arm.update()
            if reply:
                print(reply)
            else:
                sleep_ms(1)
    finally:
        arm._off()
