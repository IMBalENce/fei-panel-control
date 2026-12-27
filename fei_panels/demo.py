"""Pretend panels, so the page can be tried without hardware."""

import math
import time

from .protocol import PANELS, READ_LABEL_LIGHT, READ_LED, REPORT_LEN, WRITE_LABEL_LIGHT, WRITE_LED


class FakeDevice:
    """Behaves like an opened hidapi device: queued reports and LED replies."""

    def __init__(self):
        self.queue = []
        self.sequence = 0
        self.channels = [0] * 16
        self.light = 1
        self.writes = []
        self.unplugged = False

    def push(self, values):
        """values: {byte: value}"""
        report = [0] * REPORT_LEN
        self.sequence = (self.sequence + 1) & 0xFF
        report[1] = self.sequence
        for byte, value in values.items():
            report[byte] = value & 0xFF
        self.queue.append(report)

    def read(self, _size):
        if self.unplugged:
            raise OSError("read error")
        return self.queue.pop(0) if self.queue else []

    def write(self, data):
        payload = list(data)[1:]
        self.writes.append(payload)
        reply = [0] * REPORT_LEN
        reply[0], reply[2], reply[19] = payload[0], payload[2], payload[19]
        if payload[0] == READ_LED:
            reply[3] = self.channels[payload[2]]
        elif payload[0] == WRITE_LED:
            self.channels[payload[2]] = payload[3]
        elif payload[0] == READ_LABEL_LIGHT:
            reply[2] = self.light
        elif payload[0] == WRITE_LABEL_LIGHT:
            self.light = payload[2]
        self.queue.append(reply)
        return len(data)

    def close(self):
        pass


class DemoDevice(FakeDevice):
    """Moves by itself."""

    def __init__(self, panel_id):
        super().__init__()
        self.panel_id = panel_id
        # R3 is left alone because it switches the mode by default.
        self.controls = [c for name, c in PANELS[panel_id]["controls"].items() if name != "R3"]
        self.started = self.last = time.monotonic()
        self.x = self.y = 0

    def read(self, size):
        now = time.monotonic()
        if not self.queue and now - self.last > 0.016:
            self.last = now
            self._animate(now - self.started)
        return super().read(size)

    def _animate(self, t):
        values = {}
        held = [c for c in self.controls if c["kind"] in ("button", "pressure")]
        if held:
            control = held[int(t / 1.2) % len(held)]
            if t % 1.2 < 0.7:
                values[control["byte"]] = 1 << control["bit"] if control["kind"] == "button" else int(15 * (t % 1.2) / 0.7)
        knobs = [c for c in self.controls if c["kind"] == "knob"]
        knob = knobs[int(t / 3) % len(knobs)]
        if t % 3 < 1:
            values[knob["byte"]] = 1 if int(t / 9) % 2 else -1
        if self.panel_id == "RHP":
            size = 84 * max(0.0, math.sin(t * 0.7))
            x, y = round(size * math.cos(t * 1.9)), round(size * math.sin(t * 1.9))
            values[12], values[13] = x - self.x, -(y - self.y)
            self.x, self.y = x, y
        elif self.panel_id == "LHP" and t % 5 < 3:
            values[12], values[13] = round(4 * math.cos(t * 2.3)), round(4 * math.sin(t * 3.1))
        self.push(values)


class DemoPanels:
    def find(self):
        return {panel_id: panel_id for panel_id in PANELS}

    def open(self, path):
        return DemoDevice(path)
