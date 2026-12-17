---
description: 根据粘贴资料生成资料分析题或知识考点题，附逐字证据并校验
---

处理 AI 出题任务：$ARGUMENTS

调用 `gk-question-generator` Skill。若参数包含 `question_generation` 任务目录，先读取 manifest、专用规则和 evidence 契约，领取任务后按模式和目标难度生成 `completed.md` 与 `evidence.json`，第二轮从题干重新求解并逐题填写 `quality_check`，再使用专用 Skill 给出的绝对路径运行 complete 校验；不要猜测工作目录下的脚本位置。若脚本缺失，提示重新安装匹配版本的插件，不得手工修改任务状态。资料不足以支持题量或难度时使用 insufficient，不得硬凑、静默降级或使用资料外事实。没有任务目录时，引导用户先在 Web“AI 出题”粘贴资料并明确确认转发。不得直接写数据库或把生成题标为真题、官方答案。完成后引导用户回 Web 预览并确认导入。
