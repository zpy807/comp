# 职责清单 / 权责清单智能审核 — 市场与算法调研

> **信息截至**：2026-11-29（Asia/Shanghai）；含同日第二轮英文检索（国外专节）。  
> **配套需求**：[职责清单智能审核需求说明](./duty-list-review-prd.md)（**已通编吸收**本调研结论，见 PRD 第 0、5、6、7、12 节）。

---

## 0. 先说清楚

**背景**：本项目要做的是——多部门交来的「职责清单」互相核对，找出抢着管、没人管、写不清、说法打架等问题；完全内网、人工定稿、还要给以后编制表审核留路。

**调研范围**：国内外「职责审核 / 权责清单智能审核 / 机构编制智能化 / RACI AI / org duty conflict / role conflict mining / 合规文档表格抽取」等公开信息。

**诚实结论（先亮底）**：

- **没有找到**与本项目完全同款、可直接买来改的「陆军军区式多部门职责清单交叉智能审核平台」商业产品。
- 国内更常见的是：**政务权责清单编制与动态管理**、**编办履职清单嵌入 OA 做发文比对/派单定责**、**制度/合规条款冲突体检**——这些是「近款」或「相邻领域」。
- 国外更常见的是：**RACI 责任矩阵结构校验**、**组织设计里的职责重叠/真空 AI**、**制度/政策文档跨文冲突检测**、以及 **SoD/GRC 权限职责分离**——绝大多数是「相邻」，不是机关职责清单互审本体。第二轮英文检索详情见 **第 1.5 节国外专节**。

下面按：国内近款 → **国外专节** → 可借鉴算法 → 对本项目启示。

---

## 1. 同款或近款软件 / 系统

### 1.1 怎么读这一节

| 标签 | 含义 |
| --- | --- |
| **近款** | 场景接近：清单/职责/权责的结构化管理、比对、预警，但目标用户或输入形态不同 |
| **相邻** | 不做职责清单审核，但能力可类比（责任矩阵、制度冲突、角色重叠、文档抽取） |
| **内部实践** | 地方编办/城运等公开报道，未必是可采购的独立产品 |

---

### 1.2 国内近款（政务权责 / 履职清单）

#### （1）北大法宝「权责清单智能管理系统」— 近款

