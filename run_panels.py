"""Start the FEI panel driver and its setup page.

    python run_panels.py             use the connected panels
    python run_panels.py --demo      pretend panels; nothing is typed or clicked
"""

import argparse
import ctypes
import http.client
import io
import json
import os
import signal
import sys
import time
import webbrowser
from pathlib import Path

from fei_panels import __version__
from fei_panels.config import ConfigStore, mac_config
from fei_panels.engine import Engine, HidPanels
from fei_panels.outputs import DryRunDesktop, DryRunPad, VirtualPad, WindowsDesktop
from fei_panels.protocol import PANELS
from fei_panels.server import Server


MAC_PERMISSION = (
    "turn on the program you start this from (normally Terminal) under "
    "System Settings > Privacy & Security > Device Control and Data Access (Accessibility "
    "before macOS 27), then start it again.")


def no_virtual_pad():
    raise RuntimeError("macOS has no virtual Xbox controller. Use the profile Keyboard and mouse.")


def stop_on_signal(*_):
    raise KeyboardInterrupt  # So that a closed Terminal window releases every key.


def data_folder():
    """Where settings and logs go."""
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent
    # The packaged program may sit where it can't write, so it uses the user's
    # own folder. A config.json next to the program keeps everything there.
    program = Path(sys.executable).resolve().parent
    if (program / "config.json").exists():
        return program
    folder = Path(os.environ.get("APPDATA", Path.home())) / "FEI Panel Control"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def stop_when_window_closes(engine):
    """Closing the console window skips Python's normal clean-up."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handler_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)

    @handler_type
    def handler(event):
        if event >= 2:  # window closed, signed out or shut down
            engine.stop()
        return 0

    kernel32.SetConsoleCtrlHandler(handler, 1)
    return handler  # The caller must keep this alive.


def already_running(port):
    """Is it this program that uses the port?"""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", "/api/definition")
        return "panels" in json.loads(connection.getresponse().read())
    except (OSError, ValueError, TypeError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def show_message(text):
    """The packaged program has no console, so it uses a message box."""
    ctypes.WinDLL("user32").MessageBoxW(None, text, "FEI Panel Control", 0x10000)  # to the front


def check(folder):
    """Say what works on this PC. The virtual controller appears for a moment."""
    print(f"FEI Panel Control {__version__}")
    print(f"Settings and logs: {folder}")
    if sys.platform not in ("win32", "darwin"):
        raise SystemExit("The check needs Windows or macOS.")
    found = HidPanels().find()
    for panel_id, info in PANELS.items():
        print(f"{info['title']}: {'found' if panel_id in found else 'not found'}")
    if sys.platform == "darwin":
        from fei_panels.mac import allowed

        print(f"Mouse and keyboard control: {'allowed' if allowed() else 'not allowed yet, ' + MAC_PERMISSION}")
        return
    try:
        VirtualPad().close()
        print("Virtual Xbox controller: works")
    except Exception as exc:  # vgamepad raises many types if ViGEmBus is missing.
        print(f"Virtual Xbox controller: not available ({exc}). Only Gaming mode needs it, see the guide.")


def main():
    parser = argparse.ArgumentParser(description="FEI hand panels as PC controls.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="don't open the setup page")
    parser.add_argument("--demo", action="store_true", help="pretend panels, no real input sent")
    parser.add_argument("--sketch", action="store_true", help="open Electron Sketch, a drawing game for the knobs and the joystick")
    parser.add_argument("--check", action="store_true", help="show what works on this PC, then stop")
    args = parser.parse_args()

    folder = data_folder()
    if args.check:
        check(folder)
        return
    address = f"http://127.0.0.1:{args.port}/" + ("#sketch" if args.sketch else "")
    if args.demo:
        from fei_panels.demo import DemoPanels

        store = ConfigStore(folder / "demo_config.json")
        engine = Engine(store, DemoPanels(), DryRunDesktop(), DryRunPad, folder / "logs")
    elif sys.platform == "darwin":
        from fei_panels.mac import MacDesktop, allowed

        if not allowed(ask=True):
            print("The panels can't move the mouse or type yet: " + MAC_PERMISSION)
        store = ConfigStore(folder / "config.json", mac_config)
        engine = Engine(store, HidPanels(), MacDesktop(), no_virtual_pad, folder / "logs")
        signal.signal(signal.SIGHUP, stop_on_signal)
        signal.signal(signal.SIGTERM, stop_on_signal)
    elif sys.platform != "win32":
        raise SystemExit("The driver needs Windows or macOS. Use --demo to look at the setup page.")
    else:
        store = ConfigStore(folder / "config.json")
        engine = Engine(store, HidPanels(), WindowsDesktop(), VirtualPad, folder / "logs")

    try:
        server = Server(args.port, engine)
    except OSError:
        if not already_running(args.port):
            raise SystemExit(
                f"Another program uses port {args.port}. Close it, or start with --port and another number, "
                "for example --port 8770.") from None
        if args.no_browser:
            raise SystemExit(f"Already running at {address}") from None
        print(f"Already running at {address}")
        webbrowser.open(address)
        return
    if isinstance(sys.stdout, io.StringIO):  # No console: messages go to a file from here on.
        (folder / "logs").mkdir(exist_ok=True)
        sys.stdout = sys.stderr = (folder / "logs" / "program.txt").open("w", encoding="utf-8", buffering=1)

    on_windows = sys.platform == "win32"
    if on_windows:
        keep_alive = stop_when_window_closes(engine)  # noqa: F841
        ctypes.WinDLL("winmm").timeBeginPeriod(1)
    engine.start()
    print(f"FEI panel driver running. Setup page: {address}")
    print(f"Settings and logs: {folder}")
    print("To stop it, use Quit on the page.")
    if not args.no_browser:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopping.")
    finally:
        engine.stop()
        server.server_close()
        if on_windows:
            ctypes.WinDLL("winmm").timeEndPeriod(1)
        time.sleep(0.05)


if __name__ == "__main__":
    if sys.stdout is not None:
        main()
    else:
        words = sys.stdout = sys.stderr = io.StringIO()
        try:
            main()
            if "--check" in sys.argv:
                show_message(words.getvalue())
        except SystemExit as stop:
            show_message(stop.code if isinstance(stop.code, str) else words.getvalue())
