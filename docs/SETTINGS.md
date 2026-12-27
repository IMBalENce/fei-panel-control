# Settings

Everything on the setup page, http://127.0.0.1:8765/. Changes are saved at once.

## Top bar

| Item | What it does |
| --- | --- |
| PC control / CAD / Gaming | Switches the mode. Each mode remembers its own profile. |
| Profile | Chooses the set of assignments for this mode. |
| Manage… | Saves a copy, renames or deletes the profile. A copy can go to another mode. Each mode keeps at least one profile. |
| Pause output | Stops everything sent to the PC. The page still shows the panels. |
| TEM left, TEM right, SEM | A green dot means that the panel is connected. Panels can be plugged in at any time. |

The profiles that come with the program:

| Mode | Profile | Meant for |
| --- | --- | --- |
| PC control | PC control | Mouse, scrolling, copy and paste, volume |
| CAD | SolidWorks | Turning the model, standard views, common commands |
| Gaming | Controller (Wukong) | Games that use an Xbox controller |
| Gaming | Keyboard and mouse | Games played with W, A, S, D and the mouse |

## Control tab

Click a control in the drawing, then choose what it does. With **Select the
control I touch** ticked, using a control on the panel selects it.

Not every action suits every control:

| Action | Buttons | Pressure buttons | Knobs | Trackball | Joystick |
| --- | --- | --- | --- | --- | --- |
| Keyboard | yes | yes | yes | | yes, by direction |
| Mouse button | yes | yes | | | |
| Move the mouse | | | | yes | yes |
| Scroll | | | yes | yes | yes |
| Drag the view (CAD) | | yes | yes | | yes |
| Controller button | yes | yes | yes | | |
| Controller axis | | yes | | | |
| Controller stick | | | | yes | yes |
| Driver command | yes | yes | | | |

The pressure buttons are α tilt, β tilt and Z axis. Controller actions work only in
Gaming mode, so the page offers them only there.

### Keyboard

Click the key field and press the keys, up to five together. **More…** has keys
that the browser can't catch. × clears the field. Buttons hold the keys for as long
as you hold the button. Knobs press them once for each step.

For the joystick you choose keys for up, down, left and right. **Press at** is how
far the stick must tilt.

### Sensitivity of knobs

Knobs send counts as they turn. **Sensitivity** is how many counts make one step,
from 1 (most sensitive) to 200. Move the slider left to turn the knob further for
each step.

### Press at (pressure buttons)

How hard to press before the action starts, from 1 to 15.

### Move the mouse

| Setting | Applies to | Meaning |
| --- | --- | --- |
| Speed | Trackball, joystick | How far the pointer moves. For the joystick, this is at full tilt. |
| Acceleration | Trackball | Extra speed when you roll fast. 0 turns it off. |
| Reverse left / right, Reverse up / down | Both | Turns the direction around. |

### Scroll

| Setting | Applies to | Meaning |
| --- | --- | --- |
| Lines per step | Knobs | 1 is one notch of a mouse wheel. |
| While holding | Knobs | Keys held during the scroll, such as Ctrl to zoom. |
| Scroll sideways | Knobs | Uses the horizontal wheel. |
| Reverse | All | Turns the direction around. |
| Speed | Trackball, joystick | How fast it scrolls. |

### Drag the view (CAD)

Holds a mouse button, moves the pointer, then puts the pointer back. CAD programs
turn the model this way. Keep the pointer over the model.

| Setting | Meaning |
| --- | --- |
| Mouse button | Middle in SolidWorks. |
| While holding | In SolidWorks: nothing rotates, Ctrl pans, Shift zooms, Alt rolls. |
| Speed | Pixels per second at full tilt or full pressure. |
| Sensitivity (knobs) | Pixels for each count. Lower is finer. |
| Direction, Turning right drags | Which way the pointer moves. |

In the SolidWorks profile, holding joystick − adds Ctrl and holding joystick + adds
Shift, so the joystick rotates, pans and zooms.

If a knob uses arrow keys instead, SolidWorks decides how far each press turns the
view: Tools > Options > System Options > View > Arrow keys.

### Controller buttons, axes and sticks

These act as an Xbox 360 controller. **Sensitivity** for the trackball sets how
strongly rolling pushes the stick.

### Driver commands

| Command | Does |
| --- | --- |
| Next mode | PC control, then CAD, then Gaming, then PC control |
| Next profile in this mode | Goes through the profiles of the current mode |
| Re-center the joystick | Takes the present position as the center |
| Pause or resume output | Same as the button in the top bar |

