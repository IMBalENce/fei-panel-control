"""Sends keyboard and mouse input to macOS.

macOS asks for one permission: System Settings > Privacy & Security >
Device Control and Data Access (Accessibility before macOS 27), for the program
that runs Python (normally Terminal). Reading the panels needs no permission.
"""

import ctypes
import time

import Quartz
from AppKit import NSEvent

# Position-independent keys: macOS virtual key codes. Letters, digits and
# punctuation are looked up in the keyboard layout instead, because Z and Y,
# for example, change places on a German keyboard.
_FIXED = {
    "Ctrl": 59, "Shift": 56, "Alt": 58, "Cmd": 55, "Win": 55,
    "Enter": 36, "Esc": 53, "Space": 49, "Tab": 48, "Backspace": 51,
    "Delete": 117, "Insert": 114, "Home": 115, "End": 119,
    "PageUp": 116, "PageDown": 121, "Up": 126, "Down": 125, "Left": 123, "Right": 124,
    "CapsLock": 57,
    **{f"F{n}": code for n, code in enumerate(
        (122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111,
         105, 107, 113, 106, 64, 79, 80, 90), start=1)},
    **{f"Num{n}": code for n, code in enumerate((82, 83, 84, 85, 86, 87, 88, 89, 91, 92))},
    "NumMultiply": 67, "NumAdd": 69, "NumSubtract": 78, "NumDecimal": 65, "NumDivide": 75,
}
# US positions, for characters that the current layout has no plain key for.
_US = {
    **dict(zip("ASDFGHZXCV", (0, 1, 2, 3, 4, 5, 6, 7, 8, 9))),
    **dict(zip("BQWERYT", (11, 12, 13, 14, 15, 16, 17))),
    **dict(zip("OUIPLJKNM", (31, 32, 34, 35, 37, 38, 40, 45, 46))),
    **dict(zip("1234567890", (18, 19, 20, 21, 23, 22, 26, 28, 25, 29))),
    "-": 27, "=": 24, "[": 33, "]": 30, "\\": 42, ";": 41, "'": 39,
    ",": 43, ".": 47, "/": 44, "`": 50,
}
_MEDIA = {
    "VolumeUp": 0, "VolumeDown": 1, "VolumeMute": 7,
    "PlayPause": 16, "NextTrack": 17, "PreviousTrack": 18,
}
_FLAGS = {
    "Ctrl": Quartz.kCGEventFlagMaskControl, "Shift": Quartz.kCGEventFlagMaskShift,
    "Alt": Quartz.kCGEventFlagMaskAlternate,
    "Cmd": Quartz.kCGEventFlagMaskCommand, "Win": Quartz.kCGEventFlagMaskCommand,
}
# Real arrow and paging keys carry these flags, and some programs check them.
_FN_KEYS = {"Up", "Down", "Left", "Right", "Home", "End", "PageUp", "PageDown", "Delete", "Insert",
            *(f"F{n}" for n in range(1, 21))}

# button: number, event for down, up and moving while held
_BUTTONS = {
    "left": (0, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, Quartz.kCGEventLeftMouseDragged),
    "right": (1, Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGEventRightMouseDragged),
    "middle": (2, Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp, Quartz.kCGEventOtherMouseDragged),
    "back": (3, Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp, Quartz.kCGEventOtherMouseDragged),
    "forward": (4, Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp, Quartz.kCGEventOtherMouseDragged),
}

PIXELS_PER_NOTCH = 40   # The engine counts like Windows: 120 is one wheel notch.
CURSOR_LAG = 0.1        # macOS needs a moment before it reports a new position.


def layout_keys():
    """{character: key code} for the present keyboard layout. Main thread only."""
    carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
    core = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    carbon.TISCopyCurrentKeyboardLayoutInputSource.restype = ctypes.c_void_p
    carbon.TISGetInputSourceProperty.restype = ctypes.c_void_p
    carbon.TISGetInputSourceProperty.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    core.CFDataGetBytePtr.restype = ctypes.c_void_p
    core.CFDataGetBytePtr.argtypes = [ctypes.c_void_p]
    core.CFRelease.argtypes = [ctypes.c_void_p]
    carbon.UCKeyTranslate.argtypes = [
        ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong), ctypes.c_void_p]
    source = carbon.TISCopyCurrentKeyboardLayoutInputSource()
    if not source:
        return {}
    try:
        name = ctypes.c_void_p.in_dll(carbon, "kTISPropertyUnicodeKeyLayoutData")
        data = carbon.TISGetInputSourceProperty(source, name)
        if not data:
            return {}
        layout = core.CFDataGetBytePtr(data)
        found = {}
        for code in range(51):
            dead, length, text = ctypes.c_uint32(0), ctypes.c_ulong(0), (ctypes.c_uint16 * 4)()
            # 3: the key as shown in menus; 1: no dead keys.
            carbon.UCKeyTranslate(layout, code, 3, 0, carbon.LMGetKbdType(), 1,
                                  ctypes.byref(dead), 4, ctypes.byref(length), text)
            if length.value == 1:
                found.setdefault(chr(text[0]).upper(), code)
        return found
    finally:
        core.CFRelease(source)


