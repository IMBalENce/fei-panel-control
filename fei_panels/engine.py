"""Reads the panels, applies the active profile and drives the outputs."""

import copy
import threading
import time
import uuid
from collections import deque
from pathlib import Path

from . import config as cfg
from .outputs import MODIFIERS, connected_controllers
from .protocol import (
    BUTTON, JOYSTICK, KNOB, PANELS, PRESSURE, PRESSURE_MAX, REPORT_LEN, SKETCH_KNOBS,
    STAGE_DRIVES,
    TRACKBALL, VENDOR_ID, WRITE_LABEL_LIGHT, WRITE_LED, LedController, PanelDecoder, shape_stick,
)

POLL_SECONDS = 0.002
SCAN_SECONDS = 2.0
PULSE_SECONDS = 0.025
PULSE_GAP_SECONDS = 0.015
MAX_QUEUED_PULSES = 8
TRACKBALL_HOLD_SECONDS = 0.03
TRACKBALL_DECAY_SECONDS = 0.012
LED_BLAME_SECONDS = 3.0
SKETCH_SECONDS = 5.0        # The page renews this while Electron Sketch is open.
DRAG_START_PIXELS = 3       # Less than this would count as a middle click.
DRAG_REACH_PIXELS = 400     # Then let go, return the pointer and take hold again.
DRAG_STUCK_PIXELS = 20      # Movement asked for while the pointer stood at a screen edge.
DRAG_SETTLE_SECONDS = 0.02
KNOB_DRAG_HOLD_SECONDS = 0.4  # Keep hold between the counts of a slow turn.
DIRECTIONS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}


class HidPanels:
    """Finds and opens panels through hidapi."""

    def __init__(self):
        import hid

        self.hid = hid

    def find(self):
        by_product = {info["product_id"]: panel for panel, info in PANELS.items()}
        found = {}
        for item in self.hid.enumerate(VENDOR_ID, 0):
            panel = by_product.get(item["product_id"])
            if panel:
                found.setdefault(panel, item["path"])
        return found

    def open(self, path):
        device = self.hid.device()
        device.open_path(path)
        device.set_nonblocking(True)
        return device


class Connection:
    def __init__(self, panel_id, device):
        self.device = device
        self.decoder = PanelDecoder(panel_id)
        self.leds = LedController(panel_id, self._write)
        self.led_status_logged = None
        self.last_led_risk = None    # last LED command that might upset the panel
        self.last_report = None
        self.reports = 0
        self.lost = 0

    def _write(self, data):
        if data[1] in (WRITE_LED, WRITE_LABEL_LIGHT) or self.leds.status == "checking":
            self.last_led_risk = time.monotonic()
        return self.device.write(bytes(data))


