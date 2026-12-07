# -*- coding: utf-8 -*-
import json
from pathlib import Path

base = Path("docs/职责清单_实验数据/旌德县_职责审查测试材料/test")
for i in range(1, 21):
    d = base / f"batch_{i:02d}"
    e = json.loads((d / "expected.json").read_text(encoding="utf-8"))
    sc = e["scenario"]
    mh = sc.get("must_hit") or []
    sh = sc.get("should_hit") or []
    mn = sc.get("must_not_hit") or []
    print(
        f"batch_{i:02d} {e['meta'].get('difficulty')} "
        f"focus={e['meta'].get('focus')} docs={len(e['fixtures'])} "
        f"must={[x.get('category') for x in mh]} "
        f"should={[x.get('category') for x in sh]} "
        f"must_not={[x.get('category') for x in mn]}"
    )
