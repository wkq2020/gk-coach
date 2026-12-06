# gk-coach 公考学习助手

本地优先、来源可追溯的公考学习工具：将题库管理、行测模考、错题练习、收藏、间隔复习和 AI 辅助学习整合到一个工作台。

**Kimi Code 插件 + 本地 Web 界面 + SQLite。** 核心学习功能离线可用，不需要额外模型 API Key，也不附带第三方商业真题。

> 支持国考、省考、选调生、公务员遴选、事业单位及自定义考试的客观题。申论只提供概括与表达练习，不提供官方评分。
>
> 不熟悉编程环境？请先看 [新手安装与使用指南](docs/beginner-installation.md)。

## 核心功能

| 场景 | 功能 |
| --- | --- |
| 题库导入 | JSON、JSONL、CSV、Markdown；文件多选、文件夹选择和拖放；预览确认后导入 |
| AI 文档转换 | 自由格式文本批量转换；DOC、DOCX、PDF 单文件转换；保留来源和图片 |
| 题库管理 | 来源筛选、逐题/按来源删除、归档恢复、分页跳转、批量修改题目性质和考试分类 |
| 模考训练 | 新题优先、近期避让、材料题组完整抽取、逐题保存、刷新恢复、倒计时和交卷解析 |
| 考试分类 | 国考、省考等固定分类；其他考试通过具体名称二级下拉精确组卷 |
| 错题与收藏 | 错题隐藏/恢复、退出错题重点训练、普通题库仍可抽取；独立收藏与收藏练习 |
| 学习反馈 | 作答信心、疑问标记、用时、答案版本、薄弱点证据和再测保持率 |
| 长期积累 | SM-2 类知识卡片、八类碎片化交互练习、粘贴资料 AI 出题 |
| 分享与备份 | 公开知识包目录/ZIP、冲突预览、私人全量备份与空库恢复 |

## 工作方式

```text
本地题库或学习记录
  → 本地规则校验与任务分块
  → 用户明确交给当前 Kimi 会话处理
  → 生成候选题目、分析或学习反馈
  → 本地契约校验
  → Web 再次预览
  → 用户确认后写入数据库
```

Web 不直接调用模型 API。模型不能直接写题库、修改成绩或安排复习；AI 生成题固定标记为“模拟题 + AI 答案”。完成任务保存结果及证据哈希，事后变化会失效并需重新校验；通用导入也会复核 AI 出题专属约束。契约通过只表示结构和证据符合要求，事实、计算、OCR 和答案仍需人工复核。

## 环境要求

- Kimi Code
- Python 3.11+
- 核心功能仅使用 Python 标准库
- 原生文件窗口需要 Python 自带的 `tkinter`；不可用时仍可输入路径或使用拖放
- PDF 支持需要可选依赖 `PyMuPDF==1.27.2.2`
- DOC 转换需要本机 LibreOffice，或 Windows Microsoft Word

PDF 依赖安装：

```bash
python -m pip install "PyMuPDF==1.27.2.2"
```

PyMuPDF 使用 AGPL/商业双许可，发布包不捆绑该依赖，详见 [第三方许可](THIRD_PARTY_LICENSES.md)。

## 安装

### 从 GitHub 安装

在 Kimi Code 中执行：

```text
/plugins install <本仓库的 GitHub URL>
/reload
/plugins info gk-coach
```

### 从本地目录安装

```text
/plugins install <本地源码目录>
/reload
```

本地安装会复制到用户级插件目录。之后修改源码不会自动更新安装副本，需要重新安装并重载。

### 离线安装包

构建：

```bash
python scripts/build_plugin.py
```

ZIP 和 SHA-256 位于 `dist/`。本地 ZIP 路径不能直接交给插件安装器，请先解压：

```bash
python -m zipfile -e dist/gk-coach-0.23.0.zip <新解压目录>
```

然后安装解压目录：

```text
/plugins install <新解压目录>
/reload
```

## 启动本地 Web

从源码目录运行：

```bash
python server/dashboard.py --open
```

用户级安装副本也可以直接启动，Windows 示例：

```bash
python "C:\Users\<用户名>\.kimi-code\plugins\managed\gk-coach\server\dashboard.py" --open
```

macOS / Linux 通常为：

```bash
python ~/.kimi-code/plugins/managed/gk-coach/server/dashboard.py --open
```

默认只监听 `127.0.0.1:8765`，启动时打印带随机令牌的 URL。请勿分享该令牌。可用 `--port 0` 自动分配端口，或用 `--data-dir <目录>` 指定隔离数据目录。

页面无外部脚本、CDN 或 Electron 依赖，支持深色和浅色主题。

## 快速使用

### 第三方题库与试卷资源

本项目不附带完整的第三方真题库。以下链接仅为资源索引，请从原仓库页面下载，并在使用前阅读其最新许可和使用条款。公开可访问不等于允许二次分发；代码许可也不必然覆盖试题、答案、解析和配图。

