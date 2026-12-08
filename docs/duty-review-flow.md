# 职责清单智能审核：现行流程说明

> 本文描述**当前代码已实现**的端到端流程（以联审主路径为准），便于产品、联调与验收对齐。  
> 功能范围与验收口径仍以 [duty-function-prd.md](./duty-function-prd.md) 为准；设计背景见 [duty-function-design.md](./duty-function-design.md)。  
> 更新日期：以仓库实现为准（智能体主审 + 硬规则显式兜底）。

---

## 1. 一句话总览

先把组织名录和规则准备好，再把各部门职责材料拆条入库；勾选材料发起联审后，**默认由大模型智能体主判**，硬规则可作辅助/补漏；若大模型不可用且开启兜底，则用硬规则出结果并**明确标注「硬规则兜底」**；人工在结果上确认、退回、定稿与出报告。

```mermaid
flowchart TD
  A[组织名录] --> B[权责清单冷启动]
  B --> C[规则待审台]
  C --> D[规则生效]
  D --> E[部门职责材料入库拆条]
  E --> F[预检]
  F --> G[创建联审并勾选材料]
  G --> H[大模型智能体主审]
  H -->|成功| I[融合落库 Findings]
  H -->|失败且允许兜底| J[硬规则兜底并打标]
  J --> I
  I --> K[人工确认或退回]
  K --> L[定稿与报告]
```

---

## 2. 角色与对象

| 对象 | 通俗说法 | 代码/库表要点 |
| --- | --- | --- |
| 组织结构（Scene） | 一套名录，如某县 | `OrgScene` |
| 组织节点 | 局委办等部门节点 | `OrgNode`，规则按归属/适用范围加载 |
| 正式规则 | 已生效、联审会加载的检查 | `ReviewRule`（须有归属部门与适用范围） |
| 待审规则 | 草稿，默认不生效 | `RuleSuggestion`，待审台接受后才变正式规则 |
| 材料 | 某部门报送的职责清单文件 | `Material`，挂在组织节点上 |
| 职责条目 | 拆出来的一条条职责 | `DutyItem`（事项、角色、原文、出处） |
| 联审 | 勾选多份（也可单份）材料跑一轮审核 | `AuditReview` |
| 问题结果 | 机器/智能体产出的一条问题 | `Finding`（含 `source_kind`、证据、人工状态） |

---

## 3. 准备阶段：组织 → 规则

### 3.1 组织名录

- 可手工维护树，或从权责清单冷启动时自动建部门节点。
- 联审加载规则时：按**材料所属部门**及其祖先链匹配已启用规则；同 `rule_key` 取离材料部门最近的一条（下级覆盖上级）。

### 3.2 权责清单冷启动（规则原料）

入口示例：

- `POST /api/scenes/{scene_code}/bootstrap-from-power-list`
- `POST /api/scenes/{scene_code}/bootstrap-from-power-list-file`
- 或仅抽规则：`.../rule-suggestions:extract-from-power-list`

处理逻辑（`ingest/power_list_bootstrap.py`）：

1. **解析清单**  
   - 整齐 **Excel**：表格解析（部门段 + 事项），非模型主路径。  
   - **Word 富表**：有表头的继续表格抽。  
   - **大纲/散文 Word 或抽不全**：在启用大模型时走 LLM 补抽（`duty_engine/power_list_llm_extract.py`），失败不阻断冷启动。
2. **建/补组织节点**（可按部门名匹配）。
3. **可选**：把清单事项写入材料/条目。
4. **抽规则草稿**：按事项提出 coverage（工作覆盖）、跨部门同名提出 overlap 等，写入**待审台**（默认不生效）。

### 3.3 规则入库三入口（都先到待审，除人工新建可直接生效）

| 入口 | 说明 |
| --- | --- |
| 人工 | 规则管理里手工新建/编辑；新建默认可直接生效 |
| 知识库/清单抽取 | 文档或权责清单抽出的草稿 → 待审台 |
| 联审反馈提炼 | 人工确认 finding 后提炼的草稿 → 待审台（不自动生效） |

待审台操作：

- 单条决定：接受 / 拒绝  
- 批量：`POST .../rule-suggestions:batch-decide`  
- 可按组织节点筛选待审列表  
- 手工类建议界面不提供删除入口（以产品实现为准）

**只有「已启用的正式规则」才会进入联审加载。**

