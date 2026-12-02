"""对照 WeKnora internal/application/access。"""

from weknora.access.context import (
    HasKBGrant,
    KBAccess,
    WithSharedAgent,
    has_kb_grant,
    with_shared_agent,
)
from weknora.access.kb_permissions import KBPermissions, NewKBPermissions, kb_read_permissions
from weknora.access.kb_shares import KBSharePermissions, NewKBSharePermissions

__all__ = [
    "HasKBGrant",
    "KBAccess",
    "KBPermissions",
    "KBSharePermissions",
    "NewKBPermissions",
    "NewKBSharePermissions",
    "WithSharedAgent",
    "has_kb_grant",
    "kb_read_permissions",
    "with_shared_agent",
]