| 资源 | 内容与格式 | 使用提醒 |
| --- | --- | --- |
| [ERRRC/xingcezhenti](https://github.com/ERRRC/xingcezhenti) | 2025–2026 行测 Markdown，按模块整理，含配图 | 仅限个人学习；禁止商用和二次分发 |
| [ProfessorZhi/gwy-zhenti](https://github.com/ProfessorZhi/gwy-zhenti) | 国考、省考行测与申论 Markdown | 含回忆版和机构整理内容；答案不视为官方答案 |
| [36hxqw/gongkao-zhenti-knowledge](https://github.com/36hxqw/gongkao-zhenti-knowledge) | 行测、申论 JSONL，含考点、答案状态和配图 | 较适合脚本转换；需核对缺失答案及第三方内容权利 |
| [h1neolzr7f/guokao-real-exams-2022-2026](https://github.com/h1neolzr7f/guokao-real-exams-2022-2026) | 2022–2026 国考行测、申论，含 CSV 和答案核验材料 | 考生回忆版、机构答案；须阅读核验报告 |
| [Yaoyuan-Zhang319/AdministrativeAptitudeTest](https://github.com/Yaoyuan-Zhang319/AdministrativeAptitudeTest) | 国考、省考、选调生 PDF 试卷 | PDF 需转换；扫描页需要 OCR 和人工复核 |
| [LeonardoTan19/GuoKaoShenLun](https://github.com/LeonardoTan19/GuoKaoShenLun) | 2000–2026 国考申论 PDF 与 Typst 源文件 | 适合阅读和打印，不是行测题库 |

这些资源不代表已经通过本项目验证，也不保证可以直接导入。JSON、JSONL、CSV 和 Markdown 仍需映射为本项目字段，补齐考试类型与知识点，并核对材料题组、图片路径和答案性质；PDF 须先使用文档转换流程。第三方答案和解析应按实际证据标为机构答案或未知，不得自动标为官方答案。未经许可，不要将下载内容重新打包进本仓库或公开知识包。

### 1. 导入题库

在“题库来源 → 导入本地题库”中：

- 输入文件或文件夹路径；或点击“选择文件…”、“选择文件夹…”。
- 也可拖入多个文件、一个文件夹，或单个 Word/PDF。
- 自动模式可以混合 JSON、JSONL、CSV、Markdown，不要求所有文件格式相同。
- 点击“检查并预览”，确认数量、来源、图片和错误后再导入。
- 文件与题库分类不一致时，预览会列出差异。默认“保留当前题库分类”；如需采用文件值，切换“重复题分类处理”并重新预览。复用原题 UUID，不按题干自动合并，也不改变分享授权。
- 跨来源发现同内容候选时默认只核对、不导入；需明确选择“合并到唯一候选题”或“明确保留两题”后重新预览。同 UUID 异内容会直接阻止导入。

每道题必须具有有效 `exam_type` 和知识点。缺少考试类型不会自动变成所有考试共享的通用题；`other` 必须填写具体 `exam_name`。完整字段见 [数据规范](docs/data-spec.md)。

### 2. 转换自由格式文档

预览失败时可以生成 AI 转换任务：

- 单文件使用对应的 Markdown 或结构化转换。
- 多文件、文件夹和拖放批次可生成一个批量任务，默认只处理错误文件，也可选择整批。
- DOC、DOCX、PDF 每次单独转换；扫描页需要支持图像处理的模型。

复制页面生成的 `/gk-coach:handoff <任务目录>` 指令到 Kimi Code。模型完成后返回 Web，刷新任务状态，使用转换结果并再次确认导入。

### 3. 开始模考

选择考试类型、知识点、题量、时间和抽题策略。默认优先未做题，再安排错题和较早练习的旧题。

选择“其他”时，可以进一步选择具体考试名称，或保留“全部其他考试”。进行中的模考不显示答案与正误，交卷后展示来源、全部答案版本和解析图片。

### 4. 管理错题与收藏

- “隐藏错题”会退出错题专项和首页错题待办，普通题库仍可抽取，智能抽题不再给予错题优先权。
- “显示已隐藏”可查看并恢复；隐藏不删除作答、成绩或待办本身。
- 错题分析默认排除隐藏题；显式选择隐藏题时会显示数量并纳入任务。共享材料组含隐藏题时，整组退出错题专项，普通模考仍保持完整题组。
- “删除收藏”只取消收藏，不删除题库题目或学习记录。

### 5. 批量修改来源属性

在来源文件旁点击“编辑属性”，可统一修改真题/模拟/改编性质、考试类型和具体考试名称。

操作先预览更新数量、多来源跳过项和目标分类冲突。历史试卷快照与原始文件不变。再次导入时优先匹配原 UUID 和当前来源；分类差异由用户选择保留题库值或采用文件值，实质改题仍按内容冲突拒绝。

### 6. 其他学习入口

```text
/gk-coach:mock 用资料分析知识点出 5 题，限时 10 分钟
/gk-coach:review 查看薄弱点证据和到期复习
/gk-coach:share 预览并分享选定的公开知识卡片与题目
/gk-coach:import 预览并导入他人的知识包
/gk-coach:backup 导出或恢复私人备份
```

“AI 出题”支持资料分析题和知识考点题；“今日学习”提供词语、主旨、常识、速算、逻辑、数量模型、申论表达和政策语言八类交互练习。

## 分享与私人备份

公开知识包与私人备份是两种不同格式：

- **公开知识包**：通过 `/gk-coach:share` 选择卡片、明确允许再分发的题目，以及 `include_answer_ids` 中逐项确认的答案版本，预览许可、来源、图片和敏感信息后导出目录或 ZIP。本地保留所有答案；未选择的答案不会公开，选择预览也不返回其答案或解析全文。不自动上传或 `git push`。
- **私人备份**：包含全部学习数据库记录，只恢复到空数据库。不要公开分享。
- 私人 JSON 备份不包含 `assets/objects/` 中的图片二进制，迁移时需要另外保存资源目录。

导入时勾选“我确认有权再分发这些内容”只是记录权利声明，不会自动公开内容；仍须填写许可，且程序无法替你验证第三方题目、配图或解析的实际授权。

## 数据与隐私

默认数据库位置：

- Windows：`%LOCALAPPDATA%\gk-coach\learning.db`
- macOS：`~/Library/Application Support/gk-coach/learning.db`
- Linux：`${XDG_DATA_HOME:-~/.local/share}/gk-coach/learning.db`

可通过 `GK_COACH_DATA_DIR` 修改。当前数据库为 schema v7，现有数据库自动迁移；私人备份恢复仍要求备份与当前 schema 版本一致。

- 核心功能无云端同步、无账号体系、无自动上传。
- Web 写操作使用本机令牌，并校验 Host 和 Origin。
- 公开包默认排除档案、成绩、作答、收藏、错题隐藏状态、复习排程和私人批注。
- 来源字段可能包含本机绝对路径，导出预览会提示，但不会自动改写，分享前必须人工检查。
- 不绕过登录、付费、验证码、robots 或反爬限制。

## 主要限制

| 项目 | 当前限制 |
| --- | --- |
| 普通直接导入 | 最多 100 个题库文件、合计 50 MB、10000 题 |
| 单文件 AI 文本转换 | 源文件 2 MB，结果 5 MB |
| 批量 AI 文本转换 | 源文件合计 20 MB，结果 50 MB，最多 10000 题 |
| 文本分块 | 约 20 万字符；不是模型上下文上限 |
| Word/PDF | 单文件 50 MB，提取文本 2 MB；PDF 最多 200 页 |
| 图片 | 单张 10 MB；不同图片合计 50 MB；每题最多 20 张 |
| 拖放暂存 | 单文件及批次总计均不超过 50 MB，最多 1100 个文件（含图片） |
| 图片对象 | 事务失败时保留内容寻址对象，避免误删共享图片；暂无自动孤立对象回收 |
| 粘贴资料 AI 出题 | 每次 1–10 题，最多 200000 字符 |

复杂表格、多栏排版、公式、几何连线和扫描件 OCR 仍需人工复核。原生系统选窗、操作系统拖拽及跨浏览器表现应在目标环境再次确认。

## 开发与验证

```bash
python -m unittest discover -s tests -v
node --check web/app.js
node --check web/theme.js
node --test tests/web_copy_test.js tests/web_theme_test.js tests/web_batch_conversion_test.js
python scripts/validate_pack.py examples/public-pack
python scripts/build_plugin.py
```

官方 MCP SDK 验收（仅开发依赖）：

```bash
python -m pip install "mcp==1.27.0"
python tests/mcp_sdk_smoke.py
python tests/mcp_e2e.py
```

当前本地验证包括 167 个 Python 测试、27 个 JavaScript 测试、42 个 MCP 工具握手及完整学习链路。仓库提供 Windows/Ubuntu 与 Python 3.11/3.13 的 CI 配置；公开仓库启用后的在线结果以 GitHub Actions 为准。

## 文档与目录

- [项目展示与学习流程](PROJECT_OVERVIEW.md)
- [架构](docs/architecture.md)
- [题库与数据规范](docs/data-spec.md)
- [知识包格式](docs/knowledge-pack.md)
- [来源与内容政策](docs/source-policy.md)
- [公开路线图](docs/development-plan.md)
- [验收记录](docs/acceptance.md)
- [贡献指南](CONTRIBUTING.md)
- [安全说明](SECURITY.md)

核心目录：

```text
server/gk_coach/     MCP、SQLite 与学习业务
server/dashboard.py  本地 Web 服务
web/                 原生 HTML/CSS/JavaScript
commands/、skills/   Kimi Code 工作流与提示词
examples/            原创示例知识包
scripts/             构建、校验与模型任务交接
tests/               单元与集成测试
```

## 许可证

- 代码：[Apache License 2.0](LICENSE)
- 项目原创文档和示例知识卡片：按声明以 [CC BY 4.0](NOTICE) 提供
- 第三方题目、配图、解析和工具仍遵循各自原有许可

开源代码不等于开源题库。贡献内容必须有权提交，并说明来源、许可和答案复核状态。