### LED

For controls with an LED: the color **Normally** and **While pressed**. L1–L3 and
R1–R3 can be red or green. The other LEDs are red only. The colors are used only
while LED control is on.

## Live view tab

| Item | Shows |
| --- | --- |
| Joystick | Position, and what is sent after the deadzone. The ring marks full tilt. |
| Trackball | The path rolled. |
| Re-center joystick | Sets the present position as the center. Release the stick first. |
| Record reports | Writes all reports to a CSV file in `logs`. |
| Being sent to the PC | Keys and buttons held right now. |
| Events | Each press, turn and movement, with its time. |
| Reports from the panels | Reports per second, lost reports, the latest report and the last LED command. [Panel signals](SIGNALS.md) explains the bytes. |

## Settings tab

| Setting | Meaning | Normal value |
| --- | --- | --- |
| Calibrate joystick | Push the stick all the way in every direction, release it, then click Finish. Sets full tilt for your stick. | 85 counts |
| Deadzone | How far the stick may be from the center before it counts as moved. Raise it if things drift. | 6% |
| Show the panels' LEDs in the drawing | Reads the LEDs every 2 seconds. Changes nothing on the panel. | On |
| Control the LEDs | Sets the LEDs to the colors in the profile. Turning it off, or closing the program, puts them back. | Off |
| Label lights | The lights behind the printed labels. Used only while LED control is on. | Leave as they are |
| Game controllers in Windows | Which controller numbers are in use. Many games listen only to controller 1. | |

If a panel disconnects right after an LED command, the program turns off reading
and control. You can turn them on again here.

## Electron Sketch tab

A drawing game, also handy for testing the knobs and the joystick. It has two parts
side by side.

**Drawing.** One knob moves the pen sideways, the other up and down:

| Panel | Sideways | Up and down |
| --- | --- | --- |
| SEM | Shift X | Shift Y |
| TEM | Multifunction X, left panel | Multifunction Y, right panel |

**Line per count** sets how far the pen moves, **Clear** wipes the drawing and **Save
as picture** stores it as a PNG file.

**Trace MCEM** clears the drawing, shows the letters MCEM as a faint line to follow and
puts the pen at the start. Every stroke needs only one knob, and the text under the
drawing says which one is next. The guide isn't part of the saved picture. Press the
button again to hide it.

**Stage².** A pretend stage, laid out like the navigation panel of an FEI TEM. It
doesn't control a microscope. The joystick or the trackball drives the stage, which
leaves a trace. Choose one with the switch above the panel.
The map is 2 mm across, with a line every 200 µm.

| Control | What it does |
| --- | --- |
| Joystick | Drives the stage. The further you tilt it, the faster it goes. |
| Trackball | Moves the stage as far as you roll it. |
| − and + beside them | Slower and faster. Same as **Speed** on the page. |
| Add, Update, Delete | Store the current position, move the selected one here, or remove it. |
| Go | Drives to the selected position. Driving by hand stops it. |
| Text box | Enter names the selected position. **Find** selects the position with that name. |
| Tracks | Turns the trace on or off. |
| Clear Tracks | Wipes the trace. |
| Magnifier | Zooms in 4×, then 10×, then back out. The view follows the stage. |
| Arrow at the top | Makes the panel larger or smaller. |

Without a panel, click the drawing or the map and use the arrow keys.

While the tab is open and visible, these four knobs and the chosen joystick or
trackball, with its − and + buttons, only draw. They return to their normal actions within 5 seconds after you leave or
close the page. All other controls keep working.

## Files

| Version | Settings and logs are in |
| --- | --- |
| Windows program | `%APPDATA%\FEI Panel Control` |
| Windows program with a `config.json` beside it | The program's own folder, for example on a USB stick |
| Python version | The `panel_control` folder |

`config.json` holds all profiles and settings. To move them to another PC, copy
this file while the program is closed. To return to the defaults, rename it.

## Start options

| Option | Does |
| --- | --- |
| `--demo` | Shows pretend panels. Nothing is typed or clicked. |
| `--check` | Lists the panels found and tests the virtual controller, then stops. |
| `--sketch` | Opens the page at Electron Sketch. |
| `--no-browser` | Doesn't open the setup page. |
| `--port 8800` | Uses another port if 8765 is taken. |
