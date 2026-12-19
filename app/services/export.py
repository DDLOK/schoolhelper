"""Export cached assignments for the UNBEATABLE website's Dashboard → Import (no passwords, no descriptions)."""

from __future__ import annotations

import json

from app.constants import APP_NAME
from app.models import Assignment, to_iso

FORMAT_VERSION = 1


def assignments_to_web_json(items: list[Assignment]) -> str:
    rows = [
        {"platform": a.platform, "external_id": a.external_id, "title": a.title, "subject": a.subject,
         "due_at": to_iso(a.due_at), "status": a.status, "url": a.url}
        for a in items
    ]
    return json.dumps({"app": APP_NAME, "version": FORMAT_VERSION, "assignments": rows}, ensure_ascii=False, indent=2)
