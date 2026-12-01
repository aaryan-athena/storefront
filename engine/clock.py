"""Intake dates and the built-in clock.

Status is worked out every time the matcher runs, by comparing a program's saved intake dates with
the current date and time in Ontario. A program with no saved dates keeps the status in its entry.

Dates are stored per program as:
    {"windows": [{"opens": "2026-11-03", "closes": "2027-01-21T16:00"}, ...],
     "deadlines": ["01-31", "04-30"]}
  windows:   ISO date or date-time; None/empty = not stated. A date without a time opens at 00:00
             and closes at 23:59:59 that day (Ontario time).
  deadlines: yearly round deadlines ("MM-DD") for programs that take applications in rounds;
             these only add the next deadline to the status text.
(Firestore cannot store arrays of arrays, so windows are objects, not [opens, closes] pairs.)
"""

import datetime

from .data import STATUS_TEXT

try:
    from zoneinfo import ZoneInfo
    ONTARIO_TZ = ZoneInfo("America/Toronto")
except Exception as _e:  # pragma: no cover - environment problem, not logic
    raise RuntimeError("Ontario time-zone data is unavailable. Run: pip install tzdata") from _e

_NOW_OVERRIDE = None  # tests set this to a fixed datetime


def now_ontario():
    if _NOW_OVERRIDE is not None:
        return _NOW_OVERRIDE
    return datetime.datetime.now(ONTARIO_TZ)


def _moment(text, closing):
    """Parse a saved date or date-time; returns (datetime in Ontario time, whether a time was given)."""
    if not text:
        return None, False
    has_time = "T" in text
    if has_time:
        d = datetime.datetime.fromisoformat(text)
    else:
        day = datetime.date.fromisoformat(text)
        d = datetime.datetime.combine(day, datetime.time(23, 59, 59) if closing else datetime.time(0, 0))
    return d.replace(tzinfo=ONTARIO_TZ), has_time


_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
           "October", "November", "December"]


def fmt_day(d):
    return f"{_MONTHS[d.month - 1]} {d.day}, {d.year}"


def fmt_moment(d, with_time=True):
    if not with_time:
        return fmt_day(d)
    h = d.hour % 12 or 12
    ampm = "a.m." if d.hour < 12 else "p.m."
    return f"{fmt_day(d)} at {h}:{d.minute:02d} {ampm}"


def windows_from_pairs(pairs):
    """Convert the notebook's [[opens, closes], ...] form into the stored object form."""
    return [{"opens": o, "closes": c} for o, c in pairs]


def live_status(g, dates, now):
    """Return (status, status_text) for program `g` with saved `dates` at moment `now`."""
    if not dates or not (dates.get("windows") or dates.get("deadlines")):
        return g["status"], STATUS_TEXT[g["status"]]
    wins = []
    for w in dates.get("windows") or []:
        (od, _), (cd, ct) = _moment(w.get("opens"), False), _moment(w.get("closes"), True)
        wins.append((od, cd, ct))
    if wins:
        for od, cd, ct in wins:
            if (od is None or od <= now) and (cd is None or now <= cd):
                return "open", "Accepting applications" + (f" until {fmt_moment(cd, ct)}" if cd else "")
        upcoming = [od for od, cd, ct in wins if od is not None and od > now]
        if upcoming:
            return "closed", f"Closed at present; the next intake opens {fmt_day(min(upcoming))}"
        closes = [cd for od, cd, ct in wins if cd is not None]
        if closes:
            return "closed", f"Closed on {fmt_day(max(closes))}; the next intake has not been announced"
    status, text = g["status"], STATUS_TEXT[g["status"]]
    dls = []
    for md in dates.get("deadlines") or []:
        m, d = int(md[:2]), int(md[3:])
        for y in (now.year, now.year + 1):
            try:
                day = datetime.date(y, m, d)
            except ValueError:  # Feb 29 in a non-leap year
                continue
            if day >= now.date():
                dls.append(day)
    if dls:
        text += f"; the next round deadline is {fmt_day(min(dls))}"
    return status, text


def next_intake_summary(dates, now):
    """A short label for the admin list: the current or next window, or the next deadline."""
    if not dates:
        return ""
    best = None
    for w in dates.get("windows") or []:
        od, _ = _moment(w.get("opens"), False)
        cd, ct = _moment(w.get("closes"), True)
        if cd is not None and cd < now:
            continue
        if od is None or od <= now:
            return "Open" + (f" until {fmt_day(cd)}" if cd else "")
        if best is None or od < best:
            best = od
    if best:
        return f"Opens {fmt_day(best)}"
    if dates.get("deadlines"):
        return "Rounds: " + ", ".join(dates["deadlines"])
    if dates.get("windows"):
        return "Past windows only"
    return ""
