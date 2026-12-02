# 职责清单智能审核 — 设计说明

对应需求：[duty-function-prd.md](./duty-function-prd.md)  
工程形态：[architecture-overview.md](./architecture-overview.md)  
现有代码：`packages/org`、`packages/duty_engine`、`packages/orchestrator`、`packages/report`、`apps/api/duty_routes.py`

本文写实现。读完应能改表、写函数、接接口。  
约束：内网；机器不定权；报告只内部用。

与旧实现的关系（避免混用旧词）：

| 旧代码 / 旧说法 | 按本文 |
| --- | --- |
| `AuditBatch` / `batch_id` / 「批次」 | 去掉。材料按组织归属存；联审用 `audit_reviews` + 勾选的 `material_ids` |
| `Department` 扁平表 + 名称「对齐名录」 | 改为带 `parent_id` 的组织树节点；上传时**必选树上节点**，不以文件里的单位名当正式归属 |
| `framework_mounted` / 「挂载对照框架」 | 去掉。改为「审核规则」表；每条规则有适用层级、适用部门；可选一类「工作覆盖检查」规则 |
| 预检里「关键列 / 挂接名录」 | 改为：能否读出、内容是否完整、归属节点是否有效、拆分是否吃不准 |

---

## 1. 整条链路

```
管理员配置组织结构树（可树状展示）
        ↓
管理员配置审核规则（每条写明适用层级、适用部门）
        ↓
报送人从树上选择归属层级/部门 → 上传文件
        ↓
预检（能否读、内容全不全、归属是否有效、拆分是否吃不准）
        ↓
解析成 DutyItem（带出处 + 归属节点）
        ↓
审核员勾选多份材料 → 创建联审
        ↓
按各材料归属加载匹配规则 → 结构检查为主 → 可选近义/覆盖检查/知识补证/模型建议
        ↓
融合 → Finding → 人审 → 定稿
        ↓
冻数据出报告（可回放）
```

| 阶段 | 输入 | 中间产出 | 交给谁 |
| --- | --- | --- | --- |
| 配组织树 | 节点增删改 / 导入 | `org_nodes` 树 | 上传选归属、规则选范围 |
| 配规则 | 规则内容 + 适用层级 + 适用部门 | `review_rules` | 联审加载 |
| 上传 | 树上选中的节点 + 文件 | `materials` | 预检 / 解析 |
| 预检 | 文件 + 归属节点 | `precheck_report` | 能否进联审 |
| 解析 | 文件字节 | `duty_items` | 联审 |
| 联审 | 勾选材料的条目 + 匹配到的规则 | `findings` | 工作台 |
| 人审 | Finding + 操作 | `human_status` 等 | 定稿门禁 |
| 报告 | 定稿时冻结的数据 | 报告文件 + 哈希 | 定稿人 |

---

## 2. 数据怎么存

### 2.1 组织结构套系 `org_scenes`

一套独立的组织树（陆军一套、大学另一套）。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | int PK | |
| code | str 唯一 | 如 `army`、`university` |
| name | str | 展示名 |
| created_at | datetime | |

不再存 `framework_mounted` / `framework_version`。

### 2.2 组织节点 `org_nodes`（树）

替代原来扁平的 `departments`。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | int PK | |
| scene_id | FK | 属于哪一套结构 |
| parent_id | int? FK → org_nodes.id | 根节点为空 |
| code | str | 同一 scene 内唯一 |
| name | str | 显示名 |
| level_type | str | 层级类型，如 `root` / `org_unit` / `department` / `office`；具体枚举按套系配置 |
| aliases | JSON[str] | 简称、别名，仅检索展示用 |
| enabled | bool | false 后不可被新上传、新规则选中 |
| sort_order | int | 同级排序 |
| path_cache | str | 冗余路径文案，如 `示例军区/参谋部`，写入材料快照用 |

约束：

