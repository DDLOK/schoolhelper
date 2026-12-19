"""Plain data types for cached school work, and the urgency colour logic."""

from __future__ import annotations

import enum
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.constants import STATUS_DONE, STATUS_NOT_STARTED


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(dt: Optional[datetime]) -> Optional[str]:
    return None if dt is None else dt.astimezone(timezone.utc).isoformat()


def from_iso(text: Optional[str]) -> Optional[datetime]:
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@dataclass
class Assignment:
    platform: str
    external_id: str
    title: str
    subject: str = ""
    due_at: Optional[datetime] = None         # timezone-aware (UTC)
    status: str = STATUS_NOT_STARTED
    description: str = ""
    url: str = ""
    attachments: list[dict] = field(default_factory=list)   # [{"name":..., "url":...}]
    notified_due: Optional[str] = None

    @property
    def id(self) -> str:
        return f"{self.platform}:{self.external_id}"

    def attachments_json(self) -> str:
        return json.dumps(self.attachments, ensure_ascii=False)


@dataclass
class ImathProblem:
    assignment_id: str
    position: int
    text: str
    ext_id: str = ""
    images: list[str] = field(default_factory=list)       # local file paths

    @property
    def id(self) -> str:
        return f"{self.assignment_id}#{self.ext_id or self.position}"


class Urgency(enum.Enum):
    DONE = "done"
    OVERDUE = "overdue"
    DUE_24H = "due_24h"
    DUE_WEEK = "due_week"
    LATER = "later"
    NO_DATE = "no_date"


URGENCY_LABELS = {
    Urgency.DONE: "Done",
    Urgency.OVERDUE: "Overdue",
    Urgency.DUE_24H: "Due within 24 h",
    Urgency.DUE_WEEK: "Due this week",
    Urgency.LATER: "Later",
    Urgency.NO_DATE: "No due date",
}


def urgency(due_at: Optional[datetime], status: str, now: Optional[datetime] = None) -> Urgency:
    if status == STATUS_DONE:
        return Urgency.DONE
    if due_at is None:
        return Urgency.NO_DATE
    now = now or utcnow()
    delta = due_at - now
    if delta < timedelta(0):
        return Urgency.OVERDUE
    if delta <= timedelta(hours=24):
        return Urgency.DUE_24H
    if delta <= timedelta(days=7):
        return Urgency.DUE_WEEK
    return Urgency.LATER