---

## 4. 材料阶段：上传 → 拆条 → 预检

### 4.1 入库入口

- `POST /api/materials`（上传）
- `POST /api/scenes/{scene_code}/materials:ingest-path`（本地路径，联调常用）
- 材料必须挂到某个组织节点；拆条后的部门名对齐节点名。

### 4.2 拆条方式（`DutyParserDispatcher`）

| 格式 | 行为 |
| --- | --- |
| CSV / 标准表 | 按列拆 |
| Excel 职责/权责表 | `XlsxDutyParser` |
| Word **有职责表** | 按表头映射拆条 |
| Word **无表、段落列举**（如「1. 本局主责办理「事项」…」） | 段落拆条（`docx_parser.parse_duty_paragraphs`） |
| 解析极弱 | 进待确认条目，预检可能拦住 |

角色推断（普适规则，不绑某一份样例文档）：

- `本局主责/主办` → 主责  
- `由某某局主责…本局配合` → **配合**（避免假双主责）  
- `不得作为主责` → 不得主责（供冲突检测）  
- 附录「审查预期」等测试标注段落会跳过，不进业务条目  

### 4.3 预检

- `GET /api/materials/{id}/precheck`  
- 联审跑批前对勾选材料再跑一遍；失败则联审 `blocked`，不产出假结论。

---

## 5. 联审阶段（现行主路径）

### 5.1 创建与运行

1. `POST /api/reviews`：勾选 `material_ids`（至少 1 份；交叉场景通常 ≥2 个不同部门）。  
2. `POST /api/reviews/{id}/run` → `AuditPipeline.run_review`。

### 5.2 跑批内部步骤

```mermaid
sequenceDiagram
  participant API
  participant Pipe as AuditPipeline
  participant Agent as DutyAuditAgent
  participant LLM as 远程大模型
  participant Hard as 结构硬规则

  API->>Pipe: run_review
  Pipe->>Pipe: 材料预检
  Pipe->>Pipe: 按部门加载已启用规则
  Pipe->>Agent: 智能体主审
  Agent->>LLM: oneshot 分析条目（默认）
  LLM-->>Agent: findings JSON
  Agent->>Hard: 可选：硬问题补漏 / 事实校验
  alt 智能体成功
    Agent-->>Pipe: StrategyHit 列表
  else 失败且 DUTY_HARD_RULE_FALLBACK=1
    Pipe->>Hard: 全量硬规则
    Hard-->>Pipe: 结果并标【硬规则兜底】
  else 失败且不允许兜底
    Pipe-->>API: 报错 blocked
  end
  Pipe->>Pipe: 融合 fuse / 升级人工标记
  Pipe->>Pipe: 落库 Finding
```

要点：

1. **加载规则**：对每份材料调用 `load_rules_for_material`；合并覆盖类事项列表 `coverage_matters`。  
2. **智能体主审**（默认）  
   - 客户端：`duty_engine/remote_llm.py`（OpenAI 兼容，如 DeepSeek）。  
   - 模式：  
     - `DUTY_AUDIT_JUDGE_MODE=oneshot`（默认）：一次把条目交给模型，产出 JSON 问题列表。  
     - `=react`：多轮 tool-calling（list_items / list_rules / run_hard_rule_assist / kb_search / emit_finding / finish）。  
     - `DUTY_AUDIT_AGENT_MODE=mock`：无密钥时的本地模拟回合（便于 CI；**不是**生产主路径）。  
   - 提示中**不包含**任何密封标准答案。  
3. **模型产出后的普适后处理**（对着条目事实，不读标准答案）  
   - **补漏**：结构检查发现的高置信 overlap / conflict / broken_handoff / hard_to_assign，模型未报则补上。  
   - **校验丢掉误报**：例如「规范配合」却报 overlap（主责部门不足 2 家）；交办其他任务类套话报难定责等。  
4. **硬规则兜底**（仅失败时）  
   - 开关：`DUTY_HARD_RULE_FALLBACK`（默认开）。  
   - 摘要加前缀 `【硬规则兜底】`，`source_kind=hard_rule_fallback`，前端显示「硬规则兜底」，`review_hint` 提示人工复核。  