- 同 scene、同 parent 下 `name` 不重复。
- 删节点前：无启用子节点；无启用规则引用该节点；否则拒绝。
- 接口 `GET /api/scenes/{code}/org-tree` 返回嵌套 JSON，前端直接画树。

树接口返回示例：

```json
{
  "id": 1,
  "name": "示例·某陆军军区",
  "level_type": "root",
  "enabled": true,
  "children": [
    {
      "id": 2,
      "name": "参谋部",
      "level_type": "department",
      "enabled": true,
      "children": [
        {"id": 21, "name": "作战处", "level_type": "office", "enabled": true, "children": []}
      ]
    }
  ]
}
```

### 2.3 审核规则 `review_rules`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | int PK | |
| scene_id | FK | |
| rule_key | str | 稳定键，如 `vague.generic`、`coverage.fire_drill` |
| version | str | 如 `v3` |
| name | str | 给人看的短名 |
| check_type | str | `overlap` / `omission` / `vague` / `broken_handoff` / `conflict` / `coverage` / `hard_to_assign` |
| scope_level | str | 适用层级：具体 `level_type`，或 `*` 表示本套结构整树通用 |
| scope_dept_ids | JSON | 部门 node_id 列表；空数组且 `scope_all_in_level=true` 表示该层全部启用部门 |
| scope_all_in_level | bool | 见上 |
| definition | JSON | 判定内容：正则、上下游词、覆盖事项清单、阈值等 |
| enabled | bool | **无归属信息不允许 enabled=true**（保存时校验） |
| created_at / updated_at | datetime | |

同一 `rule_key` 可有多版本；联审只加载每条 key 的当前启用版本，或按联审记录钉死的版本集合。

`definition` 示例：

```json
{
  "vague_patterns": ["配合做好有关", "做好有关"],
  "vague_exclude_patterns": ["有关法规", "有关规定"],
  "upstream_markers": ["申报", "呈报"],
  "downstream_markers": ["审批", "批复", "把关"],
  "coverage_matters": ["营区消防设施维护与演练组织"]
}
```

规则文件也可以先从 `rules/*.yaml` 导入再写入表，但**运行时以表（或导入后的生效副本）为准**，并且每条必须带 scope。

### 2.4 材料 `materials`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | int PK | |
| scene_id | FK | |
| org_node_id | FK → org_nodes | **上传时必选**；正式归属 |
| org_path | str | 当时路径快照，节点改名后历史材料仍显示旧路径 |
| level_type | str | 当时层级快照 |
| filename | str | |
| material_type | str | `duty_list` |
| storage_path | str | |
| content_sha256 | str | 文件哈希 |
| version | int | 同一 `org_node_id` + `material_type` 递增 |
| status | str | `uploaded` / `parsed` / `parse_failed` / `precheck_failed` |
| precheck_report | JSON | 单份预检结果 |
| uploaded_by | str | |
| created_at | datetime | |

不要 `batch_id`。

### 2.5 材料版本 `material_versions`

| 字段 | 说明 |
| --- | --- |
| material_id, version, filename, storage_path | |
| item_snapshot | JSON，条目摘要，供 diff |
| created_at | |

### 2.6 职责条目 `duty_items`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | int PK | |
| scene_id | FK | |
| material_id | FK | |
| org_node_id | int | 从材料带过来 |
| org_path | str | 快照 |
| seq | str | |
| office_name | str | 材料内处室，可空 |
| matter_title | str | |
| duty_text | str | |
| role | str | `主办`/`主责`/`配合`/`协办`/`不明` |
| basis / remark | str | |
| source_ref | str | 如 `file.docx#p1#t0#r3`；非表可无 t/r/c |
| source_page / table / row / col | 可选 | |
| needs_confirm | bool | |
| content_hash | str | 规范化正文哈希 |
| ext_fields | JSON | 未识别内容 |

不要 `batch_id`。联审通过材料反查条目。

