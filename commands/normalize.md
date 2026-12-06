---
description: 将自由格式 Markdown 题库预处理并复核为可导入结构
---

预处理用户指定的文件：$ARGUMENTS

调用 `gk-markdown-normalizer` Skill。先运行规则预处理器，读取 report/candidates，再按证据补全缺失字段。保留原文件与行号，不猜考试类型、真题身份或答案性质。完成后必须再次预览，只有用户明确确认才能导入数据库。
