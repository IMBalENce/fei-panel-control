"""Run from the panel_control folder:  python -m unittest discover tests"""

import csv
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from fei_panels import config as cfg  # noqa: E402
from fei_panels.demo import FakeDevice  # noqa: E402
from fei_panels.engine import Engine  # noqa: E402
from fei_panels.outputs import DryRunDesktop, DryRunPad  # noqa: E402
from fei_panels.protocol import READ_LABEL_LIGHT, READ_LED, WRITE_LED, JoystickTracker, shape_stick  # noqa: E402
from fei_panels.server import Server  # noqa: E402


class Bench:
    """An engine with fake panels and a clock that the test moves."""

    def __init__(self, folder, *panels):
        self.pads = []
        self.engine = Engine(
            cfg.ConfigStore(Path(folder) / "config.json"), None, DryRunDesktop(), self._pad, folder)
        self.devices = {panel: FakeDevice() for panel in panels}
        for item in self.devices.items():
            self.engine.opened.append(item)
        self.now = 100.0
        self.run(0.01)

    def _pad(self):
        self.pads.append(DryRunPad())
        return self.pads[-1]

    def run(self, seconds):
        for _ in range(max(1, round(seconds / 0.002))):
            self.now += 0.002
            self.engine.step(self.now)

    def send(self, panel, values, seconds=0.008):
        self.devices[panel].push(values)
        self.run(seconds)

    def push_stick(self, dx, times, dy=0):
        for _ in range(times):
            self.send("RHP", {12: dx, 13: -dy})

    @property
    def stick(self):
        tracker = self.engine.connections["RHP"].decoder.joystick
        return tracker.x, tracker.y

    @property
    def log(self):
        return [e for e in self.engine.desktop.log if e[0] in ("key", "mouse")]


class PanelTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def bench(self, *panels):
        return Bench(self.folder, *(panels or ("LHP", "RHP")))

    def bind(self, bench, control, action):
        bench.engine.command("set_binding", {
            "profile": bench.engine.profile["id"], "control": control, "action": action})


class Joystick(PanelTest):
    def test_holding_still_keeps_the_position(self):
        bench = self.bench()
        bench.push_stick(5, 16)
        bench.run(5)
        self.assertEqual(bench.stick, (80, 0))
        bench.push_stick(-5, 16)
        self.assertEqual(bench.stick, (0, 0))

    def test_easing_back_and_pausing_keeps_the_position(self):
        bench = self.bench()
        bench.push_stick(5, 16)
        bench.push_stick(-5, 8)
        bench.run(1)
        self.assertEqual(bench.stick, (40, 0))
        bench.push_stick(-5, 8)
        self.assertEqual(bench.stick, (0, 0))

    def test_slow_push_registers(self):
        bench = self.bench()
        bench.push_stick(1, 40)
        self.assertEqual(bench.stick, (40, 0))

    def test_small_leftover_is_cleared_when_idle(self):
        bench = self.bench()
        bench.push_stick(5, 10, dy=2)
        bench.push_stick(-5, 10, dy=-2)
        bench.push_stick(-1, 2)
        bench.run(0.5)
        self.assertEqual(bench.stick, (0, 0))

    def test_recorded_log_matches_the_plain_sum(self):
        tracker, total = JoystickTracker(), 0
        with (HERE / "joystick_diagnosis.csv").open() as handle:
            for row in csv.DictReader(handle):
                now, dx = float(row["timestamp_s"]), int(row["signed8_x"])
                tracker.tick(now)
                tracker.move(dx, 0, now)
                total += dx
                self.assertLessEqual(abs(tracker.x - total), 1)
        tracker.tick(now + 1)
        self.assertEqual((tracker.x, tracker.y), (0, 0))

    def test_lost_reports_widen_the_center_window(self):
        bench = self.bench()
        bench.push_stick(5, 4)
        bench.devices["RHP"].sequence += 2  # two reports never arrive
        bench.push_stick(-5, 2)
        self.assertEqual(bench.engine.connections["RHP"].lost, 2)
        bench.run(0.5)
        self.assertEqual(bench.stick, (0, 0))

    def test_deadzone_is_round_and_has_no_jump(self):
        self.assertEqual(shape_stick(5, 0, 100, 100, 0.06), (0.0, 0.0))
        self.assertLess(shape_stick(7, 0, 100, 100, 0.06)[0], 0.02)
        self.assertAlmostEqual(shape_stick(100, 0, 100, 100, 0.06)[0], 1.0)

    def test_calibration(self):
        bench = self.bench()
        bench.engine.command("calibrate_start", {})
        with self.assertRaises(cfg.ConfigError):
            bench.engine.command("calibrate_finish", {})
        for dx, dy in ((5, 0), (-5, 0), (0, 4), (0, -4)):
            bench.push_stick(dx, 16, dy)
            bench.push_stick(-dx, 16, -dy)
        bench.engine.command("calibrate_finish", {})
        settings = bench.engine.config["settings"]
        self.assertEqual((settings["range_x"], settings["range_y"]), (78, 62))


