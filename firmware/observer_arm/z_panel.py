"""T22 z console handler. Loaded only for this RAM session."""

AXES = (None, None, (1, -3200, 3200, 200))


def panel(a, poll):
    beat = report = ticks_ms()
    n = total = seq = 0
    frame = ''
    hold = False
    renewed = beat
    # Missing PC heartbeat exits to run_panel cleanup. Hold renewal is independent.
    while True:
        now = ticks_ms()
        if ticks_diff(now, beat) > 550:
            break
        if poll.poll(0):
            c = sys.stdin.read(1)
            if not c or c == 'q':
                break
            if c in '0123456789,-' and len(frame) < 13:
                frame += c
                continue
            if c in '.+' and not frame:
                beat = now
                if c == '+' and hold:
                    renewed = now
            else:
                seq += 1
                if c in '!s':
                    if a.state != 'fault':
                        total += a.pos[2] or 0
                        a._off('stop' if c == '!' else '')
                    hold = False
                elif c == 'r' and a.state == 'fault':
                    a.command('RESET')
                elif c in 'mh' and a.state == 'stopped' and ticks_diff(now, beat) < 200:
                    n, hz = map(int, frame.split(','))
                    if not 1 <= abs(n) <= 3200 or not 20 <= hz <= 200:
                        raise ValueError('range')
                    hold = c == 'h'
                    start = renewed = now
                    a.active_drivers = (2,)
                    if a.command('M17') != 'accepted':
                        a._off('start')
                else:
                    a._off('command')
                frame = ''
        if hold and a.job is not None and ticks_diff(now, renewed) > 180:
            a._off('hold_timeout')
        if a.job is not None and ticks_diff(now, start) > 2500 + abs(n) * 65:
            a._off('timeout')
        reply = a.update()
        if a.enabled and a.job is None:
            if reply == 'ok':
                if (
                    a.command('REF Z 0') != 'ok'
                    or a.command('MOVE 0 0 %d %d' % (n, hz)) != 'accepted'
                ):
                    a._off('start')
            elif reply == 'done' and a.pos[2] == n:
                a._off()
                total += n
                hold = False
            else:
                a._off('motion')
        if ticks_diff(now, report) >= 120:
            report = now
            print('@', a.state, a.live, total + (a.pos[2] or 0), seq, a.reason or '-')
        sleep_ms(1)
