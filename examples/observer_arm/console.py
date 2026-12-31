"""Windows desktop transport shared by the three T22 panels."""

import argparse
import ctypes
import json
from pathlib import Path
import re
from time import monotonic

from mpremote.transport_serial import SerialTransport
from serial.tools.list_ports import comports

ROOT = Path(__file__).resolve().parents[2]
FIRMWARE = ROOT / 'firmware' / 'observer_arm'
RECORD = FIRMWARE / 'reset_steps.json'


def board_id(value):
    value = value.replace(':', '').lower()
    if not re.fullmatch('[0-9a-f]{12}', value):
        raise argparse.ArgumentTypeError('Expected six hexadecimal bytes')
    return value


def options(mode):
    parser = argparse.ArgumentParser(description='T22 ' + mode + ' console (Windows)')
    parser.add_argument('--port', required=True, help='USB serial port, e.g. COM7')
    parser.add_argument(
        '--board-id',
        type=board_id,
        required=True,
        help='Trusted ESP32-C3 unique ID, with or without colons',
    )
    if mode == 'reset':
        parser.add_argument(
            '--find-once', action='store_true', help='Start switch search once when idle'
        )
    args = parser.parse_args()
    args.mode = mode
    return args


def fits_reset_time(values):
    # Budget in ms for reset_panel's 350 s deadline, including power-up.
    # Reserve each full seek timeout, then 256 slow pulses and both ramps
    # (20..125 Hz in 2 Hz increments). Remaining pulses use 8 + 5 ms.
    total = 2500
    for n in values:
        total += max(60000, (n + 256) * 13)
        slow = min(n, 256 + 2 * 53)
        total += slow * 65 + (n - slow) * 13
    return total <= 350000


def read_record():
    data = json.loads(RECORD.read_text(encoding='utf-8'))
    values = [data['steps'][axis] for axis in 'XYZ']
    if (
        data['home_dir'] != [1, -1, -1]
        or data['microsteps'] != 16
        or any(type(v) is not int or v < 1 for v in values)
    ):
        raise ValueError('Invalid switch calibration')
    if not fits_reset_time(values):
        raise ValueError('Offsets exceed the 350 s reset budget')
    return data


def pressed():
    user = ctypes.windll.user32
    return bool(user.GetAsyncKeyState(2 if user.GetSystemMetrics(23) else 1) & 0x8000)


class Console:
    def __init__(self, args):
        self.args = args
        self.port = None
        self.running = False
        self.pending = self.seq = 0
        self.holding = None
        self.buf = b''
        self.beat = 0
        self.auto = getattr(args, 'find_once', False)
        self.calibration = read_record()

    def start(self, root, status, limits, refresh, receive, armed=None, busy=None):
        self.root, self.status, self.limits = root, status, limits
        self.refresh, self.receive, self.armed = refresh, receive, armed
        if busy is not None:
            def blur(event):
                if event.widget == root and (self.holding or busy() or self.pending):
                    self.stop()
            root.bind('<FocusOut>', blur)
            root.bind('<Unmap>', blur)
        root.bind_all('<ButtonRelease-1>', self.release)
        root.bind('<Escape>', self.stop)
        root.protocol('WM_DELETE_WINDOW', self.close)
        refresh()
        root.after(200, self.connect)
        try:
            root.mainloop()
        finally:
            self.disconnect()

    def connect(self):
        try:
            # Match the explicit port AND trusted serial before entering raw REPL.
            args = self.args
            device = next(
                (p for p in comports() if p.device.casefold() == args.port.casefold()), None
            )
            if not device or (device.serial_number or '').replace(':', '').lower() != args.board_id:
                raise OSError('Port missing or USB serial mismatch')
            self.port = SerialTransport(device.device, timeout=2)
            self.port.enter_raw_repl(soft_reset=False)
            # Check the chip again before loading any board code. Use a fresh dictionary
            # so a previous panel cannot leave enabled axes or callbacks in this one.
            self.execute(
                "import machine, gc\n"
                "if machine.unique_id().hex() != %r: raise OSError('chip_mismatch')\n"
                "_t22 = {'__name__':'_t22_ram', 'calibration':%r}\ngc.collect()"
                % (args.board_id, self.calibration)
            )
            for module in (
                't22_config',
                'tmc2209',
                'homing',
                'arm',
                args.mode + '_panel',
                'session',
            ):
                source = (FIRMWARE / (module + '.py')).read_text(encoding='utf-8')
                self.execute('gc.collect(); exec(%r, _t22)' % source)
            self.port.exec_raw_no_follow("_t22['run_panel'](%r)" % args.board_id)
            self.running = True
            self.port.serial.write_timeout = 0.15
            self.last = monotonic()
            self.poll()
        except Exception as exc:
            self.fail(exc)

    def execute(self, source):
        _, error = self.port.exec_raw(source)
        if error:
            raise OSError(error.decode(errors='replace').strip().splitlines()[-1])

    def disconnect(self):
        port, self.port = self.port, None
        self.holding = None
        self.auto = False
        if port is not None:
            try:
                if self.running:
                    port.serial.write(b'q')
            except OSError:
                pass
            finally:
                port.close()

    def close(self):
        try:
            self.disconnect()
        finally:
            self.root.destroy()

    def fail(self, exc):
        self.disconnect()
        if self.armed is not None:
            self.armed.set(False)
        self.refresh()
        self.status.config(text='Disconnected - cut 12 V', fg='#ad2339')
        self.limits.config(text=str(exc)[-95:], wraplength=470)
        self.root.title('T22 | Disconnected')

    def send(self, data):
        if self.port:
            try:
                if self.port.serial.write(data) != len(data):
                    raise OSError('Incomplete command')
                self.pending = max(self.seq, self.pending) + 1
                self.refresh()
            except Exception as exc:
                self.fail(exc)

    def stop(self, event=None):
        self.auto = False
        self.holding = None
        if self.armed is not None:
            self.armed.set(False)
        self.send(b'!')

    def release(self, event=None):
        if self.holding:
            self.holding = None
            self.send(b's')

    def poll(self):
        reset = self.args.mode == 'reset'
        try:
            now = monotonic()
            if now - self.last > (0.70 if reset else 0.75):
                raise OSError('Board status timeout')
            if self.holding and (not pressed() or self.root.focus_displayof() is None):
                self.release()
            if not self.port:
                return
            # 45 ms heartbeat. Only '+' renews a held move (180 ms board timeout).
            serial = self.port.serial
            if now - self.beat > 0.045:
                serial.write(b'+' if self.holding else b'.')
                self.beat = now
            self.buf += serial.read(serial.in_waiting)
            if b'\x04' in self.buf:
                raise OSError('Board session ended')
            while b'\n' in self.buf:
                line, self.buf = self.buf.split(b'\n', 1)
                if line.startswith(b'HOME ') and self.args.mode == 'home':
                    self.receive(line.decode().split())
                elif line.startswith(b'@ '):
                    fields = line.decode().split()
                    self.seq = int(fields[3 if reset else 4])
                    self.last = monotonic()
                    if self.seq >= self.pending:
                        self.pending = 0
                        if fields[1] in ('ready', 'stopped'):
                            self.holding = None
                    if fields[1] == 'fault':
                        self.holding = None
                        self.auto = False
                        if self.armed is not None:
                            self.armed.set(False)
                    self.receive(fields)
                if not self.port:
                    return
            self.root.after(20 if reset else 25, self.poll)
        except Exception as exc:
            self.fail(exc)