class Mapping(PanelTest):
    def test_combination_order(self):
        bench = self.bench()
        bench.send("LHP", {2: 0x04})
        bench.send("LHP", {})
        self.assertEqual(bench.log, [
            ("key", "Ctrl", True), ("key", "C", True), ("key", "C", False), ("key", "Ctrl", False)])

    def test_two_controls_can_share_a_key(self):
        bench = self.bench()
        self.bind(bench, "LHP.L1", {"type": "key", "keys": ["A"]})
        self.bind(bench, "LHP.L2", {"type": "key", "keys": ["A"]})
        bench.send("LHP", {2: 0x04})
        bench.send("LHP", {2: 0x0C})
        bench.send("LHP", {2: 0x08})
        self.assertEqual(bench.log, [("key", "A", True)])
        bench.send("LHP", {})
        self.assertEqual(bench.log[-1], ("key", "A", False))

    def test_fast_knob_gives_separate_presses(self):
        bench = self.bench()
        bench.send("LHP", {14: 6}, 0.5)
        self.assertEqual(bench.log, [("key", "VolumeUp", True), ("key", "VolumeUp", False)] * 3)
        bench.send("LHP", {14: -2}, 0.5)
        self.assertEqual(bench.log[-1], ("key", "VolumeDown", False))

    def test_command_reply_is_not_a_button_press(self):
        bench = self.bench()
        bench.devices["LHP"].queue.append([8, 0, 11, 1] + [0] * 15 + [5])
        bench.run(0.01)
        self.assertEqual(bench.log, [])
        self.assertEqual(bench.engine.connections["LHP"].lost, 0)

    def test_wukong_profile(self):
        bench = self.bench()
        self.assertEqual(bench.pads, [])
        bench.engine.command("select_profile", {"profile": "wukong"})
        bench.push_stick(5, 17)
        bench.send("LHP", {2: 0x06, 12: 3, 13: 3})
        buttons, axes = bench.pads[0].state
        self.assertEqual(buttons, ["a"])
        self.assertEqual((axes["lx"], axes["lt"]), (1.0, 1.0))
        self.assertGreater(axes["rx"], 0.4)
        self.assertLess(axes["ry"], -0.4)
        bench.run(0.2)
        self.assertEqual(bench.pads[0].state[1]["rx"], 0.0)

    def test_controller_exists_only_in_gaming(self):
        bench = self.bench()
        bench.engine.command("select_profile", {"profile": "wukong"})
        bench.run(0.01)
        self.assertIsNotNone(bench.engine.pad)
        for command, arguments in (
            ("pause", {"paused": True}),
            ("set_mode", {"mode": "desktop"}),
            ("select_profile", {"profile": "keyboard-game"}),
        ):
            bench.engine.command(command, arguments)
            bench.run(0.01)
            self.assertIsNone(bench.engine.pad, command)
            bench.engine.command("pause", {"paused": False})

    def test_missing_controller_driver_is_reported_once(self):
        bench = self.bench()
        tries = []

        def broken():
            tries.append(1)
            raise RuntimeError("no bus")

        bench.engine.make_pad = broken
        bench.engine.command("select_profile", {"profile": "wukong"})
        bench.run(0.1)
        self.assertEqual(len(tries), 1)
        self.assertIn("no bus", bench.engine.snapshot()["pad"]["error"])

    def test_mode_button_switches_once_and_does_not_leak(self):
        bench = self.bench()
        bench.engine.command("select_profile", {"profile": "solidworks"})
        self.bind(bench, "RHP.R3", {"type": "key", "keys": ["X"]})
        bench.engine.command("set_mode", {"mode": "desktop"})
        bench.send("RHP", {3: 1}, 0.2)
        self.assertEqual(bench.engine.config["mode"], "cad")
        self.assertEqual(bench.log, [])
        bench.send("RHP", {})
        bench.send("RHP", {3: 1})
        self.assertEqual(bench.log, [("key", "X", True)])

    def test_joystick_keys_and_release_on_pause(self):
        bench = self.bench()
        bench.engine.command("select_profile", {"profile": "keyboard-game"})
        bench.push_stick(5, 16)
        bench.run(3)
        self.assertEqual(bench.log, [("key", "D", True)])
        bench.engine.command("pause", {"paused": True})
        self.assertEqual(bench.log[-1], ("key", "D", False))

    def test_unplugging_releases_and_replugging_works(self):
        bench = self.bench()
        self.bind(bench, "LHP.L1", {"type": "key", "keys": ["A"]})
        bench.send("LHP", {2: 0x04})
        bench.devices["LHP"].unplugged = True
        bench.run(0.01)
        self.assertEqual(bench.log[-1], ("key", "A", False))
        self.assertNotIn("LHP", bench.engine.connections)
        bench.devices["LHP"] = FakeDevice()
        bench.engine.opened.append(("LHP", bench.devices["LHP"]))
        bench.send("LHP", {2: 0x04})
        self.assertEqual(bench.log[-1], ("key", "A", True))

    def test_sem_magnification_needs_four_counts_per_click(self):
        bench = self.bench("SEM")
        for _ in range(4):
            bench.send("SEM", {11: 1})
        scrolls = [e for e in bench.engine.desktop.log if e[0] == "scroll"]
        self.assertEqual(scrolls, [("scroll", 120, False)])


