"""Profiles and settings: defaults, checking, loading and saving."""

import copy
import json
import os
from pathlib import Path

from .outputs import KEYS, MOUSE_BUTTONS, PAD_BUTTONS, PAD_TRIGGERS
from .protocol import BUTTON, JOYSTICK, KNOB, PANELS, PRESSURE, TRACKBALL, control_ids, control_info

MODES = ("desktop", "cad", "game")
COMMANDS = ("switch_mode", "next_profile", "recenter", "pause")
PAD_AXES = ("lt", "rt", "lx+", "lx-", "ly+", "ly-", "rx+", "rx-", "ry+", "ry-")
LED_COLORS = ("off", "red", "green")
NONE = {"type": "none"}


class ConfigError(ValueError):
    pass


# --- Field checks ---------------------------------------------------------

def _keys(value):
    if not isinstance(value, list) or len(value) > 5 or any(k not in KEYS for k in value):
        raise ConfigError(f"Unknown key combination: {value!r}")
    return list(dict.fromkeys(value))


def _choice(options):
    def check(value):
        if not isinstance(value, str) or value not in options:
            raise ConfigError(f"{value!r} is not one of {', '.join(options)}")
        return value
    return check


def _number(low, high):
    def check(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ConfigError(f"{value!r} is not between {low} and {high}")
        return value
    return check


def _whole(low, high):
    number = _number(low, high)
    return lambda value: int(number(value))


def _flag(value):
    if not isinstance(value, bool):
        raise ConfigError(f"{value!r} is not true or false")
    return value


_PAD_CONTROL = _choice(tuple(PAD_BUTTONS) + PAD_TRIGGERS)
_PAD_CONTROL_OR_NONE = _choice(("",) + tuple(PAD_BUTTONS) + PAD_TRIGGERS)
_INVERT = {"invert_x": (_flag, False), "invert_y": (_flag, False)}
_COUNTS = {"counts": (_whole(1, 200), 2)}

_PRESS_ACTIONS = {
    "key": {"keys": (_keys, [])},
    "mouse": {"button": (_choice(tuple(MOUSE_BUTTONS)), "left")},
    "pad": {"button": (_PAD_CONTROL, "a")},
    "command": {"command": (_choice(COMMANDS), "switch_mode")},
}
_THRESHOLD = {"threshold": (_whole(1, 15), 2)}
# Holds a mouse button (and keys) and moves the pointer, as CAD programs expect.
_DRAG = {"button": (_choice(tuple(MOUSE_BUTTONS)), "middle"), "keys": (_keys, [])}

# What each kind of control can do: {kind: {action type: {field: (check, default)}}}
ACTIONS = {
    BUTTON: _PRESS_ACTIONS,
    PRESSURE: {
        **{name: {**fields, **_THRESHOLD} for name, fields in _PRESS_ACTIONS.items()},
        "pad_axis": {"axis": (_choice(PAD_AXES), "rt")},
        "drag": {**_DRAG, "direction": (_choice(("left", "right", "up", "down")), "right"),
                 "speed": (_number(20, 5000), 400)},
    },
    KNOB: {
        "key": {"cw": (_keys, []), "ccw": (_keys, []), **_COUNTS},
        "scroll": {
            "horizontal": (_flag, False), "invert": (_flag, False),
            "amount": (_whole(1, 1200), 120), "keys": (_keys, []), **_COUNTS,
        },
        "drag": {**_DRAG, "direction": (_choice(("left", "right", "up", "down")), "right"),
                 "pixels": (_number(0.1, 20), 1.0)},
        "pad": {"cw": (_PAD_CONTROL_OR_NONE, ""), "ccw": (_PAD_CONTROL_OR_NONE, ""), **_COUNTS},
    },
    TRACKBALL: {
        "mouse_move": {"gain": (_number(0.1, 50), 6.0), "acceleration": (_number(0, 2), 0.15), **_INVERT},
        "scroll": {"gain": (_number(1, 200), 30), **_INVERT},
        "pad_stick": {"stick": (_choice(("l", "r")), "r"), "gain": (_number(0.01, 1), 0.18), **_INVERT},
    },
    JOYSTICK: {
        "keys": {
            "up": (_keys, []), "down": (_keys, []), "left": (_keys, []), "right": (_keys, []),
            "press": (_number(0.05, 0.95), 0.25),
        },
        "pad_stick": {"stick": (_choice(("l", "r")), "l"), **_INVERT},
        "mouse_move": {"speed": (_number(50, 5000), 900), **_INVERT},
        "scroll": {"speed": (_number(50, 10000), 1500), **_INVERT},
        "drag": {**_DRAG, "speed": (_number(20, 5000), 600), **_INVERT},
    },
}


SETTINGS = {
    "range_x": (_number(20, 127), 85),
    "range_y": (_number(20, 127), 85),
    "deadzone": (_number(0, 0.5), 0.06),
    "leds_read": (_flag, True),
    "leds_enabled": (_flag, False),
    "label_light": (_choice(("unchanged", "on", "off")), "unchanged"),
}


def _fields(schema, values, where):
    if not isinstance(values, dict):
        raise ConfigError(f"{where}: expected an object")
    unknown = set(values) - set(schema)
    if unknown:
        raise ConfigError(f"{where}: unknown field {sorted(unknown)[0]!r}")
    result = {}
    for name, (check, default) in schema.items():
        try:
            result[name] = check(values[name]) if name in values else copy.deepcopy(default)
        except ConfigError as exc:
            raise ConfigError(f"{where}: {name}: {exc}") from None
    return result


def check_control(control_id):
    if control_id not in control_ids():
        raise ConfigError(f"Unknown control {control_id!r}")
    return control_id


def check_action(control_id, action):
    check_control(control_id)
    if not isinstance(action, dict):
        raise ConfigError(f"{control_id}: expected an object")
    kind = action.get("type")
    if kind == "none":
        return dict(NONE)
    allowed = ACTIONS[control_info(control_id)["kind"]]
    if kind not in allowed:
        raise ConfigError(f"{control_id} can't do {kind!r}")
    values = {k: v for k, v in action.items() if k != "type"}
    return {"type": kind, **_fields(allowed[kind], values, control_id)}


def check_led(control_id, led):
    check_control(control_id)
    panel, _, name = control_id.partition(".")
    channels = PANELS[panel]["leds"].get(name)
    if not channels:
        raise ConfigError(f"{control_id} has no LED")
    colors = _choice(("off",) + tuple(channels))
    return _fields({"idle": (colors, "off"), "pressed": (colors, "off")}, led, control_id)


def check_settings(settings):
    return _fields(SETTINGS, settings, "settings")


def check_name(name):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
        raise ConfigError("A profile name needs 1 to 60 characters")
    return name.strip()


def check_profile(profile):
    if not isinstance(profile, dict) or not isinstance(profile.get("id"), str):
        raise ConfigError("Profile without an id")
    bindings = {c: dict(NONE) for c in control_ids()}
    for control_id, action in profile.get("bindings", {}).items():
        bindings[control_id] = check_action(control_id, action)
    return {
        "id": profile["id"],
        "name": check_name(profile.get("name")),
        "mode": _choice(MODES)(profile.get("mode")),
        "bindings": bindings,
        "leds": {c: check_led(c, led) for c, led in profile.get("leds", {}).items()},
    }


def check_config(config):
    if not isinstance(config, dict):
        raise ConfigError("Expected an object")
    profiles = [check_profile(p) for p in config.get("profiles", [])]
    if not any(p["mode"] == "cad" for p in profiles):
        profiles.append(check_profile(_solidworks()))  # Files saved before CAD mode existed.
    by_id = {p["id"]: p for p in profiles}
    if len(by_id) != len(profiles):
        raise ConfigError("Two profiles share an id")
    active = {}
    for mode in MODES:
        available = [p["id"] for p in profiles if p["mode"] == mode]
        if not available:
            raise ConfigError(f"There must be at least one {mode} profile")
        chosen = config.get("active", {}).get(mode)
        active[mode] = chosen if chosen in available else available[0]
    return {
        "mode": _choice(MODES)(config.get("mode", "desktop")),
        "active": active,
        "settings": check_settings(config.get("settings", {})),
        "profiles": profiles,
    }


# --- Defaults -------------------------------------------------------------

def _key(*keys):
    return {"type": "key", "keys": list(keys)}


def _knob_keys(ccw, cw, **more):
    return {"type": "key", "ccw": ccw, "cw": cw, **more}


def _mouse(button):
    return {"type": "mouse", "button": button}


def _pad(button):
    return {"type": "pad", "button": button}


def _leds(two_color_idle):
    result = {}
    for panel, info in PANELS.items():
        for name, channels in info["leds"].items():
            two_color = "green" in channels
            result[f"{panel}.{name}"] = {
                "idle": two_color_idle if two_color else "off",
                "pressed": "red" if two_color_idle == "green" or not two_color else "green",
            }
    return result


def _solidworks():
    """Uses SolidWorks' own default shortcuts and mouse controls."""
    pan = {"type": "drag", "keys": ["Ctrl"]}
    # SolidWorks zooms in when the wheel turns towards you.
    zoom = {"type": "scroll", "invert": True}
    turn_sideways, turn_upright = _knob_keys(["Left"], ["Right"]), _knob_keys(["Down"], ["Up"])
    roll = _knob_keys(["Alt", "Left"], ["Alt", "Right"])
    bindings = {
        "RHP.joystick": {"type": "drag"},
        "RHP.joy_minus": _key("Ctrl"),
        "RHP.joy_plus": _key("Shift"),
        "RHP.dark_field": _key("Ctrl", "1"),
        "RHP.diff": _key("Ctrl", "5"),
        "RHP.wobbler": _key("Ctrl", "4"),
        "RHP.euc_focus": _key("Ctrl", "7"),
        "RHP.R1": _key("Enter"),
        "RHP.R2": _key("Ctrl", "Tab"),
        "RHP.R3": {"type": "command", "command": "switch_mode"},
        "RHP.z_axis_up": _key("Shift", "Z"),
        "RHP.z_axis_down": _key("Z"),
        "RHP.magnification": zoom,
        "RHP.multiY": turn_upright,
        "LHP.trackball": {"type": "mouse_move"},
        "LHP.trackball_minus": _mouse("left"),
        "LHP.trackball_plus": _mouse("right"),
        "LHP.alpha_left": {**pan, "direction": "left"},
        "LHP.alpha_right": {**pan, "direction": "right"},
        "LHP.beta_up": {**pan, "direction": "up"},
        "LHP.beta_down": {**pan, "direction": "down"},
        "LHP.intensity": roll,
        "LHP.intensity_minus": _key("F"),
        "LHP.intensity_plus": _key("Ctrl", "8"),
        "LHP.exposure": _key("Space"),
        "LHP.stigmator": _key("Ctrl", "B"),
        "LHP.multiX": turn_sideways,
        "LHP.multiX_minus": _key("Ctrl", "Z"),
        "LHP.multiX_plus": _key("Ctrl", "Y"),
        "LHP.L1": _key("Esc"),
        "LHP.L2": _key("S"),
        "LHP.L3": _key("Delete"),
        "SEM.magnification": {**zoom, "counts": 4},
        "SEM.shift_x": _knob_keys(["Ctrl", "Left"], ["Ctrl", "Right"]),
        "SEM.shift_y": _knob_keys(["Ctrl", "Down"], ["Ctrl", "Up"]),
        "SEM.stigmator_x": turn_sideways,
        "SEM.stigmator_y": turn_upright,
        "SEM.brightness": roll,
    }
    return {"id": "solidworks", "name": "SolidWorks", "mode": "cad",
            "bindings": bindings, "leds": _leds("red")}


def default_config():
    volume = _knob_keys(["VolumeDown"], ["VolumeUp"])
    zoom = {"type": "scroll", "keys": ["Ctrl"]}
    desktop = {
        "LHP.trackball": {"type": "mouse_move"},
        "LHP.trackball_minus": _mouse("left"),
        "LHP.trackball_plus": _mouse("right"),
        "LHP.intensity_minus": _mouse("middle"),
        "LHP.L1": _key("Ctrl", "C"),
        "LHP.L2": _key("Ctrl", "V"),
        "LHP.L3": _key("Ctrl", "Z"),
        "LHP.exposure": _key("PrintScreen"),
        "LHP.stigmator": _key("Enter"),
        "LHP.beta_up": _key("Up"),
        "LHP.beta_down": _key("Down"),
        "LHP.alpha_left": _key("Left"),
        "LHP.alpha_right": _key("Right"),
        "LHP.intensity": volume,
        "LHP.multiX": {"type": "scroll", "horizontal": True},
        "RHP.joystick": {"type": "scroll"},
        "RHP.R1": _mouse("back"),
        "RHP.R2": _mouse("forward"),
        "RHP.R3": {"type": "command", "command": "switch_mode"},
        "RHP.z_axis_up": _key("PageUp"),
        "RHP.z_axis_down": _key("PageDown"),
        "RHP.magnification": zoom,
        "RHP.focus_fine": {"type": "scroll", "invert": True},
        "RHP.focus_coarse": {"type": "scroll", "invert": True, "amount": 360},
        "SEM.magnification": {**zoom, "counts": 4},
        "SEM.coarse_focus": {"type": "scroll", "invert": True, "amount": 360},
        "SEM.fine_focus": {"type": "scroll", "invert": True},
        "SEM.shift_x": _knob_keys(["Left"], ["Right"]),
        "SEM.shift_y": _knob_keys(["Down"], ["Up"]),
        "SEM.brightness": volume,
    }
    wukong = {
        "RHP.joystick": {"type": "pad_stick", "stick": "l"},
        "LHP.trackball": {"type": "pad_stick", "stick": "r"},
        "LHP.trackball_minus": _pad("lb"),
        "LHP.trackball_plus": _pad("lt"),
        "RHP.joy_minus": _pad("rb"),
        "RHP.joy_plus": _pad("rt"),
        "RHP.R1": _pad("x"),
        "RHP.R2": _pad("y"),
        "LHP.L1": _pad("a"),
        "LHP.L2": _pad("b"),
    }
    keyboard_game = {
        "RHP.joystick": {"type": "keys", "up": ["W"], "down": ["S"], "left": ["A"], "right": ["D"]},
        "LHP.trackball": {"type": "mouse_move"},
        "LHP.trackball_minus": _mouse("left"),
        "LHP.trackball_plus": _mouse("right"),
        "LHP.intensity_minus": _mouse("middle"),
        "LHP.stigmator": _key("E"),
        "RHP.z_axis_up": _key("Q"),
        "RHP.z_axis_down": _key("R"),
        "RHP.dark_field": _key("1"),
        "RHP.diff": _key("2"),
        "RHP.wobbler": _key("3"),
        "RHP.euc_focus": _key("4"),
        "RHP.joy_minus": _key("Shift"),
        "RHP.joy_plus": _key("Ctrl"),
    }
    return check_config({
        "mode": "desktop",
        "profiles": [
            {"id": "desktop", "name": "PC control", "mode": "desktop",
             "bindings": desktop, "leds": _leds("off")},
            _solidworks(),
            {"id": "wukong", "name": "Controller (Wukong)", "mode": "game",
             "bindings": wukong, "leds": _leds("green")},
            {"id": "keyboard-game", "name": "Keyboard and mouse", "mode": "game",
             "bindings": keyboard_game, "leds": _leds("green")},
        ],
    })


def mac_config():
    """The defaults with the shortcuts that Macs use."""
    config = default_config()
    zoom = _knob_keys(["Cmd", "-"], ["Cmd", "="], counts=6)
    next(p for p in config["profiles"] if p["id"] == "desktop")["bindings"].update({
        "LHP.L1": _key("Cmd", "C"),
        "LHP.L2": _key("Cmd", "V"),
        "LHP.L3": _key("Cmd", "Z"),
        "LHP.exposure": _key("Ctrl", "Shift", "Cmd", "3"),  # screenshot to the clipboard
        "RHP.R1": _key("Cmd", "["),
        "RHP.R2": _key("Cmd", "]"),
        "RHP.magnification": zoom,
        "SEM.magnification": {**zoom, "counts": 4},
    })
    config["active"]["game"] = "keyboard-game"  # macOS has no virtual Xbox controller.
    return check_config(config)


class ConfigStore:
    def __init__(self, path, defaults=default_config):
        self.path = Path(path)
        self.defaults = defaults

    def load(self):
        if not self.path.exists():
            return self.defaults()
        try:
            return check_config(json.loads(self.path.read_text(encoding="utf-8")))
        except (ValueError, AttributeError, TypeError) as exc:
            raise SystemExit(
                f"{self.path} can't be used: {exc}\n"
                "Fix it, or rename it to start again from the default profiles."
            ) from None

    def save(self, config):
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(temporary, self.path)
