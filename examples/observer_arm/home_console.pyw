import tkinter as tk
from console import Console, options, pressed, ROOT
import json

def main():
    link = Console(options("home"))
    stop, release, send = link.stop, link.release, link.send
    root = tk.Tk()
    root.title('T22  |  Single-axis homing')
    root.configure(bg='#f2f5fa')
    root.resizable(False, False)
    font = 'Microsoft YaHei UI'


    def label(text, size=11, color='#243955'):
        w = tk.Label(root, text=text, font=(font, size), bg='#f2f5fa', fg=color)
        w.pack(pady=5)
        return w


    label('Single-axis homing    ·    Switch search', 17)
    label('One axis powered. Release at 20 Hz. No position saved.')
    status = label('Connecting', 13)
    limits = label('Reading switches')
    names = ('X forearm', 'Y upper arm', 'Z base')
    record = ROOT / '.runtime' / ('home_directions_' + link.args.board_id + '.json')
    saved = {}
    try:
        data = json.loads(record.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            saved = {
                k: v for k, v in data.items() if k in ('X', 'Y', 'Z') and type(v) is int and abs(v) == 1
            }
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        label('Cannot read directions. Check each sign.', 10, '#ad2339')
    directions = [tk.IntVar(value=saved.get(k, 0)) for k in 'XYZ']
    records = []


    def show_direction(k):
        return {1: 'Home +', -1: 'Home -', 0: 'Not saved'}[saved.get(k, 0)]


    def remember(k, sign):
        if k not in ('X', 'Y', 'Z') or sign not in (-1, 1):
            return
        updated = dict(saved)
        updated[k] = sign
        try:
            record.parent.mkdir(exist_ok=True)
            tmp = record.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(updated, indent=2), encoding='utf-8')
            tmp.replace(record)
        except OSError as exc:
            hint.config(text=f'{k} save failed {exc}', fg='#ad2339')
            return
        saved.update(updated)
        records['XYZ'.index(k)].config(text=show_direction(k))
        hint.config(text=f'{k} saved · {show_direction(k)}', fg='#176960')


    buttons = []
    controls = []
    bar = tk.Frame(root, bg='#f2f5fa')
    bar.pack(pady=8)
    size = tk.StringVar(value='64')
    offset = tk.StringVar(value='8')
    speed = tk.StringVar(value='20')
    for i, (name, var) in enumerate(
        (
            ('Max search  1–3200 pulses', size),
            ('Backoff  1–64 pulses', offset),
            ('Seek  20–200 Hz', speed),
        )
    ):
        tk.Label(bar, text=name, font=(font, 11), bg='#f2f5fa').grid(row=0, column=i, padx=15)
        w = tk.Entry(bar, textvariable=var, width=15, justify='center', font=(font, 14))
        w.grid(row=1, column=i)
        controls.append(w)
    hint = label('Select direction per axis. Z + matches jog +.', 10)
    armed = tk.BooleanVar()
    check = tk.Checkbutton(
        root,
        text='Arms supported, area clear, 12 V cutoff in reach',
        variable=armed,
        font=(font, 11),
        bg='#f2f5fa',
    )
    check.pack(pady=8)
    row = tk.Frame(root, bg='#f2f5fa')
    row.pack(padx=22)


    def button(parent, text, fn, color, width):
        return tk.Button(
            parent,
            text=text,
            command=fn,
            bg=color,
            fg='white',
            disabledforeground='#bfcbd9',
            font=(font, 13, 'bold'),
            width=width,
            pady=9,
            relief='flat',
            takefocus=False,
        )


    state = 'offline'


    def refresh():
        ready = (
            link.port is not None
            and state == 'stopped'
            and armed.get()
            and not link.pending
            and not link.holding
        )
        for i, b in enumerate(buttons):
            ok = ready and directions[i].get() != 0
            b.config(state='normal' if ok or b is link.holding else 'disabled')
        for w in controls:
            w.config(state='disabled' if link.holding or state == 'busy' or link.pending else 'normal')
        reset.config(
            state='normal' if link.port and state == 'fault' and not link.pending else 'disabled'
        )


    def home(i):
        if state != 'stopped' or not armed.get() or link.pending or link.holding or not pressed():
            return
        sign = directions[i].get()
        if not sign:
            return
        try:
            n = int(size.get())
            back = int(offset.get())
            hz = int(speed.get())
            if not 1 <= n <= 3200 or not 1 <= back <= 64 or not 20 <= hz <= 200:
                raise ValueError
        except ValueError:
            hint.config(text='Integers only. Seek 1-3200, backoff 1-64, speed 20-200 Hz.', fg='#ad2339')
            return
        link.holding = buttons[i]
        hint.config(
            text=f"{names[i]}  {'Forward' if sign>0 else 'Reverse'}  {hz} Hz, max {n} pulses, backoff {back} pulses",
            fg='#243955',
        )
        send(f'{i},{sign*n},{back},{hz}h'.encode())


    for i, name in enumerate(names):
        tk.Label(row, text=name, font=(font, 12), bg='#f2f5fa').grid(row=i, column=0, padx=12)
        for j, sign in enumerate((1, -1)):
            w = tk.Radiobutton(
                row,
                text=('Forward +', 'Reverse −')[j],
                variable=directions[i],
                value=sign,
                font=(font, 11),
                bg='#f2f5fa',
                command=refresh,
            )
            w.grid(row=i, column=j + 1, padx=6)
            controls.append(w)
        b = button(row, 'Hold to seek ' + name[0], None, '#176960', 16)
        b.grid(row=i, column=3, pady=4, padx=10)
        buttons.append(b)
        saved_label = tk.Label(
            row, text=show_direction(name[0]), width=12, font=(font, 11), bg='#f2f5fa', fg='#176960'
        )
        saved_label.grid(row=i, column=4)
        records.append(saved_label)
        b.bind('<ButtonPress-1>', lambda e, i=i: home(i))
        b.bind('<Leave>', release)


    button(root, 'Stop and cut motor power    Esc', stop, '#b22b3a', 36).pack(pady=11)
    reset = button(root, 'Unlock / Clear fault', lambda: send(b'r'), '#475975', 36)
    reset.pack()
    label('Release or leave to stop. Cut 12 V in an emergency.', 10)
    label('Clear all switches before unlock. Hold through backoff.', 10)
    check.config(
        command=lambda: stop() if not armed.get() and (link.pending or state == 'busy') else refresh()
    )


    def receive(fields):
        nonlocal state
        if fields[0] == 'HOME':
            _, key, sign = fields
            remember(key, int(sign))
            return
        _, state, mask, stage, ack, reason = fields
        fault = {
            'locked': 'Locked on startup',
            'limit_or_wire': 'Switch or broken wire',
            'stop': 'Stopped',
            'home_contact': 'Unstable contact',
            'home_wire': 'Switch still open',
            'cancel': 'Cancelled',
            'home_timeout': 'Seek timeout',
            'heartbeat': 'Hold timeout',
        }
        phase = {
            'idle': 'Ready',
            'power': 'Powering up',
            'seek': 'Seeking',
            'back': 'Checking release',
            'done': 'Switch released',
        }
        title = fault.get(reason, reason) if state == 'fault' else phase[stage]
        live = ''.join('XYZ'[i] for i in range(3) if int(mask) & (1 << i)) or 'none'
        root.title('T22 | Single-axis homing · ' + title + ' · Open ' + live)
        status.config(text=title, fg='#ad2339' if state == 'fault' else '#176960')
        limits.config(
            text='     '.join(
                name + (' open' if int(mask) & (1 << i) else ' OK')
                for i, name in enumerate(('X forearm', 'Y upper arm', 'Z base'))
            )
        )
        refresh()


    link.start(root, status, limits, refresh, receive, armed, lambda: state == 'busy')


if __name__ == '__main__':
    main()
