from machine import I2C, Pin, unique_id
from time import ticks_ms, ticks_diff, sleep_ms
from array import array
from binascii import hexlify
from math import sqrt, isfinite
import struct

bus = I2C(0, scl=Pin(3), sda=Pin(4), freq=400000)
ADDR = 0x33
camera = None
sequence = 0


def read(reg, n=1):
    return bus.readfrom_mem(ADDR, reg, n * 2, addrsize=16)


def word(reg):
    return struct.unpack(">H", read(reg))[0]


def write(reg, value):
    bus.writeto_mem(ADDR, reg, struct.pack(">H", value), addrsize=16)


def signed(x, bits):
    sign = 1 << (bits - 1)
    return (x & (sign - 1)) - (x & sign)


def coefficients(e, base):
    scales = e[base]
    def terms(start, count, shift):
        return [signed(e[start + i // 4] >> (4 * (i % 4)), 4) << shift
                for i in range(count)]
    rows = terms(base + 2, 24, (scales >> 8) & 15)
    cols = terms(base + 8, 32, (scales >> 4) & 15)
    ref = e[base + 1]
    if base == 16:
        ref = signed(ref, 16)
    return [ref + rows[p // 32] + cols[p % 32] +
            (signed(e[64 + p] >> (10 if base == 16 else 4), 6) << (scales & 15))
            for p in range(768)]


class MLX90640:
    def __init__(self):
        data = read(0x2400, 832)
        e = [struct.unpack_from(">H", data, i)[0] for i in range(0, 1664, 2)]
        self.bad = [p for p in range(768) if not e[64+p] or e[64+p] & 1]
        if len(self.bad) > 4:
            raise ValueError("invalid calibration")
        self.offset = coefficients(e, 16)
        self.tgc = signed(e[60], 8) / 32
        scale = e[32] >> 12
        cp = signed(e[57], 10) / 2.0 ** (scale + 27)
        correction = self.tgc * cp * (1 + signed(e[57] >> 10, 6) / 256)
        self.alpha = array('f')
        for a in coefficients(e, 32):
            self.alpha.append(a / 2.0 ** (scale + 30) - correction)
        self.kta = array('f')
        self.kv = array('f')
        ts = 2.0 ** (8 + ((e[56] >> 4) & 15))
        vs = 2.0 ** ((e[56] >> 8) & 15)
        for p in range(768):
            row = (p >> 5) & 1
            col = p & 1
            k = signed(e[54 + col] >> (8 - row * 8), 8)
            self.kta.append((k + (signed(e[64+p] >> 1, 3) << (e[56] & 15))) / ts)
            self.kv.append(signed(e[52] >> (12 - col * 8 - row * 4), 4) / vs)
        self.cp_t = signed(e[59], 8) / ts
        self.cp_v = signed(e[59] >> 8, 8) / vs
        self.cp_offset = signed(e[58], 10)
        self.cp_delta = signed(e[58] >> 10, 6)
        self.ks = [signed(e[61+i//2] >> (8*(i%2)), 8) / 2.0 ** (8+(e[63]&15))
                   for i in range(4)]
        step = ((e[63] >> 12) & 3) * 10
        t2 = ((e[63] >> 4) & 15) * step
        t3 = t2 + ((e[63] >> 8) & 15) * step
        self.ct = (-40, 0, t2, t3)
        c2 = 1 + self.ks[1] * t2
        self.corr = (1 / (1 + self.ks[0]*40), 1, c2, c2*(1+self.ks[2]*(t3-t2)))
        self.e = e[:64]
        # Use the factory calibration pattern, 4 subpages per second, both subpages enabled.
        self.chess = not (e[10] & 0x800)
        ctrl = (word(0x800D) & 0xEC60) | 0x181
        write(0x800D, ctrl | (0x1000 if self.chess else 0))
        self.res = 2.0 ** (((e[56] >> 12) & 3) - ((ctrl >> 10) & 3))

        self.pages = (bytearray(1664), bytearray(1664))
        self.tx_frame = None

    def capture(self):
        start = ticks_ms()
        seen = 0
        write(0x8000, 0x30)
        while seen != 3:
            if ticks_diff(ticks_ms(), start) > 1800:
                raise OSError("subpage timeout")
            status = word(0x8000)
            if not status & 8:
                sleep_ms(5)
                continue
            write(0x8000, 0x30)
            page = status & 1
            bus.readfrom_mem_into(ADDR, 0x0400, self.pages[page], addrsize=16)
            if word(0x8000) & 8:
                raise OSError("frame overrun")
            seen |= 1 << page
        return self.pages

    def convert(self, raw, page, result, emissivity):
        def sample(i):
            return struct.unpack_from(">h", raw, 2*i)[0]
        e = self.e
        dv = (self.res*sample(810) - ((e[51]&255)-256)*32 + 8192) / (32*signed(e[51] >> 8, 8))
        ptat = sample(800)
        art = 262144.0 * ptat / (ptat*(8 + (e[16] >> 12)/4) + sample(768))
        dt = (art / (1 + signed(e[50] >> 10, 6)*dv/4096) - e[49]) * 8 / signed(e[50], 10)
        ambient = dt + 298.15
        reflected = (ambient - 8) ** 4
        background = reflected + (ambient**4 - reflected) / emissivity
        gain = signed(e[48], 16) / sample(778)
        cp = sample(776 + 32*page)*gain - (self.cp_offset + page*self.cp_delta) * (1+self.cp_t*dt) * (1+self.cp_v*dv)
        factor = 1 + signed(e[60] >> 8, 8)*dt/8192
        ks, ct = self.ks, self.ct
        for p in range(768):
            pattern = (p >> 5) & 1
            if self.chess:
                pattern ^= p & 1
            if pattern != page or p in self.bad:
                continue
            value = sample(p)
            if value == 0x7fff:
                raise ValueError("invalid pixel")
            offset = self.offset[p]*(1+self.kta[p]*dt)*(1+self.kv[p]*dv)
            ir = (value*gain - offset - self.tgc*cp) / (emissivity*self.alpha[p]*factor)
            approx = sqrt(sqrt(ir + background)) - 273.15
            t = sqrt(sqrt(ir/(1+ks[1]*approx) + background)) - 273.15
            r = 0 if t < 0 else 1 if t < ct[2] else 2 if t < ct[3] else 3
            t = sqrt(sqrt(ir/(self.corr[r]*(1+ks[r]*(t-ct[r]))) + background)) - 273.15
            if not isfinite(t):
                raise ValueError("invalid temperature")
            result[p] = t

    def frame(self, emissivity, result=None):
        if result is None:
            result = array('f', [0.0] * 768)
        for page, raw in enumerate(self.capture()):
            self.convert(raw, page, result, emissivity)
        for p in self.bad:
            y, x = divmod(p, 32)
            neighbors = [result[j*32+i] for j in range(max(0,y-1), min(24,y+2))
                         for i in range(max(0,x-1), min(32,x+2)) if j*32+i not in self.bad]
            result[p] = sum(neighbors)/len(neighbors)
        return result


def status():
    return "MLX90640", hexlify(unique_id()).decode(), ADDR in bus.scan(), sequence


def read_frame(emissivity=0.95, *, _stream=False):
    global camera, sequence
    if camera is None:
        camera = MLX90640()
    frame = camera.frame(emissivity, camera.tx_frame if _stream else None)
    if _stream:
        camera.tx_frame = frame
    sequence += 1
    return frame


def send(emissivity):
    frame = memoryview(read_frame(emissivity, _stream=True))
    print("MLX1", sequence, ticks_ms(), end=" ")
    for start in range(0, 768, 64):
        print(hexlify(frame[start:start + 64]).decode(), end="")
    print()