### 2.7 联审 `audit_reviews`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | int PK | |
| scene_id | FK | |
| name | str | |
| status | str | 见 §2.9 |
| material_ids | JSON[int] | 勾选的材料，≥2 个不同 `org_node_id` |
| rules_used | JSON | 开审时钉死的规则列表：`[{rule_id, rule_key, version, scope_level, scope_dept_ids, check_type}]` |
| coverage_enabled | bool | 本次是否用到了 coverage 类规则 |
| model_version | str | 未用则 `off` |
| precheck_summary | JSON | 各材料预检汇总 |
| pipeline_trace | JSON | |
| skipped_stages | JSON[str] | 如 `["semantic_cluster","llm"]` |
| assignee / return_note | str | |
| report_manifest_sha256 | str? | |
| finalized_at | datetime? | |
| created_at | datetime | |

也可用表 `audit_review_materials(review_id, material_id)`，与 JSON 二选一。

### 2.8 问题 `findings`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | int PK | |
| audit_review_id | FK | |
| finding_key | str | |
| category | str | 与现网枚举一致 |
| matter / summary | str | |
| departments | JSON[str] | 展示用部门名 |
| org_node_ids | JSON[int] | 涉及节点 |
| evidence | JSON | 见 §4.8 |
| rule_id / rule_key / rule_version | | 命中规则 |
| rule_scope | JSON | `{scope_level, scope_dept_ids}` 快照 |
| strategy / confidence / conflict_type / cluster_key | | |
| llm_suggestion / severity / review_hint | | |
| strategy_trace / channels | JSON | channels 用：`structural` / `semantic` / `coverage` / `kb` / `llm` 等，**不用 framework** |
| source_kind | str | `cross_check` / `coverage_rule` / `knowledge` |
| needs_human / human_status / human_note | | |
| decision_version | int | 乐观锁 |

### 2.9 联审状态

```
draft → ready → blocked
ready → running → reviewed_machine → in_review
in_review → returned → ready（材料改完重预检后）
in_review → finalizing → finalized
```

| 状态 | 含义 |
| --- | --- |
| draft | 已建联审，材料未齐或未预检完 |
| ready | 勾选材料均可审，部门数 ≥ 2 |
| blocked | 预检汇总不通过 |
| running | 流水线执行中 |
| reviewed_machine | 已出 Finding |
| in_review | 人审中 |
| returned | 已退回 |
| finalizing / finalized | 出报告中 / 已定稿 |

非法跳转返回 409。定稿条件：所有 `needs_human=true` 的 Finding 的 `human_status != pending`。

### 2.10 其它表

- `audit_events`：`audit_review_id` 可空；`detail` JSON。  
- `report_artifacts`：`audit_review_id`、`format`、`storage_path`、`artifact_sha256`、`template_version`、`generator_version`；只追加。

---

## 3. 规则怎么匹配到材料

```text
函数: load_rules_for_material(scene_id, org_node_id, level_type) -> list[ReviewRule]

步骤:
1. 取该 scene 下 enabled=true 的规则当前版本
2. 保留满足任一条件者：
   a. scope_level == '*'（整树通用）
   b. scope_level == 材料的 level_type
      且 (scope_all_in_level 或 org_node_id in scope_dept_ids)
   c. scope_dept_ids 显式包含 org_node_id（即便 level 写法不同，以部门命中为准）
3. 返回列表；空列表不代表不能联审——至少应有内置/导入的通用结构规则挂在 '*' 或机关层
```

联审时：

```text
对每个 material_id:
  rules[m] = load_rules_for_material(...)
本次 rules_used = 去重合并所有 rules[m]，写入 audit_reviews.rules_used

跑检查时:
  - 单材料检查（模糊等）：只用 rules[m]
  - 跨部门检查（重叠等）：用参与部门并集上相关的规则；Finding 上记录实际命中的那条 rule
```

