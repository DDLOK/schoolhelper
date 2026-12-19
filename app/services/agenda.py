"""Pure functions that turn cached assignments into what the dashboard shows (no Qt, fully unit-tested)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.constants import STATUS_DONE
from app.models import Assignment, Urgency, urgency, utcnow


@dataclass
class Group:
    key: str            # overdue | day | later | none | done
    title: str
    items: list[Assignment]


def _local(dt: datetime) -> datetime:
    return dt.astimezone()


def day_title(due: datetime, now: datetime) -> str:
    d, today = _local(due).date(), _local(now).date()
    if d == today:
        return "Today"
    if d == today + timedelta(days=1):
        return "Tomorrow"
    return _local(due).strftime("%a %d %b").replace(" 0", " ")


def group_assignments(items: list[Assignment], now: Optional[datetime] = None, show_done: bool = False) -> list[Group]:
    """Overdue first, then one group per day for the coming week, then Later, No due date and (optionally) Done."""
    now = now or utcnow()
    overdue: list[Assignment] = []
    days: dict[str, list[Assignment]] = {}
    day_order: list[str] = []
    later: list[Assignment] = []
    nodate: list[Assignment] = []
    done: list[Assignment] = []
    by_due = sorted(items, key=lambda a: (a.due_at is None, a.due_at or datetime.max.replace(tzinfo=timezone.utc), a.title.lower()))
    for a in by_due:
        u = urgency(a.due_at, a.status, now)
        if u is Urgency.DONE:
            done.append(a)
        elif u is Urgency.OVERDUE:
            overdue.append(a)
        elif u is Urgency.NO_DATE:
            nodate.append(a)
        elif u is Urgency.LATER:
            later.append(a)
        else:
            title = day_title(a.due_at, now)
            if title not in days:
                days[title] = []
                day_order.append(title)
            days[title].append(a)
    groups: list[Group] = []
    if overdue:
        groups.append(Group("overdue", "Overdue", overdue))
    groups += [Group("day", t, days[t]) for t in day_order]
    if later:
        groups.append(Group("later", "Later", later))
    if nodate:
        groups.append(Group("none", "No due date", nodate))
    if show_done and done:
        groups.append(Group("done", "Done", list(reversed(done))))
    return groups


def summary_text(items: list[Assignment], now: Optional[datetime] = None) -> str:
    """The one-line headline: what needs attention right now."""
    now = now or utcnow()
    if not items:
        return "No homework yet"
    counts = {u: 0 for u in Urgency}
    for a in items:
        counts[urgency(a.due_at, a.status, now)] += 1
    soon, late, week = counts[Urgency.DUE_24H], counts[Urgency.OVERDUE], counts[Urgency.DUE_WEEK]
    parts = []
    if soon:
        parts.append(f"{soon} due in the next 24 hours")
    if late:
        parts.append(f"{late} overdue")
    if parts:
        return ", ".join(parts)
    if week:
        return f"Nothing due today. {week} due this week"
    open_count = sum(1 for a in items if a.status != STATUS_DONE)
    return "All caught up" if open_count == 0 else f"Nothing due soon. {open_count} open"


def relative_due(a: Assignment, now: Optional[datetime] = None) -> str:
    """Short human text next to a row: '3 h left', 'in 2 days', '1 day overdue'."""
    now = now or utcnow()
    if a.status == STATUS_DONE:
        return "Done"
    if a.due_at is None:
        return ""
    delta = a.due_at - now
    secs = abs(delta.total_seconds())
    if secs < 3600:
        amount = f"{max(1, int(secs // 60))} min"
    elif secs < 48 * 3600:
        amount = f"{int(secs // 3600)} h"
    else:
        days = int(secs // 86400)
        amount = f"{days} day{'s' if days != 1 else ''}"
    return f"{amount} overdue" if delta.total_seconds() < 0 else f"{amount} left"


def due_clock(a: Assignment) -> str:
    """Local time of day for the big numeral in a row ('—' when there is no due date)."""
    return "—" if a.due_at is None else _local(a.due_at).strftime("%H:%M")