class Leds(PanelTest):
    def lit(self, bench):
        return bench.engine.snapshot()["panels"]["LHP"]["leds"]["lit"]

    def test_only_reads_until_enabled_and_follows_the_panel(self):
        bench = self.bench()
        left = bench.devices["LHP"]
        left.channels[3] = 1
        bench.run(2.5)
        self.assertEqual((self.lit(bench)["L1"], self.lit(bench)["L2"]), ("green", "off"))
        left.channels[3], left.channels[2] = 0, 1
        bench.run(2.5)
        self.assertEqual((self.lit(bench)["L1"], self.lit(bench)["L2"]), ("off", "green"))
        self.assertLessEqual({w[0] for w in left.writes}, {READ_LED, READ_LABEL_LIGHT})

    def test_answers_are_logged(self):
        self.bench().run(0.5)
        self.assertIn("answer 07", (Path(self.folder) / "led_answers.txt").read_text())

    def test_no_commands_at_all_when_reading_is_off(self):
        bench = self.bench()
        bench.engine.command("set_settings", {"settings": {"leds_read": False}})
        bench.run(0.1)
        count = len(bench.devices["LHP"].writes)
        bench.run(5)
        self.assertEqual(len(bench.devices["LHP"].writes), count)

    def test_sets_an_led_that_the_panel_changed_back(self):
        bench = self.bench()
        left = bench.devices["LHP"]
        bench.engine.command("select_profile", {"profile": "wukong"})
        bench.engine.command("set_settings", {"settings": {"leds_enabled": True}})
        bench.run(0.5)
        left.channels[3] = 0
        bench.run(2.5)
        self.assertEqual(left.channels[3], 1)

    def test_one_missed_answer_is_not_an_error(self):
        bench = self.bench()
        left, write = bench.devices["LHP"], bench.devices["LHP"].write
        bench.run(0.5)
        left.write = lambda data: len(data)
        bench.run(2.0)
        left.write = write
        bench.run(3)
        self.assertEqual(bench.engine.connections["LHP"].leds.status, "ready")

    def test_unplugging_later_is_not_blamed_on_the_leds(self):
        bench = self.bench()
        bench.run(10)
        bench.engine.connections["LHP"].last_led_risk = bench.now - 9
        bench.devices["LHP"].unplugged = True
        bench.run(0.01)
        self.assertTrue(bench.engine.config["settings"]["leds_read"])

    def test_reads_first_then_sets_and_restores(self):
        bench = self.bench()
        left = bench.devices["LHP"]
        left.channels[11] = 1  # L1 red before we start
        bench.engine.command("set_settings", {"settings": {"leds_enabled": True}})
        bench.run(0.5)
        self.assertEqual(left.writes[0][0], READ_LED)
        self.assertIn(WRITE_LED, [w[0] for w in left.writes])
        self.assertEqual(left.channels[11], 0)
        bench.send("LHP", {2: 0x04}, 0.1)
        self.assertEqual(left.channels[3], 1)
        bench.engine.command("set_settings", {"settings": {"leds_enabled": False}})
        bench.run(0.5)
        self.assertEqual((left.channels[3], left.channels[11]), (0, 1))

    def test_never_red_and_green_together(self):
        bench = self.bench()
        left = bench.devices["LHP"]
        bench.engine.command("set_settings", {"settings": {"leds_enabled": True}})
        bench.engine.command("select_profile", {"profile": "wukong"})
        for values in ({}, {2: 0x04}, {}, {2: 0x1C}, {}):
            left.push(values)
            for _ in range(100):
                bench.run(0.002)
                self.assertLess(left.channels[11] + left.channels[3], 2)

    def test_silent_panel_gets_one_query_only(self):
        bench = Bench(self.folder)
        left, sent = FakeDevice(), []
        left.write = lambda data: sent.append(data) or len(data)
        bench.engine.opened.append(("LHP", left))
        bench.run(3)
        self.assertEqual(len(sent), 1)
        self.assertEqual(bench.engine.connections["LHP"].leds.status, "error")

    def test_disconnect_after_led_command_turns_leds_off(self):
        bench = self.bench()
        bench.engine.command("set_settings", {"settings": {"leds_enabled": True}})
        with bench.engine.lock:
            import fei_panels.engine as engine_module
            clock = engine_module.time.monotonic
            engine_module.time.monotonic = lambda: bench.now
            self.addCleanup(setattr, engine_module.time, "monotonic", clock)
        bench.run(0.1)
        bench.devices["LHP"].unplugged = True
        bench.run(0.01)
        self.assertFalse(bench.engine.config["settings"]["leds_enabled"])
        self.assertIn("LED", bench.engine.led_note)

    def test_sem_is_never_written_to(self):
        bench = self.bench("SEM")
        bench.engine.command("set_settings", {"settings": {"leds_enabled": True}})
        bench.run(1)
        self.assertEqual(bench.devices["SEM"].writes, [])


