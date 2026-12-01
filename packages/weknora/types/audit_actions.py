"""对齐 WeKnora internal/types/audit_log.go 的动作常量。"""

from __future__ import annotations

# RBAC / 成员
RBAC_MEMBER_ADDED = "rbac.member_added"
RBAC_MEMBER_REMOVED = "rbac.member_removed"
RBAC_MEMBER_ROLE_CHANGED = "rbac.member_role_changed"
RBAC_MEMBER_LEFT = "rbac.member_left"
RBAC_ACCESS_DENIED = "rbac.access_denied"
RBAC_INVITATION_SENT = "rbac.invitation_sent"
RBAC_INVITATION_ACCEPTED = "rbac.invitation_accepted"
RBAC_INVITATION_DECLINED = "rbac.invitation_declined"
RBAC_INVITATION_REVOKED = "rbac.invitation_revoked"
RBAC_INVITATION_EXPIRED = "rbac.invitation_expired"

# 向量库
VECTOR_STORE_CREATED = "vector_store.created"
VECTOR_STORE_UPDATED = "vector_store.updated"
VECTOR_STORE_DELETED = "vector_store.deleted"

# OpenSearch
OPENSEARCH_INDEX_CREATED = "opensearch.index_created"
OPENSEARCH_INDEX_DELETED = "opensearch.index_deleted"
OPENSEARCH_REINDEX_EXECUTED = "opensearch.reindex_executed"

# 系统
SYSTEM_SETTING_CHANGED = "system.setting_changed"
SYSTEM_ADMIN_PROMOTED = "system.admin_promoted"
SYSTEM_ADMIN_REVOKED = "system.admin_revoked"
SYSTEM_USER_CREATED = "system.user_created"
SYSTEM_USER_PASSWORD_RESET = "system.user_password_reset"
SYSTEM_API_KEY_CREATED = "system.api_key_created"
SYSTEM_API_KEY_REVOKED = "system.api_key_revoked"
SYSTEM_QUEUE_TASK_RETRIED = "system.queue_task_retried"
SYSTEM_QUEUE_TASK_DELETED = "system.queue_task_deleted"
SYSTEM_QUEUE_TASK_RUN_NOW = "system.queue_task_run_now"
SYSTEM_QUEUE_TASK_CANCELLED = "system.queue_task_cancelled"
SYSTEM_QUEUE_ARCHIVED_PURGED = "system.queue_archived_purged"

# 知识库
KB_CREATED = "kb.created"
KB_UPDATED = "kb.updated"
KB_DELETED = "kb.deleted"
KB_DUPLICATED = "kb.duplicated"
KB_CLONE_STARTED = "kb.clone_started"
KB_CLONE_COMPLETED = "kb.clone_completed"
KB_CLONE_FAILED = "kb.clone_failed"
KB_SHARE_ADDED = "kb.share_added"
KB_SHARE_PERMISSION_CHANGED = "kb.share_permission_changed"
KB_SHARE_REMOVED = "kb.share_removed"

# 知识
KNOWLEDGE_CREATED = "knowledge.created"
KNOWLEDGE_UPDATED = "knowledge.updated"
KNOWLEDGE_DELETED = "knowledge.deleted"
KNOWLEDGE_BATCH_DELETED = "knowledge.batch_deleted"
KNOWLEDGE_REPARSE_STARTED = "knowledge.reparse_started"
KNOWLEDGE_PARSE_CANCELED = "knowledge.parse_canceled"
KNOWLEDGE_MOVE_STARTED = "knowledge.move_started"
KNOWLEDGE_MOVE_COMPLETED = "knowledge.move_completed"
KNOWLEDGE_MOVE_FAILED = "knowledge.move_failed"

# 标签 / 数据源
TAG_CREATED = "tag.created"
TAG_UPDATED = "tag.updated"
TAG_DELETED = "tag.deleted"
DATASOURCE_CREATED = "datasource.created"
DATASOURCE_UPDATED = "datasource.updated"
DATASOURCE_DELETED = "datasource.deleted"
DATASOURCE_SYNC_STARTED = "datasource.sync_started"
DATASOURCE_SYNC_COMPLETED = "datasource.sync_completed"
DATASOURCE_SYNC_FAILED = "datasource.sync_failed"
DATASOURCE_PAUSED = "datasource.paused"
DATASOURCE_RESUMED = "datasource.resumed"

# Wiki / FAQ
WIKI_CONTENT_CHANGED = "wiki.content_changed"
FAQ_IMPORT_STARTED = "faq.import_started"
FAQ_IMPORT_COMPLETED = "faq.import_completed"
FAQ_IMPORT_FAILED = "faq.import_failed"

OUTCOME_SUCCESS = "success"
OUTCOME_ACCEPTED = "accepted"
OUTCOME_DENIED = "denied"
OUTCOME_FAILED = "failed"
OUTCOME_PARTIAL = "partial"
OUTCOME_CANCELED = "canceled"

AUDIT_LOG_LIST_LIMIT_MAX = 100
AUDIT_LOG_LIST_LIMIT_DEFAULT = 50
