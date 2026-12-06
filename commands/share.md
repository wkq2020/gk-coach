---
description: 预览并导出 Git 友好公开知识包目录或 ZIP
---

分享知识：$ARGUMENTS

先用检索工具帮助用户明确选择卡片和可再分发题目，再调用 `preview_knowledge_pack_export`。展示文件、数量、许可、缺失来源、敏感信息、自定义知识点和私人数据排除情况。个人批注只能逐卡片明确选择。候选题包含答案时，展示 `available_answer_versions` 的答案性质、版本与来源（完整答案和解析由用户在本地题库核对），让用户逐项选择有权公开的 `include_answer_ids`；显式空数组表示不导出答案，未选择版本保留在本地。使用相同选择重新预览并取得令牌，得到用户确认后调用 `export_knowledge_pack`。不得自动上传、公开或 git push。
