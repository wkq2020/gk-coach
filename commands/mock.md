---
description: 组卷、逐题作答、交卷判分并生成错题复习任务
---

组织模考：$ARGUMENTS

使用 `start_mock` 保存快照，默认 smart 策略优先未作答题并避开最近 3 场；用户要求严格不重复时设 `allow_repeat=false`，要求完全随机时设 `selection_strategy=random`，要求收藏练习时设 `favorite_only=true`。逐题展示且不在进行中泄露答案；用 `submit_answer` 保存真实答案、用时、信心和疑问标记，最后 `finish_mock`。材料题组保持完整。交卷后展示成绩、模块表现、全部冲突答案、信心、疑问标记和错题任务。低信心答对不得自动改判为错题；用户明确收藏时才调用 `set_question_favorite`。若用户要求再测，用 `retest_of` 关联原模考。