def allowed(ask=False):
    """May this program send input? ask=True lets macOS show its question."""
    if Quartz.CGPreflightPostEventAccess():
        return True
    return bool(ask and Quartz.CGRequestPostEventAccess())


class MacDesktop:
    """Keyboard and mouse through Quartz events."""

    def __init__(self):
        self.codes = {**_US, **{c: k for c, k in layout_keys().items() if c in _US}, **_FIXED}
        self.modifiers = set()
        self.buttons = []
        self.at = None          # where the pointer was last put
        self.at_time = 0.0
        self.click = ("", 0.0, (0.0, 0.0), 0)
        self.scroll_rest = [0.0, 0.0]

    def _flags(self):
        flags = 0
        for name in self.modifiers:
            flags |= _FLAGS[name]
        return flags

    def _post(self, event):
        Quartz.CGEventSetFlags(event, self._flags())
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        return True

    # --- Keyboard ---

    def key(self, name, down):
        if name in _MEDIA:
            return self._media(_MEDIA[name], down)
        code = self.codes.get(name)
        if code is None:
            return False  # A key that Macs don't have.
        if name in _FLAGS:
            (self.modifiers.add if down else self.modifiers.discard)(name)
        event = Quartz.CGEventCreateKeyboardEvent(None, code, down)
        flags = self._flags()
        if name in _FN_KEYS:
            flags |= Quartz.kCGEventFlagMaskSecondaryFn
        Quartz.CGEventSetFlags(event, flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        return True

    @staticmethod
    def _media(key, down):
        state = 0xA if down else 0xB
        event = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            14, (0, 0), state << 8, 0, 0, None, 8, (key << 16) | (state << 8), -1)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event.CGEvent())
        return True

    # --- Mouse ---

    def cursor(self):
        if self.at and time.monotonic() - self.at_time < CURSOR_LAG:
            return self.at
        point = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
        return point.x, point.y

    @staticmethod
    def _on_screen(old, new):
        """Keep the pointer on the displays, but let it cross between them."""
        if Quartz.CGGetDisplaysWithPoint(new, 1, None, None)[2]:
            return new
        _, displays, count = Quartz.CGGetDisplaysWithPoint(old, 1, None, None)
        box = Quartz.CGDisplayBounds(displays[0] if count else Quartz.CGMainDisplayID())
        left, top = box.origin.x, box.origin.y
        return (min(max(new[0], left), left + box.size.width - 1),
                min(max(new[1], top), top + box.size.height - 1))

    def _pointer(self, point, dx, dy):
        held = _BUTTONS[self.buttons[-1]] if self.buttons else None
        event = Quartz.CGEventCreateMouseEvent(
            None, held[3] if held else Quartz.kCGEventMouseMoved, point, held[0] if held else 0)
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventDeltaX, int(dx))
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventDeltaY, int(dy))
        self.at, self.at_time = point, time.monotonic()
        return self._post(event)

    def mouse_move(self, dx, dy):
        old = self.cursor()
        return self._pointer(self._on_screen(old, (old[0] + dx, old[1] + dy)), dx, dy)

    def move_to(self, x, y):
        old = self.cursor()
        return self._pointer((x, y), x - old[0], y - old[1])

    def mouse_button(self, name, down):
        number, press, release, _ = _BUTTONS[name]
        point, now = self.cursor(), time.monotonic()
        if down:
            last, when, where, count = self.click
            near = abs(point[0] - where[0]) < 5 and abs(point[1] - where[1]) < 5
            again = last == name and near and now - when < NSEvent.doubleClickInterval()
            self.click = (name, now, point, count + 1 if again else 1)
            self.buttons.append(name)
        elif name in self.buttons:
            self.buttons.remove(name)
        event = Quartz.CGEventCreateMouseEvent(None, press if down else release, point, number)
        # Without the count, macOS never sees a double click.
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, max(1, self.click[3]))
        return self._post(event)

    def scroll(self, amount, horizontal=False):
        axis = int(horizontal)
        total = self.scroll_rest[axis] + amount * PIXELS_PER_NOTCH / 120
        whole = int(total)
        self.scroll_rest[axis] = total - whole
        if not whole:
            return True
        # Up is positive as in Windows, but macOS counts left as positive.
        up, left = (0, -whole) if horizontal else (whole, 0)
        return self._post(Quartz.CGEventCreateScrollWheelEvent(
            None, Quartz.kCGScrollEventUnitPixel, 2, up, left))
