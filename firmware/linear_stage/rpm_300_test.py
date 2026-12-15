"""Explicit bounded 300rpm-request experiment; no motion on import.

Not a new TB6600 library speed guarantee. Call run only with checked clearance.
Finite 32-pulse batches keep interruption bounded to the current batch.
"""


def _validate_pulses(pulses):
    if type(pulses) is not int or not 800 <= pulses <= 300000:
        raise ValueError('pulses must be an integer in 800..300000')


def _period_us(index, pulses):
    if index < 400:
        return 625 - (562 * index // 399)
    if index >= pulses - 400:
        return 625 - (562 * (pulses - 1 - index) // 399)
    return 63


def make_profile(pulses=3200):
    """Offline timing plan; runtime uses shared batches to bound waveform memory."""
    _validate_pulses(pulses)
    return tuple(duration for i in range(pulses)
                 for duration in (10, _period_us(i, pulses) - 10))


def make_batches(pulses=3200):
    """Reuse steady waveform; only ramp/tail batches need distinct tuples."""
    _validate_pulses(pulses)
    steady = (10, 53) * 32
    batches = []
    for start in range(0, pulses, 32):
        end = min(start + 32, pulses)
        if start >= 400 and end <= pulses - 400 and end - start == 32:
            batches.append(steady)
        else:
            batches.append(tuple(duration for i in range(start, end)
                                 for duration in (10, _period_us(i, pulses) - 10)))
    return tuple(batches)


def run(direction_level=0, pulses=3200):
    """Run once, retain ENA low on exit; completed count is RMT evidence only."""
    if type(direction_level) is not int or direction_level not in (0, 1):
        raise ValueError('direction_level must be 0 or 1')
    import time
    import gc
    from machine import Pin
    from esp32 import RMT
    batches = make_batches(pulses)
    gc.collect()
    pulse = Pin(3, Pin.OUT, value=0)
    ena = Pin(1, Pin.OUT, value=0)
    direction = Pin(2, Pin.OUT, value=direction_level)
    submitted = completed = 0
    pending = False
    print('REQUEST_300_RPM', 'direction', direction_level, 'pulses', pulses,
          'peak_period_us', 63, 'programmed_us', sum(sum(batch) for batch in batches))
    rmt = RMT(0, pin=pulse, clock_div=80, idle_level=0)
    try:
        began = time.ticks_ms()
        time.sleep_us(1000)
        for batch in batches:
            # 发生发送异常时保留在途状态，不假定没有产生脉冲。
            pending = True
            submitted += len(batch) // 2
            rmt.write_pulses(batch, 1)
            wait_start = time.ticks_ms()
            while not rmt.wait_done(timeout=0):
                if time.ticks_diff(time.ticks_ms(), wait_start) > 100:
                    raise RuntimeError('batch timeout; no retry')
                time.sleep_us(20)
            pending = False
            completed += len(batch) // 2
        print('TRAIN_DONE', 'submitted', submitted, 'rmt_completed', completed,
              'elapsed_ms', time.ticks_diff(time.ticks_ms(), began))
    finally:
        # 无后续提交；最多等待当前有限批次。异常状态不能当作机械停稳。
        try:
            idle = not pending or rmt.wait_done(timeout=50)
        finally:
            try:
                rmt.deinit()
            finally:
                ena.value(0)
                pulse.init(Pin.OUT, value=0)
        print('FINAL', 'rmt_idle', idle, 'ENA', ena.value(),
              'submitted', submitted, 'completed_confirmed', completed,
              'physical_position', 'unknown')


if __name__ == '__main__':
    run(0)
