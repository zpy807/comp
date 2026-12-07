"""问题类型字典增删改查。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def session_factory(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory

    db = tmp_path / "types.db"
    return make_session_factory(f"sqlite:///{db.as_posix()}")


def test_seed_and_crud(session_factory):
    from common.models import RuleCheckType, ensure_default_rule_check_types

    with session_factory() as session:
        # make_session_factory 启动时已写入默认类型（现为 6 类；难定责仅旧库保留停用）
        assert session.query(RuleCheckType).count() >= 6
        # 再跑不重复插入
        assert ensure_default_rule_check_types(session) == 0
        session.commit()

        row = RuleCheckType(
            code="custom_delay",
            label="交接延误",
            hint="交接超时",
            sort_order=200,
            enabled=True,
            is_builtin=False,
        )
        session.add(row)
        session.commit()
        assert session.query(RuleCheckType).filter_by(code="custom_delay").one().label == "交接延误"

        row.label = "交接超时"
        session.commit()
        assert session.query(RuleCheckType).filter_by(code="custom_delay").one().label == "交接超时"

        session.delete(row)
        session.commit()
        assert session.query(RuleCheckType).filter_by(code="custom_delay").one_or_none() is None
