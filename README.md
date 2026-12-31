# FEI Panel Control

Use the hand panels of FEI electron microscopes as controls for a Windows PC or a Mac:
mouse and keyboard, CAD programs such as SolidWorks, or an Xbox controller for
games. You set everything up on a page in your browser that shows the panels.

![The setup page, with a drawing of both TEM panels](docs/images/setup_page.png)

There is also Electron Sketch, a small drawing game for the knobs, the joystick and
the trackball.

![Electron Sketch: a knob drawing beside a pretend TEM stage map](docs/images/electron_sketch.png)

It works with these USB panels (vendor ID `0F3F`):

| Panel | Product ID |
| --- | --- |
| TEM left, with trackball | `0100` |
| TEM right, with joystick | `0101` |
| SEM, knobs only | `0103` |

It was tried on one panel of each kind. Other versions may behave differently.

> This is a hobby project. It is not made, approved or supported by FEI or Thermo
> Fisher Scientific. Use it with panels connected to an ordinary PC, **never on a
> PC that controls a microscope**.

## Start

1. Unpack the zip file into a folder.
2. Connect the panels and leave the joystick released.
3. Start **FEI Panel Control.exe**. The setup page opens in your browser at
   http://127.0.0.1:8765/ and works only on this PC.
4. The program has no window of its own, only the page. It keeps working when you close
   the page. To see the page again, start the program again. To stop it, press **Quit**
   at the top of the page.

Close other programs that read the panels first, because both would react.

**"Windows protected your PC".** The program isn't signed, so Windows doesn't know
who made it and may show this warning. Continue only if you got the file from a
source that you trust. You can also build it yourself, see below.

**Gaming mode** also needs the ViGEmBus driver, which makes the virtual Xbox
controller. Get it from https://github.com/nefarius/ViGEmBus/releases. Its author
has retired the project, so it gets no more updates. PC control and CAD mode work
without it.

**Nothing happens in one program?** Windows ignores input from this program while a
program that runs as administrator is in front.

To see what works on your PC, open a command window in the folder and run
`"FEI Panel Control.exe" --check`. To look around without panels, use `--demo`.

## On a Mac

There is no ready-made Mac program, so it runs from source. It needs Python 3.9 or newer.

1. Double-click `start_panels.command`. The first start installs `hidapi` and
   `pyobjc-framework-Quartz` into the folder `.venv`.
2. macOS asks whether Terminal may control the computer. Turn Terminal on under System
   Settings > Privacy & Security > Device Control and Data Access (called Accessibility
   before macOS 27), then start the program again. Reading the panels needs no permission.
3. To stop, press **Quit** on the page or close the Terminal window.

What is different from Windows:

- The first settings use Mac shortcuts, such as Cmd+C. The key Win works as Cmd.
- There is no virtual Xbox controller. Gaming mode sends keyboard and mouse input instead.
- macOS gives each panel to one program at a time.

`./start_panels.command --check` shows what works.

## Documentation

- [Settings](docs/SETTINGS.md): every option on the setup page
- [Panel signals](docs/SIGNALS.md): the USB reports and LED commands, and which
  parts were confirmed on real panels

Settings and logs are kept in `%APPDATA%\FEI Panel Control`. To remove the program,
delete its folder and that one.

## Run it from source

For a Mac, see above. On a PC it needs Windows 10 or 11 and 64-bit Python 3.9 or newer.

    pip install hidapi vgamepad
    python run_panels.py

Installing `vgamepad` also starts the ViGEmBus installer. This way, settings and
logs are kept in the project folder.

- `packaging\build_exe.bat` builds the Windows program into `dist`.
- `python -m unittest discover tests` runs the tests, which need no panels.

| File | Contents |
| --- | --- |
| `fei_panels/protocol.py` | Reports, joystick position, LED commands |
| `fei_panels/config.py` | Profiles, defaults and checks |
| `fei_panels/engine.py` | Applies the active profile |
| `fei_panels/outputs.py` | Windows keyboard, mouse and controller output |
| `fei_panels/mac.py` | macOS keyboard and mouse output |
| `fei_panels/server.py`, `fei_panels/web/` | The setup page |

## Credits and license

Made by Zhou Xu. Many thanks to Laura Yin and Tim Williams for donating the control
panels for tinkering.

The LED commands and channel numbers come from the protocol description of the
[FEIghtstick](https://github.com/Disturbed-Electrons/FEIghtstick) project by Hüseyin
Çelik and Tolga Wagner. None of its code is used here.

This project is under the [MIT License](LICENSE). The Windows program also contains
other people's software under their own licenses, see
[THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt).
