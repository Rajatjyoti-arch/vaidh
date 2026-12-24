"""Dates and lengths of time as legal papers write them. No model is involved."""

from __future__ import annotations

import re
from datetime import date, timedelta


def mentions_date(text: str, value: str) -> bool:
    """Whether the text states this ISO date, day, month and year, in a usual form."""
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return False
    name = f"(?:{day:%B}|{day:%b})"
    patterns = [
        value,
        rf"\b0?{day.day}(?:st|nd|rd|th)?\s+(?:of\s+)?{name},?\s+{day.year}",
        rf"\b{name}\s+0?{day.day}(?:st|nd|rd|th)?,?\s+{day.year}",
        rf"\b0?{day.day}[/.-]0?{day.month}[/.-]{day.year}",
    ]
    return any(re.search(p, text, re.I) for p in patterns)


_MONTH = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|"
    r"nov(?:ember)?|dec(?:ember)?"
)
_DATES = re.compile(
    rf"\b(?P<iso>\d{{4}}-\d{{2}}-\d{{2}})\b"
    rf"|\b(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<m1>{_MONTH})\b\.?(?:,?\s+(?P<y1>\d{{4}})\b(?!-))?"
    rf"|\b(?P<m2>{_MONTH})\.?\s+(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(?P<y2>\d{{4}})\b(?!-))?",
    re.I,
)


def dates_in(text: str, year: int) -> list[tuple[str, int]]:
    """Every date the text states as an ISO date with its position. `year` completes a date written without one."""
    found = []
    for m in _DATES.finditer(text):
        try:
            when = (
                date.fromisoformat(m["iso"])
                if m["iso"]
                else date(
                    int(m["y1"] or m["y2"] or year),
                    "janfebmaraprmayjunjulaugsepoctnovdec".index((m["m1"] or m["m2"]).lower()[:3]) // 3 + 1,
                    int(m["d1"] or m["d2"]),
                )
            )
        except ValueError:  # for example 31 June
            continue
        found.append((when.isoformat(), m.start()))
    return found


_ONES = (
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
)
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_SPOKEN = {**{w: i + 1 for i, w in enumerate(_ONES)}, **{w: 10 * (i + 2) for i, w in enumerate(_TENS)}}
_PERIOD = re.compile(
    rf"\b(\d{{1,3}}|(?:{'|'.join(_TENS)})(?:[- ](?:{'|'.join(_ONES[:9])}))?|{'|'.join(_ONES)}|an?)\b(?:\s*\(\d{{1,3}}\))?\s*[- ]?(?:clear |calendar )?(day|week|fortnight|month)s?\b",
    re.I,
)


def periods_in(text: str) -> list[tuple[int, str]]:
    """Every length of time in a text, as a number and a unit: "30 days", "twenty-one days", "a fortnight", "two months"."""
    found = []
    for number, unit in _PERIOD.findall(text):
        parts, unit = re.split(r"[- ]", number.lower()), unit.lower()
        size = int(number) if number.isdigit() else 1 if parts[0] in ("a", "an") else sum(_SPOKEN[p] for p in parts)
        found.append((size * 2, "week") if unit == "fortnight" else (size, unit))
    return found


def period_end(start: date, size: int, unit: str) -> date | None:
    """The day a period ends, or begins when its size is negative. None when that lies outside the calendar.

    A month ends on the same day of another month, or on its last day when that is shorter.
    """
    if unit != "month":
        try:
            return start + timedelta(days=size * (7 if unit == "week" else 1))
        except OverflowError:
            return None
    year, month = start.year + (start.month - 1 + size) // 12, (start.month - 1 + size) % 12 + 1
    return next((date(year, month, day) for day in range(start.day, min(start.day, 28) - 1, -1) if _exists(year, month, day)), None)


def _exists(year: int, month: int, day: int) -> bool:
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True


_NO_YEAR = 1804  # stands for "no year given": before any paper of a matter, and a leap year, so that 29 February exists


def unexplained(statement: str, shown: str) -> list[str]:
    """The dates of a statement, in its own words, that `shown` does not state and does not lead to with a stated date and period."""
    stated = {day for day, _ in dates_in(shown, _NO_YEAR)}
    spans = {(sign * size, unit) for size, unit in periods_in(shown) for sign in (1, -1)}
    if re.search(r"\bday (?:before|after)\b|\b(?:previous|preceding|next|following) day\b", shown, re.I):
        spans |= {(1, "day"), (-1, "day")}
    stated |= {str(end) for day in stated for size, unit in spans if (end := period_end(date.fromisoformat(day), size, unit))}

    def same(a: str, b: str) -> bool:  # "5 June" agrees with 5 June of any year
        return a == b or (str(_NO_YEAR) in (a[:4], b[:4]) and a[4:] == b[4:])

    return [_DATES.match(statement, at)[0] for day, at in dates_in(statement, _NO_YEAR) if not any(same(day, s) for s in stated)]