class Cad(PanelTest):
    def cad(self):
        bench = self.bench()
        bench.engine.command("set_mode", {"mode": "cad"})
        bench.engine.desktop.log.clear()
        return bench

    def test_joystick_drags_and_puts_the_pointer_back(self):
        bench = self.cad()
        desktop = bench.engine.desktop
        bench.push_stick(5, 10)
        bench.run(0.3)
        self.assertEqual(bench.log, [("mouse", "middle", True)])
        self.assertGreater(desktop.position[0], 520)
        self.assertEqual(desktop.position[1], 500)
        bench.push_stick(-5, 10)
        bench.run(0.1)
        self.assertEqual(bench.log[-1], ("mouse", "middle", False))
        self.assertEqual(desktop.log[-1], ("move_to", 500, 500))

    def test_long_drag_takes_hold_again_from_the_start(self):
        bench = self.cad()
        bench.push_stick(8, 10)
        reach = 0
        for _ in range(1000):
            bench.run(0.002)
            reach = max(reach, bench.engine.desktop.position[0] - 500)
        self.assertLess(reach, 410)
        self.assertGreaterEqual(bench.log.count(("mouse", "middle", True)), 2)

    def test_tilt_pans_with_ctrl_down_first(self):
        bench = self.cad()
        bench.send("LHP", {7: 15}, 0.3)
        self.assertEqual(bench.log, [("key", "Ctrl", True), ("mouse", "middle", True)])
        self.assertLess(bench.engine.desktop.position[0], 500)
        bench.send("LHP", {}, 0.1)
        self.assertEqual(bench.log[2:], [("mouse", "middle", False), ("key", "Ctrl", False)])

    def test_knob_drag_moves_by_the_turn_and_lets_go(self):
        bench = self.cad()
        self.bind(bench, "LHP.multiX", {"type": "drag", "pixels": 0.5})
        for _ in range(40):
            bench.send("LHP", {17: 1}, 0.02)
        self.assertEqual(bench.log, [("mouse", "middle", True)])
        self.assertAlmostEqual(bench.engine.desktop.position[0], 520, delta=1)
        bench.run(0.6)
        self.assertEqual(bench.log[-1], ("mouse", "middle", False))
        self.assertEqual(bench.engine.desktop.position, (500, 500))

    def test_low_knob_sensitivity(self):
        bench = self.cad()
        self.bind(bench, "LHP.multiX", {"type": "key", "cw": ["Right"], "ccw": ["Left"], "counts": 100})
        for _ in range(199):
            bench.send("LHP", {17: 1})
        bench.run(0.2)
        self.assertEqual(bench.log.count(("key", "Right", True)), 1)

    def test_adding_ctrl_starts_a_new_drag(self):
        bench = self.cad()
        bench.push_stick(5, 10)
        bench.run(0.1)
        bench.send("RHP", {2: 0x01}, 0.1)
        self.assertEqual(bench.log, [
            ("mouse", "middle", True), ("mouse", "middle", False), ("key", "Ctrl", True), ("mouse", "middle", True)])

    def test_pausing_lets_go(self):
        bench = self.cad()
        bench.push_stick(5, 10)
        bench.run(0.1)
        bench.engine.command("pause", {"paused": True})
        bench.run(0.2)
        self.assertEqual(bench.log[-1], ("mouse", "middle", False))
        self.assertEqual(bench.engine.desktop.position, (500, 500))

    def test_older_settings_file_gets_the_cad_profile(self):
        old = cfg.default_config()
        old["profiles"] = [p for p in old["profiles"] if p["mode"] != "cad"]
        del old["active"]["cad"], old["settings"]["leds_read"]
        old["profiles"][0]["name"] = "Mine"
        new = cfg.check_config(old)
        self.assertEqual(new["active"]["cad"], "solidworks")
        self.assertEqual(new["profiles"][0]["name"], "Mine")