- **干什么**：面向部委到乡镇的行政权责清单，把权力事项与法规依据动态关联；可对事项名称、依据做核验补充、失效提醒、依据版本更新；数据可与「互联网+监管」中台汇聚。
- **和本项目像在哪**：都是「清单条目 + 依据核验 + 动态维护」，强调清单不能只是纸面。
- **不像在哪**：主战场是**行政权力事项与法规依据**，不是多部门 Word/PDF 职责表互相比对找「主责冲突」；也不是军区机关部门职责交叉审核工作台。
- **来源**：[北大法宝数字法治政府解决方案](https://gov.pkulaw.com/)；[系列产品介绍（微信）](https://mp.weixin.qq.com/s/6HZ81MkmRs867Oz2NqIW1g)

#### （2）WPS 智能文档「政务清单动态调整」/ 集团权责清单 — 近款（文档协同侧）

- **干什么**：权责清单标准化编制、多人协同编审、版本快照与差异比对、流程审批、向一网通办等系统同步；另有制度文件 AI 体检、集团权责清单协同与 AI 合规（条款冲突、权责模糊、越权提示等营销能力）。
- **和本项目像在哪**：**版本留痕、差异比对、协同审改、结构化字段**——正是审核平台的「材料接入与编审壳」；制度 AI 体检里「权责重叠 / 表述模糊」与本项目问题类型接近。
- **不像在哪**：公开材料偏**编制与发布协同**、办公套件生态；缺少公开、可核验的「多部门职责交叉金标评测」与军区式互审工作台细节；私有化/AI 能力多为商业加购，不等于开箱即用的交叉审核引擎。
- **来源**：[WPS 政务清单动态调整](https://365.wps.cn/content/a91b07dd6d4c4f10b5678117f6fc0ef7.html)；[制度文件 AI 体检](https://365.wps.cn/content/38cf4f6a197a47a5991ba02318a875c3.html)；[集团管控权责清单方案](https://365.wps.cn/content/eaf08b39133e4f788035a4a3cf4f9a0e.html)

#### （3）嵊州市委编办「履职事项清单智能化应用」— 近款（内部实践，很值得学流程）

- **干什么**：把乡镇履职事项清单结构化进库（关键词库），嵌进政务 OA；对部门下发文件做文字识别 + 算法比对，三色弹窗预警「违反清单」的内容，并显示关联条款；形成「清单界定—智能审核—动态优化」闭环。
- **和本项目像在哪**：**结构化清单 → 智能比对 → 预警 → 人工闭环**，与本项目主链路高度同构；强调清单是「活工具」不是静态文本。
- **不像在哪**：比对对象主要是**发文内容 vs 履职清单**（减负/定责），不是**多份部门职责清单两两交叉**；公开信息是地方实践报道，不是可买的标准产品规格书。
- **来源**：[浙江机构编制网报道（2025-09-16）](http://www.zjjgbz.gov.cn/art/2025/9/16/art_1229753022_853019.html)

#### （4）招远「城运智能助手」履职清单定责派单 — 近款（应用侧）

- **干什么**：履职清单结构化库 + 工单与职责智能关联；热线工单自动比对权责，生成责任认定与派单建议，全程留痕；用争议工单反向检视清单盲区。
- **和本项目像在哪**：把清单变成**可计算的定责规则**；「反向用业务数据校验清单」值得吸收进评测与知识校准。
- **不像在哪**：场景是**城市运行派单**，不是材料审核报告工作台。
- **来源**：[烟台招远报道](https://www.afzhan.com/news/detail/109432.html)

#### （5）宁波「智管优配」数字编办等机构编制数字化 — 相邻（编制侧预留）

- **干什么**：机构编制实名制、职能配置、监测预警、绩效评估；推进编办 AI（人员编制趋势、职能运行监测）；职能配置分析强调「这个部门管什么 / 这件事归谁管」，横向比对服务事项与监管事项清单差异。
- **和本项目像在哪**：与**编制表扩展、部门主数据、职能监测**同族；「三色预警、逻辑校验」可借鉴平台治理。
- **不像在哪**：公开重点是**编制资源与实名制数据**，不是职责条文语义交叉审核产品。
- **来源**：[宁波编办数字化建设](https://www.zjjgbz.gov.cn/art/2025/3/24/art_1229753022_851886.html)；[实名制数据管理办法](http://www.nbbb.gov.cn/art/2025/10/20/art_8343_633765.html)；[绍兴越城职能配置数字化探索（较早）](https://jgbz.sx.gov.cn/art/2021/7/13/art_1478857_58898905.html)

#### （6）灵境云「政境」等政务 AI — 相邻（权责矩阵能力点）

- **干什么**：政务知识库、智能派单等；公开案例提到住建局**权责矩阵**、自动检测职责交叉冲突、市民描述到责任科室映射。
- **和本项目像在哪**：明确写出「职责交叉冲突检测」——与本项目问题定义接近。
- **不像在哪**：公开页偏解决方案营销，缺少可复核的算法细节与评测；场景是政务服务派单而非清单互审报告。
- **来源**：[灵境云政务 AI](https://www.ljyun.cn/solution/gov)

#### （7）广西电网「权责清单智能识别助手」等企业治理 AI — 相邻

- **干什么**：公司治理权责清单 + 议案智能审核、上会依据问答等「AI+」工具矩阵。
- **启发**：企业治理里「权责清单 ↔ 议案应上会」联动，类似清单与业务动作挂钩；不是机关部门职责互审。
- **来源**：[国务院国资委转载](http://www.sasac.gov.cn/n4470048/n32559362/n34503500/n34503529/c34629619/content.html)

---

### 1.3 国外 / 通用责任矩阵与 GRC（相邻）

#### （8）RACI AI 审查工作流（ONES 等）— 相邻

- **干什么**：用 AI 扫 RACI 矩阵：每行至少有一个 Responsible、恰好一个 Accountable；标出缺失执行人、多个拍板人；**明确要求人确认，AI 不能自己定谁有权**。
- **和本项目像在哪**：问题类型同构——「没人主责 / 多人争主责」；「机器只提问、人拍板」与本项目硬约束一致。
- **不像在哪**：输入是已结构化的矩阵单元格，不是杂乱 Word/PDF 职责表；对象是项目角色，不是机关部门职责领域。
- **来源**：[ONES：How to Use AI to Review RACI Matrix](https://ones.com/blog/how-to-use-ai-to-review-raci-matrix-role-gaps-and-conflicts/)

#### （9）Agensi「RACI Matrix Builder」技能 / 开源 AgenRACI — 相邻（规则引擎味更浓）

- **干什么**：从任务描述建矩阵；十余条显式校验（缺口、重叠、一人多责等）；负载统计；开源 AgenRACI 把 Function / Permission / Authority 拆开，规则检查「单一拍板人、无矛盾授权」等。
- **启发**：把「可自动判死」的结构规则与「必须人审」的语义判断分开——本项目应同样分层。
- **来源**：[Agensi raci-matrix-builder](https://www.agensi.io/skills/raci-matrix-builder)；[jing-ny/agenraci](https://github.com/jing-ny/agenraci)

#### （10）smartGRC「AI Role Overlap Detector」— 相邻（权限角色重叠）

- **干什么**：对企业（常为 SAP）权限角色目录做两两相似度、近重复聚类，提出合并方案；人审后走迁移；强调 SoD（职责分离）校验。
- **启发**：「近重复聚类 → 建议合并 → 人审」流水线可直接映射到「近义职责条聚类 → 标重叠/遗漏候选」。
- **不像在哪**：比的是事务码/权限对象集合，不是中文职责叙述。
- **来源**：[smartGRC Role Overlap](https://smartgrc.eu/platform/ai-agents/role-overlap/)

---

### 1.4 本节小结：最接近的三个

| 排序 | 名称 | 一句话 |
| --- | --- | --- |
| 1 | 嵊州履职事项清单智能化应用 | 把履职清单嵌进 OA，对发文做智能比对与三色预警——流程骨架最像本项目「结构化清单 + 审核闭环」。 |
| 2 | 北大法宝权责清单智能管理系统 | 政务权责清单与法规依据的核验、失效提醒、动态管理——「清单条目可计算、可追溯」最近。 |
| 3 | WPS 政务/集团权责清单 + 制度 AI 体检 | 协同编审、版本差异、条款冲突/权责模糊提示——文档壳与冲突问题类型较近，但不是军区式互审产品。 |

> 国外侧「最接近的 3 个」见下方 **第 1.5.6 节**（问题形态最近 ≠ 可直接采购同款）。

---

## 1.5 国外专节（第二轮英文检索）

> **检索方向**：RACI AI conflict detection、responsibility matrix software、role/org duty overlap AI、policy document conflict detection、SoD / GRC access-role conflict、process mining responsibility、IBM / OpenText / ServiceNow / SAP / SailPoint 等。  
> **诚实总判**：仍**未找到**「多部门自然语言职责清单交叉智能审核」的真·同款商业产品。国外强项分三条线：**（A）RACI/组织问责结构校验**、**（B）政策文档语义冲突**、**（C）SoD/身份治理权限冲突**——（A）（B）问题像，输入不同；（C）名字都带 duty，其实是权限互斥，别当同款。

### 1.5.1 近款偏近：责任矩阵 / 组织问责（问题形态像）

#### （F1）Centercode Labs「RACI Reactor」— 近款（轻量工具）

- **干什么**：选 RACI/RAPID/DACI/RASCI，可手填或 AI 生成矩阵；跑 AI review 抓缺失角色、冲突分配、无人认领任务；导出 CSV/Markdown。
- **像**：直接做「缺拍板人 / 冲突分配」扫描。
- **不像**：项目任务×角色格子，不是机关 Word/PDF 职责表互审；偏免费实验室小工具，不是内网审核平台。
- **来源**：[RACI Reactor](https://labs.centercode.com/raci-reactor)

#### （F2）Agensi / Squillify / ARPS / Kanbai 等 RACI 校验器 — 近款（规则引擎）

- **干什么**：Agensi 用 V1–V13 机械校验（恰好一个 A、负载、缺陷分级与改法建议）；Squillify / Kanbai / ARPS 强调**确定性校验**——只判矩阵结构是否自洽，**不判「该不该是谁」**。
- **像**：与本项目「缺主责 / 多主责」硬规则一一对应；「机器不定权」写进产品边界。
- **不像**：要求输入已是矩阵；不做非结构化文档解析与跨部门语义近义。
- **来源**：[Agensi](https://www.agensi.io/skills/raci-matrix-builder)；[Squillify raci_validate](https://www.squillify.com/docs/skills/business.raci_validate)；[ARPS checker](https://arps.cc/en/tools/raci-matrix-checker/)；[Kanbai](https://kanbai.app/tools/raci)

#### （F3）Functionly OrgPilot / PROMIVO Org Accountability / TAOM Process Studio — 近款（组织设计）

- **干什么**：Functionly 用 AI 找角色**重叠、真空、role creep**并给改法；PROMIVO 专查「没人管 / 两人抢 / 单点不可替 / 没人拍板」；TAOM 把组织做成可查询模型，预制「无 A / 多 A」等问题。
- **像**：问题清单几乎就是本项目审核意见类型（重叠、遗漏、无主责）。
- **不像**：面向企业组织设计/HR 场景，输入是角色说明与工作地图，不是多份机关职责清单材料包与报告工作台；多为 SaaS。
- **来源**：[Functionly](https://www.functionly.com/features/data-integrations-ai-templates)；[PROMIVO](https://promivo.app/agents/org-accountability-agent)；[TAOM](https://taom.ai/org-chart-responsibility-raci/)；综述：[AI Org Design Tools 2026](https://peoplemanagingpeople.com/tools/best-ai-org-design-tools/)

#### （F4）ServiceNow — 相邻（平台有 RACI 用法，无同款审核产品）

- **干什么**：公开文档里大量是**治理角色表**（AI steward / asset owner 等）和顾问写的 RACI 模板；AI Control Tower 管的是 AI 资产治理，不是职责清单互审。
- **结论**：大厂名字常被问到，但**检索不到**「ServiceNow RACI conflict detection」类成品模块可对标本项目；属相邻平台能力，不是同款。
- **来源**：[ServiceNow AI 管理角色](https://www.servicenow.com/docs/r/intelligent-experiences/platai-roles-responsibilities-ai-admin.html)；[第三方 AI Control Tower + RACI 说明](https://ngenioussolutions.com/blog/servicenow-ai-control-tower-guide/)

---

### 1.5.2 近款偏近：政策 / 制度文档冲突（材料形态像）

#### （F5）Leena AI「Policy Conflict Analysis」（Beta）— 近款（跨文档冲突）

- **干什么**：对知识库已发布政策做「健康检查」；**段落级**互相比对，标严重度；冲突类型含数值矛盾、流程矛盾、适用范围矛盾、一般规则 vs 例外未写清等；强调 AI 找问题，**不裁决哪份政策优先**。
- **像**：多份材料交叉找「说法打架」+ 点到具体段落 + 人审闭环——与本项目报告形态接近。
- **不像**：比的是 HR/企业政策知识库，不是部门职责主责矩阵；且偏 SaaS 知识库产品。
- **来源**：[Conflict Analysis 文档](https://docs.leena.ai/docs/conflict-analysis-beta)

#### （F6）Procurize AI Document Analysis — 近款（文内 + 跨文冲突）

- **干什么**：自动检出单篇内部不一致、与知识库其他公开文档冲突；引用原句、跳转片段、给改写建议；结果跟文档版本绑定。
- **像**：证据引用、跨文冲突、修订后再跑——可映射到审核报告与版本复核。
- **不像**：通用政策/协议一致性，不是「部门×事项×责任类型」结构化互审。
- **来源**：[Procurize 文档分析](https://docs.procurize.ai/how-to-use-ai-document-analysis/)；[产品页](https://www.procurize.ai/platform/ai-document-analysis/)

#### （F7）开源示范：agentic-compliance-auditor — 相邻（实现套路可抄）

- **干什么**：政策/控制库版本感知比对；**规则优先、AI 辅助**；带引用的 typed findings、评审任务、审计日志。
- **启发**：与 PRD「规则 + 模型 + 人审 + 证据」同构；作者自陈非生产合规引擎。
- **来源**：[GitHub](https://github.com/cherryaugusta/agentic-compliance-auditor)

---

### 1.5.3 相邻（别当同款）：SoD / GRC / 身份治理

名字里常有 duty / responsibility / conflict，**比的是系统权限能否同时授予同一个人**，不是「两个处室职责条文是否抢管同一件事」。

| 产品 | 一句话 | 来源 |
| --- | --- | --- |
| **SAP Access Control（GRC）** | 用规则集做 SoD / 关键操作风险分析、仿真整改、缓解控制 | [SAP Learning：Access Control](https://learning.sap.com/courses/exploring-the-fundamentals-of-sap-system-security/describing-sap-access-control_d8e2aac1-e2ff-4d2e-ae86-d06fcfaa1f85)；[Ruleset 说明](https://blog.sap-press.com/rulesets-in-sap-access-control) |
| **IBM Security Verify Governance** | SoD 风险建模（活动/权限冲突）；可外挂 SAP GRC 做检查 | [IBM SoD 文档](https://www.ibm.com/docs/en/sig-and-i/10.0.1?topic=model-segregation-duties-sod-specific-type-risk)；[与 SAP 集成 PDF](https://www.ibm.com/support/pages/system/files/inline-files/ISVG-SAP_TechnicalOverview.pdf) |
| **OpenText Identity Governance** | SoD 策略持续检出违规、建案、审批/补救 | [OpenText SoD](https://docs.microfocus.com/doc/2131/25.3/user_guide_understanding_sods) |
| **SailPoint SoD + Role Mining** | 两列访问列表互斥；Role Discovery 从图聚类挖角色 | [SailPoint SoD](https://documentation.sailpoint.com/saas/help/sod/index.html)；[Role Discovery](https://documentation.sailpoint.com/saas/help/ai/access_modeling/discover_roles.html) |
| **smartGRC Role Overlap**（前文已述） | 权限角色近重复聚类与合并建议 | [smartGRC](https://smartgrc.eu/platform/ai-agents/role-overlap/) |

**可借**：互斥规则库、检出→缓解控制→人审、合并前再查冲突。  
**别照搬**：把机关职责审核做成权限 GRC；数据对象（事务码/权限）与职责短句完全不同。

---

### 1.5.4 相邻：流程挖掘里的责任 / SoD

- **Disco（Fluxicon）**等可用过滤器查「同一资源是否做了互斥活动对」（四眼原则落地检查）——查的是**事件日志里真实谁干了什么**，不是审职责文件写了什么。  
- 学术上流程挖掘有「组织/资源视角」（谁参与、如何分角色），Disco/Celonis 等偏控制流与绩效。  
- **来源**：[Disco 查 SoD](https://fluxicon.com/blog/2014/03/how-to-check-segregation-of-duties-with-disco/)；[流程挖掘视角综述](https://www.mdpi.com/2079-9292/10/4/451)  
- **对本项目**：中长期若有「工单/公文流转日志」，可做「纸面职责 vs 实际承办」对照；**首期没有这类日志就别当主路径**。

---

### 1.5.5 国外算法与产品对本项目的启示（专表）

| 建议吸收 | 来自 | 落法 |
| --- | --- | --- |
| 结构规则可开关、结论确定性可复现 | Squillify / Kanbai / Agensi | 「缺主责/多主责」做成纯函数规则包，与 LLM 输出分开存 |
| 冲突分型 + 严重度 | Leena（数值/流程/范围/例外未写清） | 审核意见类型表可参考其 T1–T5 思路改写成职责域标签 |
| 段落/片段级引用 | Leena、Procurize | 报告每条意见绑原文锚点；改完再跑 |
| 规则优先、AI 辅助、评审任务 | agentic-compliance-auditor | 与平台编排、工作台状态机对齐 |
| 组织问责问题清单 | Functionly / PROMIVO / TAOM | 产品验收用例：真空、双主、无拍板 |
| SoD「互斥对 + 缓解控制」思想 | SAP / SailPoint / IBM | 仅用于「允许共管白名单 / 例外审批」配置，不迁权限模型 |

| 建议别照搬 | 原因 |
| --- | --- |
| 整套 SAP/IBM/SailPoint SoD 产品 | 对象是权限，不是职责条文；且多为外网/企业套件 |
| ServiceNow 当「有同款模块」 | 公开材料主要是治理 RACI 模板，不是清单互审引擎 |
| 公有云 RACI Reactor 一类助手直连 | 违反内网约束；可借规则思想，不借托管服务 |
| 流程挖掘当首期主能力 | 缺事件日志则无米下锅 |

---

### 1.5.6 国外最接近的 3 个点（回报用）

| 排序 | 名称 | 一句话 | 标签 |
| --- | --- | --- | --- |
| 1 | **Leena AI Policy Conflict Analysis** | 多份政策**段落级**互相比对、分级冲突、人审消解——跨文档「说法打架」形态最近。 | 近款（政策域） |
| 2 | **Functionly / PROMIVO 类组织问责 AI** | 专找职责重叠、真空、双主、无拍板——**问题类型**与本项目审核意见几乎同构。 | 近款（组织设计） |
| 3 | **Agensi / Squillify 等 RACI 结构校验** | 缺 R / 多 A 等硬规则、机器不定权——可直接翻译成缺主责/多主责规则包。 | 近款（矩阵规则） |

> 若用户问「大厂有没有」：SAP/IBM/OpenText/SailPoint 有的是 **SoD 权限冲突**（相邻）；ServiceNow 未见同款互审模块。不要把 SoD 说成职责清单同款。

---

## 2. 可借鉴的算法、论文与开源实现

### 2.1 结构规则层（先做「死规则」，再上语义）

**做法**：把职责条目规范化为「部门 × 事项 × 责任类型（主责/协办/配合等）」后，用确定性规则扫描：

- 同一事项：**0 个主责** → 遗漏/真空；**≥2 个主责** → 重叠/争主（除非白名单允许共管）。
- 对应 RACI 文献与产品共识：**至少 1 个 R、恰好 1 个 A**；AI 只标问题，不定权威。

**开源/产品参照**：AgenRACI 规则集；ONES RACI AI 审查清单。  
**对本项目**：首期「交叉复核」里，结构规则应作为**高可信、可解释**的第一道闸，误报低于纯向量/纯大模型。

---

### 2.2 语义近义 / 近重复挖掘（找「说法不同、管的是一件事」）

**做法**：

1. 将职责短句向量化（句向量模型，如 Sentence-Transformers 系）。
2. 用余弦相似度做**释义挖掘（paraphrase mining）**或**社区聚类（community detection）**，把高相似职责条聚成簇。
3. 簇内若跨多个部门且责任类型冲突 → 推给规则层/大模型研判。

**开源参照**：

- [Sentence-Transformers paraphrase mining / community_detection](https://github.com/huggingface/sentence-transformers/blob/main/sentence_transformers/util/retrieval.py)
- [快速聚类示例](https://github.com/huggingface/sentence-transformers/blob/main/examples/sentence_transformer/applications/clustering/fast_clustering.py)

**产品类比**：smartGRC 对角色目录的两两相似度与近重复簇。  
**注意**：纯相似度会把「指导」与「承办」、上下游分工误报成重叠——必须叠领域词典、责任类型、白名单与人工改判。

---

### 2.3 流程/组织视角的角色不一致检测（NLP + 组织名录）

**论文**：*Detecting Role Inconsistencies in Process Models*（ECIS；马斯特里赫特大学公开 PDF）

- **做法概要**：从活动文本里用句法分析抽主语 → 用**组织实体目录**过滤出真角色 → 与流程图上挂的角色比对 → 发现模糊、冗余、缺失角色。
- **在电信公司真实流程库上做了定量评估**（文中称 282 条活动）。
- **来源**：[PDF](https://cris.maastrichtuniversity.nl/ws/portalfiles/portal/37679869/RoleInconsistency_ECIS.pdf)

**对本项目**：核心可迁移点不是 BPMN，而是——**先有权威部门名录，再从自然语言里抽「谁」并做集合对应**；职责清单拆条后，部门挂接应走同一套主数据，而不是靠模型自由发挥部门名。

---

### 2.4 知识图谱 / 本体上的冲突与规范冲突

| 方向 | 要点 | 链接 |
| --- | --- | --- |
| 规范冲突本体 | 用语义网语言表达义务/禁止，检测「同时必做又禁止」等冲突，并可指到冲突来源公理 | [EUMAS 论文 PDF](https://homepages.abdn.ac.uk/f.guerin/pages/EUMAS08.pdf) |
| 组织知识模型 OKM | 统一 Organisation/Unit/Role/Function/Task + `responsibleFor` 等关系，**每条关系带证据与时效** | [OKM Specification](https://github.com/OKM-OrgKnowledgeModel/OKM-Specification) |
| 制度合规审查专利思路 | 抽条款要素 → 库内相似条款 → 冲突/从属/合法性融合预警（减少纯人工建图谱滞后） | [制度文件合规性审查方法](https://www.xjishu.com/zhuanli/55/202511323581.html) |
| 金融合规图谱（相邻） | 规则语义检索 + 数值/逻辑约束冲突 + 可解释报告 | [专利 CN121457588B](https://patents.google.com/patent/CN121457588B/zh) |

**对本项目**：图谱适合表达「部门—事项—责任类型—依据—版本时间」；冲突检测优先用**显式关系与规则**，大模型只做候选与解释。证据边（出处页码/单元格）与本项目「点回原文」一致。  
**别照搬**：完整 OWL 规范推理、城市规划式空间冲突图谱——建设成本高，首期过重。

---

### 2.5 访问控制里的 Role Mining / 职责分离（SoD）— 借思想不借场景

- 学术上大量「角色挖掘 + Separation of Duty」研究（如 MDPI *RMO_SODSDA*、ICISS 等）处理的是**权限互斥**，不是机关职责条文。
- **可借**：互斥约束、最小权限、「合并前先查冲突」的审查顺序（smartGRC 合并前查 SoD 同理）。
- **别照搬**：把职责审核做成权限角色挖掘产品。

---

### 2.6 文档表格与版面抽取（合规材料接入的地基）

职责清单常见于 Word/PDF/扫描件表格——**抽错表，后面全错**。

| 工具/技术 | 特点 | 链接 |
| --- | --- | --- |
| **Docling**（IBM 开源） | 版面 + TableFormer 表结构；本地可跑；输出结构化文档 | [docling.ai](https://docling.ai/)；[技术报告](https://arxiv.org/html/2408.09869v4) |
| **PaddleOCR PP-Structure / V3** | 中文文档强；版面、表格、阅读顺序；可私有化 | [PaddleOCR 3.0 报告](https://arxiv.org/html/2507.05595)；[PP-Structure 表格说明](https://raw.githubusercontent.com/PaddlePaddle/PaddleOCR/main/ppstructure/table/README_ch.md) |
| **Camelot** | PDF 表专用；lattice/stream/ml；单元格置信度 | [GitHub](https://github.com/camelot-dev/camelot/) |
| 合规抽取治理要点 | **溯源**（字段↔页/框）≠ **审计**（谁改过）≠ **治理**（谁可持有）；抽取与决策分层 | [ImageToTable 文](https://imagetotable.ai/blog/compliance-document-extraction-apis)；[治理清单](https://trueocr.app/building-a-governance-checklist-for-ai-driven-document-extra) |

**对本项目**：解析层必须保留**页码/表格区域/单元格坐标 + 置信度**；低置信强制进人审队列；抽取模型与「是否判定重叠」的决策层拆开——与 PRD 证据链一致。

---

### 2.7 本节最值得借鉴的三个技术点

1. **责任结构硬规则**（缺主责 / 多主责，对标 RACI 的缺 R / 多 A）——高解释性、宜做第一道闸。  
2. **句向量近义聚类 + 人工/规则复核**——专打「说法不同、实为一事」的交叉重叠。  
3. **版面/表格结构化抽取 + 字段级溯源框**（Docling / PaddleOCR 等内网可部署路线）——保证报告能点回原文。

（加分项：组织主数据约束下的角色/部门实体对齐；图谱上的证据边与版本时效。）

---

## 3. 对本项目的启示

### 3.1 建议吸收进平台的

| 能力 | 从哪学 | 怎么落 |
| --- | --- | --- |
| 清单结构化入库 + 关键词/事项库 | 嵊州、招远 | 解析后统一成「部门-事项-责任类型-原文锚点」 |
| 版本快照与差异比对 | WPS 清单编审 | 材料版本登记、改判前后对比 |
| 三色/分级预警与闭环 | 嵊州、宁波编办数据质控 | 工作台状态机：检出→复核→退回→关闭 |
| 结构规则优先于大模型 | RACI / AgenRACI | 重叠/遗漏的「硬伤」先规则，语义歧义再模型 |
| 近义职责聚类 | Sentence-Transformers、smartGRC | 向量召回候选，规则+LLM 定级，人确认 |
| 证据链三层 | 合规抽取治理文 | 溯源框、审计日志、权限治理分开做 |
| 反向用业务校验清单 | 招远争议工单 | 中长期：用真实争议案例校准规则与金标 |
| 部门主数据唯一 | 编办数字化、OKM | 职责与未来编制表挂同一组织目录 |
| AI 只提问不定权 | ONES RACI 文、Squillify/Kanbai | 产品文案与流程写死：系统建议 ≠ 正式定责 |
| 跨文档冲突分型 + 片段引用 | Leena、Procurize | 意见类型与原文锚点设计可对标 |
| 组织问责验收用例 | Functionly / PROMIVO / TAOM | 用「真空/双主/无拍板」做金标场景 |

### 3.2 建议别照搬的

| 别照搬什么 | 为什么 |
| --- | --- |
| 整套「互联网+监管 / 一网通办」权责事项中台 | 业务对象是行政权力事项与对外办事，不是军区部门职责互审 |
| 把产品做成「上传一下出报告」的单点小工具 | 与已拍板的平台底座方向冲突；近款里文档协同/知识库底座反而说明平台感必要 |
| 公有云大模型 RACI 聊天式审查 / RACI Reactor 托管 | 违反完全内网约束；国外工具默认外网助手 |
| SAP/IBM/SailPoint/OpenText 整套 SoD·身份治理 | 数据模型是权限对象，不是职责条文；名字带 duty 也不是同款 |
| 把 ServiceNow 当成已有同款模块 | 公开材料主要是治理 RACI 模板，未见职责清单互审引擎 |
| 重型 OWL 规范推理 / 多规冲突空间图谱 | 首期投入过大，收益不确定 |
| 让 AI 自动指定「谁该主责」并当正式意见 | 国内外成熟做法都强调人确认；本项目也不进正式发文 |

### 3.3 产品定位一句话

公开市场上：国内近款在「政务权责/履职清单数字化与比对」和「制度冲突体检」；**国外近款在「政策跨文冲突 + 组织问责/RACI 结构校验」，相邻在「SoD/GRC 权限冲突」**；算法近邻仍是「硬规则 + 语义近重复 + 文档表抽取」。  
本项目应做成：**内网平台上的「多源职责材料解析 → 结构规则 + 语义聚类 + 图谱关系 + 大模型研判 → 人审工作台 → 带证据报告」**，而不是再做一个权责事项公示系统、通用 RACI 生成器，或权限 SoD 套件。

---

## 4. 检索说明与局限

- **检索渠道**：公开网页、产品页、地方编办报道、论文 PDF、开源仓库、专利摘要；第二轮补英文产品文档与 GRC/SoD 厂商页；**未做**付费标书库、未登录的招投标全文、未授权的内部军工/涉密系统调研。
- **可能漏掉的**：军队/保密单位定制系统、未公开的省级编办平台模块、仅标书出现的「职责交叉智能分析」厂商能力；部分企业组织设计 SaaS 需登录才能看清算法细节。
- **营销水分**：部分「AI 检测权责冲突」仅出现在解决方案文案，**未见到可复核评测集或开源实现**——文中已标为相邻/待核验。
- **SoD 易混**：国外「duty conflict」多数指权限职责分离，**不等于**部门职责条文交叉审核。
- **时间**：正文判断以 **2026-11-29（Asia/Shanghai）** 检索快照为准（含同日第二轮英文检索）；链接失效或产品改版后需复检。

---

## 5. 主要来源速查

**国内与通用**  
1. https://gov.pkulaw.com/  
2. https://mp.weixin.qq.com/s/6HZ81MkmRs867Oz2NqIW1g  
3. https://365.wps.cn/content/a91b07dd6d4c4f10b5678117f6fc0ef7.html  
4. https://365.wps.cn/content/38cf4f6a197a47a5991ba02318a875c3.html  
5. http://www.zjjgbz.gov.cn/art/2025/9/16/art_1229753022_853019.html  
6. https://www.afzhan.com/news/detail/109432.html  
7. https://www.zjjgbz.gov.cn/art/2025/3/24/art_1229753022_851886.html  
8. https://www.ljyun.cn/solution/gov  
9. https://ones.com/blog/how-to-use-ai-to-review-raci-matrix-role-gaps-and-conflicts/  
10. https://www.agensi.io/skills/raci-matrix-builder  
11. https://github.com/jing-ny/agenraci  
12. https://smartgrc.eu/platform/ai-agents/role-overlap/  
13. https://cris.maastrichtuniversity.nl/ws/portalfiles/portal/37679869/RoleInconsistency_ECIS.pdf  
14. https://github.com/OKM-OrgKnowledgeModel/OKM-Specification  
15. https://docling.ai/ · https://arxiv.org/html/2408.09869v4  
16. https://arxiv.org/html/2507.05595 · PaddleOCR PP-Structure  
17. https://github.com/camelot-dev/camelot/  
18. https://github.com/huggingface/sentence-transformers  
19. https://imagetotable.ai/blog/compliance-document-extraction-apis  

**国外专节（第二轮）**  
20. https://labs.centercode.com/raci-reactor  
21. https://www.squillify.com/docs/skills/business.raci_validate  
22. https://arps.cc/en/tools/raci-matrix-checker/  
23. https://kanbai.app/tools/raci  
24. https://www.functionly.com/features/data-integrations-ai-templates  
25. https://promivo.app/agents/org-accountability-agent  
26. https://taom.ai/org-chart-responsibility-raci/  
27. https://docs.leena.ai/docs/conflict-analysis-beta  
28. https://docs.procurize.ai/how-to-use-ai-document-analysis/  
29. https://github.com/cherryaugusta/agentic-compliance-auditor  
30. https://learning.sap.com/courses/exploring-the-fundamentals-of-sap-system-security/describing-sap-access-control_d8e2aac1-e2ff-4d2e-ae86-d06fcfaa1f85  
31. https://www.ibm.com/docs/en/sig-and-i/10.0.1?topic=model-segregation-duties-sod-specific-type-risk  
32. https://docs.microfocus.com/doc/2131/25.3/user_guide_understanding_sods  
33. https://documentation.sailpoint.com/saas/help/sod/index.html  
34. https://fluxicon.com/blog/2014/03/how-to-check-segregation-of-duties-with-disco/  
35. https://www.servicenow.com/docs/r/intelligent-experiences/platai-roles-responsibilities-ai-admin.html  
 
