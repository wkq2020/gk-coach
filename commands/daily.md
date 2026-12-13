---
description: 按选择的能力进行碎片化交互练习，一次一个小活动并等待作答
---

处理今日练习任务：$ARGUMENTS

调用 `gk-daily-practice` Skill。若参数包含 `daily_practice` 任务目录，先读取 manifest 和对应能力、当前难度规则，领取任务后只给第一个小活动并等待用户回答。不得一次性输出整套题或答案，不得替用户作答，不得只改变题量或时长来冒充难度，不静默升降档。按对应类型提供证据化反馈，chunks/ 中的近期已练活动仅用于避免直接重复，用户明确复习时允许重复。含活动历史版本的新任务结束时写 `result.md` 和 `activities.json`，登记实际活动的短标签、准确题干或材料、训练重点及可选来源，不写用户原始作答；再运行 `scripts/model_handoff.py complete --task-dir "<任务目录>"` 校验。用户询问练习历史时使用 `list_daily_practice_history`，不要凭会话记忆编造。没有任务目录时，引导用户先在 Web“今日学习”选择能力并确认。不得自动修改成绩、错题或复习排期。
