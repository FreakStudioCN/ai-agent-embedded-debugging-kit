"""T22 reset console handler. Loaded only for this RAM session."""

# Counts are relative to contact; no calibrated far-side stop.
AXES = ((1, -float('inf'), 0, 200), (1, 0, float('inf'), 200), (1, 0, float('inf'), 200))


def panel(a, poll):
    beat = report = renew = ticks_ms()
    phase = 'idle'
    frame = ''
    seq = 0
    hold = False
    # Missing PC heartbeat exits to run_panel cleanup. Hold renewal is independent.
    while True:
        now = ticks_ms()
        if ticks_diff(now, beat) > 450:
            break
        if poll.poll(0):
            c = sys.stdin.read(1)
            if not c or c == 'q':
                break
            if c in '0123456789,-' and len(frame) < 36 and a.job is None:
                frame += c
                continue
            if c in '.+' and not frame:
                beat = now
                if c == '+' and hold:
                    renew = now
            else:
                seq += 1
                if c == '!':
                    a._off('stop')
                elif c == 's':
                    if phase == 'jog' and a.job is not None:
                        a.command('STOP')
                    hold = False
                elif c == 'r' and a.state == 'fault':
                    a.command('RESET')
                    phase = 'idle'
                elif (
                    c == 'f'
                    and phase == 'idle'
                    and a.state == 'stopped'
                    and ticks_diff(now, beat) < 200
                ):
                    goal = tuple(map(int, frame.split(','))) if frame else None
                    if goal and (len(goal) != 3 or min(goal) < 1):
                        raise ValueError('steps')
                    start = now
                    phase = 'power'
                    a.active_drivers = (0, 1, 2)
                    if a.command('M17') != 'accepted':
                        a._off('enable')
                elif c in 'mh' and phase == 'ready' and ticks_diff(now, beat) < 200:
                    i, n, hz = map(int, frame.split(','))
                    if not 0 <= i < 3 or not 1 <= abs(n) <= 3200 or not 20 <= hz <= 200:
                        raise ValueError('jog')
                    delta = [0, 0, 0]
                    delta[i] = -HOME_DIR[i] * n
                    if abs(a.pos[i]) + n < 1 or a._move(delta, hz) != 'accepted':
                        a._off('travel')
                    else:
                        phase = 'jog'
                        hold = c == 'h'
                        renew = start = now
                else:
                    a._off('command')
                frame = ''
        if hold and ticks_diff(now, renew) > 180:
            a._off('heartbeat')
        # Whole sequence deadline in ms, in addition to per-axis timeouts.
        if a.job is not None and ticks_diff(now, start) > 350000:
            a._off('timeout')
        a.update()
        if a.state == 'fault':
            phase = 'fault'
            hold = False
        elif a.enabled and a.job is None:
            if phase == 'power':
                phase = 'home'
                if a.home_switches(goal) != 'accepted':
                    a._off('home')
            elif phase in ('home', 'jog'):
                if None in a.pos or a.trip:
                    a._off('reference')
                else:
                    phase = 'ready'
                    hold = False
        if ticks_diff(now, report) >= 100:
            report = now
            stage = phase
            if phase == 'home' and a.home_axis >= 0:
                stage = 'XYZ'[a.home_axis] + ('seek' if a.approach else 'back')
            values = [str(abs(p)) if p is not None else '-' for p in a.pos]
            print('@', stage, a.live, seq, a.reason or '-', ','.join(values))
        sleep_ms(1)
