import logging

from .models import AuditEvent

logger = logging.getLogger(__name__)


def log_action(user, action, obj=None, metadata=None):
    """Record an audit event. Never raises into the calling workflow."""
    try:
        AuditEvent.objects.create(
            user=user if getattr(user, "is_authenticated", False) else None,
            action=action,
            object_type=obj.__class__.__name__ if obj is not None else "",
            object_id=str(getattr(obj, "pk", "") or ""),
            metadata={**(metadata or {}), **({"acted_by": user._acting_member} if getattr(user, "_acting_member", None) else {})},
        )
    except Exception:  # pragma: no cover - audit must not break requests
        logger.exception("Failed to write audit event %s", action)
