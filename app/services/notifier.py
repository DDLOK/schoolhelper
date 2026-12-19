"""Decides which assignments deserve a "due within 24 hours" tray notification (each only once per due date)."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from app.db import Database
from app.models import Assignment, Urgency, to_iso, urgency, utcnow


def due_soon(assignments: list[Assignment], now: Optional[datetime] = None) -> list[Assignment]:
    """Assignments due within 24 h (not overdue, not done) that were not already announced for this due date."""
    now = now or utcnow()
    out = []
    for a in assignments:
        if urgency(a.due_at, a.status, now) is Urgency.DUE_24H and a.notified_due != to_iso(a.due_at):
            out.append(a)
    return sorted(out, key=lambda a: a.due_at)


def format_notification(items: list[Assignment]) -> tuple[str, str]:
    """(title, body) for one combined notification."""
    if len(items) == 1:
        a = items[0]
        when = a.due_at.astimezone().strftime("%a %H:%M") if a.due_at else ""
        return "Due within 24 hours", f"{a.title} ({a.subject or a.platform}) — {when}".strip(" —")
    lines = [f"• {a.title}" for a in items[:4]]
    if len(items) > 4:
        lines.append(f"…and {len(items) - 4} more")
    return f"{len(items)} assignments due within 24 hours", "\n".join(lines)


def mark_announced(db: Database, items: list[Assignment]) -> None:
    for a in items:
        db.mark_notified(a.id, a.due_at)
