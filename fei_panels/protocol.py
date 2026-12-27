"""What the FEI hand panels send and accept.

Nothing in here touches hardware, so all of it can be tested offline.

Input reports are 20 bytes. Byte 0 is zero for control reports and byte 1
counts reports, wrapping at 255. A nonzero byte 0 marks a reply to a command.

The LED commands follow the protocol description published by the FEIghtstick
project (https://github.com/Disturbed-Electrons/FEIghtstick).
"""

import math
from collections import deque

VENDOR_ID = 0x0F3F
REPORT_LEN = 20

BUTTON = "button"
PRESSURE = "pressure"
KNOB = "knob"
TRACKBALL = "trackball"
JOYSTICK = "joystick"

PRESSURE_MAX = 15


def signed8(raw):
    return raw - 256 if raw >= 128 else raw


def _button(byte, bit, label):
    return {"kind": BUTTON, "byte": byte, "bit": bit, "label": label}


def _pressure(byte, label):
    return {"kind": PRESSURE, "byte": byte, "label": label}


def _knob(byte, label, sign=1, counts=2):
    return {"kind": KNOB, "byte": byte, "label": label, "sign": sign, "counts": counts}


PANELS = {
    "LHP": {
        "title": "TEM left panel",
        "family": "TEM",
        "product_id": 0x0100,
        "controls": {
            "trackball": {"kind": TRACKBALL, "byte": 12, "label": "Trackball"},
            "trackball_minus": _button(2, 0, "Trackball −"),
            "trackball_plus": _button(2, 1, "Trackball +"),
            "L1": _button(2, 2, "L1"),
            "L2": _button(2, 3, "L2"),
            "L3": _button(2, 4, "L3"),
            "multiX_minus": _button(2, 5, "Multifunction fine (−)"),
            "multiX_plus": _button(2, 6, "Multifunction coarse (+)"),
            "exposure": _button(2, 7, "Exposure"),
            "stigmator": _button(3, 0, "Stigmator"),
            "intensity_plus": _button(3, 1, "Intensity coarse (+)"),
            "intensity_minus": _button(3, 2, "Intensity fine (−)"),
            "beta_up": _pressure(4, "β tilt up"),
            "beta_down": _pressure(5, "β tilt down"),
            "alpha_right": _pressure(6, "α tilt right"),
            "alpha_left": _pressure(7, "α tilt left"),
            "intensity": _knob(14, "Intensity"),
            "multiX": _knob(17, "Multifunction X"),
        },
        # LED channel numbers, by the control each LED belongs to.
        "leds": {
            "L1": {"red": 11, "green": 3},
            "L2": {"red": 10, "green": 2},
            "L3": {"red": 9, "green": 1},
            "intensity_minus": {"red": 8},
            "intensity_plus": {"red": 0},
            "exposure": {"red": 6},
            "stigmator": {"red": 14},
        },
    },
    "RHP": {
        "title": "TEM right panel",
        "family": "TEM",
        "product_id": 0x0101,
        "controls": {
            "joystick": {"kind": JOYSTICK, "byte": 12, "label": "Joystick"},
            "joy_minus": _button(2, 0, "Joystick −"),
            "joy_plus": _button(2, 1, "Joystick +"),
            "dark_field": _button(2, 2, "Dark field"),
            "diff": _button(2, 3, "Diffraction"),
            "wobbler": _button(2, 4, "Wobbler"),
            "euc_focus": _button(2, 5, "Eucentric focus"),
            "R1": _button(2, 6, "R1"),
            "R2": _button(2, 7, "R2"),
            "R3": _button(3, 0, "R3"),
            "z_axis_down": _pressure(4, "Z axis down"),
            "z_axis_up": _pressure(5, "Z axis up"),
            "focus_fine": _knob(14, "Focus (inner knob)"),
            "focus_coarse": _knob(15, "Focus step (outer ring)", sign=-1),
            "magnification": _knob(16, "Magnification"),
            "multiY": _knob(17, "Multifunction Y"),
        },
        "leds": {
            "R1": {"red": 13, "green": 4},
            "R2": {"red": 12, "green": 3},
            "R3": {"red": 11, "green": 2},
            "wobbler": {"red": 5},
            "dark_field": {"red": 6},
            "diff": {"red": 14},
        },
    },
    "SEM": {
        "title": "SEM panel",
        "family": "SEM",
        "product_id": 0x0103,
        "controls": {
            # The magnification knob clicks: four counts per click.
            "magnification": _knob(11, "Magnification", counts=4),
            "coarse_focus": _knob(12, "Coarse focus"),
            "fine_focus": _knob(13, "Fine focus"),
            "shift_y": _knob(14, "Shift Y"),
            "shift_x": _knob(15, "Shift X"),
            "stigmator_x": _knob(16, "Stigmator X"),
            "stigmator_y": _knob(17, "Stigmator Y"),
            "brightness": _knob(18, "Brightness"),
            "contrast": _knob(19, "Contrast"),
        },
        "leds": {},
    },
}


