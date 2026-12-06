---
description: 查看成绩、正确率、速度、复习任务和再测保持率
---

生成学习仪表盘：$ARGUMENTS

调用 `get_progress`，必要时补充 `get_weakness_report(create_plan=false)`。聚焦少量可完成任务以及正确率、速度、重复错误减少和再测保持率，不制造学习时长虚荣指标。无足够样本时如实显示数据不足。

如果用户明确要求打开 Web 图形界面，从当前源码目录或 managed 插件目录运行 `python server/dashboard.py --open` 作为后台任务，把启动时打印的带令牌 URL 提供给用户。服务只绑定 127.0.0.1，不修改端口或关闭令牌，不上传数据。需要指定数据目录时使用 `GK_COACH_DATA_DIR` 或 `--data-dir`。
