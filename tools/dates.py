"""Dates as the Lab writes them for a person to read: 28.11.2026 (day.month.year, no leading zeros), 28.11. where
there is no room for the year, and 28.11.2026, 15:27 with a time (the owner's decision of 30.11.2026).

Only what a person reads goes through here. Stored data, file names, folder names and URLs keep the ISO form
2026-11-28, which sorts and parses; never write the dotted form into a file name.

    eu_date(d)               28.11.2026
    eu_date(d, year=False)   28.11.
    eu_date(d, year="auto")  28.11. in the current year, else 28.11.2026
    eu_when(t)               28.11.2026, 15:27   (year=False: 28.11., 15:27; "auto" as above)
    eu_text(s)               every ISO date (2026-11-28) in a string written in the dotted form

d may be a datetime.date or datetime, a time.struct_time, seconds since the epoch, or a string that starts with an ISO
date ("2026-11-28", "2026-11-28 15:27", "2026-11-28T15:27:00"). Anything else comes back as it was given (as text).
"""
import datetime as _dt
import re
import time

ISO = re.compile(r"(?<![\w/.\\-])(\d{4})-(\d\d)-(\d\d)(?![\w/\\-]|\.\w)")   # not inside a path, file name or URL


def _as_datetime(d):
    if d is None or d == "":
        return None
    if isinstance(d, _dt.datetime):
        return d
    if isinstance(d, _dt.date):
        return _dt.datetime(d.year, d.month, d.day)
    if isinstance(d, time.struct_time):
        return _dt.datetime(*d[:6])
    if isinstance(d, (int, float)):
        return _dt.datetime.fromtimestamp(d)
    if isinstance(d, str):
        m = re.match(r"\s*(\d{4})-(\d\d)-(\d\d)(?:[ T](\d\d):(\d\d)(?::(\d\d))?)?", d)
        if m:
            try:
                return _dt.datetime(*(int(x) for x in m.groups() if x is not None))
            except ValueError:
                return None
    return None


def _with_year(x, year):
    return x.year != _dt.date.today().year if year == "auto" else bool(year)


def eu_date(d, year=True):
    """28.11.2026, or 28.11. with year=False ("auto": the year only when it is not this year)."""
    x = _as_datetime(d)
    if x is None:
        return "" if d in (None, "") else str(d)
    return f"{x.day}.{x.month}.{x.year}" if _with_year(x, year) else f"{x.day}.{x.month}."


def eu_when(t, year=True):
    """28.11.2026, 15:27 (24-hour clock, local time)."""
    x = _as_datetime(t)
    if x is None:
        return "" if t in (None, "") else str(t)
    return f"{eu_date(x, year)}, {x.hour:02d}:{x.minute:02d}"


def eu_text(s):
    """The same text with every ISO date in it (2026-11-28) written as 28.11.2026. For short strings that were stored
    with an ISO date inside them, such as "2026-11-26 by the steward"; not for paths or URLs."""
    if not s:
        return s or ""

    def one(m):
        try:
            return eu_date(_dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
        except ValueError:
            return m.group(0)
    return ISO.sub(one, str(s))


def today(year=True):
    return eu_date(_dt.date.today(), year)