class Engine:
    def __init__(self, store, panels, desktop, make_pad, log_folder="logs"):
        self.store = store
        self.config = store.load()
        self.panels = panels
        self.desktop = desktop
        self.make_pad = make_pad
        self.log_folder = Path(log_folder)

        self.lock = threading.RLock()
        self.stopping = threading.Event()
        self.threads = []
        self.revision = 1
        self.connections = {}
        self.opened = deque()

        self.paused = False
        self.held = []               # output tokens that are down now
        self.pressed = set()         # controls that count as pressed
        self.blocked = set()         # held during a profile change; wait for release
        self.stick_keys = set()
        self.knob_counts = {}
        self.pulses = {}
        self.fraction = {}
        self.ball = [0.0, 0.0]
        self.ball_time = None
        self.last_step = None
        self.sketch_until = None     # sketch_controls only draw until then.
        self.sketch_controls = set()
        self.drag = None
        self.drag_owed = [0.0, 0.0]  # Movement asked for but not sent yet.
        self.knob_drags = {}

        self.pad = None
        self.pad_error = None
        self.pad_state = None
        self.pad_before = []
        self.pad_number = None
        self.controllers = []
        self.led_note = None

        self.calibration = None
        self.events = deque(maxlen=600)
        self.event_id = 0
        self.recording = None
        self.record_path = None

    # --- Running ----------------------------------------------------------

    def start(self):
        for target in (self._run, self._scan):
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            self.threads.append(thread)

    def _run(self):
        while not self.stopping.is_set():
            with self.lock:
                self.step(time.monotonic())
            time.sleep(POLL_SECONDS)

    def _scan(self):
        while not self.stopping.is_set():
            try:
                self.scan()
            except Exception as exc:  # A failed scan must not end detection.
                print(f"Panel scan failed: {exc}")
            self.stopping.wait(SCAN_SECONDS)

    def scan(self):
        """Look for newly plugged panels. Slow, so it stays off the input loop."""
        with self.lock:
            missing = set(PANELS) - set(self.connections)
        for panel_id, path in (self.panels.find() if missing else {}).items():
            if panel_id in missing:
                try:
                    self.opened.append((panel_id, self.panels.open(path)))
                except OSError as exc:
                    print(f"{panel_id} found but not opened: {exc}")
        controllers = connected_controllers()
        with self.lock:
            self.controllers = controllers
            if self.pad and self.pad_number is None:
                new = [n for n in controllers if n not in self.pad_before]
                self.pad_number = new[0] if len(new) == 1 else None

    def stop(self):
        """Release every output and put the LEDs back. Safe to call twice."""
        if self.stopping.is_set():
            return
        self.stopping.set()
        for thread in self.threads:
            if thread is not threading.current_thread():
                thread.join(timeout=3)
        with self.lock:
            self._release_all()
            self._close_pad()
            self._stop_recording()
            for connection in self.connections.values():
                if connection.leds.original is not None:
                    connection.leds.want_original()
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                busy = [c for c in self.connections.values() if not c.leds.settled()]
                if not busy:
                    break
                for connection in busy:
                    try:
                        self._read(connection)
                    except (OSError, ValueError):
                        connection.leds.fail("Disconnected")
                    connection.leds.tick(time.monotonic())
                time.sleep(POLL_SECONDS)
            for panel_id, connection in self.connections.items():
                if connection.leds.trace:
                    self._log_leds(panel_id, connection.leds)
                connection.device.close()
            self.connections.clear()
            while self.opened:
                self.opened.popleft()[1].close()

    # --- One pass of the input loop ---------------------------------------

    def step(self, now):
        elapsed = min(0.05, now - self.last_step) if self.last_step is not None else 0.0
        self.last_step = now
        while self.opened:
            panel_id, device = self.opened.popleft()
            self.connections[panel_id] = Connection(panel_id, device)
            self._event(panel_id, "", "status", "connected")

        for panel_id, connection in list(self.connections.items()):
            try:
                reports = self._read(connection)
            except (OSError, ValueError):
                self._disconnect(panel_id, connection, now)
                continue
            for report in reports:
                self._handle_report(panel_id, connection, report, now)
            if connection.decoder.joystick:
                connection.decoder.joystick.tick(now)

        self._update_calibration()
        self._update_outputs(now, elapsed)
        self._update_leds(now)

    def _read(self, connection):
        reports = []
        for _ in range(64):
            data = connection.device.read(64)
            if not data:
                break
            report = list(data)
            if len(report) >= REPORT_LEN and report[0] != 0:
                connection.leds.reply(report)
            else:
                reports.append(report)
        return reports

    def _disconnect(self, panel_id, connection, now):
        try:
            connection.device.close()
        except (OSError, ValueError):
            pass
        del self.connections[panel_id]
        self.pressed = {c for c in self.pressed if not c.startswith(panel_id + ".")}
        self.pulses = {c: p for c, p in self.pulses.items() if not c.startswith(panel_id + ".")}
        if panel_id == "RHP":
            self.calibration = None
        self._event(panel_id, "", "status", "disconnected")
        risk = connection.last_led_risk
        if risk is not None and now - risk < LED_BLAME_SECONDS:
            # Otherwise a panel that drops out on LED commands would be sent
            # another one each time it came back.
            self.config["settings"].update(leds_read=False, leds_enabled=False)
            self.led_note = (
                f"{PANELS[panel_id]['title']} disconnected right after an LED command, "
                "so LED reading and control were turned off. You can turn them on again under Settings."
            )
            self._save()

    def _handle_report(self, panel_id, connection, report, now):
        decoder = connection.decoder
        before = dict(decoder.levels)
        stick = decoder.joystick
        stick_before = (stick.x, stick.y) if stick else None
        previous = decoder.sequence
        motion = decoder.decode(report, now)
        connection.reports += 1
        connection.last_report = report
        if previous is not None and len(report) >= REPORT_LEN:
            lost = (report[1] - previous - 1) % 256
            if lost:
                connection.lost += lost
                self._event(panel_id, "", "status", f"{lost} report(s) lost")
        if self.recording:
            self.recording.write(f"{time.time():.4f},{panel_id},{bytes(report).hex(' ')}\n")

        for name, value in decoder.levels.items():
            if value != before[name]:
                connection.leds.read_soon(now)
                self._event(panel_id, name, PANELS[panel_id]["controls"][name]["kind"], value)
        for name, value in motion.items():
            control = PANELS[panel_id]["controls"][name]
            self._event(panel_id, name, control["kind"], value)
            self._move(f"{panel_id}.{name}", control["kind"], value, now)
        if stick and stick_before != (stick.x, stick.y):
            self._event(panel_id, "joystick", JOYSTICK, (stick.x, stick.y))

    def _event(self, panel_id, control, kind, value):
        self.event_id += 1
        self.events.append({
            "id": self.event_id, "time": time.time(), "panel": panel_id,
            "control": control, "kind": kind, "value": value,
        })

    # --- Profile to outputs -----------------------------------------------

    @property
    def profile(self):
        return self._profile(self.config["active"][self.config["mode"]])

    def _profile(self, profile_id):
        for profile in self.config["profiles"]:
            if profile["id"] == profile_id:
                return profile
        raise cfg.ConfigError("That profile no longer exists")

    def _sketching(self, control_id, now):
        return (self.sketch_until is not None and now < self.sketch_until
                and control_id in self.sketch_controls)

    def _move(self, control_id, kind, value, now):
        """Handle trackball and knob movement, which happens once per report."""
        action = self.profile["bindings"][control_id]
        if self.paused or action["type"] == "none":
            return
        if self._sketching(control_id, now):
            return
        if kind == TRACKBALL:
            dx = -value[0] if action["invert_x"] else value[0]
            dy = -value[1] if action["invert_y"] else value[1]
            if action["type"] == "mouse_move":
                gain, extra = action["gain"], action["acceleration"]
                self._mouse_move(
                    control_id,
                    dx * gain * (1 + extra * max(0, abs(dx) - 1)),
                    dy * gain * (1 + extra * max(0, abs(dy) - 1)),
                )
            elif action["type"] == "scroll":
                self._scroll(control_id, dx * action["gain"], -dy * action["gain"])
            else:
                self.ball = [
                    max(-1.0, min(1.0, dx * action["gain"])),
                    max(-1.0, min(1.0, -dy * action["gain"])),
                ]
                self.ball_time = now
        elif action["type"] == "drag":
            x, y = DIRECTIONS[action["direction"]]
            turn = self.knob_drags.setdefault(control_id, {"action": action, "x": 0.0, "y": 0.0})
            turn["x"] += x * value * action["pixels"]
            turn["y"] += y * value * action["pixels"]
            turn["until"] = now + KNOB_DRAG_HOLD_SECONDS
        elif kind == KNOB:
            total = self.knob_counts.get(control_id, 0)
            if total * value < 0:
                total = 0  # Turning back starts a fresh step.
                self.pulses.pop(control_id, None)
            total += value
            steps = int(total / action["counts"])
            self.knob_counts[control_id] = total - steps * action["counts"]
            if not steps:
                return
            if action["type"] == "scroll":
                amount = steps * action["amount"] * (-1 if action["invert"] else 1)
                extra = [k for k in action["keys"] if ("key", k) not in self.held]
                for key in extra:
                    self.desktop.key(key, True)
                self.desktop.scroll(amount, action["horizontal"])
                for key in reversed(extra):
                    self.desktop.key(key, False)
                return
            target = action["cw" if steps > 0 else "ccw"]
            if target:
                tokens = [("key", k) for k in target] if action["type"] == "key" else [("pad", target)]
                pulse = self.pulses.setdefault(control_id, {"count": 0, "down": False, "until": now})
                pulse["tokens"] = tokens
                pulse["count"] = min(MAX_QUEUED_PULSES, pulse["count"] + abs(steps))

    def _whole(self, slot, value):
        """Carry fractions over, so slow movement isn't lost."""
        total = value + self.fraction.get(slot, 0.0)
        whole = int(total)
        self.fraction[slot] = total - whole
        return whole

    def _mouse_move(self, slot, dx, dy):
        x, y = self._whole((slot, "x"), dx), self._whole((slot, "y"), dy)
        if x or y:
            self.desktop.mouse_move(x, y)

    def _scroll(self, slot, right, up):
        x, y = self._whole((slot, "h"), right), self._whole((slot, "v"), up)
        if y:
            self.desktop.scroll(y)
        if x:
            self.desktop.scroll(x, True)

    def _stick(self):
        connection = self.connections.get("RHP")
        if not connection:
            return 0.0, 0.0
        tracker, settings = connection.decoder.joystick, self.config["settings"]
        return shape_stick(
            tracker.x, tracker.y, settings["range_x"], settings["range_y"], settings["deadzone"])

    def _update_outputs(self, now, elapsed):
        profile = self.profile
        axes = dict.fromkeys(("lx", "ly", "rx", "ry", "lt", "rt"), 0.0)
        wanted = []
        commands = []
        drags = []

        for panel_id, connection in self.connections.items():
            for name, level in connection.decoder.levels.items():
                control_id = f"{panel_id}.{name}"
                action = profile["bindings"][control_id]
                threshold = action.get("threshold", 1)
                if control_id in self.pressed:
                    threshold = max(1, threshold - 1)
                if level < threshold:
                    self.pressed.discard(control_id)
                    self.blocked.discard(control_id)
                    continue
                fresh = control_id not in self.pressed
                self.pressed.add(control_id)
                if self._sketching(control_id, now):
                    self.blocked.add(control_id)
                if control_id in self.blocked:
                    continue
                kind = action["type"]
                if kind == "key":
                    wanted += [("key", key) for key in action["keys"]]
                elif kind in ("mouse", "pad"):
                    wanted.append((kind, action["button"]))
                elif kind == "pad_axis":
                    axis = action["axis"]
                    amount = min(1.0, level / PRESSURE_MAX)
                    axes[axis[:2]] += -amount if axis.endswith("-") else amount
                elif kind == "drag":
                    x, y = DIRECTIONS[action["direction"]]
                    speed = action["speed"] * min(1.0, level / PRESSURE_MAX)
                    drags.append((action, x * speed * elapsed, y * speed * elapsed))
                elif kind == "command" and fresh:
                    commands.append(action["command"])

        if not self.paused:
            if self._sketching("RHP.joystick", now):
                self.stick_keys.clear()
            else:
                self._apply_joystick(profile["bindings"]["RHP.joystick"], axes, wanted, drags, elapsed)
            self._apply_ball(profile["bindings"]["LHP.trackball"], axes, now, elapsed)
            for control_id, turn in list(self.knob_drags.items()):
                if now > turn["until"]:
                    del self.knob_drags[control_id]
                else:
                    drags.append((turn["action"], turn["x"], turn["y"]))
                    turn["x"] = turn["y"] = 0.0
            self._apply_drags(drags, wanted, now)
            wanted += self._apply_pulses(now)
        else:
            wanted = []

        self._set_held(wanted)
        self._update_pad(axes)
        for command in commands:
            self._panel_command(command)

    def _apply_joystick(self, action, axes, wanted, drags, elapsed):
        kind = action["type"]
        if kind == "none":
            return
        x, y = self._stick()
        if action.get("invert_x"):
            x = -x
        if action.get("invert_y"):
            y = -y
        if kind == "pad_stick":
            axes[action["stick"] + "x"] += x
            axes[action["stick"] + "y"] += y
        elif kind == "keys":
            now_active = set()
            for direction, amount in (("up", y), ("down", -y), ("right", x), ("left", -x)):
                limit = action["press"] * (0.5 if direction in self.stick_keys else 1.0)
                if amount >= limit:
                    now_active.add(direction)
                    wanted += [("key", key) for key in action[direction]]
            self.stick_keys = now_active
        elif kind == "drag":
            if x or y:
                drags.append((action, x * action["speed"] * elapsed, -y * action["speed"] * elapsed))
        elif x or y:
            size = (x * x + y * y) ** 0.5
            rate = action["speed"] * size * elapsed
            if kind == "mouse_move":
                self._mouse_move("joystick", x * rate, -y * rate)
            else:
                self._scroll("joystick", x * rate, y * rate)

    def _apply_drags(self, drags, wanted, now):
        """Turn the view the way a CAD program expects: hold a button and move.

        The pointer returns to where it was afterwards. Dragging far would end
        at the screen edge, so a long drag is made of several shorter ones.
        """
        modifiers = {token for token in wanted if token[0] == "key" and token[1] in MODIFIERS}
        drags = [([("key", k) for k in a["keys"]] + [("mouse", a["button"])], x, y)
                 for a, x, y in drags]
        drag = self.drag
        if drag is None:
            if not drags:
                self.drag_owed = [0.0, 0.0]
                return
            hold = drags[0][0]
        else:
            hold = drag["hold"]
        same = [d for d in drags if d[0] == hold]
        owed = self.drag_owed
        owed[0] += sum(d[1] for d in same)
        owed[1] += sum(d[2] for d in same)

        if drag is None:
            if max(map(abs, owed)) < DRAG_START_PIXELS:
                return
            home = self.desktop.cursor()
            self.drag = {"hold": hold, "modifiers": modifiers, "home": home, "at": home,
                         "travel": [0.0, 0.0], "stuck": 0.0, "phase": "press",
                         "until": now + DRAG_SETTLE_SECONDS}
            wanted += hold
        elif drag["phase"] == "press":
            wanted += hold
            if now >= drag["until"]:
                drag["phase"] = "move"
        elif drag["phase"] == "move":
            travel = drag["travel"]
            if (not same or modifiers != drag["modifiers"] or drag["stuck"] > DRAG_STUCK_PIXELS
                    or max(map(abs, travel)) > DRAG_REACH_PIXELS):
                drag["phase"] = "release"  # Not in wanted, so the button goes up now.
                drag["until"] = now + DRAG_SETTLE_SECONDS
                return
            wanted += hold
            dx, dy = owed
            self.drag_owed = [0.0, 0.0]
            self._mouse_move("drag", dx, dy)
            travel[0] += dx
            travel[1] += dy
            at = self.desktop.cursor()
            drag["stuck"] = drag["stuck"] + max(abs(dx), abs(dy)) if at == drag["at"] else 0.0
            drag["at"] = at
        elif now >= drag["until"]:
            self.desktop.move_to(*drag["home"])
            self.drag = None
            if not same:
                self.drag_owed = [0.0, 0.0]

    def _apply_ball(self, action, axes, now, elapsed):
        if action["type"] != "pad_stick" or self.ball_time is None:
            return
        if now - self.ball_time > TRACKBALL_HOLD_SECONDS:
            keep = max(0.0, 1.0 - elapsed / TRACKBALL_DECAY_SECONDS)
            self.ball = [v * keep if abs(v * keep) > 0.02 else 0.0 for v in self.ball]
        axes[action["stick"] + "x"] += self.ball[0]
        axes[action["stick"] + "y"] += self.ball[1]

    def _apply_pulses(self, now):
        tokens = []
        for control_id, pulse in list(self.pulses.items()):
            if now >= pulse["until"]:
                if pulse["down"]:
                    pulse["down"] = False
                    pulse["until"] = now + PULSE_GAP_SECONDS
                elif pulse["count"]:
                    pulse["count"] -= 1
                    pulse["down"] = True
                    pulse["until"] = now + PULSE_SECONDS
                else:
                    del self.pulses[control_id]
                    continue
            if pulse["down"]:
                tokens += pulse["tokens"]
        return tokens

    def _set_held(self, wanted):
        """Press and release only what changed. Two controls can share a key."""
        wanted = list(dict.fromkeys(wanted))
        modifier = lambda token: token[0] == "key" and token[1] in MODIFIERS
        for token in sorted((t for t in self.held if t not in wanted), key=modifier):
            self._send(token, False)
        for token in sorted((t for t in wanted if t not in self.held), key=modifier, reverse=True):
            self._send(token, True)
        self.held = wanted

    def _send(self, token, down):
        kind, name = token
        if kind == "key":
            self.desktop.key(name, down)
        elif kind == "mouse":
            self.desktop.mouse_button(name, down)

    def _release_all(self):
        self._set_held([])
        if self.drag:
            self.desktop.move_to(*self.drag["home"])
            self.drag = None
        self.drag_owed = [0.0, 0.0]
        self.knob_drags.clear()
        self.pulses.clear()
        self.knob_counts.clear()
        self.fraction.clear()
        self.stick_keys.clear()
        self.ball = [0.0, 0.0]
        self.ball_time = None

    # --- Virtual controller -----------------------------------------------

    def _pad_needed(self):
        return (
            not self.paused and self.connections and self.config["mode"] == "game"
            and any(a["type"].startswith("pad") for a in self.profile["bindings"].values())
        )

    def _update_pad(self, axes):
        if not self._pad_needed():
            self._close_pad()
            return
        if self.pad is None:
            if self.pad_error:
                return
            self.pad_before = connected_controllers()
            self.pad_number = None
            try:
                self.pad = self.make_pad()
            except Exception as exc:  # vgamepad raises many types if ViGEmBus is missing.
                self.pad_error = f"The virtual controller could not start: {exc}"
                return
        buttons = sorted(name for kind, name in self.held if kind == "pad" and name not in ("lt", "rt"))
        for trigger in ("lt", "rt"):
            if ("pad", trigger) in self.held:
                axes[trigger] = 1.0
        axes = {name: round(max(-1.0, min(1.0, value)), 4) for name, value in axes.items()}
        if (buttons, axes) != self.pad_state:
            self.pad_state = (buttons, axes)
            try:
                self.pad.apply(buttons, axes)
            except Exception as exc:
                self._close_pad()
                self.pad_error = f"The virtual controller stopped: {exc}"

    def _close_pad(self):
        self.pad_error = None
        if self.pad:
            try:
                self.pad.close()
            except Exception as exc:
                print(f"Virtual controller did not close cleanly: {exc}")
        self.pad = self.pad_state = self.pad_number = None

    # --- LEDs -------------------------------------------------------------

    def _update_leds(self, now):
        settings = self.config["settings"]
        light = {"on": True, "off": False}.get(settings["label_light"])
        for panel_id, connection in self.connections.items():
            leds = connection.leds
            enabled = settings["leds_enabled"]
            if leds.status == "off" and (enabled or settings["leds_read"]):
                leds.start()
            if leds.status == "ready":
                if enabled:
                    leds.take()
                    colors = {}
                    for name in leds.leds:
                        control_id = f"{panel_id}.{name}"
                        led = self.profile["leds"].get(control_id)
                        if led:
                            colors[name] = led["pressed" if control_id in self.pressed else "idle"]
                    leds.want(colors, leds.original_light if light is None else light)
                elif leds.original is not None:
                    leds.want_original()
                    if leds.settled():
                        leds.release()
                elif not settings["leds_read"]:
                    connection.leds = LedController(panel_id, connection._write)
                    continue
            leds.tick(now)
            if leds.status in ("ready", "error") and leds.status != connection.led_status_logged:
                connection.led_status_logged = leds.status
                self._log_leds(panel_id, leds)

    def _log_leds(self, panel_id, leds):
        """Keep the exact bytes, so an unexpected answer can be looked into."""
        try:
            self.log_folder.mkdir(parents=True, exist_ok=True)
            with (self.log_folder / "led_answers.txt").open("a", encoding="utf-8") as log:
                log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {panel_id} {leds.status} {leds.error or ''}\n")
                log.writelines(f"  {line}\n" for line in leds.trace)
        except OSError as exc:
            print(f"LED log not written: {exc}")

    # --- Calibration and recording ----------------------------------------

    def _update_calibration(self):
        if self.calibration is None or "RHP" not in self.connections:
            return
        stick, reach = self.connections["RHP"].decoder.joystick, self.calibration
        reach["right"] = max(reach["right"], stick.x)
        reach["left"] = max(reach["left"], -stick.x)
        reach["up"] = max(reach["up"], stick.y)
        reach["down"] = max(reach["down"], -stick.y)

    def _stop_recording(self):
        if self.recording:
            self.recording.close()
        self.recording = None

    # --- Commands ---------------------------------------------------------

    def _save(self):
        self.revision += 1
        try:
            self.store.save(self.config)
        except OSError as exc:
            print(f"Settings not saved: {exc}")

    def _profile_changed(self):
        self._release_all()
        self._close_pad()
        self.blocked = set(self.pressed)
        self._save()

    def _panel_command(self, command):
        if command == "switch_mode":
            position = cfg.MODES.index(self.config["mode"])
            self.do_set_mode(cfg.MODES[(position + 1) % len(cfg.MODES)])
        elif command == "next_profile":
            mode = self.config["mode"]
            ids = [p["id"] for p in self.config["profiles"] if p["mode"] == mode]
            position = ids.index(self.config["active"][mode])
            self.do_select_profile(ids[(position + 1) % len(ids)])
        elif command == "recenter":
            self.do_recenter()
        elif command == "pause":
            self.do_pause(not self.paused)

    def command(self, name, arguments):
        method = getattr(self, f"do_{name}", None)
        if method is None:
            raise cfg.ConfigError(f"Unknown command {name!r}")
        with self.lock:
            return method(**arguments)

    def do_set_mode(self, mode):
        if mode not in cfg.MODES:
            raise cfg.ConfigError(f"Unknown mode {mode!r}")
        self.config["mode"] = mode
        self._profile_changed()

    def do_select_profile(self, profile):
        chosen = self._profile(profile)
        self.config["mode"] = chosen["mode"]
        self.config["active"][chosen["mode"]] = chosen["id"]
        self._profile_changed()

    def do_copy_profile(self, profile, name, mode):
        new = copy.deepcopy(self._profile(profile))
        new.update(id=uuid.uuid4().hex[:8], name=name, mode=mode)
        new = cfg.check_profile(new)
        self.config["profiles"].append(new)
        self.do_select_profile(new["id"])

    def do_rename_profile(self, profile, name):
        self._profile(profile)["name"] = cfg.check_name(name)
        self._save()

    def do_delete_profile(self, profile):
        doomed = self._profile(profile)
        others = [p for p in self.config["profiles"] if p["mode"] == doomed["mode"] and p is not doomed]
        if not others:
            raise cfg.ConfigError("Each mode needs at least one profile")
        self.config["profiles"].remove(doomed)
        if self.config["active"][doomed["mode"]] == doomed["id"]:
            self.config["active"][doomed["mode"]] = others[0]["id"]
            self._profile_changed()
        else:
            self._save()

    def do_set_binding(self, profile, control, action):
        target = self._profile(profile)
        target["bindings"][control] = cfg.check_action(control, action)
        if target is self.profile:
            self._release_all()
            self.blocked = set(self.pressed)
        self._save()

    def do_set_led(self, profile, control, led):
        self._profile(profile)["leds"][control] = cfg.check_led(control, led)
        self._save()

    def do_set_settings(self, settings):
        if not isinstance(settings, dict):
            raise cfg.ConfigError("Expected an object")
        self.config["settings"] = cfg.check_settings({**self.config["settings"], **settings})
        if settings.get("leds_enabled") or settings.get("leds_read"):
            self.do_retry_leds()
        self._save()

    def do_retry_leds(self):
        """Start with a fresh read, except where the driver already has control."""
        self.led_note = None
        for panel_id, connection in self.connections.items():
            if connection.leds.original is None or connection.leds.status == "error":
                connection.leds = LedController(panel_id, connection._write)

    def do_pause(self, paused):
        self.paused = bool(paused)
        self._release_all()
        self.blocked = set(self.pressed)

    def do_sketch(self, on, drive="joystick"):
        """Keep the sketch controls from reaching the PC while the page draws.

        It runs out by itself, so a closed page can't leave them dead.
        """
        if drive not in STAGE_DRIVES:
            raise cfg.ConfigError(f"Unknown stage control {drive!r}")
        self.sketch_controls = set(SKETCH_KNOBS) | STAGE_DRIVES[drive]
        on = bool(on) and self.last_step is not None
        self.sketch_until = self.last_step + SKETCH_SECONDS if on else None

    def do_recenter(self):
        if "RHP" in self.connections:
            self.connections["RHP"].decoder.joystick.recenter()

    def do_calibrate_start(self):
        if "RHP" not in self.connections:
            raise cfg.ConfigError("The right TEM panel isn't connected")
        self.do_recenter()
        self.calibration = {"left": 0, "right": 0, "up": 0, "down": 0}

    def do_calibrate_cancel(self):
        self.calibration = None

    def do_calibrate_finish(self):
        reach = self.calibration
        if reach is None:
            raise cfg.ConfigError("Calibration isn't running")
        short = [side for side, value in reach.items() if value < 25]
        if short:
            raise cfg.ConfigError(f"Push the stick all the way {' and '.join(short)} first")
        self.calibration = None
        # Slightly inside the weaker side, so full tilt always reads as full.
        self.do_set_settings({
            "range_x": round(0.97 * min(reach["left"], reach["right"])),
            "range_y": round(0.97 * min(reach["up"], reach["down"])),
        })

    def do_record(self, on):
        self._stop_recording()
        if on:
            self.log_folder.mkdir(parents=True, exist_ok=True)
            self.record_path = self.log_folder / time.strftime("reports_%Y%m%d_%H%M%S.csv")
            self.recording = self.record_path.open("w", encoding="utf-8")
            self.recording.write("time,panel,report\n")

    # --- For the page -----------------------------------------------------

    def get_config(self):
        with self.lock:
            return copy.deepcopy(self.config)

    def snapshot(self, after_event=0):
        with self.lock:
            panels = {}
            for panel_id, connection in self.connections.items():
                leds = connection.leds
                panels[panel_id] = {
                    "levels": dict(connection.decoder.levels),
                    "reports": connection.reports,
                    "lost": connection.lost,
                    "raw": connection.last_report,
                    "leds": {
                        "status": leds.status,
                        "on": sorted(c for c, on in leds.channels.items() if on),
                        "error": leds.error,
                        "trace": list(leds.trace)[-2:],
                        "lit": {
                            name: next((color for color, channel in channels.items()
                                        if leds.channels.get(channel)), "off")
                            for name, channels in leds.leds.items()
                        } if leds.status == "ready" else {},
                    },
                }
            right = self.connections.get("RHP")
            stick = None
            if right:
                tracker = right.decoder.joystick
                x, y = self._stick()
                stick = {"x": tracker.x, "y": tracker.y, "out_x": x, "out_y": y, "lost": tracker.lost}
            return {
                "revision": self.revision,
                "mode": self.config["mode"],
                "profile": self.profile["id"],
                "paused": self.paused,
                "panels": panels,
                "stick": stick,
                "pressed": sorted(self.pressed),
                "held": [list(token) for token in self.held],
                "pad": {
                    "on": self.pad is not None, "error": self.pad_error,
                    "number": self.pad_number, "others": self.pad_before if self.pad else [],
                    "state": self.pad_state,
                },
                "controllers": self.controllers,
                "led_note": self.led_note,
                "calibration": self.calibration,
                "recording": str(self.record_path) if self.recording else None,
                "events": [e for e in self.events if e["id"] > after_event],
                "last_event": self.event_id,
            }
