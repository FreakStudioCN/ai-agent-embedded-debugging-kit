"""T22 home console handler. Loaded only for this RAM session."""

AXES = ((1, -3200, 3200, 200),) * 3
SEEK = [None] * 3


def single(a, i, hz, offset):
    yield from a._seek_group((i,), hz)
    yield from a._leave_switch(i, offset)


def panel(a, poll):
    a._off('locked')
    beat = last = renew = ticks_ms()
    frame = ''
    seq = 0
    stage = 'idle'
    # Missing PC heartbeat exits to run_panel cleanup. Hold renewal is independent.
    while True:
        now = ticks_ms()
        if ticks_diff(now, beat) > 500:
            break
        if poll.poll(0):
            c = sys.stdin.read(1)
            if not c or c == 'q':
                break
            if c in '0123456789,-' and len(frame) < 15 and a.job is None:
                frame += c
                continue
            if c in '.+' and not frame:
                beat = now
                if c == '+':
                    renew = now
            else:
                seq += 1
                if c == '!':
                    a._off('stop')
                elif c == 's':
                    if a.job is not None:
                        a._off('cancel')
                elif c == 'r' and a.state == 'fault':
                    a.command('RESET')
                    stage = 'idle'
                elif c == 'h' and a.state == 'stopped' and ticks_diff(now, beat) < 180:
                    axis, budget, offset, hz = map(int, frame.split(','))
                    if not (
                        0 <= axis < 3
                        and 1 <= abs(budget) <= 3200
                        and 1 <= offset <= 64
                        and 20 <= hz <= 200
                    ):
                        raise ValueError('range')
                    # Signed pulse budget, 65 ms/pulse plus startup margin.
                    SEEK[axis] = (budget, 2500 + 65 * (abs(budget) + offset))
                    renew = start = now
                    stage = 'power'
                    a.active_drivers = (axis,)
                    if a.command('M17') != 'accepted':
                        a._off('start')
                else:
                    a._off('command')
                frame = ''
        if a.job is not None:
            if ticks_diff(now, renew) > 180:
                a._off('heartbeat')
            elif ticks_diff(now, start) > SEEK[axis][1] + 2000:
                a._off('home_timeout')
        reply = a.update()
        if a.enabled and a.job is None:
            if reply == 'ok' and stage == 'power':
                stage = 'seek'
                a._start_path(single(a, axis, hz, offset))
            elif reply == 'ok' and a.state == 'done' and not a.trip:
                a._off()
                stage = 'done'
                print('HOME', 'XYZ'[axis], 1 if budget > 0 else -1)
            else:
                a._off('motion')
        if a.home_axis >= 0 and not a.approach:
            stage = 'back'
        if ticks_diff(now, last) >= 90:
            last = now
            print('@', a.state, a.live, stage, seq, a.reason or '-')
        sleep_ms(1)
