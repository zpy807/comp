"""对齐 Go internal/types/audit_log.go 的 action / outcome 常量。"""

from __future__ import annotations

# ---- RBAC ----
AUDIT_ACTION_MEMBER_ADDED = "rbac.member_added"
AUDIT_ACTION_MEMBER_REMOVED = "rbac.member_removed"
AUDIT_ACTION_MEMBER_ROLE_CHANGED = "rbac.member_role_changed"
AUDIT_ACTION_MEMBER_LEFT = "rbac.member_left"
AUDIT_ACTION_ACCESS_DENIED = "rbac.access_denied"
AUDIT_ACTION_INVITATION_SENT = "rbac.invitation_sent"
AUDIT_ACTION_INVITATION_ACCEPTED = "rbac.invitation_accepted"
AUDIT_ACTION_INVITATION_DECLINED = "rbac.invitation_declined"
AUDIT_ACTION_INVITATION_REVOKED = "rbac.invitation_revoked"
AUDIT_ACTION_INVITATION_EXPIRED = "rbac.invitation_expired"

# ---- Vector store / OpenSearch ----
AUDIT_ACTION_VECTOR_STORE_CREATED = "vector_store.created"
AUDIT_ACTION_VECTOR_STORE_UPDATED = "vector_store.updated"
AUDIT_ACTION_VECTOR_STORE_DELETED = "vector_store.deleted"
AUDIT_ACTION_OPENSEARCH_INDEX_CREATED = "opensearch.index_created"
AUDIT_ACTION_OPENSEARCH_INDEX_DELETED = "opensearch.index_deleted"
AUDIT_ACTION_OPENSEARCH_REINDEX_EXECUTED = "opensearch.reindex_executed"

# ---- System admin ----
AUDIT_ACTION_SYSTEM_SETTING_CHANGED = "system.setting_changed"
AUDIT_ACTION_SYSTEM_ADMIN_PROMOTED = "system.admin_promoted"
AUDIT_ACTION_SYSTEM_ADMIN_REVOKED = "system.admin_revoked"
AUDIT_ACTION_SYSTEM_USER_PASSWORD_RESET = "system.user_password_reset"
AUDIT_ACTION_SYSTEM_USER_CREATED = "system.user_created"
AUDIT_ACTION_SYSTEM_API_KEY_CREATED = "system.api_key_created"
AUDIT_ACTION_SYSTEM_API_KEY_REVOKED = "system.api_key_revoked"
AUDIT_ACTION_SYSTEM_QUEUE_TASK_RETRIED = "system.queue_task_retried"
AUDIT_ACTION_SYSTEM_QUEUE_TASK_DELETED = "system.queue_task_deleted"
AUDIT_ACTION_SYSTEM_QUEUE_TASK_RUN_NOW = "system.queue_task_run_now"
AUDIT_ACTION_SYSTEM_QUEUE_TASK_CANCELLED = "system.queue_task_cancelled"
AUDIT_ACTION_SYSTEM_QUEUE_ARCHIVED_PURGED = "system.queue_archived_purged"

# ---- Knowledge base activity ----
AUDIT_ACTION_KB_CREATED = "kb.created"
AUDIT_ACTION_KB_UPDATED = "kb.updated"
AUDIT_ACTION_KB_DELETED = "kb.deleted"
AUDIT_ACTION_KB_DUPLICATED = "kb.duplicated"
AUDIT_ACTION_KB_CLONE_STARTED = "kb.clone_started"
AUDIT_ACTION_KB_CLONE_COMPLETED = "kb.clone_completed"
AUDIT_ACTION_KB_CLONE_FAILED = "kb.clone_failed"

AUDIT_ACTION_KNOWLEDGE_CREATED = "knowledge.created"
AUDIT_ACTION_KNOWLEDGE_UPDATED = "knowledge.updated"
AUDIT_ACTION_KNOWLEDGE_DELETED = "knowledge.deleted"
AUDIT_ACTION_KNOWLEDGE_BATCH_DELETED = "knowledge.batch_deleted"
AUDIT_ACTION_KNOWLEDGE_REPARSE_STARTED = "knowledge.reparse_started"
AUDIT_ACTION_KNOWLEDGE_PARSE_CANCELED = "knowledge.parse_canceled"
AUDIT_ACTION_KNOWLEDGE_MOVE_STARTED = "knowledge.move_started"
AUDIT_ACTION_KNOWLEDGE_MOVE_COMPLETED = "knowledge.move_completed"
AUDIT_ACTION_KNOWLEDGE_MOVE_FAILED = "knowledge.move_failed"

AUDIT_ACTION_TAG_CREATED = "tag.created"
AUDIT_ACTION_TAG_UPDATED = "tag.updated"
AUDIT_ACTION_TAG_DELETED = "tag.deleted"

AUDIT_ACTION_DATASOURCE_CREATED = "datasource.created"
AUDIT_ACTION_DATASOURCE_UPDATED = "datasource.updated"
AUDIT_ACTION_DATASOURCE_DELETED = "datasource.deleted"
AUDIT_ACTION_DATASOURCE_SYNC_STARTED = "datasource.sync_started"
AUDIT_ACTION_DATASOURCE_SYNC_COMPLETED = "datasource.sync_completed"
AUDIT_ACTION_DATASOURCE_SYNC_FAILED = "datasource.sync_failed"
AUDIT_ACTION_DATASOURCE_PAUSED = "datasource.paused"
AUDIT_ACTION_DATASOURCE_RESUMED = "datasource.resumed"

AUDIT_ACTION_KB_SHARE_ADDED = "kb.share_added"
AUDIT_ACTION_KB_SHARE_PERMISSION_CHANGED = "kb.share_permission_changed"
AUDIT_ACTION_KB_SHARE_REMOVED = "kb.share_removed"
AUDIT_ACTION_WIKI_CONTENT_CHANGED = "wiki.content_changed"

AUDIT_ACTION_FAQ_IMPORT_STARTED = "faq.import_started"
AUDIT_ACTION_FAQ_IMPORT_COMPLETED = "faq.import_completed"
AUDIT_ACTION_FAQ_IMPORT_FAILED = "faq.import_failed"

# ---- Outcomes ----
AUDIT_OUTCOME_SUCCESS = "success"
AUDIT_OUTCOME_ACCEPTED = "accepted"
AUDIT_OUTCOME_DENIED = "denied"
AUDIT_OUTCOME_FAILED = "failed"
AUDIT_OUTCOME_PARTIAL = "partial"
AUDIT_OUTCOME_CANCELED = "canceled"

AUDIT_LOG_LIST_LIMIT_DEFAULT = 50
AUDIT_LOG_LIST_LIMIT_MAX = 100
