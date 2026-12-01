# 示例·综合机关压力场景

虚构机关职责，用来压测算法：该报的要报，不该报的别误报。

## 怎么用

1. 导入 `org/organization-directory.csv`
2. 入库 `ground-truth/all-duties.csv`
3. 跑多策略联审
4. 对照 `ground-truth/expected-findings.csv`（`must_hit=1` 必中，`must_hit=0` 禁止误报）

## 埋点摘要

| 编号 | 期望 | 说明 |
| --- | --- | --- |
| S01 | 必中 overlap | 采购中心「拟制」与综合办公室「编制」近义跨部门主办 |
| S02 | 必中 broken_handoff | 采购需求申报无审批 |
| S03–S05 | 必中 vague | 空话「有关/配合做好」 |
| S06 | 必中 omission | 有供电保障，缺应急电源保障（邻接覆盖） |
| S07–S12 | 禁止误报 | 审批≠争主、防护≠培训、食堂≠网安、清楚的「有关」、已有下游、正常配合 |
