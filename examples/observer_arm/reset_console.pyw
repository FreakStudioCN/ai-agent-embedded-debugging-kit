import tkinter as tk
from console import Console, options, pressed, RECORD, fits_reset_time
from pathlib import Path
from tempfile import NamedTemporaryFile
import json

def main():
    link = Console(options("reset"))
    stop, release, send = link.stop, link.release, link.send
    root = tk.Tk()
    root.title('T22 | Offset calibration')
    root.configure(bg='#edf2f6')
    root.resizable(False, False)
    font = 'Microsoft YaHei UI'


    def label(parent, text, size=11, color='#203b54'):
        return tk.Label(parent, text=text, font=(font, size), bg='#edf2f6', fg=color)


    def button(parent, text, cb, width=12, color='#1e6179'):
        return tk.Button(
            parent,
            text=text,
            command=cb,
            width=width,
            bg=color,
            fg='white',
            font=(font, 11, 'bold'),
            relief='flat',
            pady=7,
            takefocus=False,
        )


    label(root, 'Three-axis offset calibration', 17).pack(pady=8)
    status = label(root, 'Connecting to ' + link.args.port, 13)
    status.pack()
    limits = label(root, 'Reading switches')
    limits.pack(pady=4)
    label(root, 'Zero at switch. Backoff included. Do not move by hand.').pack()
    bar = tk.Frame(root, bg='#edf2f6')
    bar.pack(pady=8)
    size = tk.StringVar(value='32')
    speed = tk.StringVar(value='50')
    for k, (name, var) in enumerate((('Pulses 1–3200', size), ('Speed 20–200 Hz', speed))):
        label(bar, name).grid(row=0, column=2 * k, padx=8)
        tk.Entry(bar, width=7, textvariable=var, font=(font, 13), justify='center').grid(
            row=0, column=2 * k + 1
        )
    table = tk.Frame(root, bg='#edf2f6')
    table.pack(padx=12, pady=5)
    for j, title in enumerate(('Axis', 'Pulses', 'Move −', 'Move +', 'Hold −', 'Hold +')):
        label(table, title).grid(row=0, column=j, padx=6)
    record = RECORD
    phase = 'offline'
    pos = ['-'] * 3
    buttons = []
    counts = []
    saved = [link.calibration['steps'][k] for k in 'XYZ']


    def refresh():
        ready = link.port is not None and phase == 'ready' and not link.pending and link.holding is None
        for b in buttons:
            b.config(state='normal' if ready or b is link.holding else 'disabled')
        save.config(state='normal' if ready else 'disabled')
        find.config(
            state='normal' if link.port and phase == 'idle' and not link.pending else 'disabled'
        )
        restore.config(
            state=(
                'normal' if link.port and phase == 'idle' and not link.pending and saved else 'disabled'
            )
        )
        reset.config(
            state='normal' if link.port and phase == 'fault' and not link.pending else 'disabled'
        )


    def jog(i, d, b=None):
        if phase != 'ready' or link.pending or link.holding is not None:
            return
        try:
            hz = int(speed.get())
            room = 3200 if d > 0 else min(3200, int(pos[i]) - 1)
            n = room if b else int(size.get())
            if not 1 <= n <= room or not 20 <= hz <= 200:
                raise ValueError
        except ValueError:
            hint.config(text='1-3200 pulses, 20-200 Hz. Stay at least one pulse from contact.')
            return
        if b and not pressed():
            return
        link.holding = b
        hint.config(text='Hold: release to stop.' if b else 'Fixed move: Esc cuts motor power.')
        send(f"{i},{d*n},{hz}{'h' if b else 'm'}".encode())


    def store_steps():
        nonlocal saved
        if phase != 'ready' or link.holding or link.pending:
            return
        values = list(map(int, pos))
        if not fits_reset_time(values):
            hint.config(text='Not saved: offsets exceed the 350 s reset budget.')
            return
        data = dict(link.calibration, steps=dict(zip('XYZ', values)))
        try:
            tmp = NamedTemporaryFile('w', dir=record.parent, encoding='utf8', delete=False)
            try:
                with tmp:
                    json.dump(data, tmp, indent=2)
                Path(tmp.name).replace(record)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        except OSError as e:
            hint.config(text='Save failed ' + str(e))
            return
        saved = values
        show_saved()
        hint.config(text='Saved reset_steps.json. Close to cut motor power.')


    def show_saved():
        summary.config(
            text='Saved    X %d    Y %d    Z %d' % tuple(saved) if saved else 'No offsets saved'
        )


    for i, name in enumerate(('X forearm', 'Y upper arm', 'Z base')):
        label(table, name, 12).grid(row=i + 1, column=0, padx=5)
        count = label(table, '—', 15, '#176960')
        counts.append(count)
        count.grid(row=i + 1, column=1)
        for j, d in enumerate((-1, 1, -1, 1)):
            b = button(
                table, 'Toward' if d < 0 else 'Away', None, 10, '#275a80' if d < 0 else '#176960'
            )
            b.grid(row=i + 1, column=j + 2, padx=4, pady=5)
            buttons.append(b)
            if j < 2:
                b.config(command=lambda i=i, d=d: jog(i, d))
            else:
                b.bind('<ButtonPress-1>', lambda e, i=i, d=d: jog(i, d, e.widget))
                b.bind('<Leave>', release)
    hint = label(root, 'Find switches, adjust axes, then save.', 10)
    hint.pack(pady=5)
    summary = label(root, '')
    summary.pack()
    show_saved()
    save = button(root, 'Save current offsets', store_steps, 38, '#176960')
    save.pack(pady=6)
    row = tk.Frame(root, bg='#edf2f6')
    row.pack()
    find = button(row, 'Find switches', lambda: send(b'f'), 15)
    restore = button(
        row, 'Home to saved pose', lambda: send((','.join(map(str, saved)) + 'f').encode()), 19
    )
    reset = button(row, 'Clear fault', lambda: send(b'r'), 12)
    for b in (find, restore, reset):
        b.pack(side='left', padx=5)
    button(root, 'Esc   Cut motor power and invalidate counts', stop, 42, '#b22b3a').pack(pady=10)
    label(root, 'Counts are pulses. Rehome after power loss. Cut 12 V in an emergency.', 10).pack(
        pady=4
    )
    root.bind('<FocusOut>', lambda event: release() if event.widget == root else None)


    def receive(fields):
        nonlocal phase, pos
        _, phase, mask, ack, reason, steps = fields
        pos = steps.split(',')
        for w, p in zip(counts, pos):
            w.config(text=p)
        label_text = {
            'idle': 'Drives off',
            'power': 'Powering up',
            'home': 'Homing',
            'ready': 'Ready, powered',
            'jog': 'Moving',
            'fault': 'Fault ' + reason,
        }.get(phase)
        if not label_text:
            label_text = phase[0] + (' seek' if phase.endswith('seek') else ' backoff')
        live = ''.join(k for i, k in enumerate('XYZ') if int(mask) & (1 << i)) or 'none'
        root.title('T22 | ' + label_text + ' | ' + steps + ' | open ' + live)
        status.config(text=label_text, fg='#aa2030' if phase == 'fault' else '#176960')
        limits.config(text='Open switches    ' + live)
        refresh()
        if link.auto and phase == 'idle' and not link.pending:
            link.auto = False
            send(b'f')


    link.start(root, status, limits, refresh, receive)


if __name__ == '__main__':
    main()