**禁止**：材料归属是部门甲，却用了只适用部门乙的规则出结论且不写明。匹配函数单测要覆盖。

---

## 4. 输入 → 处理 → 输出（按步骤）

### 4.1 维护组织树

```text
create_node(scene_code, parent_id, code, name, level_type, aliases=[])
update_node / disable_node / move_node
get_org_tree(scene_code) -> nested dict

disable_node:
  若有 enabled 子节点 → 400
  若有 enabled 规则引用 → 400
  enabled=false；已上传材料的 org_node_id / org_path 不动
```

前端：左侧树，支持展开折叠；上传页、规则配置页复用同一树组件。

### 4.2 维护规则

```text
upsert_rule(...):
  if not scope_level: reject
  if not scope_all_in_level and not scope_dept_ids: reject
  if enabled and 引用了 disabled 的 dept: reject
  保存新 version 或覆盖策略按产品定（建议只追加 version）
```

覆盖类规则 `check_type=coverage` 的 `definition.coverage_matters` 为人读事项列表；未配置任何 coverage 规则时，遗漏只靠材料互核。

### 4.3 上传

```text
upload_material(scene_code, org_node_id, file, user) -> Material

1. org_node = get(org_node_id)；不存在或 enabled=false 或 scene 不符 → 400
2. 校验扩展名、大小；算 content_sha256；落盘
3. insert Material(
     org_node_id, org_path=node.path_cache, level_type=node.level_type,
     status=uploaded, version=下一版
   )
4. 若有旧版，写 material_versions 快照
5. 触发 precheck + parse（同步或队列）
```

**未传 org_node_id → 直接 400**，不要用文件里的「部门」列顶替正式归属。

### 4.4 预检（不假设是表）

```text
precheck_material(material_id) -> dict

检查项:
1. readable: 能否打开；加密/损坏/不支持格式 → ready=false, code=unreadable
2. has_duty_content: 解析后是否几乎没有事项/职责正文
   - 表：可统计「事项或正文为空」的比例作为辅助信号
   - 非表：统计拆出的有效条目数；为 0 → ready=false
3. org_valid: material.org_node_id 仍 enabled；否则 code=org_disabled
4. split_uncertain: needs_confirm 条目列表；只作为 yellow，不必然 ready=false

输出写入 material.precheck_report:
{
  "ready": bool,
  "issues": [{"level":"red|yellow","code":"...","message":"..."}],
  "stats": {"item_count": N, "needs_confirm": M}
}

禁止静默删除已读出内容。
```

联审汇总：任一勾选材料 `ready=false` → 联审 `blocked`（或按产品允许排除失败材料，但必须在汇总里写明；默认建议：失败材料不得勾进联审）。

### 4.5 解析

```text
parse_material(material_id) -> list[DutyItem]

1. 按后缀选解析器（docx/pdf/pptx）
2. 表：列别名映射；合并单元格展开；一格多条拆分
3. 非表：按编号/段落拆条；吃不准整段保留 + needs_confirm
4. 每条写入 org_node_id、org_path（来自材料，不从正文猜部门当归属）
5. source_ref 至少含 filename；有页则写页
6. 失败行不丢；整文件失败 → status=parse_failed
```

角色归一：`主办/主责` → LEAD；`配合/协办` → SUPPORT；其余 → 不明。

### 4.6 创建联审并跑流水线

```text
create_review(scene_code, name, material_ids[]) -> AuditReview
  - 去重；各部门 org_node_id 集合 size >= 2 否则 400
  - 每个材料 status 为 parsed 且 precheck.ready 否则 400/blocked

run_review(review_id, idempotency_key):
  status=running
  items = DutyItem where material_id in material_ids
  rules_used = 合并 load_rules_for_material(...)
  写 audit_reviews.rules_used
  执行流水线（下节）
  status=reviewed_machine
```

### 4.7 联审流水线

