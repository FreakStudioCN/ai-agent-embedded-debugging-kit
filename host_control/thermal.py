import argparse
import ast
from datetime import datetime
from pathlib import Path

import numpy as np
from mpremote.transport_serial import SerialTransport
from serial.tools.list_ports import comports


class ThermalCamera:
    @staticmethod
    def ports():
        return {p.serial_number.replace(":", "").lower(): p.device for p in comports()
                if (p.vid, p.pid) == (0x303A, 0x1001) and p.serial_number
                and not (p.location or "").endswith(".2")}

    def __init__(self, port=None, emissivity=0.95, timeout=5, device_id=None):
        self.uid = device_id.replace(":", "").lower() if device_id else None
        if not port:
            devices = self.ports()
            if not self.uid and len(devices) == 1:
                self.uid = next(iter(devices))
            if self.uid not in devices:
                raise OSError(f"Select an available device by ID or port: {devices}")
            port = devices[self.uid]
        self.port = port
        self.error = None
        self.emissivity = float(emissivity)
        if not 0 < self.emissivity <= 1:
            raise ValueError("Emissivity must be in (0, 1]")
        self.timeout = timeout
        self.link = SerialTransport(port)

    def __enter__(self):
        try:
            self.reset()
            return self
        except BaseException:
            self.link.close()
            raise

    def __exit__(self, *args):
        try:
            self.link.exit_raw_repl()
        finally:
            self.link.close()

    def _call(self, command):
        try:
            data, error = self.link.exec_raw(command, timeout=self.timeout)
            if error:
                raise RuntimeError(error.decode().strip())
            return data.decode().strip()
        except Exception as exc:
            self.error = str(exc)
            raise

    def reset(self):
        self.link.enter_raw_repl(soft_reset=True, timeout_overall=self.timeout)
        self._call("import sys, mlx90640 as cam")
        self.sequence = self.ticks_ms = 0
        self.error = None
        info = self.get_info()
        if self.uid and info["id"] != self.uid:
            raise OSError("Unexpected device ID")
        return info

    def get_info(self):
        firmware, board = ast.literal_eval(self._call("print((sys.version, sys.implementation._machine))"))
        return dict(self.get_status(), firmware=firmware, board=board)

    def get_error(self):
        return self.error

    def get_status(self):
        model, uid, online, count = ast.literal_eval(self._call("print(cam.status())"))
        if not online:
            self.error = "MLX90640 offline at 0x33"
        return dict(port=self.port, id=uid, sensor=model, online=online,
                    frames=count, width=32, height=24, unit="°C", last_error=self.error)

    status = get_status

    def read_frame(self):
        try:
            tag, number, ticks, payload = self._call(f"cam.send({self.emissivity})").split()
            if tag != "MLX1" or len(payload) != 6144:
                raise ValueError("Incomplete MLX90640 frame")
            frame = np.frombuffer(bytes.fromhex(payload), dtype="<f4").reshape(24, 32)
            self.sequence, self.ticks_ms = int(number), int(ticks)
            return frame
        except ValueError as exc:
            self.error = str(exc)
            raise

    def get_hotspot(self, threshold=None, frame=None):
        if frame is None:
            frame = self.read_frame()
        y, x = np.unravel_index(frame.argmax(), frame.shape)
        peak = float(frame[y, x])
        return dict(x=int(x), y=int(y), temperature=peak,
                    alarm=None if threshold is None else peak >= threshold)

    def frames(self):
        while True:
            yield self.read_frame()

    def get_max_temp(self, frame=None):
        return float(np.max(self.read_frame() if frame is None else frame))

    def get_min_temp(self, frame=None):
        return float(np.min(self.read_frame() if frame is None else frame))

    def get_avg_temp(self, frame=None):
        return float(np.mean(self.read_frame() if frame is None else frame))

    def get_region_temp(self, x, y, width, height, frame=None):
        if not (0 <= x < x+width <= 32 and 0 <= y < y+height <= 24):
            raise ValueError("Region outside 32x24 frame")
        if frame is None:
            frame = self.read_frame()
        return self.get_avg_temp(frame[y:y+height, x:x+width])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port")
    parser.add_argument("--id")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--threshold", type=float, help="Alarm temperature in °C")
    parser.add_argument("--emissivity", type=float, default=0.95)
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--save", metavar="PNG")
    parser.add_argument("--csv", metavar="CSV")
    parser.add_argument("--no-show", action="store_true")
    args = parser.parse_args()
    if args.list:
        print(ThermalCamera.ports())
        return
    with ThermalCamera(args.port, args.emissivity, device_id=args.id) as camera:
        print(camera.get_info())
        if args.status:
            return
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(8, 6.6), layout="constrained")
        image = ax.imshow(np.zeros((24, 32)), cmap="inferno", interpolation="nearest")
        fig.colorbar(image, ax=ax, label="°C")
        point, = ax.plot([], [], "o", mfc="none", mec="#162b40", mew=1.6, markersize=11)
        ax.set_xticks([0, 5, 10, 15, 20, 25, 31])
        ax.set_yticks([0, 5, 10, 15, 20, 23])
        fig.suptitle("MLX90640    /    32 × 24", weight="bold", fontsize=15)
        for frame in camera.frames():
            now = datetime.now().astimezone()
            low, high, avg = frame.min(), frame.max(), frame.mean()
            hot = camera.get_hotspot(args.threshold, frame)
            x, y = hot["x"], hot["y"]
            title = f"Min {low:.2f}   Mean {avg:.2f}   Max {high:.2f} °C at ({x}, {y})"
            if args.threshold is not None:
                title += f"   {'ALARM' if hot['alarm'] else 'Below'} {args.threshold:g} °C"
            print(camera.sequence, title, flush=True)
            image.set_data(frame)
            image.set_clim(low, max(high, low + 0.1))
            point.set_data([x], [y])
            ax.set_title(title, fontsize=11, pad=10)
            ax.set_xlabel(f"{now:%Y-%m-%d %H:%M:%S %z}    /    {camera.port}    /    ε = {camera.emissivity:g}    /    Frame {camera.sequence}")
            suffix = now.strftime("_%Y%m%d_%H%M%S_%f") if args.live else ""
            if args.csv:
                path = Path(args.csv)
                np.savetxt(path.with_name(path.stem + suffix + ".csv"), frame, delimiter=",", fmt="%.9g")
            if args.save:
                path = Path(args.save)
                fig.savefig(path.with_name(path.stem + suffix + ".png"), dpi=150)
            if not args.live:
                break
            if not args.no_show:
                plt.pause(0.05)
                if not plt.fignum_exists(fig.number):
                    break
    if not args.no_show and not args.live:
        plt.show()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
