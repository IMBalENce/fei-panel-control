"""Sends keyboard, mouse and virtual controller input to Windows."""

import ctypes
import sys

# name: virtual-key code
KEYS = {
    **{chr(c): c for c in range(ord("A"), ord("Z") + 1)},
    **{str(d): 0x30 + d for d in range(10)},
    **{f"F{n}": 0x6F + n for n in range(1, 25)},
    "Ctrl": 0x11, "Shift": 0x10, "Alt": 0x12, "Win": 0x5B,
    "Enter": 0x0D, "Esc": 0x1B, "Space": 0x20, "Tab": 0x09, "Backspace": 0x08,
    "Delete": 0x2E, "Insert": 0x2D, "Home": 0x24, "End": 0x23,
    "PageUp": 0x21, "PageDown": 0x22,
    "Up": 0x26, "Down": 0x28, "Left": 0x25, "Right": 0x27,
    "PrintScreen": 0x2C, "Pause": 0x13, "CapsLock": 0x14,
    "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, "\\": 0xDC, ";": 0xBA,
    "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF, "`": 0xC0,
    "Num0": 0x60, "Num1": 0x61, "Num2": 0x62, "Num3": 0x63, "Num4": 0x64,
    "Num5": 0x65, "Num6": 0x66, "Num7": 0x67, "Num8": 0x68, "Num9": 0x69,
    "NumMultiply": 0x6A, "NumAdd": 0x6B, "NumSubtract": 0x6D,
    "NumDecimal": 0x6E, "NumDivide": 0x6F,
    "VolumeUp": 0xAF, "VolumeDown": 0xAE, "VolumeMute": 0xAD,
    "PlayPause": 0xB3, "NextTrack": 0xB0, "PreviousTrack": 0xB1,
}
MODIFIERS = ("Ctrl", "Shift", "Alt", "Win")
if sys.platform == "darwin":  # The same key, by its Mac name. mac.py sends it.
    KEYS["Cmd"] = KEYS["Win"]
    MODIFIERS += ("Cmd",)

# These have no reliable scan code, so they go out as virtual keys.
_VIRTUAL_ONLY = {
    "VolumeUp", "VolumeDown", "VolumeMute", "PlayPause", "NextTrack",
    "PreviousTrack", "Pause", "PrintScreen",
}
_EXTENDED = {
    "Win", "Delete", "Insert", "Home", "End", "PageUp", "PageDown", "Up",
    "Down", "Left", "Right", "NumDivide", "PrintScreen",
}

MOUSE_BUTTONS = {
    "left": (0x0002, 0x0004, 0),
    "right": (0x0008, 0x0010, 0),
    "middle": (0x0020, 0x0040, 0),
    "back": (0x0080, 0x0100, 1),
    "forward": (0x0080, 0x0100, 2),
}

PAD_BUTTONS = {
    "a": "XUSB_GAMEPAD_A", "b": "XUSB_GAMEPAD_B",
    "x": "XUSB_GAMEPAD_X", "y": "XUSB_GAMEPAD_Y",
    "lb": "XUSB_GAMEPAD_LEFT_SHOULDER", "rb": "XUSB_GAMEPAD_RIGHT_SHOULDER",
    "back": "XUSB_GAMEPAD_BACK", "start": "XUSB_GAMEPAD_START",
    "guide": "XUSB_GAMEPAD_GUIDE",
    "ls": "XUSB_GAMEPAD_LEFT_THUMB", "rs": "XUSB_GAMEPAD_RIGHT_THUMB",
    "up": "XUSB_GAMEPAD_DPAD_UP", "down": "XUSB_GAMEPAD_DPAD_DOWN",
    "left": "XUSB_GAMEPAD_DPAD_LEFT", "right": "XUSB_GAMEPAD_DPAD_RIGHT",
}
PAD_TRIGGERS = ("lt", "rt")


class _MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long), ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_void_p),
    ]


class _KeyboardInput(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class _InputUnion(ctypes.Union):
    _fields_ = [("mi", _MouseInput), ("ki", _KeyboardInput)]


class _Input(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _InputUnion)]


class WindowsDesktop:
    """Keyboard and mouse through SendInput."""

    def __init__(self):
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        try:
            # Real pixels on every monitor (-4), so move_to lands where cursor read.
            self.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            pass  # Before Windows 10.

    def _send(self, item):
        # Windows refuses input while an administrator window or the lock
        # screen has focus. That is not a reason to stop the driver.
        return self.user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(item)) == 1

    def _mouse(self, dx=0, dy=0, data=0, flags=0):
        event = _MouseInput(dx, dy, data & 0xFFFFFFFF, flags, 0, None)
        return self._send(_Input(0, _InputUnion(mi=event)))

    def key(self, name, down):
        code = KEYS[name]
        flags = 0 if down else 0x0002
        if name in _EXTENDED:
            flags |= 0x0001
        # Many games read scan codes and ignore virtual keys.
        scan = 0 if name in _VIRTUAL_ONLY else self.user32.MapVirtualKeyW(code, 0)
        if scan:
            event = _KeyboardInput(0, scan, flags | 0x0008, 0, None)
        else:
            event = _KeyboardInput(code, 0, flags, 0, None)
        return self._send(_Input(1, _InputUnion(ki=event)))

    def mouse_button(self, name, down):
        press, release, data = MOUSE_BUTTONS[name]
        return self._mouse(data=data, flags=press if down else release)

    def mouse_move(self, dx, dy):
        return self._mouse(dx, dy, flags=0x0001)

    def cursor(self):
        point = (ctypes.c_long * 2)()
        self.user32.GetCursorPos(ctypes.byref(point))
        return point[0], point[1]

    def move_to(self, x, y):
        """Goes through SendInput too, so it can't overtake a button release."""
        left, top, width, height = (self.user32.GetSystemMetrics(n) for n in (76, 77, 78, 79))
        scale = lambda value, size: round(value * 65535 / max(1, size - 1))
        return self._mouse(scale(x - left, width), scale(y - top, height), flags=0xC001)

    def scroll(self, amount, horizontal=False):
        return self._mouse(data=amount, flags=0x1000 if horizontal else 0x0800)


class VirtualPad:
    """A virtual Xbox 360 controller. It exists only between open and close."""

    def __init__(self):
        import vgamepad

        self.buttons = vgamepad.XUSB_BUTTON
        self.pad = vgamepad.VX360Gamepad()

    def apply(self, buttons, axes):
        self.pad.reset()
        for name in buttons:
            self.pad.press_button(getattr(self.buttons, PAD_BUTTONS[name]))
        self.pad.left_joystick(round(axes["lx"] * 32767), round(axes["ly"] * 32767))
        self.pad.right_joystick(round(axes["rx"] * 32767), round(axes["ry"] * 32767))
        self.pad.left_trigger(round(axes["lt"] * 255))
        self.pad.right_trigger(round(axes["rt"] * 255))
        self.pad.update()

    def close(self):
        self.pad.reset()
        self.pad.update()
        self.pad = None  # vgamepad unplugs the controller when it is freed.


class DryRunDesktop:
    """Accepts everything and sends nothing. Used by --demo and the tests."""

    def __init__(self):
        self.log = []
        self.position = (500, 500)

    def key(self, name, down):
        self.log.append(("key", name, down))
        return True

    def mouse_button(self, name, down):
        self.log.append(("mouse", name, down))
        return True

    def mouse_move(self, dx, dy):
        self.log.append(("move", dx, dy))
        self.position = (self.position[0] + dx, self.position[1] + dy)
        return True

    def cursor(self):
        return self.position

    def move_to(self, x, y):
        self.log.append(("move_to", x, y))
        self.position = (x, y)
        return True

    def scroll(self, amount, horizontal=False):
        self.log.append(("scroll", amount, horizontal))
        return True


class DryRunPad:
    def __init__(self):
        self.state = None

    def apply(self, buttons, axes):
        self.state = (sorted(buttons), dict(axes))

    def close(self):
        self.state = None


def connected_controllers():
    """Xbox controller numbers (0-3) that Windows currently reports."""
    if sys.platform != "win32":
        return []
    for library in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
        try:
            xinput = ctypes.WinDLL(library)
            break
        except OSError:
            continue
    else:
        return []
    state = ctypes.create_string_buffer(16)
    return [n for n in range(4) if xinput.XInputGetState(n, state) == 0]