对齐现有 `AuditPipeline`，改点：入参 `review_id`；规则来自 `rules_used`；去掉 framework_mounted。

| 阶段 | 必跑？ | 输入 | 输出 | 失败 |
| --- | --- | --- | --- | --- |
| A 结构规则 | 是 | items + 匹配的结构/模糊/断裂等规则 | StrategyHit[] | 整次失败 |
| B 图谱 | 否 | items | Hit[] | skip，记 skipped_stages |
| C 近义 | 否 | items | Hit[] | skip |
| D 覆盖检查 | 若 rules_used 含 coverage | items + coverage 事项 | Hit[] category 偏 omission | 无此类规则则跳过 |
| E 融合 | 是 | 全部 Hit | FusedFinding[] | |
| F 知识补证 | 否 | Finding 上下文 | 追加 evidence，不改 category | skip |
| G 模型建议 | 否 | 模糊/难例 | llm_suggestion | skip，model_version=off |
| H 人审升级 | 是 | fused | needs_human | |
| I 落库 | 是 | | delete+insert Finding；写 trace | 事务回滚 |

结构规则逻辑保持与 `StructuralRuleEngine` 一致（重叠、悬空、真空、模糊、上下游、邻接覆盖等），但：

- 模糊正则等从**匹配到的规则 definition**读，而不是写死只读一个无归属的全局包；
- 全局 YAML 可当作「scope_level=`*` 的默认规则」导入。

融合、置信度、红黄绿与现网 `fuse_hits` 一致。channels 里原来的 `framework` 改为 `coverage`。

### 4.8 证据结构

```json
{
  "duty_item_id": 12,
  "org_node_id": 2,
  "org_path": "示例军区/参谋部",
  "office": "作战处",
  "matter_title": "年度军事训练计划统筹拟制",
  "duty_text": "……",
  "role": "主办",
  "source_ref": "参谋部-职责清单.docx#p1#t0#r4",
  "from_channel": "structural"
}
```

### 4.9 人审与定稿

```text
decide(finding_id, status, note, expected_version)
return_review(review_id, note)
finalize(review_id):
  门禁通过 → finalizing → build_and_store_report → finalized
  Finding 只读
```

### 4.10 报告

```text
build_and_store_report(review_id):
1. 组 manifest（含 material 归属路径、rules_used、items、findings、skipped_stages、版本号）
2. manifest_sha256 = sha256(canonical_json(manifest))
3. 按 PRD §4.3 章节渲染；总览必须列出各材料归属、本次规则范围、skipped_stages
4. 封面固定内部使用声明 + 不定权声明
5. 写 report_artifacts；verify 失败禁止当成功下载
```

空章保留标题，写「本联审未检出」。

### 4.11 落责查询

```text
query_accountability(scene_code, keyword, review_id=None):
  在指定已定稿联审（或当前联审）条目中搜
  主责部门数 == 1 → 可落责；否则难落责，primary 为空
  禁止随便指定一个部门
```

---

## 5. API 草案

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| POST | `/api/scenes` | 建组织结构套系 |
| GET | `/api/scenes/{code}/org-tree` | 树状结构 |
| POST | `/api/scenes/{code}/org-nodes` | 增节点 |
| PATCH | `/api/org-nodes/{id}` | 改 / 停用 / 移动 |
| GET/POST | `/api/scenes/{code}/rules` | 规则列表 / 新建 |
| PATCH | `/api/rules/{id}` | 改规则；启用时校验归属 |
| POST | `/api/materials` | multipart：`org_node_id` + file |
| GET | `/api/materials/{id}/precheck` | 预检结果 |
| PATCH | `/api/duty-items/{id}` | 改拆条 |
| POST | `/api/reviews` | `{name, scene_code, material_ids}` |
| POST | `/api/reviews/{id}/run` | 开审；`Idempotency-Key` |
| GET | `/api/reviews/{id}/findings` | 过滤 severity / human_status |
| POST | `/api/findings/{id}/decision` | 人审 |
| POST | `/api/reviews/{id}/return` | 退回 |
| POST | `/api/reviews/{id}/finalize` | 定稿 |
| GET | `/api/reviews/{id}/report` | 下载（先校验） |
| POST | `/api/reviews/{id}/report:verify` | 校验哈希 |
| POST | `/api/reviews/{id}/accountability` | `{keyword}` |

