# -*- coding: utf-8 -*-
"""
对 test/batch_01…20 做联审对照：
- 入库 → 联审 → 对照 expected.json 的 must_hit / must_not_hit
- should_hit 只报告不挡通过
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

TEST_ROOT = ROOT / "docs" / "职责清单_实验数据" / "旌德县_职责审查测试材料" / "test"
RULE_PACK = ROOT / "rules" / "v1_structural.yaml"
OUT_PATH = ROOT / "data" / "test20_batches_last.json"
OUT_PATH_200 = ROOT / "data" / "test200_batches_last.json"

CAT_ALIAS = {"coverage": {"coverage", "omission"}, "omission": {"coverage", "omission"}}

CAT_ZH = {
    "overlap": "职责重叠",
    "vague": "表述模糊",
    "broken_handoff": "申报审批衔接断裂",
    "hard_to_assign": "责任难落、主次不清",
    "conflict": "主责口径自相矛盾",
    "omission": "应管事项无人主责",
    "coverage": "覆盖检查发现遗漏",
    "suspended": "只有配合没有主责",
}

MODE_ZH = {
    "mock": "模拟模式（用结构规则代替大模型，结果可复现）",
    "agent": "大模型联审模式（不靠硬规则补漏）",
    "auto": "自动模式（有密钥走大模型，否则走模拟）",
}


def _cat_zh(cat: str) -> str:
    return CAT_ZH.get(cat or "", cat or "未分类问题")


def _model_zh(model: str | None) -> str:
    m = (model or "").strip()
    if not m:
        return "未记录模型"
    if m.startswith("mock:"):
        return f"模拟客户端（{m}）"
    if "deepseek" in m.lower():
        return f"DeepSeek 兼容接口（{m}）"
    if "siliconflow" in m.lower() or "openai-compatible" in m.lower():
        return f"远程大模型（{m}）"
    return m


def _load_dotenv():
    for name in (".env.local", ".env"):
        env = ROOT / name
        if not env.exists():
            continue
        for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v


def _cats(c: str) -> set[str]:
    return CAT_ALIAS.get(c, {c})


def _blob(f) -> str:
    parts = [f.summary or "", f.matter or "", " ".join(f.departments or [])]
    for ev in f.evidence or []:
        if isinstance(ev, dict):
            parts.append(str(ev.get("text") or ""))
            parts.append(str(ev.get("duty_text") or ""))
        else:
            parts.append(str(ev))
    return "\n".join(parts)


def _match_hit(f, spec: dict) -> bool:
    if f.category not in _cats(spec["category"]):
        return False
    matter = spec.get("matter")
    if matter and matter not in (f.matter or "") and matter not in _blob(f):
        return False
    dept = spec.get("department")
    if dept and dept not in (f.departments or []) and dept not in _blob(f):
        return False
    want = spec.get("departments") or []
    if want:
        have = set(f.departments or [])
        blob = _blob(f)
        if not all(d in have or d in blob for d in want):
            return False
    keys = spec.get("evidence_contains_any") or []
    if keys and not any(k in _blob(f) for k in keys):
        return False
    return True


def _match_must_not(findings, spec: dict):
    for f in findings:
        if f.category not in _cats(spec["category"]):
            continue
        # 覆盖类海量时，非覆盖类 must_not 不盯 omission
        if f.category == "omission" and spec["category"] not in {"omission", "coverage"}:
            continue
        matter = spec.get("matter")
        if matter and matter not in (f.matter or "") and matter not in _blob(f):
            continue
        dept = spec.get("department")
        if dept and dept not in (f.departments or []) and dept not in _blob(f):
            continue
        want_depts = spec.get("departments") or []
        if want_depts:
            have = set(f.departments or [])
            blob = _blob(f)
            # 指定了部门时：finding 必须落在这些部门上才算误报
            if not any(d in have or d in blob for d in want_depts):
                continue
        # 无 matter/dept 约束时：同类即算误报（干净对照）
        return f
    return None


def _ensure_org(session, org, scene, departments: list[str]):
    from common.models import OrgNode

    root = (
        session.query(OrgNode)
        .filter_by(scene_id=scene.id, level_type="root", enabled=True)
        .order_by(OrgNode.id)
        .first()
    )
    if root is None:
        root = org.create_node(scene.code, code="root", name="旌德20批测试根", level_type="root")
        session.flush()
    existing = {
        n.name: n
        for n in session.query(OrgNode).filter_by(scene_id=scene.id, enabled=True).all()
    }
    for d in departments:
        if d not in existing:
            n = org.create_node(
                scene.code,
                code=f"n-{abs(hash(d)) % 10_000_000}",
                name=d,
                level_type="department",
                parent_id=root.id,
            )
            existing[d] = n
    session.flush()
    return existing


def run_batch(session, *, org, scene, pipe, file_store, batch_dir: Path) -> dict:
    from common.models import AuditReview
    from ingest.duty_parser import DutyParserDispatcher
    from ingest.service import IngestService

    expected = json.loads((batch_dir / "expected.json").read_text(encoding="utf-8"))
    sc = expected["scenario"]
    file_dept = {fx["file"]: fx["department"] for fx in expected["fixtures"]}
    departments = list(dict.fromkeys(file_dept.values()))
    nodes = _ensure_org(session, org, scene, departments)

    ingest = IngestService(session, DutyParserDispatcher(), file_store)
    material_ids: list[int] = []
    ingest_info = []
    for fname in sc["materials"]:
        dept = file_dept[fname]
        node = nodes[dept]
        path = batch_dir / fname
        material, items, warnings, _ = ingest.ingest_for_org_node(
            scene_id=scene.id,
            scene_code=scene.code,
            org_node_id=int(node.id),
            path=path,
            actor="test20",
            replace=True,
        )
        session.flush()
        material_ids.append(material.id)
        ingest_info.append(
            {
                "file": fname,
                "dept": dept,
                "items": len(items),
                "roles": sorted({i.role for i in items}),
                "matters_sample": [i.matter_title for i in items[:8]],
                "warnings": warnings,
            }
        )

    review = AuditReview(
        scene_id=scene.id,
        name=f"test20-{batch_dir.name}",
        material_ids=material_ids,
        status="ready",
    )
    session.add(review)
    session.flush()
    findings = pipe.run_review(review.id, actor="test20")
    session.commit()
    session.refresh(review)

    must_miss = []
    must_ok = []
    for spec in sc.get("must_hit") or []:
        hit = next((f for f in findings if _match_hit(f, spec)), None)
        if hit:
            must_ok.append({"spec": spec, "finding_key": hit.finding_key})
        else:
            must_miss.append(spec)

    must_not_fail = []
    for spec in sc.get("must_not_hit") or []:
        bad = _match_must_not(findings, spec)
        if bad is not None:
            must_not_fail.append(
                {
                    "spec": spec,
                    "hit": {
                        "cat": bad.category,
                        "matter": bad.matter,
                        "deps": bad.departments,
                        "sum": (bad.summary or "")[:160],
                    },
                }
            )

    should_ok = []
    should_miss = []
    for spec in sc.get("should_hit") or []:
        hit = next((f for f in findings if _match_hit(f, spec)), None)
        if hit:
            should_ok.append({"spec": spec, "finding_key": hit.finding_key})
        else:
            should_miss.append(spec)

    passed = not must_miss and not must_not_fail
    return {
        "batch_id": batch_dir.name,
        "name": sc.get("name") or expected.get("meta", {}).get("name"),
        "passed": passed,
        "model_version": review.model_version,
        "finding_count": len(findings),
        "ingest": ingest_info,
        "must_ok": must_ok,
        "must_miss": must_miss,
        "must_not_fail": must_not_fail,
        "should_ok": should_ok,
        "should_miss": should_miss,
        "findings_brief": [
            {
                "cat": f.category,
                "matter": f.matter,
                "deps": f.departments,
                "sum": (f.summary or "")[:120],
            }
            for f in findings
            if f.category
            in {
                "overlap",
                "vague",
                "broken_handoff",
                "hard_to_assign",
                "conflict",
                "omission",
                "coverage",
                "suspended",
            }
        ][:40],
        "pipeline_trace": review.pipeline_trace,
    }


def _resolve_batch_dirs(spec: str) -> list[Path]:
    """
    支持：
    - 1-20 / 1,2,8 → 原 batch_XX
    - all200 → 全部 r*_b*
    - r01 → 整轮 r01_b01…b20
    - r01_b05,r02_b01 → 指定扁平批
    """
    token = (spec or "").strip()
    if not token:
        return [TEST_ROOT / f"batch_{i:02d}" for i in range(1, 21)]

    if token.lower() == "all200":
        dirs = sorted(TEST_ROOT.glob("r*_b*"))
        return [p for p in dirs if p.is_dir() and (p / "expected.json").exists()]

    if token.lower() == "web20":
        dirs = sorted(TEST_ROOT.glob("web_b*"))
        return [p for p in dirs if p.is_dir() and (p / "expected.json").exists()]

    out: list[Path] = []
    for part in token.split(","):
        part = part.strip()
        if not part:
            continue
        low = part.lower()
        if low.startswith("web_b"):
            out.append(TEST_ROOT / low)
            continue
        if low.startswith("r") and "_b" in low:
            out.append(TEST_ROOT / low)
            continue
        if low.startswith("r") and low[1:].isdigit():
            rid = int(low[1:])
            for bid in range(1, 21):
                out.append(TEST_ROOT / f"r{rid:02d}_b{bid:02d}")
            continue
        if "-" in part and part.replace("-", "").isdigit():
            a, b = part.split("-", 1)
            for i in range(int(a), int(b) + 1):
                out.append(TEST_ROOT / f"batch_{i:02d}")
            continue
        if part.isdigit():
            out.append(TEST_ROOT / f"batch_{int(part):02d}")
            continue
        raise ValueError(f"无法解析批次参数: {part}")
    # 去重保序
    seen = set()
    uniq = []
    for p in out:
        key = str(p.resolve()) if p.exists() else str(p)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(p)
    return uniq


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--batches",
        default="1-20",
        help="1-20 | all200 | web20 | r01 | web_b05 | r01_b05",
    )
    parser.add_argument(
        "--mode",
        choices=["mock", "agent", "auto"],
        default="mock",
        help="mock=硬规则可复现；agent=真模型",
    )
    parser.add_argument("--quiet-llm-log", action="store_true")
    args = parser.parse_args()

    _load_dotenv()
    os.environ["DUTY_LLM_ENABLED"] = "1"
    if args.mode == "mock":
        os.environ["DUTY_AUDIT_AGENT_MODE"] = "mock"
        os.environ["DUTY_HARD_RULE_FALLBACK"] = "1"
    elif args.mode == "agent":
        os.environ["DUTY_AUDIT_AGENT_MODE"] = "agent"
        os.environ["DUTY_AUDIT_JUDGE_MODE"] = os.environ.get("DUTY_AUDIT_JUDGE_MODE") or "oneshot"
        # 纯大模型验收：失败不兜底，成功后也不用硬规则补漏
        os.environ["DUTY_HARD_RULE_FALLBACK"] = "0"
        os.environ["DUTY_HARD_RULE_ASSIST"] = "0"
        if not (
            os.getenv("DUTY_LLM_API_KEY")
            or os.getenv("DEEPSEEK_API_KEY")
            or os.getenv("SILICONFLOW_API_KEY")
        ):
            print("FAIL: agent 模式需要 API Key")
            return 2
        # 优先 DeepSeek；仅在没有 DeepSeek / 未显式配置时再试 SiliconFlow
        if not os.getenv("DUTY_LLM_API_KEY"):
            if os.getenv("DEEPSEEK_API_KEY"):
                os.environ.setdefault("DUTY_LLM_API_KEY", os.environ["DEEPSEEK_API_KEY"])
                os.environ.setdefault(
                    "DUTY_LLM_BASE_URL",
                    os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com/v1",
                )
                os.environ.setdefault("DUTY_LLM_MODEL", "deepseek-chat")
            elif os.getenv("SILICONFLOW_API_KEY"):
                os.environ.setdefault("DUTY_LLM_API_KEY", os.environ["SILICONFLOW_API_KEY"])
                os.environ.setdefault("DUTY_LLM_BASE_URL", "https://api.siliconflow.cn/v1")
                os.environ.setdefault("DUTY_LLM_MODEL", "deepseek-ai/DeepSeek-V3")
    else:
        os.environ["DUTY_AUDIT_AGENT_MODE"] = "auto"
        os.environ["DUTY_HARD_RULE_FALLBACK"] = "1"

    if args.quiet_llm_log:
        os.environ["LLM_LOG_PRINT"] = "0"

    batch_dirs = _resolve_batch_dirs(args.batches)
    if not batch_dirs:
        print("FAIL: 未解析到任何批次目录")
        return 2
    missing = [p for p in batch_dirs if not (p / "expected.json").exists()]
    if missing:
        print(f"FAIL: 缺少 expected.json 的目录数={len(missing)} 例: {missing[0]}")
        return 2

    from common.adapters import LocalFileStore
    from common.models import make_session_factory
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService

    is_200 = any(p.name.startswith("r") and "_b" in p.name for p in batch_dirs)
    is_web = any(p.name.startswith("web_b") for p in batch_dirs)
    if is_200:
        out_path = OUT_PATH_200
        db_name, store_name, scene_code, scene_name = (
            "test200_batches_run.db",
            "files_test200",
            "test200-batches",
            "旌德200批联审验证",
        )
        label = "pass_test200"
    elif is_web:
        out_path = ROOT / "data" / "test_web20_batches_last.json"
        db_name, store_name, scene_code, scene_name = (
            "test_web20_batches_run.db",
            "files_test_web20",
            "test-web20-batches",
            "网文口吻20批联审验证",
        )
        label = "pass_test_web20"
    else:
        out_path = OUT_PATH
        db_name, store_name, scene_code, scene_name = (
            "test20_batches_run.db",
            "files_test20",
            "test20-batches",
            "旌德20批联审验证",
        )
        label = "pass_test20"
    db = ROOT / "data" / db_name
    if db.exists():
        db.unlink()
    SessionLocal = make_session_factory(f"sqlite:///{db.as_posix()}")
    file_store = LocalFileStore(ROOT / "data" / store_name)
    results = []
    all_ok = True

    with SessionLocal() as session:
        org = OrgService(session)
        scene = org.ensure_scene(scene_code, scene_name)
        pipe = AuditPipeline(session, RULE_PACK)
        print(
            f"\n开始联审对照：一共 {len(batch_dirs)} 个目录。"
            f"当前是{MODE_ZH.get(args.mode, args.mode)}。"
        )
        for bdir in batch_dirs:
            print(f"\n--------")
            print(f"正在处理测试目录：{bdir.name}")
            if (bdir / "expected.json").exists():
                try:
                    meta = json.loads((bdir / "expected.json").read_text(encoding="utf-8"))
                    title = (meta.get("scenario") or {}).get("name") or (meta.get("meta") or {}).get(
                        "name"
                    )
                    if title:
                        print(f"这批题目叫：{title}")
                except Exception:
                    pass
            try:
                row = run_batch(
                    session,
                    org=org,
                    scene=scene,
                    pipe=pipe,
                    file_store=file_store,
                    batch_dir=bdir,
                )
            except Exception as exc:
                session.rollback()
                all_ok = False
                row = {"batch_id": bdir.name, "passed": False, "error": str(exc)}
                print(f"这批跑不下去了，系统报错：{exc}")
                results.append(row)
                continue
            results.append(row)
            all_ok = all_ok and row["passed"]
            if row["passed"]:
                print(
                    f"结论：这批通过。"
                    f"系统一共打出 {row['finding_count']} 条问题；"
                    f"金标要求必须打中的 {len(row['must_ok'])} 条都对上了；"
                    f"不该误报的也没有踩到。"
                )
            else:
                print(
                    f"结论：这批没有通过。"
                    f"系统一共打出 {row['finding_count']} 条问题；"
                    f"金标必须打中且已对上 {len(row['must_ok'])} 条，"
                    f"漏掉 {len(row['must_miss'])} 条，"
                    f"不该打却打了 {len(row['must_not_fail'])} 条。"
                )
            print(f"本次实际使用的裁判：{_model_zh(row.get('model_version'))}")
            for info in row["ingest"]:
                roles = "、".join(info.get("roles") or []) or "未识别到角色"
                samples = info.get("matters_sample") or []
                sample_txt = "；".join(samples[:3]) if samples else "（没有事项样例）"
                print(
                    f"  入库文件《{info['file']}》挂到「{info['dept']}」，"
                    f"拆出 {info['items']} 条职责，角色有：{roles}。"
                    f"事项样例：{sample_txt}"
                )
            if row["must_miss"]:
                print("  下面这些是金标要求必须打中、但系统没打出来的：")
                for spec in row["must_miss"]:
                    parts = [f"类型「{_cat_zh(spec.get('category'))}」"]
                    if spec.get("matter"):
                        parts.append(f"事项「{spec['matter']}」")
                    depts = list(spec.get("departments") or [])
                    if not depts and spec.get("department"):
                        depts = [spec["department"]]
                    if depts:
                        parts.append(f"涉及部门：{'、'.join(depts)}")
                    if spec.get("reason"):
                        parts.append(f"出题说明：{spec['reason']}")
                    print("    - " + "；".join(parts) + "。")
            if row["must_not_fail"]:
                print("  下面这些是金标明确不该报、但系统误报了的：")
                for item in row["must_not_fail"]:
                    spec = item.get("spec") or {}
                    hit = item.get("hit") or {}
                    print(
                        f"    - 不该出现「{_cat_zh(spec.get('category'))}」，"
                        f"但系统打出了：{(hit.get('sum') or hit.get('matter') or '（无摘要）')[:160]}"
                    )
            if row["should_miss"]:
                print(
                    "  另外有一些“最好能打中、但不影响是否通过”的条目没打中"
                    f"（共 {len(row['should_miss'])} 条），只提醒，不算挂科。"
                )
            shown = 0
            for b in row["findings_brief"]:
                if b["cat"] == "omission":
                    continue
                deps = "、".join(b.get("deps") or []) or "未标注部门"
                print(
                    f"  系统打出的问题：【{_cat_zh(b['cat'])}】"
                    f"事项「{b.get('matter') or '（未写事项名）'}」，"
                    f"涉及部门：{deps}。"
                    f"摘要：{(b.get('sum') or '').strip() or '（无摘要）'}"
                )
                shown += 1
            if row["finding_count"] and shown == 0:
                print("  系统有打出问题，但本轮摘要里主要是覆盖/遗漏类，上面没有逐条展开。")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    passed_n = sum(1 for r in results if r.get("passed"))
    print("\n========")
    print(
        f"全部跑完了。通过 {passed_n} / {len(results)} 批。"
        f"{'全部通过。' if all_ok else '还有没通过的，请往上看具体哪批、漏了什么或误报了什么。'}"
    )
    print(f"跑法：{MODE_ZH.get(args.mode, args.mode)}。")
    print(f"详细结果已写入：{out_path}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
