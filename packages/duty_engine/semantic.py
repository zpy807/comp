"""语义通道：近义聚类 + 二次结构规则，与硬规则通道交叉复核。"""

from __future__ import annotations

from collections import defaultdict

from common.models import DutyItem
from duty_engine.cluster import cluster_items, jaccard
from duty_engine.provenance import evidence_from_item
from duty_engine.rules import LEAD_ROLES, SUPPORT_ROLES
from duty_engine.synonyms import near_duplicate
from duty_engine.types import StrategyHit
from duty_engine.vector_cluster import cluster_by_vector


class SemanticChannel:
    """语义近义：本地哈希向量聚类为主，字二元组并查集兜底。"""

    def __init__(
        self,
        threshold: float = 0.58,
        use_vector: bool = True,
        *,
        min_fuzzy_title_sim: float = 0.42,
    ):
        self.threshold = threshold
        self.use_vector = use_vector
        # 异标题近义争主：组内主责标题两两相似度至少要够，否则当误报丢掉
        self.min_fuzzy_title_sim = min_fuzzy_title_sim

    def run(self, items: list[DutyItem]) -> list[StrategyHit]:
        if self.use_vector and items:
            clusters = cluster_by_vector(items, threshold=max(0.62, self.threshold))
        else:
            clusters = cluster_items(items, threshold=self.threshold, enabled=True)
        hits: list[StrategyHit] = []
        for key, group in clusters.items():
            if len(group) < 2:
                continue
            # 仅当组内标题并非完全一致时，才算“语义发现”
            titles = {i.matter_title for i in group}
            fuzzy = len(titles) > 1
            leads = [i for i in group if i.role in LEAD_ROLES]
            lead_depts = sorted({i.department_name for i in leads})
            supports = [i for i in group if i.role in SUPPORT_ROLES]

            if len(lead_depts) >= 2:
                pairs = self._pair_scores(leads)
                synonymish = any(
                    near_duplicate(a.matter_title or "", b.matter_title or "")
                    for i, a in enumerate(leads)
                    for b in leads[i + 1 :]
                )
                if fuzzy and not synonymish:
                    max_sim = max((p.get("title_sim") or 0.0) for p in pairs) if pairs else 0.0
                    if max_sim < self.min_fuzzy_title_sim:
                        # 向量凑到一起、标题却不像同一事项 → 不报重叠
                        continue
                hits.append(
                    StrategyHit(
                        finding_key=f"overlap:{key}",
                        category="overlap",
                        matter=key if not fuzzy else sorted(titles, key=len)[0],
                        summary=(
                            f"语义通道：近义事项组疑似多家主责 → {'、'.join(lead_depts)}"
                            + ("（说法不完全相同）" if fuzzy else "")
                        ),
                        departments=lead_depts,
                        evidence=[self._ev(i) for i in leads]
                        + ([{"pair_scores": pairs, "role": "semantic_similarity"}] if pairs else []),
                        channel="semantic",
                        confidence="high" if (not fuzzy or synonymish) else "medium",
                        conflict_type="范围打架" if fuzzy and not synonymish else "主责对立",
                        cluster_key=key,
                        strategy="semantic_overlap",
                        score=0.9 if (not fuzzy or synonymish) else 0.85,
                    )
                )
            elif supports and not leads:
                hits.append(
                    StrategyHit(
                        finding_key=f"suspended:{key}",
                        category="suspended",
                        matter=key,
                        summary=f"语义通道：近义组「{key}」仅有配合、无主责",
                        departments=sorted({i.department_name for i in supports}),
                        evidence=[self._ev(i) for i in supports],
                        channel="semantic",
                        confidence="medium",
                        cluster_key=key,
                        strategy="semantic_suspended",
                        score=0.8,
                    )
                )

            # 组内角色口径打架（一家主办一家写不明/配合，但正文像主责）
            if leads and any(self._looks_like_lead(i) for i in group if i.role not in LEAD_ROLES):
                suspects = [i for i in group if i.role not in LEAD_ROLES and self._looks_like_lead(i)]
                hits.append(
                    StrategyHit(
                        finding_key=f"conflict:{key}",
                        category="conflict",
                        matter=key,
                        summary=f"语义通道：近义组内角色口径不一致（有主办，另有条目正文像主责却未标主办）",
                        departments=sorted(
                            {i.department_name for i in leads + suspects}
                        ),
                        evidence=[self._ev(i) for i in leads + suspects],
                        channel="semantic",
                        confidence="medium",
                        conflict_type="流程口径不一致",
                        cluster_key=key,
                        strategy="semantic_role_conflict",
                        score=0.72,
                    )
                )
        return hits

    def _pair_scores(self, leads: list[DutyItem]) -> list[dict]:
        out = []
        for i in range(len(leads)):
            for j in range(i + 1, len(leads)):
                a, b = leads[i], leads[j]
                s = jaccard(a.matter_title, b.matter_title)
                out.append(
                    {
                        "a": a.department_name,
                        "b": b.department_name,
                        "title_sim": round(s, 3),
                        "a_title": a.matter_title,
                        "b_title": b.matter_title,
                    }
                )
        return out

    @staticmethod
    def _looks_like_lead(item: DutyItem) -> bool:
        text = (item.duty_text or "") + (item.matter_title or "")
        # 「按主办部门/处室要求」是配合口径，不应当成自称主责
        if any(k in text for k in ("按主办", "主办部门", "主办处室", "配合主办")):
            return False
        return any(k in text for k in ("负责", "主办", "牵头", "统筹", "组织实施"))

    @staticmethod
    def _ev(item: DutyItem) -> dict:
        return evidence_from_item(item)
