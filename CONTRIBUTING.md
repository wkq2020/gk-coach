# 贡献指南

1. 提交前运行 `python -m unittest discover -s tests -v`、`node --check web/app.js`、`node --test tests/web_copy_test.js tests/web_theme_test.js tests/web_batch_conversion_test.js`、`python scripts/validate_pack.py examples/public-pack` 和 `python scripts/build_plugin.py`。修改 MCP 时另外运行 `python tests/mcp_sdk_smoke.py` 与 `python tests/mcp_e2e.py`。
2. 修改 MCP schema 时同步更新实现、Skill/命令、数据规范和集成测试。
3. 新增学习逻辑必须附已知结果测试；知识包变更必须覆盖幂等、冲突、隐私和回滚。
4. 不提交 `.env`、数据库、备份、私人导出、日志、凭据或未授权题目资源。
5. 知识卡片和题目贡献须说明作者、来源、许可、答案性质与人工复核状态。AI 内容不得标为官方答案或真题。
6. 真实推送、公开仓库和 Release 由维护者明确决定；插件不得代替用户执行。
7. 安全问题不要放入公开 issue，按 `SECURITY.md` 报告。