5. **融合与落库**  
   - `fuse_hits` 合并通道；智能体通道权重高于弱语义。  
   - `Finding.source_kind` 常见取值：  
     - `audit_agent`：智能体主审  
     - `hard_rule_fallback`：硬规则兜底  
     - `coverage_rule`：工作覆盖类  
     - `cross_check`：其他交叉检查  

### 5.3 问题类型（机器可报）

| 类型 | 含义（白话） |
| --- | --- |
| overlap | 同一事项两家及以上写主责/主办 |
| vague | 空泛措辞（有关/相关、配合做好有关…）；「有关法规/规定」等除外 |
| broken_handoff | 有呈报/申报，未见审批/批复/把关/审核 |
| hard_to_assign | 共同负责难定责，或实质事项真空（交办其他任务套话除外） |
| conflict | 同一事项既写本局主责又写不得作为主责 |
| omission / coverage | 启用覆盖规则后，应有人管的事项未见主责 |
| suspended | 只有配合、没有任何主责 |

### 5.4 环境变量（联审相关）

| 变量 | 含义 |
| --- | --- |
| `DUTY_LLM_ENABLED` | 是否启用大模型（默认开） |
| `DUTY_LLM_API_KEY` / `DEEPSEEK_API_KEY` | 远程模型密钥 |
| `DUTY_LLM_BASE_URL` | 默认 DeepSeek 兼容地址 |
| `DUTY_LLM_MODEL` | 默认 `deepseek-chat` |
| `DUTY_AUDIT_AGENT_MODE` | `auto` / `agent` / `mock` |
| `DUTY_AUDIT_JUDGE_MODE` | `oneshot` / `react` |
| `DUTY_HARD_RULE_FALLBACK` | 模型失败时是否硬规则兜底 |
| `DUTY_KB_EVIDENCE` | 是否对结果追加知识库证据（默认关） |

---

## 6. 人工阶段与报告

- 查看 findings：`GET /api/reviews/{id}/findings`  
- 人工状态：确认 / 驳回等（工作台操作）  
- 退回改稿：`POST /api/reviews/{id}/return`  
- 问责查询（可选）：`assign-query`  
- 定稿：`finalize`  
- 报告：`GET .../report`，校验：`report:verify`  

界面会展示问题来源（如「智能体联审」「硬规则兜底」「工作覆盖规则」），避免把兜底结果当成模型结论。

---

## 7. 与旧路径的关系

| 路径 | 状态 |
| --- | --- |
| 材料 + 联审（`/api/materials`、`/api/reviews`） | **现行主路径** |
| 批次 `/api/batches*` | 兼容保留；完整多通道流水线仍用于部分金标/旧测 |
| 「结构硬规则为主裁判」 | 代码保留；联审默认**不再**作为主裁判，仅辅助/兜底 |

---

## 8. 自测与盲测（开发侧）

| 用途 | 入口 |
| --- | --- |
| 合成通用材料联审 | `docs/samples/synthetic-duty-review/` + `tests/test_synthetic_duty_agent_review.py` |
| 旌德风格 20 轮盲测 | `scripts/_gen_jingde_blind_20rounds.py` 生成材料与密封 `planted.sealed.json`；`scripts/run_jingde_blind_20.py` **先跑大模型联审，再打开密封答案对照**（联审过程不读答案；无密钥则失败，不静默改硬规则） |

盲测协议要点：

1. 造数时故意埋漏洞，答案只进密封文件。  
2. 联审只看到材料与已启用规则。  
3. 审完再比对 must_hit / must_not_hit。  

---

## 9. 前端菜单对应关系（概要）

统一前台侧栏「职责审核」常见能力：

1. 组织名录  
2. 规则管理 / 待审台（含批量生效、组织筛选）  
3. 材料上传与预检  
4. 联审创建、跑批、结果确认  
5. 报告查看  

具体路由以 `apps/ragbase-web` 与 `apps/web` 实现为准。

---

## 10. 变更记录（流程口径）

| 口径 | 现行 |
| --- | --- |
| 联审主裁判 | 大模型智能体（oneshot 默认） |
| 硬规则 | 辅助补漏 + 事实校验；失败时可显式兜底 |
| Word 职责材料 | 支持段落列举拆条 |
| 权责 Word 抽规则 | 乱版可 LLM 补抽；Excel 仍表格主路径 |
| 单部门联审 | 允许（干净对照等场景） |
| 机器不定权 | 仍成立：系统出问题与证据，不裁定谁该主责；人工确认 |