class Sketch(PanelTest):
    def test_knobs_only_draw_while_open_and_come_back_by_themselves(self):
        bench = self.bench()
        self.bind(bench, "LHP.multiX", {"type": "key", "cw": ["Right"], "ccw": [], "counts": 1})
        bench.engine.command("sketch", {"on": True})
        bench.send("LHP", {17: 3}, 0.2)
        self.assertEqual(bench.log, [])
        self.assertEqual(bench.engine.snapshot()["events"][-1]["value"], 3)
        bench.send("LHP", {2: 0x04}, 0.1)  # Other controls still work.
        self.assertNotEqual(bench.log, [])
        bench.run(5)
        bench.send("LHP", {17: 1}, 0.2)
        self.assertIn(("key", "Right", True), bench.log)

    def test_joystick_and_its_buttons_only_drive_the_stage(self):
        bench = self.bench()
        self.bind(bench, "RHP.joystick", {
            "type": "keys", "up": ["W"], "down": ["S"], "left": ["A"], "right": ["D"], "press": 0.4})
        self.bind(bench, "RHP.joy_plus", {"type": "key", "keys": ["F5"]})
        bench.engine.command("sketch", {"on": True})
        bench.push_stick(5, 16)
        bench.send("RHP", {2: 0x02}, 0.1)
        self.assertEqual(bench.log, [])
        self.assertGreater(bench.engine.snapshot()["stick"]["out_x"], 0.5)
        bench.engine.command("sketch", {"on": False})
        bench.run(0.1)
        self.assertEqual(bench.log, [("key", "D", True)])  # The held button waits for a new press.

    def test_only_the_chosen_one_of_joystick_and_trackball_is_held_back(self):
        bench = self.bench()
        self.bind(bench, "LHP.trackball", {"type": "scroll", "gain": 1.0})
        scrolls = lambda: [e for e in bench.engine.desktop.log if e[0] == "scroll"]
        bench.engine.command("sketch", {"on": True, "drive": "trackball"})
        bench.send("LHP", {12: 5, 13: 5}, 0.1)
        self.assertEqual(scrolls(), [])
        bench.engine.command("sketch", {"on": True, "drive": "joystick"})
        bench.send("LHP", {12: 5, 13: 5}, 0.1)
        self.assertNotEqual(scrolls(), [])
        with self.assertRaises(cfg.ConfigError):
            bench.engine.command("sketch", {"on": True, "drive": "mouse"})

    def test_closing_it_frees_the_knobs_at_once(self):
        bench = self.bench()
        self.bind(bench, "LHP.multiX", {"type": "key", "cw": ["Right"], "ccw": [], "counts": 1})
        bench.engine.command("sketch", {"on": True})
        bench.engine.command("sketch", {"on": False})
        bench.send("LHP", {17: 1}, 0.2)
        self.assertIn(("key", "Right", True), bench.log)


