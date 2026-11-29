# 本地开发（Windows）

**目录：** `D:\project\comp`  
**仓库：** https://github.com/zpy807/comp  

## 1. 克隆

```powershell
mkdir D:\project\comp -Force
cd D:\project
git clone https://github.com/zpy807/comp.git comp
cd D:\project\comp
```

## 2. 本地 Cursor Agent Worker

```powershell
cursor agent login
cursor agent worker start
```

在 Project **comp** 中，后续任务选择在该 **本地 worker** 执行（与 checkout 同机）。

## 3. Git 与 Project Context

- 重要文档变更：在本目录 `git commit` 并 `git push`。
- Cursor [Project Notes](cursor.agent://project/notes) / [Library](cursor.agent://project/context) 仍可协作；以 Git 为准。