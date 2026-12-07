"""从知识库文档抽取审核规则草稿。

算法参考（保证完整、可追溯）：
1. Structure-aware segmentation（SARE-IR / 中文法规编号切分）
   - 按「第X条」、枚举项「（一）/1.」、句号/分号切分
   - 「下列/以下」引导句作为父条款，子项继承主体与情态
2. Clause mining + deontic 分类（Chalkidis 义务/禁止抽取；SHAMROQ）
   - obligation / prohibition / permission / role
3. Schema extract：原子规则固定 JSON（intent/look_for/detectors/出处）
4. Inheritance reconstruction：子项缺主语或情态时从父条款回填
5. Gate + Dedup：结构校验、出处、归属；签名去重 + 语义合并
6. 只写 rule_suggestions（pending），禁止直接 enabled

有内网 LLM 时可替换 extract_atomic_rule_from_span；默认启发式保证可离线跑通。
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from sqlalchemy.orm import Session

from common.models import OrgNode, RuleSuggestion
from common.platform_models import KbChunk, KbDocument, KnowledgeBase
from duty_engine.rule_propose import create_suggestion

# —— 情态 / 职责线索 ——
_OBLIGATION = re.compile(r"(应当|应|必须|须|务必|要)")
_PROHIBITION = re.compile(r"(不得|禁止|严禁|不准|不可|不能)")
_PERMISSION = re.compile(r"(可以|可|有权|允许|准予)")
_ROLE = re.compile(r"(负责|主办|主责|牵头|配合|协办|归口|审核|审批|批复|把关|组织|协调|监督|落实|承担)")
_DEONTIC = re.compile(
    r"(应当|应|必须|须|务必|不得|禁止|严禁|不准|不可|不能|可以|可|有权|允许|"
    r"负责|主办|主责|牵头|配合|协办|归口|审核|审批|批复|把关|组织|协调|监督|落实|承担)"
)
_EXCEPTION = re.compile(r"(除|除外|特殊情况|经批准|不受此限|例外|但书)")
_VAGUE = re.compile(r"(有关|相关|配合做好|做好有关|等事项|适当|必要时)")
_UPSTREAM = re.compile(r"(申报|呈报|报送|申请|请示)")
_DOWNSTREAM = re.compile(r"(审批|批复|核准|把关|审定)")
_ROLE_MAIN = re.compile(r"(主责|主办|牵头|归口)")
_ROLE_SUPPORT = re.compile(r"(配合|协办|参与)")
_SUBJECTISH = re.compile(
    r"([\u4e00-\u9fff]{2,12}(?:部|局|处|办|组|室|中心|旅|团|营|连|机关|单位|部门|人员|值班员))"
)
_HEADER_FOLLOWING = re.compile(r"(下列|以下各|包括以下|包括：|包括:)")
_ARTICLE_SPLIT = re.compile(r"(?=第[一二三四五六七八九十百零〇两\d]+条)")
_ITEM_LINE = re.compile(
    r"(?:^|\n)\s*(?:[（(]([一二三四五六七八九十百]+)[）)]|([一二三四五六七八九十百]+)[、.]|(\d+)[）).、])\s*"
)
_SENT_SPLIT = re.compile(r"(?<=[。；;])\s+")

_CHECK_HINTS = (
    ("overlap", re.compile(r"(重叠|争主|双主责|多头|同时主责|同时写主责)")),
    ("omission", re.compile(r"(遗漏|真空|无人负责|衔接|断档)")),
    ("vague", re.compile(r"(模糊|笼统|空话|不具体|过于笼统)")),
    ("conflict", re.compile(r"(冲突|矛盾|不一致|口径)")),
    ("broken_handoff", re.compile(r"(上下游|衔接|申报.*审批|呈报.*批复)")),
    ("coverage", re.compile(r"(应当覆盖|应有人|必须明确主责|应纳入)")),
    ("hard_to_assign", re.compile(r"(难定责|无法落责|责任不清)")),
)


def _cn_ord(token: str) -> int:
    table = {
        "零": 0,
        "〇": 0,
        "一": 1,
        "二": 2,
        "两": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
        "十": 10,
    }
    if token.isdigit():
        return int(token)
    if token in table:
        return table[token]
    if token.startswith("十"):
        rest = token[1:]
        return 10 + (table.get(rest, 0) if rest else 0)
    if "十" in token:
        left, _, right = token.partition("十")
        return table.get(left, 0) * 10 + (table.get(right, 0) if right else 0)
    return 0


def classify_deontic(text: str) -> str | None:
    """义务模态分类：禁止优先于义务，再权限，再职责角色。"""
    if _PROHIBITION.search(text or ""):
        return "prohibition"
    if _OBLIGATION.search(text or ""):
        return "obligation"
    if _PERMISSION.search(text or ""):
        return "permission"
    if _ROLE.search(text or ""):
        return "role"
    return None


def _guess_subject(text: str, dept_names: list[str] | None = None) -> str:
    for name in dept_names or []:
        if name and name in text:
            return name
    m = _SUBJECTISH.search(text or "")
    return m.group(1) if m else ""


def _split_items_with_header(block: str) -> list[tuple[str, str]]:
    """把「下列…：」+ 枚举项拆成 (header, item_text)；无枚举则整块返回。"""
    raw = (block or "").strip()
    if not raw:
        return []
    matches = list(_ITEM_LINE.finditer(raw))
    if not matches:
        return [("", raw)]

    header = raw[: matches[0].start()].strip()
    # 无「下列」类引导时，枚举前缀也当共享上下文
    if header and not _HEADER_FOLLOWING.search(header) and len(header) > 80:
        # 过长前缀更像上一段正文，不当作继承父句
        header = ""

    out: list[tuple[str, str]] = []
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
        item = raw[start:end].strip().strip("；;。")
        if not item:
            continue
        out.append((header, item))
    if not out:
        return [("", raw)]
    return out


def _expand_block_to_units(block: str) -> list[dict[str, str]]:
    """块内：枚举展开 + 句级切分；返回 {text, parent_text, kind}。"""
    units: list[dict[str, str]] = []
    for header, body in _split_items_with_header(block):
        if header:
            # 枚举项：整项作为一条（内部再按句号切会破坏继承）
            units.append(
                {
                    "text": body,
                    "parent_text": header,
                    "kind": "item",
                }
            )
            continue
        # 普通段落：按句号/分号切
        parts = [p.strip() for p in _SENT_SPLIT.split(body) if p.strip()]
        if not parts:
            parts = [body]
        for p in parts:
            units.append({"text": p, "parent_text": "", "kind": "sentence"})
    return units


def split_paragraph_spans(text: str, *, doc_id: int, chunk_id: int, ordinal: int) -> list[dict]:
    """结构感知切分：条 → 段/枚举项 → 句；保留 span_id 与继承父句。"""
    raw = (text or "").replace("\r\n", "\n").strip()
    if not raw:
        return []

    # 先按「第X条」切；没有则按空行切成块
    articles = [a.strip() for a in _ARTICLE_SPLIT.split(raw) if a and a.strip()]
    if len(articles) <= 1:
        articles = [p.strip() for p in re.split(r"\n{2,}", raw) if p.strip()] or [raw]

    spans: list[dict] = []
    global_i = 0
    offset = 0
    for art_i, article in enumerate(articles):
        for unit in _expand_block_to_units(article):
            body = (unit["text"] or "").strip()
            parent = (unit.get("parent_text") or "").strip()
            # 继承重建后的可读全文（用于挖掘与抽槽）
            if parent and body:
                # 若子项本身已有情态，仍保留父句作条件上下文
                reconstructed = f"{parent}{body}" if not parent.endswith(("：", ":", "，", ",")) else f"{parent}{body}"
                if not parent.endswith(("：", ":")) and not body.startswith(("应当", "应", "必须", "不得", "禁止")):
                    reconstructed = f"{parent}：{body}"
            else:
                reconstructed = body
            if len(reconstructed) < 8:
                offset += len(body) + 2
                continue
            span_id = f"kb:{doc_id}:c{chunk_id}:p{ordinal}:a{art_i}:s{global_i}"
            spans.append(
                {
                    "span_id": span_id,
                    "text": reconstructed,
                    "surface": body,
                    "parent_text": parent,
                    "kind": unit.get("kind") or "sentence",
                    "doc_id": doc_id,
                    "chunk_id": chunk_id,
                    "start": offset,
                    "end": offset + len(reconstructed),
                }
            )
            global_i += 1
            offset += len(body) + 2
    return spans


def inherit_reconstruct(span: dict) -> dict:
    """列表继承：子项缺情态/主语时从父条款回填（SARE-IR inheritance）。"""
    text = span.get("text") or ""
    parent = span.get("parent_text") or ""
    surface = span.get("surface") or text
    deontic = classify_deontic(surface) or classify_deontic(text)
    if not deontic and parent:
        deontic = classify_deontic(parent)
        if deontic and surface and surface not in text:
            text = f"{parent}：{surface}"
        elif deontic and parent and parent not in text:
            text = f"{parent}{surface}"
    out = dict(span)
    out["text"] = text
    out["deontic"] = deontic
    return out


def mine_clause_candidates(spans: list[dict]) -> list[dict]:
    """筛出可执行条款，并打标记；弱枚举项若仅作条件则降级丢弃独立规则。"""
    out: list[dict] = []
    for raw in spans:
        span = inherit_reconstruct(raw)
        text = span["text"]
        deontic = span.get("deontic") or classify_deontic(text)
        if not deontic and not _DEONTIC.search(text):
            continue
        # 纯权限句默认不进审核规则（除非同时带职责/禁止）
        if deontic == "permission" and not _ROLE.search(text) and not _PROHIBITION.search(text):
            continue
        tags: list[str] = []
        if deontic:
            tags.append(f"deontic:{deontic}")
        if _EXCEPTION.search(text):
            tags.append("exception")
        if _ROLE_MAIN.search(text):
            tags.append("main_role")
        if _ROLE_SUPPORT.search(text):
            tags.append("support_role")
        if _VAGUE.search(text):
            tags.append("vague_signal")
        if _UPSTREAM.search(text) and _DOWNSTREAM.search(text):
            tags.append("handoff")
        if span.get("kind") == "item":
            tags.append("enum_item")
        if span.get("parent_text"):
            tags.append("inherited")

        # 弱枚举：无独立动作线索 → 不单独成规则
        if "enum_item" in tags and deontic is None and not _ROLE.search(span.get("surface") or ""):
            continue

        score = 1 + len(tags)
        if deontic in {"obligation", "prohibition"}:
            score += 2
        if len(text) > 240:
            score -= 1
        if len(text) < 12:
            score -= 2
        cand = dict(span)
        cand["tags"] = tags
        cand["score"] = score
        cand["deontic"] = deontic
        out.append(cand)
    out.sort(key=lambda x: (-x["score"], x["span_id"]))
    return out


def _guess_check_type(text: str, tags: list[str], deontic: str | None) -> str:
    for name, pat in _CHECK_HINTS:
        if pat.search(text):
            return name
    if "handoff" in tags:
        return "broken_handoff"
    if "vague_signal" in tags and "main_role" not in tags:
        return "vague"
    if "main_role" in tags and "support_role" in tags:
        return "overlap"
    if deontic == "prohibition":
        return "conflict"
    return "coverage"


_CHECK_TYPE_CN = {
    "overlap": "重叠",
    "omission": "遗漏",
    "vague": "模糊",
    "broken_handoff": "流程不完整",
    "conflict": "冲突",
    "coverage": "应管未管",
    "hard_to_assign": "难定责",
}


def _slug_key(check_type: str, text: str) -> str:
    """稳定代号：中文类型 + 条款摘要，便于人读；同摘要同类型可覆盖。"""
    label = _CHECK_TYPE_CN.get(check_type, check_type)
    short = re.sub(r"\s+", "", (text or "").strip())[:18]
    if not short:
        digest = hashlib.sha1((check_type + text).encode("utf-8")).hexdigest()[:8]
        return f"{label}·{digest}"
    return f"{label}·{short}"


def extract_atomic_rule_from_span(
    span: dict,
    *,
    dept_names: list[str],
) -> dict[str, Any]:
    """把一条候选条款抽成固定 schema 的原子规则（启发式）。"""
    text = span["text"]
    tags = list(span.get("tags") or [])
    deontic = span.get("deontic") or classify_deontic(text)
    check_type = _guess_check_type(text, tags, deontic)
    subject = _guess_subject(text, dept_names)
    exceptions: list[str] = []
    if "exception" in tags:
        for m in _EXCEPTION.finditer(text):
            start = max(0, m.start() - 4)
            end = min(len(text), m.end() + 24)
            exceptions.append(text[start:end].strip(" ，,。；;"))

    look_for: list[str] = []
    for pat in (_ROLE_MAIN, _ROLE_SUPPORT, _UPSTREAM, _DOWNSTREAM, _VAGUE, _PROHIBITION, _OBLIGATION):
        for m in pat.finditer(text):
            token = m.group(0)
            if token not in look_for:
                look_for.append(token)

    mentioned = [n for n in dept_names if n and n in text]
    if subject and subject not in mentioned:
        # 可能是泛称「值班人员」等，不进部门列表
        pass

    short = text[:48] + ("…" if len(text) > 48 else "")
    deontic_label = {
        "obligation": "义务",
        "prohibition": "禁止",
        "permission": "许可",
        "role": "职责",
    }.get(deontic or "", "规范")
    type_cn = _CHECK_TYPE_CN.get(check_type, check_type)
    # 标题用短摘要，不直接把整段正文塞进去
    topic = re.split(r"[，,；;。]", (span.get("surface") or text or "").strip())[0].strip()
    if len(topic) < 4:
        topic = (subject or "").strip() or (mentioned[0] if mentioned else "")
    if not topic:
        topic = text[:18].strip()
    topic = re.sub(r"\s+", "", topic)[:18]
    display_name = f"{type_cn}：{topic}" if topic else type_cn
    intent = f"检查{deontic_label}条款是否落实：{short}"
    applies = ["材料或制度出现相关职责表述时"]
    if mentioned:
        applies.append(f"涉及部门：{'、'.join(mentioned[:4])}")
    if span.get("parent_text"):
        applies.append(f"源自列举引导：{(span.get('parent_text') or '')[:40]}")
    if subject:
        applies.append(f"规范主体：{subject}")

    detectors: dict[str, Any] = {
        "deontic": deontic or "unknown",
        "subject": subject or "",
        "action_excerpt": (span.get("surface") or text)[:80],
    }
    if check_type == "vague":
        detectors["vague_patterns"] = [t for t in look_for if _VAGUE.search(t)] or ["有关", "相关"]
    if check_type == "broken_handoff":
        detectors["upstream_markers"] = ["申报", "呈报", "报送"]
        detectors["downstream_markers"] = ["审批", "批复", "把关"]
    if check_type == "coverage":
        matter = re.split(r"[，,；;。]", span.get("surface") or text)[0].strip()
        if 4 <= len(matter) <= 40:
            detectors["coverage_matters"] = [matter]
        else:
            detectors["coverage_matters"] = [text[:36].strip()]
    if check_type == "conflict" and deontic == "prohibition":
        detectors["forbidden_patterns"] = [t for t in look_for if _PROHIBITION.search(t)] or ["不得"]

    definition = {
        "intent": intent,
        "applies_when": applies,
        "look_for": look_for or ["主责", "配合"],
        "ask_claims": [
            {
                "id": "excerpt",
                "q": "材料中是否出现与下列要求同类的职责表述？列出原文短句。",
            },
            {
                "id": "roles",
                "q": "相关事项分别写了哪些部门为主责/配合？",
            },
        ],
        "pass_example": "职责写清部门 + 事项 + 动作 + 主责/配合",
        "fail_example": text[:80],
        "exceptions": exceptions,
        "decide": f"若材料违反「{text[:60]}」所表达的{deontic_label}要求则命中 {check_type}",
        "severity": "major"
        if check_type in {"overlap", "conflict", "hard_to_assign"} or deontic == "prohibition"
        else "minor",
        "evidence_need": "必须引用职责或制度原文短句",
        "detectors": detectors,
    }
    return {
        "rule_key": _slug_key(check_type, text),
        "check_type": check_type,
        "name": display_name,
        "definition": definition,
        "source_refs": [
            {
                "span_id": span["span_id"],
                "doc_id": span.get("doc_id"),
                "chunk_id": span.get("chunk_id"),
                "quote": text[:200],
                "parent_text": (span.get("parent_text") or "")[:120],
                "deontic": deontic,
            }
        ],
        "mentioned_depts": mentioned,
    }


def structural_signature(rule: dict) -> str:
    definition = rule.get("definition") or {}
    detectors = definition.get("detectors") or {}
    parts = [
        rule.get("check_type") or "",
        str(detectors.get("deontic") or ""),
        (definition.get("intent") or "")[:80],
        "|".join(definition.get("look_for") or []),
        "|".join((detectors.get("coverage_matters") or [])[:3]),
        str(detectors.get("action_excerpt") or "")[:60],
    ]
    return hashlib.sha1("||".join(parts).encode("utf-8")).hexdigest()


def _token_set(text: str) -> set[str]:
    return {t for t in re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9_]{3,}", text or "")}


def semantic_similar(a: dict, b: dict, *, threshold: float = 0.72) -> bool:
    if a.get("check_type") != b.get("check_type"):
        return False
    ta = _token_set((a.get("definition") or {}).get("intent", "") + " " + str(a.get("source_refs")))
    tb = _token_set((b.get("definition") or {}).get("intent", "") + " " + str(b.get("source_refs")))
    if not ta or not tb:
        return False
    inter = len(ta & tb)
    union = len(ta | tb) or 1
    return (inter / union) >= threshold


def dedupe_candidates(candidates: list[dict]) -> list[dict]:
    """结构签名去重 + 语义合并；保留全部出处。"""
    kept: list[dict] = []
    sig_index: dict[str, int] = {}
    for cand in candidates:
        sig = structural_signature(cand)
        if sig in sig_index:
            idx = sig_index[sig]
            kept[idx]["source_refs"].extend(cand.get("source_refs") or [])
            continue
        merged = False
        for i, prev in enumerate(kept):
            if semantic_similar(prev, cand):
                kept[i]["source_refs"].extend(cand.get("source_refs") or [])
                merged = True
                break
        if merged:
            continue
        sig_index[sig] = len(kept)
        kept.append(cand)
    return kept


def resolve_owner_dept(
    session: Session,
    *,
    scene_id: int,
    mentioned_depts: list[str],
    fallback_node_id: int | None = None,
) -> int | None:
    nodes = session.query(OrgNode).filter_by(scene_id=scene_id, enabled=True).all()
    by_name = {n.name: n.id for n in nodes}
    for name in mentioned_depts:
        if name in by_name:
            return by_name[name]
    if fallback_node_id is not None:
        return fallback_node_id
    root = (
        session.query(OrgNode)
        .filter_by(scene_id=scene_id, parent_id=None, enabled=True)
        .order_by(OrgNode.id)
        .first()
    )
    return root.id if root else None


def propose_rules_from_knowledge(
    session: Session,
    *,
    scene_id: int,
    kb_id: int | None = None,
    document_id: int | None = None,
    actor: str = "system",
    max_spans: int = 80,
) -> list[RuleSuggestion]:
    """
    主入口：扫本 scene 知识库 → 结构切分 → 情态挖掘 → 继承重建 → 抽原子规则 → 闸门 → 待审。
    """
    kb_q = session.query(KnowledgeBase).filter_by(scene_id=scene_id)
    if kb_id is not None:
        kb_q = kb_q.filter(KnowledgeBase.id == kb_id)
    kbs = list(kb_q.all())
    if not kbs:
        return []
    kb_ids = [k.id for k in kbs]

    chunk_q = session.query(KbChunk).filter(KbChunk.kb_id.in_(kb_ids))
    if document_id is not None:
        chunk_q = chunk_q.filter_by(document_id=document_id)
    chunks = list(chunk_q.order_by(KbChunk.document_id, KbChunk.ordinal).limit(400).all())
    if not chunks:
        return []

    dept_names = [
        n.name
        for n in session.query(OrgNode).filter_by(scene_id=scene_id, enabled=True).all()
        if n.name
    ]

    spans: list[dict] = []
    for ch in chunks:
        spans.extend(
            split_paragraph_spans(
                ch.content or "",
                doc_id=ch.document_id,
                chunk_id=ch.id,
                ordinal=ch.ordinal or 0,
            )
        )
    candidates = mine_clause_candidates(spans)[:max_spans]
    extracted = [extract_atomic_rule_from_span(s, dept_names=dept_names) for s in candidates]
    extracted = dedupe_candidates(extracted)

    suggestions: list[RuleSuggestion] = []
    for item in extracted:
        owner_id = resolve_owner_dept(
            session,
            scene_id=scene_id,
            mentioned_depts=list(item.get("mentioned_depts") or []),
        )
        scope_dept_ids = [owner_id] if owner_id else []
        sug = create_suggestion(
            session,
            scene_id=scene_id,
            source="knowledge_base",
            check_type=item["check_type"],
            proposed_scope_level="*" if not owner_id else "department",
            proposed_scope_dept_ids=scope_dept_ids,
            proposed_scope_all_in_level=False,
            definition=item["definition"],
            source_refs=item["source_refs"],
            support_stats={
                "proposer": actor,
                "pipeline": "seg→deontic→inherit→extract→dedupe",
                "span_count": len(item["source_refs"]),
                "algo": "SARE-IR-lite+deontic",
                "display_name": item.get("name") or "",
            },
            proposed_owner_dept_id=owner_id,
            proposed_rule_key=item["rule_key"],
            created_from_knowledge_id=str((item["source_refs"] or [{}])[0].get("doc_id") or ""),
        )
        suggestions.append(sug)
    return suggestions


def extract_rule_draft_from_feedback(
    session: Session,
    *,
    feedback_id: int,
    actor: str = "system",
) -> RuleSuggestion:
    """入口 C：单条人审反馈 → 待审草稿。"""
    from common.models import FeedbackEvent, Finding

    ev = session.get(FeedbackEvent, feedback_id)
    if ev is None:
        raise ValueError("feedback event not found")
    if not ev.learnable or ev.promotion_status == "disabled":
        raise ValueError("该经验不可用于提炼规则")
    # 改判必须有理由；驳回可无理由（工作台默认「误报」或空，照样可提炼）
    if ev.action == "relabel" and not (ev.reason or "").strip():
        raise ValueError("改判缺少理由，不能提炼规则")

    finding = session.get(Finding, ev.finding_id) if ev.finding_id else None
    matter = ""
    check_type = "coverage"
    if finding is not None:
        matter = (finding.matter or "").strip()
        check_type = (finding.category or "coverage").strip() or "coverage"
        if not matter:
            matter = (finding.summary or "").strip()[:80]
        if not matter and finding.llm_suggestion:
            matter = str(finding.llm_suggestion).strip()[:80]
        if not matter and finding.review_hint:
            matter = str(finding.review_hint).strip()[:80]
        if not matter and finding.evidence:
            try:
                first = finding.evidence[0] if isinstance(finding.evidence, list) else {}
                matter = str(
                    (first or {}).get("quote")
                    or (first or {}).get("text")
                    or (first or {}).get("snippet")
                    or ""
                ).strip()[:80]
            except (TypeError, IndexError, KeyError):
                matter = ""
        if not matter:
            matter = f"{check_type}问题#{finding.id}"
    if not matter:
        matter = str((ev.payload or {}).get("matter") or "").strip()
    if not matter:
        matter = (ev.reason or "").strip()[:80]
    if not matter:
        # 退料等无 finding 的反馈：用动作名兜底，避免整条链路报错
        matter = f"人审反馈#{ev.id}·{ev.action or 'feedback'}"

    quote = (ev.reason or matter).strip() or matter
    definition = {
        "intent": f"根据人审反馈沉淀口径：{quote[:80]}",
        "applies_when": [f"出现事项「{matter}」时"],
        "look_for": [matter],
        "ask_claims": [
            {"id": "matter", "q": f"材料中是否涉及「{matter}」？列出原文"},
            {"id": "decision", "q": "主责/配合如何表述？"},
        ],
        "pass_example": "与人工确认口径一致的写法",
        "fail_example": quote[:120],
        "exceptions": [],
        "decide": f"按人审动作 {ev.action} 的口径判定；理由：{quote[:100]}",
        "severity": "major",
        "evidence_need": "引用职责原文与人审理由",
        "detectors": {"coverage_matters": [matter]} if check_type in {"coverage", "omission"} else {},
    }
    owner_id = None
    if finding is not None and finding.org_node_ids:
        try:
            owner_id = int(list(finding.org_node_ids)[0])
        except (TypeError, ValueError, IndexError):
            owner_id = None

    return create_suggestion(
        session,
        scene_id=ev.scene_id,
        source="feedback_flywheel",
        check_type=check_type
        if check_type
        in {
            "overlap",
            "omission",
            "vague",
            "broken_handoff",
            "conflict",
            "coverage",
            "hard_to_assign",
        }
        else "coverage",
        proposed_scope_level="department" if owner_id else "*",
        proposed_scope_dept_ids=[owner_id] if owner_id else [],
        proposed_scope_all_in_level=False,
        definition=definition,
        source_refs=[
            {
                "feedback_id": ev.id,
                "finding_id": ev.finding_id,
                "action": ev.action,
                "quote": quote[:200],
            }
        ],
        support_stats={"proposer": actor, "from": "single_feedback"},
        created_from_feedback_id=ev.id,
        proposed_owner_dept_id=owner_id,
        proposed_rule_key=_slug_key(check_type, matter + quote),
    )