错误：`400` 参数（含未选 org_node_id）；`409` 状态/乐观锁；`422` 规则无归属却启用；`415` 文件类型。

---

## 6. 正确性、可用性、报告（落到代码）

### 6.1 正确性

1. 正式归属 = 上传所选 `org_node_id`，不用模型发明部门。  
2. 主结论来自匹配规则的结构检查；知识库 / 模型不改 category。  
3. 同一 items + 同一 `rules_used`，关闭近义/模型后，两次 `finding_key` 集合一致。  
4. 金标样例：争主、悬空、空话、上下游断裂。  
5. `llm_suggestion` 渲染前过滤「应由某某主责」类表述。

### 6.2 可用性

1. B/C/F/G 阶段超时只写 `skipped_stages`，不挡 A+E+I。  
2. 单材料解析失败不影响其它材料；失败材料不能勾进联审。  
3. `/readyz` = 进程 + DB + 磁盘；模型不进 ready。  
4. 解析与联审建议异步，避免拖死 API。

### 6.3 报告

1. 定稿冻 manifest + 双哈希；规则变更不改旧报告。  
2. 总览打印材料归属路径、`rules_used` 摘要、`skipped_stages`。  
3. 无 `source_ref` 的意见不进问题章。  
4. 制品只追加。

### 6.4 鲁棒

1. 预检/联审/定稿关键写用事务。  
2. 人审 `decision_version`。  
3. 所有查询带 `scene_id`。  
4. 上传目录与解析工作目录隔离。

---

## 7. 与现有代码的改造清单

| 位置 | 改什么 |
| --- | --- |
| `common/models.py` | `Department` → `OrgNode`（parent_id 等）；`Material` 加 `org_node_id`/`org_path`，删 `batch_id`；新增 `ReviewRule`；`AuditBatch` → `AuditReview`；`Finding` 改 FK 与规则字段；去掉 `framework_mounted` |
| `org/service.py` | 树 CRUD、`get_org_tree`、`build_path` |
| `duty_engine/precheck.py` | 按 §4.4 重写检查项；入参 material_id |
| `duty_engine/rules.py` | 从匹配规则的 definition 读模式；coverage 独立 check_type |
| `orchestrator/pipeline.py` | `run_review`；加载 `load_rules_for_material`；channels 用 coverage |
| `report/builder.py` | 总览打归属与 rules_used；manifest + verify |
| `apps/api/duty_routes.py` | 上传必收 `org_node_id`；`/reviews` 替代 batch API；组织树与规则 API |
| 前端 | 组织树组件；上传页强制选节点；规则编辑选层级/部门 |

迁移建议：先加新表/新字段并行，读路径切到新模型，再删 `batch_id` 与 `framework_*`。

---

## 8. 建议实现顺序

1. `org_nodes` 树 + API + 前端树。  
2. 上传强制 `org_node_id`；材料/条目带归属快照。  
3. `review_rules` + 匹配函数单测。  
4. 预检按新口径；结构规则联审 + 金标。  
5. 人审、定稿、报告 manifest。  
6. 再接近义、知识库、模型（可跳过）。  

---

## 9. 配置默认值（实现前可改）

| 项 | 建议默认 |
| --- | --- |
| 上传大小 | 50MB |
| 解析超时 | 120s/文件 |
| 联审单阶段超时 | 60s（模型 120s） |
| 近义阈值 | 0.55 |
| level_type 枚举 | 每套 org_scene 可配置；样例：`root,department,office` |