# Electron Sketch: the knobs that move the pen, and along which axis.
SKETCH_KNOBS = {
    "SEM.shift_x": "x", "SEM.shift_y": "y",
    "LHP.multiX": "x", "RHP.multiY": "y",
}
# What can drive the stage there. The buttons change its speed.
STAGE_DRIVES = {
    "joystick": {"RHP.joystick", "RHP.joy_minus", "RHP.joy_plus"},
    "trackball": {"LHP.trackball", "LHP.trackball_minus", "LHP.trackball_plus"},
}


def control_ids():
    return [f"{panel}.{name}" for panel, info in PANELS.items() for name in info["controls"]]


def control_info(control_id):
    panel, _, name = control_id.partition(".")
    return PANELS[panel]["controls"][name]


class JoystickTracker:
    """Turns the joystick's movement reports into a position.

    The stick reports only changes of tilt, and nothing while it is held still.
    The position is therefore the running sum, and silence must never be taken
    as "released". The sum is set to zero only when the stick is idle and
    already almost there. A lost report widens that window by the most the
    missing reports could have moved the stick.
    """

    IDLE_SECONDS = 0.4
    NEAR_CENTER = 4
    COUNTS_PER_LOST_REPORT = 7
    MAX_WINDOW = 30

    def __init__(self):
        self.x = 0
        self.y = 0
        self.lost = 0
        self.last_motion = None

    def move(self, dx, dy, now):
        if dx or dy:
            self.x += dx
            self.y += dy
            self.last_motion = now

    def report_lost(self, count):
        self.lost += count

    def tick(self, now):
        if self.last_motion is None or now - self.last_motion < self.IDLE_SECONDS:
            return
        window = min(self.NEAR_CENTER + self.COUNTS_PER_LOST_REPORT * self.lost, self.MAX_WINDOW)
        if math.hypot(self.x, self.y) <= window:
            self.recenter()

    def recenter(self):
        self.x = 0
        self.y = 0
        self.lost = 0
        self.last_motion = None


def shape_stick(x, y, range_x, range_y, deadzone):
    """Scale counts to -1..1 with a round deadzone and no jump at its edge."""
    nx = max(-1.0, min(1.0, x / range_x))
    ny = max(-1.0, min(1.0, y / range_y))
    size = math.hypot(nx, ny)
    if size <= deadzone:
        return 0.0, 0.0
    target = min(1.0, (size - deadzone) / (1.0 - deadzone))
    return nx / size * target, ny / size * target


class PanelDecoder:
    """Decodes the control reports of one panel."""

    def __init__(self, panel_id):
        self.panel_id = panel_id
        self.controls = PANELS[panel_id]["controls"]
        self.sequence = None
        self.levels = {
            name: 0 for name, c in self.controls.items() if c["kind"] in (BUTTON, PRESSURE)
        }
        self.joystick = JoystickTracker() if "joystick" in self.controls else None

    def decode(self, report, now):
        """Update held state and return this report's movement as {name: value}."""
        if len(report) < REPORT_LEN or report[0] != 0:
            return {}
        lost = 0 if self.sequence is None else (report[1] - self.sequence - 1) % 256
        self.sequence = report[1]
        if lost and self.joystick:
            self.joystick.report_lost(lost)

        motion = {}
        for name, control in self.controls.items():
            kind = control["kind"]
            raw = report[control["byte"]]
            if kind == BUTTON:
                self.levels[name] = (raw >> control["bit"]) & 1
            elif kind == PRESSURE:
                self.levels[name] = raw
            elif kind == KNOB:
                if raw:
                    motion[name] = signed8(raw) * control["sign"]
            else:
                # Right and down are positive for the trackball; right and up
                # for the joystick.
                dx, dy = signed8(raw), signed8(report[control["byte"] + 1])
                if kind == JOYSTICK:
                    self.joystick.move(dx, -dy, now)
                elif dx or dy:
                    motion[name] = (dx, dy)
        return motion


# --- Commands -------------------------------------------------------------

READ_LED = 0x07
WRITE_LED = 0x08
WRITE_LABEL_LIGHT = 0x06
READ_LABEL_LIGHT = 0x05


def command_payload(operation, sequence, byte2=0, byte3=0):
    payload = [0] * REPORT_LEN
    payload[0] = operation
    payload[2] = byte2
    payload[3] = byte3
    payload[19] = sequence & 0xFF
    return payload


