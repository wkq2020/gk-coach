---
description: 显式导出私人全量备份，或恢复到新的空数据目录
---

处理私人备份：$ARGUMENTS

导出前说明文件包含档案、成绩、作答、批注和排程，确认后用 `export_private_backup`，不得上传。恢复前建议设置全新的 `GK_COACH_DATA_DIR` 并启动新会话；取得准确 `RESTORE` 确认后调用 `restore_private_backup`。工具会拒绝覆盖非空数据库。
