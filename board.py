#!/usr/bin/env python3
"""Commute board, step 1: live departures for a few stops on a 16x2 LCD, flip pages with buttons.

    python3 board.py                     # real LCD + buttons + live MVG data
    python3 board.py --fake-lcd          # draw the LCD in the terminal (no wiring needed)
    python3 board.py --preview           # print every page once and exit
    python3 board.py --demo ...          # fake departures (no network needed)
    python3 board.py find "Marienplatz"  # look up a station's ID
"""
from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
import tomllib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import mvg
from lcd import FakeLCD, GPIOLCD

TZ = ZoneInfo("Europe/Berlin")
ROOT = Path(__file__).resolve().parent
log = logging.getLogger("board")

# Pins use BCM (GPIO) numbers, which is what's printed on most GPIO breakout boards.
PINS = {"rs": 25, "e": 24, "d4": 23, "d5": 17, "d6": 18, "d7": 22}
BUTTON_NEXT, BUTTON_PREV = 5, 6


def as_list(value) -> list[str]:
    if not value:
        return []
    return [value] if isinstance(value, str) else list(value)


class Feed:
    """Fetches all stops in the background every `refresh` seconds."""

    def __init__(self, stops: list[dict], refresh: int, demo: bool):
        self.stops, self.refresh, self.demo = stops, refresh, demo
        self.data: list[dict] = [{"deps": [], "error": None, "ok_at": 0.0} for _ in stops]
        self.lock = threading.Lock()

    def fetch_all(self) -> None:
        for i, stop in enumerate(self.stops):
            lines, dirs = as_list(stop.get("lines")), as_list(stop.get("direction"))
            try:
                if self.demo:
                    deps = mvg.demo_departures(lines, dirs, i)
                else:
                    types = as_list(stop.get("types")) or mvg.guess_types(lines)
                    deps = mvg.departures(stop["station"], types, lines, dirs)
                with self.lock:
                    self.data[i] = {"deps": deps, "error": None, "ok_at": time.time()}
            except Exception as exc:          # keep the old data, flag the problem
                log.warning("%s: %s", stop.get("name"), exc)
                with self.lock:
                    self.data[i] = {**self.data[i], "error": str(exc)}

    def run_forever(self) -> None:
        while True:
            self.fetch_all()
            time.sleep(self.refresh)

    def get(self, i: int) -> dict:
        with self.lock:
            return dict(self.data[i])


