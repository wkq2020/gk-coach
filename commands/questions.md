---
description: 合法导入或检索国考/省考行测题库，保留出处和答案冲突
---

处理用户请求：$ARGUMENTS

使用 gk-coach Skill。导入时确认 JSON/JSONL/CSV/Markdown 文件由用户合法取得，并提供来源、使用说明和许可；调用 `import_questions`。检索调用 `search_questions`，展示来源、答案性质、冲突版本和未核实状态。不得把 AI 分析冒充标准答案，不得自动抓取第三方题库。
