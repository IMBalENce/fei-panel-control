"""The macOS output. Events are caught before they reach the system."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fei_panels import config as cfg  # noqa: E402

try:
    import Quartz
    from fei_panels import mac
except ImportError:
    Quartz = None


@unittest.skipUnless(sys.platform == "darwin", "needs macOS")
class MacDefaults(unittest.TestCase):
    def test_defaults_use_mac_shortcuts(self):
        config = cfg.mac_config()
        desktop = next(p for p in config["profiles"] if p["id"] == "desktop")
        self.assertIn("Cmd", str(desktop["bindings"]["LHP.L1"]))
        self.assertEqual(config["active"]["game"], "keyboard-game")


@unittest.skipUnless(sys.platform == "darwin" and Quartz, "needs macOS and pyobjc-framework-Quartz")
class MacOutput(unittest.TestCase):
    def setUp(self):
        self.events = []
        patches = [
            mock.patch.object(Quartz, "CGEventPost", lambda tap, event: self.events.append(event)),
            mock.patch.object(mac, "layout_keys", lambda: {"Z": 16, "Y": 6}),  # German
            mock.patch.object(mac.MacDesktop, "_on_screen", staticmethod(lambda old, new: new)),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.desktop = mac.MacDesktop()

    def field(self, name, event=None):
        return Quartz.CGEventGetIntegerValueField(event or self.events[-1], name)

    def test_shortcut_follows_the_keyboard_layout(self):
        self.desktop.key("Cmd", True)
        self.desktop.key("Z", True)
        self.assertEqual(self.field(Quartz.kCGKeyboardEventKeycode), 16)
        self.assertTrue(Quartz.CGEventGetFlags(self.events[-1]) & Quartz.kCGEventFlagMaskCommand)
        self.desktop.key("Z", False)
        self.desktop.key("Cmd", False)
        self.assertFalse(Quartz.CGEventGetFlags(self.events[-1]) & Quartz.kCGEventFlagMaskCommand)

    def test_unknown_key_is_refused(self):
        self.assertFalse(self.desktop.key("NoSuchKey", True))
        self.assertEqual(self.events, [])

    def test_moving_with_a_held_button_drags(self):
        self.desktop.move_to(100, 100)
        self.desktop.mouse_move(5, -3)
        self.assertEqual(Quartz.CGEventGetType(self.events[-1]), Quartz.kCGEventMouseMoved)
        self.desktop.mouse_button("left", True)
        self.desktop.mouse_move(5, 0)
        self.assertEqual(Quartz.CGEventGetType(self.events[-1]), Quartz.kCGEventLeftMouseDragged)
        point = Quartz.CGEventGetLocation(self.events[-1])
        self.assertEqual((point.x, point.y), (110, 97))

    def test_second_quick_click_is_a_double_click(self):
        self.desktop.move_to(100, 100)
        for expected in (1, 2):
            self.desktop.mouse_button("left", True)
            self.desktop.mouse_button("left", False)
            self.assertEqual(self.field(Quartz.kCGMouseEventClickState), expected)

    def test_small_scroll_steps_add_up(self):
        for _ in range(6):
            self.desktop.scroll(1)      # 6 * 40 / 120 = 2 pixels
        moved = sum(self.field(Quartz.kCGScrollWheelEventPointDeltaAxis1, e) for e in self.events)
        self.assertEqual(moved, 2)


if __name__ == "__main__":
    unittest.main()
