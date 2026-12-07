---
description: 根据粘贴资料生成资料分析题或知识考点题，附逐字证据并校验
---

处理 AI 出题任务：$ARGUMENTS

调用 `gk-question-generator` Skill。若参数包含 `question_generation` 任务目录，先读取 manifest、专用规则和 evidence 契约，领取任务后按模式和目标难度生成 `completed.md` 与 `evidence.json`，再运行 `scripts/model_handoff.py complete --task-dir "<任务目录>"` 校验。资料不足以支持题量或难度时使用 insufficient，不得硬凑、静默降级或使用资料外事实。没有任务目录时，引导用户先在 Web“AI 出题”粘贴资料并明确确认转发。不得直接写数据库或把生成题标为真题、官方答案。完成后引导用户回 Web 预览并确认导入。