def minutes(dep: dict, now_ms: int) -> int:
    return max(0, int((dep["time"] - now_ms) // 60000))


def local(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, TZ)


def with_clock(text: str, now_ms: int, style: str, stale: bool = False) -> str:
    """Top line: text, a "!" if the data may be old, then the time.

    countdown: "U3→Moosach 15:30"  (colon blinks, so you can see the board is alive)
    clock:     "U3→Moosach   15h"  (just the hour; the departure minutes are on line 2)
    """
    t = local(now_ms)
    mark = "!" if stale else " "
    if style == "clock":
        return text[:12].ljust(12) + mark + t.strftime("%Hh")
    return text[:10].ljust(10) + mark + t.strftime("%H:%M" if t.second % 2 == 0 else "%H %M")


def departure_text(d: dict, now_ms: int, style: str) -> str:
    if d["cancelled"]:
        return "X"
    if style == "clock":
        t, now = local(d["time"]), local(now_ms)
        # same hour as shown on top: just the minute; next hour: full time
        text = f"{t.minute:02d}" if (t.date(), t.hour) == (now.date(), now.hour) else t.strftime("%H:%M")
    else:
        m = minutes(d, now_ms)
        text = "now" if m == 0 else f"{m}'"
    if d["delay"]:
        text += f"{d['delay']:+d}"           # +2 late, -1 early
    return text


def page_lines(stop: dict, entry: dict, now_ms: int, style: str = "countdown") -> tuple[str, str]:
    """Line 1: line → destination + time. Line 2: next departures."""
    deps = [d for d in entry["deps"] if d["time"] > now_ms - 30000]
    stale = entry["error"] is not None or (time.time() - entry["ok_at"] > 300)
    if not deps:
        title = with_clock(stop.get("name", ""), now_ms, style)
        if entry["ok_at"] == 0 and entry["error"]:
            return title, "no connection"
        return title, "loading..." if entry["ok_at"] == 0 else "no departures"

    first = deps[0]
    line1 = with_clock(f"{first['label']}→{first['destination']}", now_ms, style, stale)

    parts = []
    for d in deps:
        part = departure_text(d, now_ms, style)
        if len("|".join(parts + [part])) > 16:
            break
        parts.append(part)
    return line1, "|".join(parts)


def splash_lines(i: int, stops: list[dict], now_ms: int, style: str = "countdown") -> tuple[str, str]:
    """Shown for a moment after a button press: which stop this page is."""
    stop = stops[i]
    return with_clock(f"{i + 1}/{len(stops)} {stop.get('name', '')}", now_ms, style), stop["station"]


class App:
    SPLASH_SECONDS = 1.5

    def __init__(self, cfg: dict, lcd, demo: bool):
        self.stops = cfg["stop"]
        settings = cfg.get("settings", {})
        self.lcd = lcd
        self.feed = Feed(self.stops, int(settings.get("refresh_seconds", 60)), demo)
        self.style = settings.get("time_style", "countdown")
        self.page = 0
        self.splash_until = 0.0
        self.wake = threading.Event()

    def turn(self, step: int) -> None:
        self.page = (self.page + step) % len(self.stops)
        self.splash_until = time.time() + self.SPLASH_SECONDS
        self.wake.set()

    def draw(self) -> None:
        now_ms = int(time.time() * 1000)
        if time.time() < self.splash_until:
            self.lcd.show(*splash_lines(self.page, self.stops, now_ms, self.style))
        else:
            self.lcd.show(*page_lines(self.stops[self.page], self.feed.get(self.page), now_ms, self.style))

    def run(self, use_buttons: bool) -> None:
        if use_buttons:
            from gpiozero import Button
            self._buttons = [Button(BUTTON_NEXT, bounce_time=0.05), Button(BUTTON_PREV, bounce_time=0.05)]
            self._buttons[0].when_pressed = lambda: self.turn(+1)
            self._buttons[1].when_pressed = lambda: self.turn(-1)
        else:
            threading.Thread(target=self._keyboard, daemon=True).start()

        self.lcd.show("Commute board", "starting...")
        threading.Thread(target=self.feed.run_forever, daemon=True).start()
        self.turn(0)
        while True:
            self.draw()
            self.wake.wait(timeout=1)
            self.wake.clear()

    def _keyboard(self) -> None:
        """Without real buttons: type n (next) or p (previous) and press Enter."""
        print("Keys: n = next stop, p = previous stop (then Enter). Ctrl+C to quit.")
        for line in sys.stdin:
            if line.strip().lower().startswith("n"):
                self.turn(+1)
            elif line.strip().lower().startswith("p"):
                self.turn(-1)


def preview(cfg: dict, demo: bool, style: str | None = None) -> None:
    stops = cfg["stop"]
    style = style or cfg.get("settings", {}).get("time_style", "countdown")
    feed = Feed(stops, 60, demo)
    feed.fetch_all()
    lcd = FakeLCD(quiet=True)
    now_ms = int(time.time() * 1000)
    for i, stop in enumerate(stops):
        print(f"\nPage {i + 1}: {stop.get('name')}")
        lcd.show(*splash_lines(i, stops, now_ms, style))
        print("  after a button press (1.5 s):\n" + indent(lcd.render()))
        lcd.show(*page_lines(stop, feed.get(i), now_ms, style))
        print("  then:\n" + indent(lcd.render()))


def indent(text: str) -> str:
    return "\n".join("    " + line for line in text.splitlines())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", choices=["run", "find"], default="run")
    ap.add_argument("query", nargs="?")
    ap.add_argument("--config", default=str(ROOT / "config.toml"))
    ap.add_argument("--fake-lcd", action="store_true", help="draw the display in the terminal")
    ap.add_argument("--preview", action="store_true", help="print all pages once and exit")
    ap.add_argument("--demo", action="store_true", help="use fake departures")
    ap.add_argument("--style", choices=["clock", "countdown"], help="override time_style from the config")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    if args.command == "find":
        for s in mvg.find_stations(args.query or ""):
            print(f"{s['globalId']:<20} {s.get('name')}, {s.get('place', '')}  {s.get('transportTypes', [])}")
        return

    cfg_path = Path(args.config)
    if not cfg_path.exists():
        cfg_path = ROOT / "config.example.toml"
        log.info("no config.toml yet, using config.example.toml")
    cfg = tomllib.loads(cfg_path.read_text(encoding="utf-8"))

    if args.preview:
        return preview(cfg, args.demo, args.style)

    if args.style:
        cfg.setdefault("settings", {})["time_style"] = args.style
    lcd = FakeLCD() if args.fake_lcd else GPIOLCD(**PINS)
    app = App(cfg, lcd, args.demo)
    try:
        app.run(use_buttons=not args.fake_lcd)
    except KeyboardInterrupt:
        lcd.close()


if __name__ == "__main__":
    main()
