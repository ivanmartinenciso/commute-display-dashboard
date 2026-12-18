"""16x2 character LCD (HD44780 / JHD 162A) in 4-bit mode, plus a fake one for previews."""
from __future__ import annotations

import time

COLS, ROWS = 16, 2
ROW_ADDR = [0x00, 0x40]

# The JHD 162A uses the HD44780 "A00" character ROM. ASCII works as-is; these extras
# map to the ROM's own glyphs. Capital umlauts don't exist in the ROM, so we use the small ones.
CHARMAP = {"ä": 0xE1, "ö": 0xEF, "ü": 0xF5, "Ä": 0xE1, "Ö": 0xEF, "Ü": 0xF5,
           "ß": 0xE2, "°": 0xDF, "→": 0x7E, "←": 0x7F}
GLYPHS = {0xE1: "ä", 0xEF: "ö", 0xF5: "ü", 0xE2: "ß", 0xDF: "°", 0x7E: "→", 0x7F: "←"}


def encode(text: str) -> bytes:
    """Fit text to one row and convert it to the LCD's character codes."""
    out = []
    for ch in text[:COLS].ljust(COLS):
        if ch in CHARMAP:
            out.append(CHARMAP[ch])
        elif 32 <= ord(ch) < 126 and ch != "\\":   # 0x5C is ¥ on this ROM
            out.append(ord(ch))
        else:
            out.append(ord("?"))
    return bytes(out)


class LCD:
    """Only redraws rows that changed, so there's no flicker."""

    def __init__(self):
        self._shown = [b""] * ROWS

    def show(self, line1: str, line2: str = "") -> None:
        rows = [encode(line1), encode(line2)]
        if rows == self._shown:
            return
        for r, data in enumerate(rows):
            if data != self._shown[r]:
                self._write_row(r, data)
        self._shown = rows
        self._after_show()

    def _write_row(self, row: int, data: bytes) -> None:
        raise NotImplementedError

    def _after_show(self) -> None:
        pass

    def close(self) -> None:
        pass


class GPIOLCD(LCD):
    """Real display, wired straight to the Pi's pins (R/W tied to GND)."""

    def __init__(self, rs: int, e: int, d4: int, d5: int, d6: int, d7: int):
        super().__init__()
        from gpiozero import DigitalOutputDevice  # only needed on the Pi
        self.rs = DigitalOutputDevice(rs)
        self.e = DigitalOutputDevice(e)
        self.data = [DigitalOutputDevice(p) for p in (d4, d5, d6, d7)]
        self._init_display()

    def _pulse(self) -> None:
        self.e.on()
        time.sleep(0.000001)
        self.e.off()
        time.sleep(0.0001)       # most commands need ~40 µs

    def _write4(self, nibble: int) -> None:
        for bit, pin in enumerate(self.data):
            pin.value = (nibble >> bit) & 1
        self._pulse()

    def _send(self, byte: int, is_char: bool) -> None:
        self.rs.value = is_char
        self._write4(byte >> 4)
        self._write4(byte & 0x0F)

    def _init_display(self) -> None:
        time.sleep(0.05)                       # wait for the LCD to power up
        self.rs.off()
        for wait in (0.005, 0.0002, 0.0002):   # standard "wake up" sequence
            self._write4(0x3)
            time.sleep(wait)
        self._write4(0x2)                      # switch to 4-bit mode
        for cmd in (0x28, 0x0C, 0x06):         # 2 lines 5x8 font, display on/cursor off, left-to-right
            self._send(cmd, False)
        self._send(0x01, False)                # clear
        time.sleep(0.002)

    def _write_row(self, row: int, data: bytes) -> None:
        self._send(0x80 | ROW_ADDR[row], False)
        for b in data:
            self._send(b, True)

    def close(self) -> None:
        self._send(0x01, False)
        time.sleep(0.002)


class FakeLCD(LCD):
    """Draws the display in the terminal, using exactly what the real one would show."""

    def __init__(self, quiet: bool = False):
        super().__init__()
        self.quiet = quiet

    def _write_row(self, row: int, data: bytes) -> None:
        pass

    def render(self) -> str:
        text = ["".join(GLYPHS.get(b, chr(b)) for b in row) for row in self._shown]
        return "┌" + "─" * COLS + "┐\n" + "".join(f"│{t}│\n" for t in text) + "└" + "─" * COLS + "┘"

    def _after_show(self) -> None:
        if not self.quiet:
            print(self.render(), flush=True)
