# commute-display-dashboard

A home display for live Munich public transport (MVG) departures, delays and changes.

**Step 1 (proof of concept):** live MVG departures for a few stops on a 16x2 LCD (JHD 162A) connected to a Raspberry Pi 3 B.
Two buttons flip between stops.

## Wiring

**Power off the Pi while wiring.** The pins below are given both as GPIO names (printed on most
GPIO breakout boards) and as physical pin numbers on the Pi's header (pin 1 is next to the SD card corner,
odd pins on the inner row).

### LCD

| LCD pin | Name | Connect to | GPIO name | Physical pin |
|---|---|---|---|---|
| 1 | VSS | ground | GND | 6 |
| 2 | VDD | 5 V | 5V | 2 |
| 3 | V0 (contrast) | **~1 kΩ resistor → ground** | GND | 25 |
| 4 | RS | | GPIO 25 | 22 |
| 5 | RW | ground (**important**: keeps 5 V off the Pi's pins) | GND | 14 |
| 6 | E | | GPIO 24 | 18 |
| 7–10 | D0–D3 | nothing | — | — |
| 11 | D4 | | GPIO 23 | 16 |
| 12 | D5 | | GPIO 17 | 11 |
| 13 | D6 | | GPIO 18 | 12 |
| 14 | D7 | | GPIO 22 | 15 |
| 15 | A (backlight +) | **220 Ω resistor → 5 V** | 5V | 4 |
| 16 | K (backlight −) | ground | GND | 20 |

**Contrast without a potentiometer:** with power on, you should see a row of faint boxes on the top line.
- Nothing visible → use a smaller resistor (470 Ω, or connect pin 3 straight to GND).
- Solid black boxes → use a bigger one (2.2 kΩ).

**Resistor colour codes:** 220 Ω = red-red-brown, 470 Ω = yellow-violet-brown, 1 kΩ = brown-black-red,
2.2 kΩ = red-red-red. The last band is gold (tolerance).

### Buttons

No resistors needed: the Pi has built-in pull-up resistors. Each button connects its GPIO pin to ground.
On a 4-leg button, use two **diagonally opposite** legs.

| Button | GPIO | Physical pin | Ground pin |
|---|---|---|---|
| Next stop | GPIO 5 | 29 | 30 |
| Previous stop | GPIO 6 | 31 | 34 |

### Header map

```
                  3V3 (1)  (2)  5V      ← LCD 2 (VDD)
                      (3)  (4)  5V      ← 220 Ω → LCD 15 (backlight +)
                      (5)  (6)  GND     ← LCD 1 (VSS)
                      (7)  (8)
                  GND (9)  (10)
LCD 12 (D5) →  GPIO17 (11) (12) GPIO18  ← LCD 13 (D6)
                      (13) (14) GND     ← LCD 5 (RW)
LCD 14 (D7) →  GPIO22 (15) (16) GPIO23  ← LCD 11 (D4)
                  3V3 (17) (18) GPIO24  ← LCD 6 (E)
                      (19) (20) GND     ← LCD 16 (backlight −)
                      (21) (22) GPIO25  ← LCD 4 (RS)
                      (23) (24)
          1 kΩ → GND (25) (26)          ← LCD 3 (V0) through the resistor
                      (27) (28)
Button next →   GPIO5 (29) (30) GND     ← Button next (other leg)
Button prev →   GPIO6 (31) (32)
                      (33) (34) GND     ← Button prev (other leg)
```

## Install on the Pi

```bash
sudo apt update
sudo apt install -y python3-gpiozero python3-lgpio
# copy this folder to the Pi, e.g. from your laptop:
#   scp -r commute-board <user>@commute.local:~/
cd ~/commute-board
cp config.example.toml config.toml     # then edit your stops: nano config.toml
```

## Run

```bash
python3 board.py find "Marienplatz"   # find a stop's exact ID
python3 board.py --preview            # print all pages in the terminal (no wiring needed)
python3 board.py --fake-lcd           # live, in the terminal; n / p + Enter = buttons
python3 board.py                      # the real thing: LCD + buttons
```

## What the display shows

Default (`time_style = "countdown"` in config.toml): the time on top, minutes until departure below.

```
┌────────────────┐
│19→Pasing  15:38│     the colon blinks, so you can see the board is running
│3'+2|11'|22'+1  │     in 3 min (2 min late), in 11 min, in 22 min (1 min late)
└────────────────┘
```

Or `time_style = "clock"`: the hour on top, departure minutes below.

```
┌────────────────┐     line → destination, current hour ("!" before it = data may be old)
│19→Pasing Bf 15h│
│42+2 50 16:01+1 │     departs at :42 (2 min late), :50, then 16:01 (1 min late); X = cancelled
└────────────────┘
```

After a button press it shows `2/4 <name>` and the station for 1.5 seconds, then the departures.
Data refreshes once a minute.
