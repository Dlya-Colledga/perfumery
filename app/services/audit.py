"""Append-only administrative event entries, without storing secrets."""

import json
from collections.abc import Mapping

from sqlalchemy.orm import Session

from app.models import AuditLog

_SENSITIVE = ("password", "secret", "token", "hash", "session", "api_key")


def _safe_json(values: Mapping | None) -> str | None:
    if values is None:
        return None
    sanitized = {
        str(key)[:80]: str(value)[:256]
        for key, value in values.items()
        if not any(secret in str(key).casefold() for secret in _SENSITIVE)
    }
    return json.dumps(sanitized, ensure_ascii=False, sort_keys=True)


def audit(
    db: Session,
    *,
    actor_id: int | None,
    action: str,
    entity_type: str,
    entity_id: str | int | None,
    summary: str,
    old_values: Mapping | None = None,
    new_values: Mapping | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_user_id=actor_id,
            action=action[:80],
            entity_type=entity_type[:80],
            entity_id=str(entity_id)[:100] if entity_id is not None else None,
            summary=summary[:500],
            old_values=_safe_json(old_values),
            new_values=_safe_json(new_values),
        )
    )