class LedController:
    """Drives one panel's LEDs, one acknowledged command at a time.

    It reads the LEDs and keeps reading them, because the panels also change
    them by themselves. It writes only between take() and release(), and only
    after the panel has answered a read. Any unexpected answer stops it,
    because arbitrary writes have disconnected these panels before.

    It asks for each channel by itself (07). Command 09 answers for all of
    them at once, but these panels pack that answer into bits, not into the
    bytes that the FEIghtstick description gives.
    """

    TIMEOUT = 0.5
    REFRESH = 2.0
    RETRIES = 2

    def __init__(self, panel_id, send):
        self.leds = PANELS[panel_id]["leds"]
        self.used = [c for led in self.leds.values() for c in led.values()]
        self.queue = []       # Channels still to ask for.
        self.trace = deque(maxlen=40)  # The latest commands and answers, as text.
        self.send = send
        self.status = "off"
        self.error = None
        self.sequence = 0
        self.pending = None
        self.channels = {}
        self.next_read = 0.0
        self.unanswered = 0
        self.original = None  # The states to put back; set while taken.
        self.light = None
        self.original_light = None
        self.wanted = {}
        self.wanted_light = None

    def start(self):
        if not self.leds:
            self.status = "unsupported"
            return
        if self.status in ("checking", "ready"):
            return
        self.status = "checking"

    def take(self):
        """Start changing the LEDs, remembering how they were."""
        if self.original is None:
            self.original = dict(self.channels)
            self.original_light = self.light

    def release(self):
        self.original = self.original_light = None
        self.wanted = {}
        self.wanted_light = None

    def fail(self, message):
        self.status = "error"
        self.error = message
        self.pending = None

    def want(self, colors, light=None):
        """colors: {led name: "off" | "red" | "green"}; light: True, False or None."""
        wanted = {}
        for name, color in colors.items():
            channels = self.leds.get(name)
            if channels:
                for channel_color, channel in channels.items():
                    wanted[channel] = channel_color == color
        self.wanted = wanted
        self.wanted_light = light

    def want_original(self):
        self.wanted = dict(self.original)
        self.wanted_light = self.original_light

    def settled(self):
        return self.status != "ready" or (self.pending is None and self._next() is None)

    def _next(self):
        changes = [(on, c) for c, on in self.wanted.items() if self.channels.get(c) != on]
        if changes:
            on, channel = min(changes)  # False sorts first: turn colors off before on.
            return WRITE_LED, channel, int(on)
        if None not in (self.light, self.wanted_light) and self.wanted_light != self.light:
            return WRITE_LABEL_LIGHT, int(self.wanted_light), 0
        return None

    def _next_read(self, now):
        if now >= self.next_read and not self.queue:
            self.next_read = now + self.REFRESH
            self.queue = list(self.used)
        return (READ_LED, self.queue[0], 0) if self.queue else None

    def tick(self, now):
        if self.status not in ("checking", "ready"):
            return
        if self.pending:
            if now - self.pending[2] <= self.TIMEOUT:
                return
            self.unanswered += 1
            if self.status == "checking" or self.unanswered > self.RETRIES:
                self.fail("The panel did not answer an LED command.")
                return
            self.pending = None
            self.next_read = now
        if self.status == "checking":
            known = len(self.channels) == len(self.used)
            command = (READ_LABEL_LIGHT, 0, 0) if known else self._next_read(now)
        else:
            command = self._next() or self._next_read(now)
        if command is None:
            return
        self.sequence = (self.sequence + 1) & 0xFF
        self.pending = (command, self.sequence, now)
        payload = command_payload(command[0], self.sequence, *command[1:])
        self.trace.append("sent   " + bytes(payload).hex(" "))
        try:
            written = self.send([0] + payload)
        except (OSError, ValueError) as exc:
            self.fail(f"LED command failed: {exc}")
            return
        if written < 0:
            self.fail("Windows could not send an LED command to the panel.")

    def read_soon(self, now):
        """A button press can change the LEDs, so don't wait for the next read."""
        self.next_read = min(self.next_read, now + 0.2)

    def reply(self, report):
        self.trace.append("answer " + bytes(report).hex(" "))
        if not self.pending:
            return
        (operation, byte2, byte3), sequence, _ = self.pending
        if report[0] != operation or report[19] != sequence:
            return
        if operation == READ_LED and report[1] == 0 and report[2] != byte2:
            return
        self.pending = None
        self.unanswered = 0
        if report[1] != 0:
            if operation == READ_LABEL_LIGHT:
                self.status = "ready"  # Leave the label lights alone.
            else:
                self.fail(f"The panel refused LED command {operation} (status {report[1]}).")
        elif operation == READ_LED:
            self.queue = [channel for channel in self.queue if channel != byte2]
            self.channels[byte2] = report[3] != 0
        elif operation == READ_LABEL_LIGHT:
            self.light = report[2] != 0
            self.status = "ready"
        elif operation == WRITE_LED:
            self.channels[byte2] = bool(byte3)
        elif operation == WRITE_LABEL_LIGHT:
            self.light = bool(byte2)