class ConfigAndServer(PanelTest):
    def test_saved_and_loaded(self):
        bench = self.bench()
        self.bind(bench, "LHP.L1", {"type": "key", "keys": ["F5"]})
        loaded = cfg.ConfigStore(Path(self.folder) / "config.json").load()
        self.assertEqual(loaded, bench.engine.config)

    def test_bad_values_are_refused(self):
        for control, action in (
            ("LHP.L1", {"type": "key", "keys": ["Nope"]}),
            ("LHP.L1", {"type": "mouse_move"}),
            ("LHP.trackball", {"type": "mouse_move", "gain": 1e9}),
            ("LHP.trackball", {"type": "mouse_move", "gain": float("nan")}),
            ("XXX.L1", {"type": "none"}),
        ):
            with self.assertRaises(cfg.ConfigError):
                cfg.check_action(control, action)
        with self.assertRaises(cfg.ConfigError):
            cfg.check_led("LHP.exposure", {"idle": "green"})

    def test_last_profile_of_a_mode_stays(self):
        bench = self.bench()
        with self.assertRaises(cfg.ConfigError):
            bench.engine.command("delete_profile", {"profile": "desktop"})

    def test_quit_stops_the_server(self):
        server = Server(0, self.bench().engine)
        self.addCleanup(server.server_close)
        running = threading.Thread(target=server.serve_forever, daemon=True)
        running.start()
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_address[1]}/api/command", b'{"command": "quit"}',
            {"Content-Type": "application/json"})
        with urllib.request.urlopen(request) as reply:
            self.assertEqual(reply.status, 200)
        running.join(timeout=3)
        self.assertFalse(running.is_alive())

    def test_server_accepts_only_its_own_page(self):
        bench = self.bench()
        server = Server(0, bench.engine)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def call(path, body=None, **headers):
            data = json.dumps(body).encode() if body else None
            headers.setdefault("Content-Type", "application/json")
            headers = {k.replace("_", "-"): v for k, v in headers.items()}
            try:
                with urllib.request.urlopen(urllib.request.Request(base + path, data, headers)) as reply:
                    return reply.status
            except urllib.error.HTTPError as error:
                with error:
                    return error.code

        pause = {"command": "pause", "arguments": {"paused": True}}
        self.assertEqual(call("/api/definition"), 200)
        self.assertEqual(call("/api/command", pause, Origin="http://evil.example"), 403)
        self.assertEqual(call("/api/command", pause, Host="evil.example"), 403)
        self.assertFalse(bench.engine.paused)
        self.assertEqual(call("/api/command", {"command": "nope"}), 400)
        self.assertEqual(call("/api/command", pause, Origin=base), 200)
        self.assertTrue(bench.engine.paused)


if __name__ == "__main__":
    unittest.main()
