"""Minimal 5-field cron parser/matcher for ghtea.

Supports ``*``, single values, comma lists, ranges (``a-b``), and steps
(``*/15``, ``1-30/2``). Day matching follows classic cron semantics: when
both day-of-month and day-of-week are restricted, a day matches when either
field matches.
"""

from __future__ import annotations

from datetime import datetime, timedelta

FIELD_BOUNDS = [(0, 59), (0, 59), (1, 31), (1, 12), (0, 7)]
FIELD_NAMES = ("minute", "hour", "day-of-month", "month", "day-of-week")


def _parse_field(text, lo, hi, name):
    values = set()
    if not text:
        raise ValueError(f"empty {name} field")
    for part in text.split(","):
        part = part.strip()
        if not part:
            raise ValueError(f"empty list item in {name} field: {text!r}")
        if "/" in part:
            base, _, step_text = part.partition("/")
            try:
                step = int(step_text)
            except ValueError:
                raise ValueError(f"invalid step in {name} field: {part!r}") from None
            if step <= 0:
                raise ValueError(f"step must be positive in {name} field: {part!r}")
        else:
            base, step = part, 1
        if base == "*":
            start, end = lo, hi
        elif "-" in base:
            a_text, _, b_text = base.partition("-")
            try:
                start, end = int(a_text), int(b_text)
            except ValueError:
                raise ValueError(f"invalid range in {name} field: {part!r}") from None
        else:
            try:
                start = int(base)
            except ValueError:
                raise ValueError(f"invalid value in {name} field: {part!r}") from None
            # "5/2" means 5-max/2 (Vixie cron); plain "5" is just 5.
            end = hi if "/" in part else start
        if start < lo or end > hi or start > end:
            raise ValueError(
                f"{name} value out of range ({lo}-{hi}): {part!r}"
            )
        values.update(range(start, end + 1, step))
    return values


class CronExpression:
    def __init__(self, expr):
        if not isinstance(expr, str):
            raise ValueError("cron expression must be a string")
        fields = expr.split()
        if len(fields) != 5:
            raise ValueError(
                f"cron expression must have 5 fields, got {len(fields)}: {expr!r}"
            )
        self.expr = " ".join(fields)
        parsed = [
            _parse_field(text, lo, hi, name)
            for text, (lo, hi), name in zip(fields, FIELD_BOUNDS, FIELD_NAMES)
        ]
        self.minutes, self.hours, self.dom, self.months = parsed[:4]
        dow = parsed[4]
        self.dow = {0 if v == 7 else v for v in dow}  # both 0 and 7 mean Sunday
        self.dom_restricted = fields[2] != "*"
        self.dow_restricted = fields[4] != "*"

    def _day_matches(self, dt):
        dom_hit = dt.day in self.dom
        cron_dow = (dt.weekday() + 1) % 7  # Mon=1 .. Sat=6, Sun=0
        dow_hit = cron_dow in self.dow
        if self.dom_restricted and self.dow_restricted:
            return dom_hit or dow_hit
        return dom_hit and dow_hit

    def matches(self, dt):
        return (
            dt.minute in self.minutes
            and dt.hour in self.hours
            and dt.month in self.months
            and self._day_matches(dt)
        )

    def next_run(self, after):
        """First datetime strictly after ``after`` matching this expression."""
        start = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
        hours = sorted(self.hours)
        minutes = sorted(self.minutes)
        day = start.date()
        for _ in range(366 * 5 + 2):
            probe = datetime(day.year, day.month, day.day, tzinfo=after.tzinfo)
            if probe.month in self.months and self._day_matches(probe):
                for hour in hours:
                    for minute in minutes:
                        candidate = probe.replace(hour=hour, minute=minute)
                        if candidate >= start:
                            return candidate
            day += timedelta(days=1)
        raise ValueError(f"no occurrence within 5 years for cron expression: {self.expr!r}")


def parse(expr):
    return CronExpression(expr)


def next_run(expr, after):
    return parse(expr).next_run(after)
