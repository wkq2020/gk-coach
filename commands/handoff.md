---
description: 领取并完成本地模型任务包，支持转换、答疑、错因分析与学习教练
---

处理模型任务：$ARGUMENTS

调用 `gk-model-handoff` Skill。若任务为 `question_generation`，改用专用 `gk-question-generator` Skill；若任务为 `daily_practice`，改用专用 `gk-daily-practice` Skill。若参数包含其他 model-tasks 任务目录，先读取 manifest、规则和结果契约，再分块处理并使用专用 Skill 给出的绝对路径运行 claim/complete 校验；若脚本缺失，提示重新安装匹配版本的插件，不得手工修改任务状态。错题任务包含 `required_asset_refs` 时，先提示用户选择支持图像处理的模型，实际读取图片后再分析；不支持时明确降级。文档任务包含 `required_visual_asset_refs` 时必须实际读取全部图片并填写 visual-review.md，扫描页不能降级为纯文本猜测完成。没有任务目录时，说明应先在 Web 失败预览或“错题分析”页生成任务包。不要直接写数据库或宣称未经校验的结果已完成。
