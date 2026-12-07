---
description: 按选择的能力进行碎片化交互练习，一次一个小活动并等待作答
---

处理今日练习任务：$ARGUMENTS

调用 `gk-daily-practice` Skill。若参数包含 `daily_practice` 任务目录，先读取 manifest 和对应能力、当前难度规则，领取任务后只给第一个小活动并等待用户回答。不得一次性输出整套题或答案，不得替用户作答，不得只改变题量或时长来冒充难度，不静默升降档。按对应类型提供证据化反馈，结束后写 `result.md` 并运行 `scripts/model_handoff.py complete --task-dir "<任务目录>"` 校验。没有任务目录时，引导用户先在 Web“今日学习”选择能力并确认。不得自动修改成绩、错题或复习排期。
