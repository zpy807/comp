"""Wiki 模块：slug / 链接解析 / 入库流水线。"""

from weknora.wiki.ingest import (
    clear_wiki_for_knowledge,
    clear_wiki_for_knowledge_base,
    enqueue_wiki_ingest,
    process_wiki_ingest,
    recover_pending_wiki_tasks,
    should_run_wiki,
)
from weknora.wiki.links import extract_out_links
from weknora.wiki.slug import (
    WIKI_CATEGORY_MAX_DEPTH,
    WIKI_PAGE_TYPES,
    WIKI_PAGE_STATUSES,
    clean_wiki_category_path,
    is_valid_page_status,
    is_valid_page_type,
    normalize_edit_source,
    slugify,
    suggest_slug,
)

__all__ = [
    "WIKI_CATEGORY_MAX_DEPTH",
    "WIKI_PAGE_TYPES",
    "WIKI_PAGE_STATUSES",
    "clean_wiki_category_path",
    "clear_wiki_for_knowledge",
    "clear_wiki_for_knowledge_base",
    "enqueue_wiki_ingest",
    "extract_out_links",
    "is_valid_page_status",
    "is_valid_page_type",
    "normalize_edit_source",
    "process_wiki_ingest",
    "recover_pending_wiki_tasks",
    "should_run_wiki",
    "slugify",
    "suggest_slug",
]
