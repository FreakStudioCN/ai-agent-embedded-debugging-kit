"""Switch search and offset moves serviced by Arm.update()."""
from time import ticks_ms, ticks_diff

if __name__ != '_t22_ram':
    from t22_config import (AXES, CALIBRATED, HOME_BACKOFF, HOME_DIR, HOME_HZ,
                            HOME_XYZ, RESET_STEPS, SEEK, START_HZ)


class Homing:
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
        # Allow 5 ms scheduling overhead per pulse and at least 60 s per axis.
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
                # Stop on the latched edge. Require 20 ms stable within 150 ms.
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
        # 65 ms per pulse covers the slow 20 Hz release plus service time.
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
