# Panel signals

What the FEI hand panels send and accept over USB, as used by this program.

FEI has not published this. Each part says where it comes from:

| Mark | Meaning |
| --- | --- |
| **Confirmed** | Seen on real panels: one left TEM panel, one right TEM panel (with joystick) and one SEM panel. |
| **FEIghtstick** | Taken from the description by the [FEIghtstick](https://github.com/Disturbed-Electrons/FEIghtstick) project and not checked separately. |
| **Inferred** | Concluded from a few observations. Treat with care. |

Other panel versions or firmware may differ. Bytes are counted from 0, and bit 0
is the lowest bit.

## USB identity

| Panel | Vendor ID | Product ID | Source |
| --- | --- | --- | --- |
| TEM left | `0x0F3F` | `0x0100` | Confirmed |
| TEM right | `0x0F3F` | `0x0101` | Confirmed |
| SEM | `0x0F3F` | `0x0103` | Confirmed |

The panels are USB HID devices, so Windows needs no special driver for them. The
TEM panels use vendor usage page `0xFF00`, usage 1 (FEIghtstick).

## Input reports

Every report has 20 bytes (Confirmed). HID libraries that show the report ID put
one extra byte in front of them.

| Byte | Meaning | Source |
| --- | --- | --- |
| 0 | `00` for a control report. Anything else marks the answer to a command. | Confirmed |
| 1 | Report counter. Goes up by 1 and wraps from 255 to 0, so a gap means lost reports. | Confirmed |
| 2–19 | Controls, listed below. | |

While a control moved, reports arrived about every 15 ms. While nothing moved, no
reports arrived (Confirmed on the right TEM panel).

There are three kinds of values:

- **Buttons and pressure** give the present state. A lost report corrects itself
  with the next one.
- **Knobs and the trackball** give movement since the last report, as a signed
  byte: `01` is +1, `FF` is −1.
- **The joystick** also gives movement, not position. See below.

### TEM left panel

| Byte | Bit | Control |
| --- | --- | --- |
| 2 | 0 | Trackball − |
| 2 | 1 | Trackball + |
| 2 | 2 | L1 |
| 2 | 3 | L2 |
| 2 | 4 | L3 |
| 2 | 5 | Multifunction fine (−) |
| 2 | 6 | Multifunction coarse (+) |
| 2 | 7 | Exposure |
| 3 | 0 | Stigmator |
| 3 | 1 | Intensity coarse (+) |
| 3 | 2 | Intensity fine (−) |
| 4 | | β tilt up, pressure |
| 5 | | β tilt down, pressure |
| 6 | | α tilt right, pressure |
| 7 | | α tilt left, pressure |
| 12 | | Trackball sideways, right is positive |
| 13 | | Trackball up and down, down is positive |
| 14 | | Intensity knob |
| 17 | | Multifunction X knob |

### TEM right panel

| Byte | Bit | Control |
| --- | --- | --- |
| 2 | 0 | Joystick − |
| 2 | 1 | Joystick + |
| 2 | 2 | Dark field |
| 2 | 3 | Diffraction |
| 2 | 4 | Wobbler |
| 2 | 5 | Eucentric focus |
| 2 | 6 | R1 |
| 2 | 7 | R2 |
| 3 | 0 | R3 |
| 4 | | Z axis down, pressure |
| 5 | | Z axis up, pressure |
| 12 | | Joystick sideways, right is positive |
| 13 | | Joystick up and down, down is positive |
| 14 | | Focus, inner knob |
| 15 | | Focus step, outer ring. Its sign is reversed. |
| 16 | | Magnification knob |
| 17 | | Multifunction Y knob |

### SEM panel

This panel has knobs only.

| Byte | Control |
| --- | --- |
| 11 | Magnification. It clicks, and each click gives 4 counts. |
| 12 | Focus coarse |
| 13 | Focus fine |
| 14 | Shift Y |
| 15 | Shift X |
| 16 | Stigmator X |
| 17 | Stigmator Y |
| 18 | Brightness |
| 19 | Contrast |

The assignments in these three tables are Confirmed by operating each control.
FEIghtstick lists the same bytes for the TEM panels. It does not cover the SEM
panel. Turning right is positive for the knobs except where noted.

The pressure buttons give 0 when released and a higher number the harder they
are pressed. The program treats 15 as fully pressed (FEIghtstick).

### Joystick position

The joystick reports only **changes** of tilt. Its position is the sum of all
changes since it was last at rest (Confirmed: in a recording, the sum returned to
exactly 0 when the stick was released).

- Holding the stick still sends nothing. Silence does not mean "released".
- Full tilt is a sum of roughly 85 (Confirmed to one side, where a recording
  reached 84; FEIghtstick uses 90). Sticks can differ, so calibrate yours.
- A lost report shifts the sum. The program resets it to 0 only after 0.4 seconds
  without movement and only when it is already close to 0. The window widens
  after lost reports.
- The stick must be released when the program starts.

## Commands

Commands control the LEDs and the lights behind the labels. They apply to the two
TEM panels. None are known for the SEM panel, and the program sends it none.

> **Send only the commands below.** Trying out unknown output data has made
> panels disconnect from USB.

A command is a 20-byte output report. HID libraries expect one more byte `00`
(the report ID) in front. The answer comes back as an input report.

| Byte | Command | Answer |
| --- | --- | --- |
| 0 | Command number | The same number |
| 1 | `00` | Status, `00` means success |
| 2 | Channel, or value for command 06 | Depends on the command |
| 3 | Value for command 08, otherwise `00` | Depends on the command |
| 4–18 | `00` | Not used |
| 19 | Any number you choose | The same number, to match answer and command |

| Number | Does | Bytes sent | Bytes answered | Source |
| --- | --- | --- | --- | --- |
| `05` | Reads the label lights | | 2: `00` off, `01` on | An off answer is Confirmed |
| `06` | Sets the label lights | 2: `00` off, `01` on | | FEIghtstick |
| `07` | Reads one LED channel | 2: channel | 2: channel, 3: `00` off, `01` on | Confirmed |
| `08` | Sets one LED channel | 2: channel, 3: `00` off, `01` on | 2: channel | Confirmed that it works; answer from FEIghtstick |
| `09` | Reads all LED channels | | Differs, see below | |
| `02` | Reads panel information | | 2–18: information | FEIghtstick, not used here |

Send one command at a time and wait for its answer. This program waits up to
0.5 seconds.

Example from a left panel: is L2 green (channel 2) on? Yes.

    sent    07 00 02 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 05
    answer  07 00 02 01 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 05

### Command 09 differs between descriptions

FEIghtstick describes the answer as one byte for each channel in bytes 2–17. The
panels tested here answered with one **bit** for each channel instead:

| Panel | Byte 2 | Bits set | LEDs that were on |
| --- | --- | --- | --- |
| Left | `0C` | 2 and 3 | L2 and L1 green, Confirmed with command 07 |
| Right | `14` | 2 and 4 | R3 and R1 green, Inferred from the channel list |

Byte 3 probably holds channels 8–15 (Inferred). Because the two forms can be
mistaken for each other, this program doesn't use command 09. It reads each
channel with command 07.

### LED channels

| Panel | LED | Red | Green |
| --- | --- | --- | --- |
| Left | L1 | 11 | 3 |
| Left | L2 | 10 | 2 |
| Left | L3 | 9 | 1 |
| Left | Intensity fine | 8 | |
| Left | Intensity coarse | 0 | |
| Left | Exposure | 6 | |
| Left | Stigmator | 14 | |
| Right | R1 | 13 | 4 |
| Right | R2 | 12 | 3 |
| Right | R3 | 11 | 2 |
| Right | Wobbler | 5 | |
| Right | Dark field | 6 | |
| Right | Diffraction | 14 | |

The channel numbers come from FEIghtstick. LED control with them works on the
real panels, though not every channel was checked one by one. L1–L3 and R1–R3
have two LEDs each. Turn one color off before you turn the other on.

The panels also switch some green LEDs by themselves, without any program. What
triggers this is not known.

## Checking your own panel

1. Open **Live view** on the setup page. It shows the latest report from each
   panel in hexadecimal, and each control as you use it.
2. **Record reports** writes every report to a CSV file with the columns `time`,
   `panel` and `report`.
3. `logs\led_answers.txt` holds the LED commands and the panels' exact answers.

If a control on your panel behaves differently from these tables, a recording of
that one control is the most useful thing to share.
