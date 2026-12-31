import tkinter as tk
from console import Console, options, pressed

def main():
    link = Console(options("z"))
    stop, release, send = link.stop, link.release, link.send
    root = tk.Tk()
    root.title('T22  |  Z base jog')
    root.configure(bg='#f2f5fa')
    root.resizable(False, False)
    font = 'Microsoft YaHei UI'


    def label(text, size=11, color='#243955'):
        w = tk.Label(root, text=text, font=(font, size), bg='#f2f5fa', fg=color)
        w.pack(pady=5)
        return w


    label('Z base jog', 17)
    label(link.args.port + ' / X and Y disabled / No automatic homing')
    status = label('Connecting', 13)
    limits = label('Reading switches')
    steps = label('Net pulses   0')
    size = tk.StringVar(value='64')
    speed = tk.StringVar(value='20')
    bar = tk.Frame(root, bg='#f2f5fa')
    bar.pack(pady=7)
    for i, (name, var) in enumerate((('Pulses  1–3200', size), ('Speed  20–200 Hz', speed))):
        tk.Label(bar, text=name, font=(font, 11), bg='#f2f5fa').grid(row=0, column=i, padx=18)
        tk.Entry(bar, textvariable=var, width=15, justify='center', font=(font, 14)).grid(
            row=1, column=i
        )
    hint = label('Hold uses speed only, up to 3200 pulses per press.', 10)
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
        for b in (minus, plus, back, forward):
            b.config(state='normal' if ready or b is link.holding else 'disabled')
        reset.config(
            state='normal' if link.port and state == 'fault' and not link.pending else 'disabled'
        )


    def jog(sign, button=None):
        if state != 'stopped' or not armed.get() or link.pending or link.holding:
            return
        try:
            n = 3200 if button else int(size.get())
            hz = int(speed.get())
            if not 1 <= n <= 3200 or not 20 <= hz <= 200:
                raise ValueError
        except ValueError:
            hint.config(text='Enter 1-3200 pulses and 20-200 Hz (integers).', fg='#ad2339')
            return
        if button:
            if not pressed():
                return
            link.holding = button
        hint.config(text='Hold uses speed only, up to 3200 pulses per press.', fg='#243955')
        send(f"{sign*n},{hz}{'h' if button else 'm'}".encode())


    minus = button(row, 'Move   −', lambda: jog(-1), '#235b86', 17)
    plus = button(row, 'Move   +', lambda: jog(1), '#176960', 17)
    minus.pack(side='left', padx=5)
    plus.pack(side='left', padx=5)
    row2 = tk.Frame(root, bg='#f2f5fa')
    row2.pack(pady=(10, 0))
    back = button(row2, 'Hold   −', None, '#235b86', 17)
    forward = button(row2, 'Hold   +', None, '#176960', 17)
    for b, d in ((back, -1), (forward, 1)):
        b.pack(side='left', padx=5)
        b.bind('<ButtonPress-1>', lambda e, d=d: jog(d, e.widget))
        b.bind('<Leave>', release)


    button(root, 'Stop and cut motor power    Esc', stop, '#b22b3a', 36).pack(pady=11)
    reset = button(root, 'Unlock / Clear fault', lambda: send(b'r'), '#475975', 36)
    reset.pack()
    label('Hold: release to stop. Fixed move: Esc cuts motor power.', 10)
    label('Counts are estimates. Close to release the port.', 10)
    check.config(
        command=lambda: stop() if not armed.get() and (link.pending or state == 'busy') else refresh()
    )


    def receive(fields):
        nonlocal state
        _, state, mask, count, ack, reason = fields
        title = {
            'stopped': 'Ready, relay off',
            'busy': 'Jogging' if link.holding else 'Moving',
            'fault': 'Stopped · ' + reason,
        }[state]
        root.title('T22 | Z base · ' + title)
        status.config(text=title, fg='#ad2339' if state == 'fault' else '#176960')
        limits.config(
            text='     '.join(
                name + (' open' if int(mask) & (1 << i) else ' OK')
                for i, name in enumerate(('X forearm', 'Y upper arm', 'Z base'))
            )
        )
        steps.config(text='Net pulses   ' + count)
        refresh()


    link.start(root, status, limits, refresh, receive, armed, lambda: state == 'busy')


if __name__ == '__main__':
    main()
