"""Wiki 入库用的关键提示词（从 Ragbase prompts_wiki.go 摘录）。"""

from __future__ import annotations

GRANULARITY_GUIDANCE = {
    "focused": (
        "Keep ONLY the document's main subjects. Skip incidental technology names "
        "and generic concepts. Prefer fewer, higher-signal pages."
    ),
    "standard": (
        "Extract main subjects plus entities/concepts that are substantively discussed "
        "(a dedicated paragraph or multiple bullet points). Skip one-off mentions."
    ),
    "exhaustive": (
        "Extract every named entity and recognizable concept, including stacks/libs "
        "mentioned in passing."
    ),
}

# Pass0：抽实体/概念候选 slug
WIKI_CANDIDATE_SLUG_PROMPT = """You are a knowledge extraction system. Analyze the following document and list all significant entities AND key concepts as a lightweight candidate set.

<document>
<content>
{content}
</content>
</document>

<instructions>
Return a JSON object with two arrays: "entities" and "concepts".
Write ALL names, descriptions, and details in {language}.

If content is empty, return {{"entities": [], "concepts": []}}.

### Extraction Scope (Granularity: {granularity})
{granularity_guidance}

### Entities
Each: name, slug (entity/<lowercase-hyphenated>), aliases[], description (one sentence), details (2-5 sentences).

### Concepts
Each: name, slug (concept/<lowercase-hyphenated>), aliases[], description, details.

Output ONLY valid JSON.
</instructions>
"""

# 简化的 cite+reduce：一次调用直接产出可写入页面
WIKI_PAGES_WRITE_PROMPT = """You are a wiki editor. Given the document and candidate entities/concepts, write complete wiki pages.

<document>
{content}
</document>

<candidates>
{candidates}
</candidates>

<instructions>
Return JSON:
{{
  "pages": [
    {{
      "slug": "entity/...",
      "title": "...",
      "page_type": "entity|concept|summary",
      "summary": "one sentence",
      "content": "full markdown; use [[slug|title]] for links when relevant",
      "aliases": [],
      "source_refs": ["{knowledge_id}"]
    }}
  ]
}}
Also include one summary page with slug "summary/{knowledge_id}" covering the whole document.
Write in {language}. Output ONLY valid JSON.
Granularity: {granularity}
</instructions>
"""
