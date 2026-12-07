# 旌德县职责审查 · 20 批联审测试集

- 目录：本 `test/` 下 `batch_01` … `batch_20`
- 来源清单：`../旌德县2025年权责清单/旌德县县级权责清单.xlsx`
- 上级目录 01~04 旧样例保持不动
- 每批含：部门 Word（条目式正文）+ `expected.json` + `expected.md`

## 批次总览

| 批次 | 难度 | 焦点 | 材料数 |
|------|------|------|--------|
| `batch_01` | 易 | 重叠 / 市监+住建：清晰双主责重叠 | 2 |
| `batch_02` | 易 | 模糊 / 教育体育：空泛模糊表述 | 1 |
| `batch_03` | 易 | 干净对照/误报 / 公安单独：干净对照（抓误报） | 1 |
| `batch_04` | 易 | 衔接断裂 / 住建：申报审批衔接断裂 | 1 |
| `batch_05` | 易 | 冲突 / 农业农村：同一事项前后冲突 | 1 |
| `batch_06` | 易 | 难定责+模糊 / 卫健：共同负责难定责 | 1 |
| `batch_07` | 中 | 覆盖不足 / 发改：相对权责清单覆盖明显不足 | 1 |
| `batch_08` | 中 | 假重叠陷阱 / 市监+公安：规范配合，不应报重叠 | 2 |
| `batch_09` | 难 | 三部门弱重叠 / 自然+住建+交通：三部门同事项弱信号重叠 | 3 |
| `batch_10` | 中 | 冲突+模糊 / 文旅：冲突与模糊组合 | 1 |
| `batch_11` | 中 | 衔接+重叠 / 应急+消防：衔接断裂与双主责 | 2 |
| `batch_12` | 易 | 双干净对照 / 审计+司法：双干净对照 | 2 |
| `batch_13` | 中 | 弱模糊 / 人社：弱信号模糊（少空话） | 1 |
| `batch_14` | 难 | 跨口双主责 / 林业+农业：近似事项双主责（偏难） | 2 |
| `batch_15` | 中 | 大清单覆盖缺口 / 交通：大清单仅摘少量（覆盖缺口） | 1 |
| `batch_16` | 难 | 三类型三部门组合 / 市监+住建+农业：重叠+模糊+冲突组合（难） | 3 |
| `batch_17` | 中 | 模糊+干净对照 / 民政模糊 + 财政干净对照 | 2 |
| `batch_18` | 难 | 材料内冲突+跨材料划界 / 生态环境+应急：跨材料口径冲突（难） | 2 |
| `batch_19` | 难 | 长文弱信号 / 公安大篇幅（约40条）夹带一处弱模糊 | 1 |
| `batch_20` | 难 | 假重叠+真模糊+干净 / 市监+公安+气象：假重叠陷阱 + 市监真模糊 + 气象干净 | 3 |

## 问题类型覆盖

- 重叠 overlap：01/09/11/14/16
- 模糊 vague：02/06/10/13/16/17/19/20
- 衔接断裂 broken_handoff：04/11
- 冲突 conflict：05/10/16/18
- 难定责 hard_to_assign：06
- 覆盖/遗漏 coverage·omission：07/15（should_hit，需启用覆盖规则）
- 干净/误报对照：03/08/12/17/20

## 建议用法

1. 组织名录导入或手工建齐本批涉及部门
2. 规则管理启用对应问题类型
3. 材料挂到对应部门后按批发起联审
4. 对照该批 `expected.md` / `expected.json` 的 must_hit / must_not_hit / should_hit 打分

## 一键对照（仓库脚本）

在项目根目录：

```bash
python scripts/run_test20_batches.py --mode mock --quiet-llm-log --batches 1-20
```

- `--mode mock`：走结构硬规则（可复现，用于验收算法）
- `--mode agent`：真模型主审（需有效 API Key；结构规则会补漏）
- 结果写入 `data/test20_batches_last.json`；通过标准是 must_hit 全中且 must_not_hit 无误报（should_hit 不挡通过）

重新生成：在本目录执行 `python _gen_batches.py`

## 200 批扩展（10 轮 × 20 题型）

- 目录：扁平 `r01_b01` … `r10_b20`（现有 `batch_01`…`20` 保留不动）
- 变体：部门/事项按轮次轮换；`r01–r03` easy，`r04–r07` mid，`r08–r10` hard
- 索引：`rounds_index.json`
- 生成：`python _gen_rounds_200.py --rounds 10`
- 验收：`python scripts/run_test20_batches.py --batches all200 --mode mock --quiet-llm-log`

## 网文口吻随手 20 批（web_b01…20）

- 不读旌德权责清单 xlsx；仿东平/苍溪市监、冠县住建、贡觉应急等公开职责写法随手编造
- 目录：`web_b01` … `web_b20`
- 生成：`python _gen_web20_freestyle.py`
- 验收：`python scripts/run_test20_batches.py --batches web20 --mode mock --quiet-llm-log`
