# 职责审核联调勾选清单

本地约定：API `8001`（完整职责路由；旧 `/batches*` 已标废弃），职责前端 `5173`（`duty.html`），WeKnora 前台 `5174`。若本机还有旧进程占着 `8000`，联调不要打 `8000`。

## 主链（P5）

页面入口：`duty.html`（或壳里职责审核菜单）。「材料与联审」路由是 `?page=batches`；组织名录是 `?page=scenes`（`?page=org` 会自动转到 scenes）。

1. 组织名录：导入组织结构  
2. 材料与联审：按部门上传，或「一键导入样例」；勾选 ≥2 份材料开联审  
3. 审核工作台：跑交叉联审 → 人审（至少一条带理由）  
4. 报告中心：定稿并校验哈希  
5. （可选）难定责查询  

自动化：
- `tests/e2e/test_duty_happy_path.py::test_duty_happy_path_create_org_upload_review_finalize_report`
- `tests/test_duty_materials_reviews_api.py`

## 增强（P7～P9）

打开 `duty.html?page=improve`：

1. 无出处提出建议 → 应失败闸门  
2. 有出处提出 → 拒绝一次（正式规则不变）→ 再接受一次  
3. 联审驳回覆盖类问题 →「从经验生成建议」→ 不点接受再审行为不变  
4. 接受飞轮建议后覆盖项收回  
5. 登记工作主题；有规则标已覆盖，无规则是缺口  
6. 停用一条经验后，相关待确认建议作废  

自动化：`tests/e2e/test_duty_happy_path.py::test_duty_happy_path_suggest_flywheel_topics`

## 回归命令

```text
pytest -q -k duty_
```
