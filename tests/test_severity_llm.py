"""风险等级只认大模型判定，不按问题类型映射。"""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from duty_engine.severity import normalize_severity, pick_severity
from duty_engine.audit_agent import _case_severity


def test_normalize_severity_aliases():
    assert normalize_severity("red") == "red"
    assert normalize_severity("高风险") == "red"
    assert normalize_severity("minor") == "yellow"
    assert normalize_severity("一般") == "yellow"
    assert normalize_severity("") == ""


def test_pick_severity_prefers_red():
    assert pick_severity(["yellow", "red"]) == "red"
    assert pick_severity([]) == "yellow"
    assert pick_severity(["unknown"]) == "yellow"


def test_case_severity_ignores_category_name():
    # 同为 high：牵涉多部门才抬红，与叫不叫 overlap 无关
    assert (
        _case_severity(confidence="high", departments=["A", "B"], evidence_text="短")
        == "red"
    )
    assert (
        _case_severity(confidence="medium", departments=["A", "B"], evidence_text="短")
        == "yellow"
    )
    assert (
        _case_severity(confidence="high", departments=["A"], evidence_text="短")
        == "yellow"
    )
