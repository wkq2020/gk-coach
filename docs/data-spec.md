# 题库与数据规范

## JSON / JSONL

JSON 使用数组或 `{ "questions": [...] }`；JSONL 每行一个对象。题目字段：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `id` | 否 | UUID；省略时按题干、选项、题型和材料哈希生成稳定 UUID |
| `stem` | 是 | 题干 |
| `options` | 是 | `[{"key":"A","text":"..."}]`，也接受 `{"A":"..."}` |
| `question_type` | 否 | `single` / `multiple` / `judgment`，默认 `single` |
| `exam_type` | 是 | `national` / `provincial` / `xuanxiao` / `linxuan` / `public_institution` / `other` |
| `exam_name` | 条件必填 | 完整考试名称；`other` 时必填，其他类型缺省使用标准名称 |
| `syllabus_version` | 否 | 考纲或分类版本 |
| `year`、`region`、`session` | 否 | 年份、地区、场次 |
| `material_id`、`material` | 否 | 共享材料题组 ID 与原文 |
| `difficulty` | 否 | 1–5 |
| `origin` | 否 | `genuine` / `simulated` / `adapted` / `unknown`，默认 `unknown` |
| `taxonomy_ids` | 是 | 字符串数组；`primary_taxonomy_id` 可指定主考点 |
| `assets` | 否 | 配图引用；公开分享需逐项来源、许可和授权 |
| `answer` | 否 | `"A"` 或 `["A","B"]` |
| `answer_type` | 否 | `official` / `institution` / `ai` / `unknown` |
| `explanation`、`answer_version`、`credibility_note` | 否 | 解析、版本和可信度说明 |

多版本答案使用 `answers` 数组，每项含 `answer`、`answer_type`、`version`、`source_name`、`source_ref` 等。多出处使用 `sources` 数组，每项含 `name`、`ref`、`usage_note`、`license`。

`import_questions` 还需文件级 `source_name`、`source_ref`、`usage_note`。`allow_redistribution=true` 时必须提供许可；这只记录用户声明，不替代权利审查。

文件夹导入时 `format` 可为 `auto`，递归识别 `.json`、`.jsonl`、`.csv`、`.md`，其他文件和符号链接跳过。Web“选择文件…”或 API `paths` 可明确传入 1–100 个普通文件，与 `path` 二选一，不接受文件夹或符号链接；自动模式可混合四种直接导入格式，逐文件解析并保留各自来源和相对图片根目录。单次最多 100 个文件、合计 50 MB、10000 道题。先调用 `preview_question_import` 获取令牌，再以 `confirmed=true` 和令牌调用 `import_questions`；同一文件夹或同一批所选文件在一个事务中提交，任一失败整体回滚。DOC/DOCX/PDF 仅按单文件进入转换任务，不参与文件夹或多文件直接导入。

重复题使用 `classification_policy=preserve_local|use_file` 处理分类差异，默认 `preserve_local`。匹配顺序为原 UUID、当前来源内“除考试分类外内容一致”的记录、全局内容哈希；同 UUID 异内容在预览阶段直接报错，不发令牌。若以上均未命中，程序只在规范化题干相同且选项、材料、题型、图片及分类无关哈希完全一致的现有题中寻找跨来源候选，不会只按题干自动合并。`cross_source_duplicate_policy=review` 默认阻断预览；`merge` 只允许合并唯一候选，`separate` 明确保留为独立题，选择变化必须重新预览。预览的 `classification_changes` 和 `cross_source_duplicates` 列出当前值、文件值、处理动作和目标冲突，确认令牌覆盖两种策略。`use_file` 只更新 `origin`、`exam_type`、`exam_name` 及相应哈希，保留原 UUID、历史试卷和分享授权；重复导入不得自行提升 `share_allowed`。

Web 拖放支持多个文件或一个文件夹，先写入受控本地暂存再复用上述预览与确认流程。拖拽批次最多 1100 个文件（含图片）、50 MB；多个文件或文件夹的相对路径映射为 `drop:file:` / `drop:folder:` 来源，单个文档映射为 `drop:document:`。清除、成功导入或模型任务创建后清理暂存，图片资源继续由内容哈希保存。文件与文件夹不能混合拖入，多个文件夹需分批。

## CSV

支持 `options_json`，或 `option_a` 至 `option_e`。其他常用列：`stem`、`answer`、`answer_type`、`explanation`、`exam_type`、`year`、`region`、`question_type`、`origin`、`difficulty`、`taxonomy_ids`。多个知识点用 `|`、逗号或中文逗号分隔。

## Markdown

每题以二级标题开始。标题可为 UUID，也可为其他稳定外部标识（后者只用于识别章节，数据库 ID 仍按内容生成）。

```markdown
## 6f0c68fd-64dd-48b7-9c2a-e90d20dc8ab1
题干: 原创模拟题题干
A. 选项甲
B. 选项乙
答案: A
解析: 原创解析
考试: national
题型: single
答案性质: ai
答案版本: 1
知识点: xingce.data.growth
主考点: xingce.data.growth
真实性: simulated
难度: 2
```

题干、解析、材料可续行。选项图片应与选项文字放在同一行，题干、材料和解析图片可放在对应字段的续行。

自由格式文档可先运行 `scripts/normalize_markdown.py` 或 Web“预处理 Markdown”。预处理器支持常见标题、`第 N 题`、`A.`、`A、`、`(A)` 和字段别名，输出候选结构及行号警告。它不替代本规范，不完整字段必须在 `gk-markdown-normalizer` Skill 中按证据复核后再次预览。

## 结构化文件模型转换

不符合规范的单个 JSON、JSONL、CSV 文件可创建 `structured_normalize` 任务，模型输出仍是上述 Markdown 契约，不直接生成数据库记录。`rules.md` 分别说明 JSON 嵌套、JSONL 行边界、CSV 引号和选项列映射，避免统一当作 Markdown 猜测。

可预解析源文件中的本地 `assets`、选项 `assets`、`explanation_assets` 和 `answers[].assets` 会按内容哈希复制到任务 `assets/`，`source-assets.json` 保存原始路径、记录序号、角色和映射。结果必须保留全部图片出现次数；缺图或来源外图片不能完成。语法无法预解析时，清单标记为不完整，模型只能保留有明确证据的原始相对路径并提示复核。

## 批量文件模型转换

`collection_normalize` 用于原生多选、文件夹或拖放批次中的多个 JSON/JSONL/CSV/Markdown 文件。Web 默认只把预检失败的文件纳入任务，可明确勾选整批转换；未纳入文件不会自动入库。DOC/DOCX/PDF 不参与此批量类型，仍限单文件转换。

任务 `manifest.sources[]` 为每个文件分配 `source-NNN`，保存原始相对路径、实际格式、来源引用、原始快照及 SHA-256。每个片段头部重复来源编号与格式，模型不得跨文件拼接题目、答案或图片。`completed.md` 每题必须在二级标题下填写 `来源文件: source-NNN`。原始文本合计最大 20 MB，题目最多 10000 道，派生导入结果最大 50 MB。

`source-results.json` 必须逐一覆盖全部来源：`converted` 表示至少转换一题，`no_questions` 表示确无题目并填写非空原因。CLI 拒绝遗漏、重复、未知编号、状态与题目数量冲突及被修改的来源快照。全部文件确无题目时任务可完成，但 Web 不提供导入按钮。

可识别的图片记录来源编号，契约同时校验全局及分文件出现次数，禁止漏图、来源外图片和跨文件移动。新任务在 manifest 中保存图片清单 SHA-256、按哈希出现次数和分文件计数，完成时以创建时锚点复验，不能只靠一致改写清单与结果契约绕过；全部来源快照（包括 `no_questions`）都在解析结果前校验。该机制用于发现遗漏和错挂，不是抵御完全可写任务目录的数字签名。无法预解析的结构化源会在 `incomplete_asset_sources` 中明确列出，不能宣称其图片已完整打包。完成后程序根据受控来源编号生成带逐题来源字段的 `completed.json`；Web 以 JSON 格式重新预览并取得确认后才导入，模型不直接写数据库。

## DOC / DOCX / PDF 文档转换

这三种格式不直接入库。`preview_question_import` 先返回 `conversion_required=true` 和文档报告，随后创建 `document_normalize` 任务；模型生成 `completed.md`，通过 CLI 校验后仍需常规导入预览与用户确认。

- DOCX 使用 Python 标准库读取 Office Open XML 正文、表格与行内 PNG/JPEG/GIF/WebP，不执行宏、脚本、OLE 对象或外部关系。复杂文本框、公式、脚注、尾注和批注需人工复核。
- DOC 通过用户本机 LibreOffice 无界面转换，或由 Windows Microsoft Word 只读打开并禁用宏后转为 DOCX；未安装转换器则明确拒绝，不上传文件。
- PDF 使用可选的 `PyMuPDF==1.27.2.2` 提取文本、检测页面图像和渲染页面。加密 PDF 不绕过访问控制，需用户先合法解密。

PDF 每页记录 `text_characters`、`image_coverage`、`drawing_count`、`kind`、`needs_ocr` 和 `needs_visual_review`。`kind` 为 `text`、`scanned`、`mixed` 或 `blank`，文件级 `document_kind` 为 `text`、`scanned` 或 `mixed`。没有可提取文本且带图像/矢量内容的页面归为扫描页；少量文本加整页图像也可归为扫描页。该启发式用于选择 OCR 与视觉复核，不是“是否可编辑”的证明。

扫描页和含图页以 PNG 保存在任务 `assets/`，页面图像属于 `page_evidence`。模型必须实际读取所有图像，并在 `visual-review.md` 的每个图片二级标题下填写：

```text
视觉状态: 已读取
直接观察：可核验的文字、形状、数字或位置
识别不确定性：模糊、遮挡、图表或无法确认之处
结果使用位置：对应题号及题干/材料/选项/解析，或说明仅为页面证据
```

只有确属题目的图片才进入 `completed.md`，同一页面可合理复用，禁止来源外图片。CLI 校验图片哈希、每图章节、已读取状态及上述字段；契约通过不代表模型真的看图或 OCR 内容已经人工复核。扫描页不支持图像输入时不得按纯文本任务伪造完成，图表、几何连线、公式和复杂表格必须提示人工复核。

单个 Word/PDF 最大 50 MB，PDF 最多 200 页，提取文本最大 2 MB；图片仍受单张 10 MB、1000 处及不同图片总计 50 MB 限制。原始文档不变，任务源保留二进制 SHA-256 与提取文本 SHA-256。

## 图片与图形推理

题目 `assets`、选项 `assets` 和答案 `assets` 均为数组。数组项可使用 `path` 指向所选题库目录内的图片，也可使用知识包生成的受控 `ref`。支持字段：`alt` 替代文字、`role`（`stem`/`material`/`option`/`explanation`）、`source_name`、`source_ref`、`license`、`share_allowed`。纯图片选项的 `text` 可省略或为空；没有文字也没有图片的选项无效。单答案顶层输入可使用 `explanation_assets`，多答案应分别使用 `answers[].assets`，不会在不同答案版本间共享解析图片。

```json
{
  "stem": "选择下一幅图",
  "assets": [{"path": "images/stem.png", "alt": "题干图形序列"}],
  "options": [
    {"key": "A", "text": "", "assets": [{"path": "images/a.png", "alt": "选项 A 图形"}]},
    {"key": "B", "text": "文字选项"}
  ]
}
```

Markdown 在题干、材料、选项和解析中使用 `![替代文字](images/picture.png)`；带空格的路径可写成 `![说明](<images/my picture.png>)`。预处理器会把有效图片复制到输出目录并保留引用。解析图片随对应答案版本及模考答案快照保存，交卷后才显示。schema v4 会自动迁移旧答案中能够从原始题库目录定位的图片；无法定位的记录保留原始文本。

AI 转换任务在创建时统一解码 Base64 并复制图片，`source-assets.json` 记录原始行号、来源和哈希。模型只保留 `assets/<SHA-256>` 引用，不重复解码；完成时按哈希核对最少出现次数，缺图或来源外图片不能通过。

完成任务在 manifest 保存 `result_sha256`；AI 出题另存证据哈希，批量转换另存来源状态和派生 JSON 哈希。读取时若文件变化，查询仍返回 HTTP 200 与 `ok=true`，同时返回 `status=invalidated`、`can_use_result=false` 及具体 `integrity_error`，页面隐藏结果使用入口并提示重新执行 complete；结果读取和导入仍拒绝失效内容。再次执行 complete 会重新校验而不是直接返回，并在新分支通过后清除互斥旧状态；通用导入遇到任务目录结果时也检查哈希，AI 出题还必须重新通过 `validate_generation_result`，不能改成真题或官方答案。错题分析在 `result_requirements` 中保存创建时的必需章节、错误记录 ID 和图片引用，完成时与结果契约逐项核对，缺失或篡改均拒绝。

仅支持 PNG、JPEG、GIF、WebP，按文件头识别格式，不支持 SVG。图片及其父目录不能是符号链接，必须位于所选题库目录内。单图最大 10 MB，每题最多 20 张，单次最多 1000 张不同图片且总计 50 MB。预览后图片变化、文件缺失、格式不符或越界会阻止导入。

确认导入后，图片以内容 SHA-256 存储在学习数据目录 `assets/objects/`。题目及模考快照保存哈希和元数据，不依赖原始路径；纯文字题的旧内容哈希不变。事务失败只回滚数据库并保留内容寻址图片，避免并发回滚误删共享资源；未引用对象可能留存，当前不提供自动垃圾回收。私人 JSON 备份不包含图片二进制，迁移时需另外保留资源目录。

## AI 资料出题契约

`create_question_generation_task` 接收用户明确粘贴并确认转发的文本，每次 1–10 题、最多 200000 字符。`generation_mode=data_analysis` 生成带完整材料的资料分析题；`generation_mode=knowledge` 按历史、文学、传统文化、基础地理及基础科学资料考点出题。目标考试只是练习分类，不是题目来源。

可选 `difficulty=easy|medium|hard`，默认 `medium`，分别对应基础、适中、困难。该值写入任务 manifest 与结果契约，并生成分模式难度规则；它只表示 AI 设计目标，不是统计标定结果，当前不写入题库；今日学习另有分类型交互难度规则。资料分析按计算和指标关系分层，知识考点按概念理解和条件综合分层。资料不足时建议补充资料、减少题量或降低难度，不得静默降级。

模型必须同时生成 `completed.md` 与 `evidence.json`。每题恰好 A–D 四个选项、一个最佳答案，固定 `origin=simulated` 和 `answer_type=ai`。资料分析题必须有 `material` 和 `material_id`，使用 `xingce.data`；知识考点题使用 `xingce.common`。文本任务不允许新增图片或外部资源。

`evidence.json` 在成功时为：

```json
{
  "status": "ready",
  "questions": [{
    "external_id": "q1",
    "test_point": "资料明确支持的考点",
    "difficulty": "medium",
    "difficulty_basis": "达到目标难度所依据的推理或计算层级",
    "source_lines": [1, 2],
    "quotes": ["资料中的逐字引文"],
    "answer_rationale": "答案唯一正确的理由；计算题写出复核过程",
    "quality_check": {
      "kind": "arithmetic",
      "expression": "(120-100)/100*100",
      "option_values": {"A": "10", "B": "20", "C": "25", "D": "30"},
      "answer": "B"
    }
  }]
}
```

每题编号必须与 `completed.md` 一致，引文必须逐字存在于任务资料，行号必须有效。新任务的每题 `difficulty` 必须与任务一致，`difficulty_basis` 必须具体说明推理或计算层级；`quality_policy_version=1` 的新任务每题还必须有 `quality_check`，缺少对应锚点的旧任务仍按原契约校验。CLI 同时校验题量、选项、答案键、目标分类、AI 标识、知识分类和重复题干。资料不足时使用 `status=insufficient`，提供 `reason`、`missing_information` 和 `suggestions`，不得同时生成可导入题目。

`quality_check.kind` 支持 `arithmetic`、`logic` 和 `source_review`。算式只接受数字、括号及 `+ - * /`，程序用精确分数复算并要求只匹配答案选项，可用 `rounding.places` 与 `half_up` 声明通常四舍五入；开放数值活动可用 `expected_value` 替代四选一的 `option_values`，其值必须已经符合声明精度，不会再次舍入后放行。数值字符串允许科学计数法，但指数绝对值不得超过 100。逻辑模型声明有限变量域、公共条件和四个选项的 `possible|impossible|necessary|not_necessary|multiple_models` 判断，组合数最多 100000，公共条件无解直接失败；单个取值域及排序比较两侧必须类型一致，布尔值不按整数处理。`source_review.reason` 记录不宜形式化内容的人工核对依据，不计入机器通过数。任务规则给出完整表达式格式和示例。新 AI 出题还检查整体相似度、字符片段覆盖率及共享实质语句，近似重复会阻止完成；同材料但具有明确不同考点的资料分析题不按重复阻断。

难度字段只用于一致性校验和人工复核，程序不能据此证明客观难度。机器只证明声明的算式或逻辑模型与答案一致，不证明题干语义、资料对应关系或自然语言解析无误；`source_review` 项目仍需人工核对。结果必须再次经过常规导入预览和用户确认；来源使用 `pasted://question-generation/<资料 SHA-256>`，粘贴资料不进入公开知识包。专用工作流为 `gk-question-generator` 和 `/gk-coach:generate`。

## 今日碎片化交互练习

`create_daily_practice_task` 接收 `practice_type`、`minutes=5/10/15`、可选 `difficulty=easy|medium|hard`、`topic` 和 `confirmed=true`，默认难度为 `medium`，创建 `daily_practice` 任务。八类值为 `vocabulary`、`main_idea`、`common_knowledge`、`data_speed`、`logic_rules`、`quantity_model`、`shenlun_expression`、`policy_language`。

任务源只包含用户选择的能力、难度、时长和主题，不是正式学习资料，也不自动批量出题。难度同时写入 manifest 与结果契约，每类只把当前档位的专项规则写入 `rules.md`。三档改变认知复杂度，不增加题量、材料长度或时长，不静默升降档。专用 `gk-daily-practice` Skill 首次只给一个小活动，必须等待用户真实作答后反馈，未回答不得代答或继续。目标时长只是预算，达到预算或用户停止时可结束。

结束结果 `result.md` 必须包含五个非空二级标题：`练习类型`、`已完成活动`、`用户原始作答`、`反馈与证据`、`后续建议`。新任务的“练习类型”首行以 `能力名称 / 实际难度（difficulty）` 开头，如 `词语与成语辨析 / 适中（medium）`，随后可附主题或时长，但不得出现其他结构化难度标记或难度键；CLI 核对任务与结果契约的难度。普通词汇不构成语义校验，程序不能判断自然语言声明是否真实。缺少难度锚点的旧任务按原契约完成。没有作答的部分写未完成，不虚构练习记录。模型原创练习属于模拟内容，不自动修改成绩、错题或复习排期。难度字段不证明真实交互过程或客观难度。

图形题需要实际图片，时政需要合法来源和日期；证据不足时明确降级。

### 活动索引、避重与历史查询

含 `activity_history_version=1` 的新任务必须同时提交 `activities.json`，顶层只能包含 `activities` 数组，登记 1–50 个实际活动，文件不超过 256 KB。每项只允许以下字段：

```json
{
  "activity_id": "a1",
  "label": "给定完工时间型工程",
  "prompt": "甲单独完成需10天，乙单独完成需15天，合作需要几天？",
  "focus": "最小公倍数赋值",
  "source_ref": "",
  "source_date": "",
  "quality_check": {
    "kind": "arithmetic",
    "expression": "1/(1/10+1/15)",
    "expected_value": "6"
  }
}
```

`activity_id` 在任务内唯一，label 用于展示，prompt 用于程序计算内容哈希，focus 记录训练方法或辨析维度。来源引用和日期必须同时填写或同时留空；日期使用 YYYY-MM-DD。活动索引不得包含用户原始作答，未开展内容不得登记。manifest 与结果契约必须同时包含该版本锚点，只有一侧存在时拒绝完成；没有该锚点的旧任务按原契约完成，不要求补文件。

`quality_policy_version=1` 的新任务增加可选字段 `quality_check`，但速算和数量活动必须填写 `arithmetic`，逻辑活动必须填写 `logic` 或带具体 `reason` 的 `source_review`；其他开放活动可省略。示例中的开放数值算式会独立复算，四选一活动则使用 `option_values` 和 `answer`。质量证据不进入活动表内容哈希、公开知识包或用户原始作答记录，但整个 `activities.json` 仍受完成哈希保护。重复完成按 `task_id + activity_id` 同步新增、修改和删除，避免文件修订后数据库保留旧活动。机器校验不证明题干语义、实际交互或客观难度。

程序按能力、难度、规范化标签、训练重点和题干/材料计算精确内容哈希，只用于避免直接重复，不证明语义级不重复。完成时保存 `activities_sha256`，事后改动会使任务失效。活动写入 `daily_practice_activities`，包括任务 ID、活动 ID、类型、难度、短标签、摘要、哈希、可选来源和完成时间；`task_id + activity_id` 幂等去重，允许主动复习形成多次历史记录。文件与数据库不是同一事务，失败后可重新 complete，重复执行不重复入库。

创建新任务时读取同类型、同难度最近 20 个不同哈希的活动，将简短标签和训练重点作为不可信避重摘要写入 chunks，并在 manifest 保存 `recent_activity_hashes`。摘要不含原始作答，模型应优先设计不同活动，用户明确复习时允许重复。该机制不能保证近似改写题永不出现。

`list_daily_practice_history` 支持 `practice_type`、`difficulty`、`query`、`days=0..3650`、`limit=1..100` 和 `offset` 筛选，返回 `total`、当前页 `count` 和活动索引，`raw_answers_included=false`。Web“近期活动索引”按当前类型与难度显示最近 10 条。活动表属于私人数据，纳入私人备份，不进入公开知识包。

MCP 工具总数 43 个，数据库为 schema v8。

## 判分与诊断

单选、多选和判断均按规范化选项键集合精确判分。`unknown` 或空答案不计分；`ai` 可判分但始终保留 AI 标识。超时、未作答和主动放弃分别记录，只有状态为 `answered` 且有判分答案的记录计入得分。

诊断样本门槛为至少 5 次可判分作答、2 道不同题。优先级是透明排序规则，不是心理测量能力分。

## 作答信心与收藏题

`attempts.confidence` 保存 1–5 的作答信心，`marked` 保存疑问标记；交卷报告、历史错题和收藏列表均返回这些原始记录。信心 1–2 且答对只作为“建议重做”提示，不改写 `is_correct`，也不自动产生错题任务。

schema v6 新增 `favorite_questions(question_id, created_at, updated_at)`。`set_question_favorite` 可收藏当前或归档题，`list_favorite_questions` 返回实时收藏状态、最近作答和 `available_count`。收藏是私人手动练习范围，不属于公开知识包；私人备份包含该表，旧备份仍按 schema 版本匹配。

`start_mock` 的 `favorite_only=true` 只从收藏且未归档的题目组卷。未显式指定考试时，不套用档案目标考试，避免漏掉其他考试收藏；显式 `question_ids`、考试和知识点筛选仍可取交集。收藏练习是否避让近期题目由 `avoid_recent` 和 `allow_repeat` 决定。

收藏计为题目引用：删除未使用且已收藏的题目时改为归档，不物理删除。归档收藏可以查看和移除，恢复后才能组卷；取消收藏不改变任何模考、作答或错题记录。Web“删除收藏”只执行取消收藏，不删除题库题目。

## 错题隐藏与重点训练

schema v7 新增私人表 `hidden_wrong_questions(question_id, created_at)`。隐藏用于排除误选或已经熟练、不再需要重点训练的错题，不删除题目、作答、成绩、诊断或待办本身。隐藏状态随私人备份保存，不进入公开知识包；现有数据库自动迁移，旧私人备份仍按 schema 版本匹配策略恢复。

schema v8 新增私人表 `daily_practice_activities`，保存今日学习的结构化活动索引，用于近期避重和历史查询。该表随私人备份保存，不进入公开知识包；现有数据库自动迁移。

- 错题列表和创建分析任务默认都排除隐藏题及含隐藏题的共享材料组，`list_wrong_questions(include_hidden=true)` 可同时查看并恢复；只有显式 `include_hidden=true` 才把隐藏题纳入分析，Web 会显示所选隐藏题数量。`hidden_total` 按相同时间、考试、知识点、模考和重复错误筛选统计，不再返回全库总数。
- 首页 `retake` 待办按隐藏状态过滤，隐藏时不显示、不删除，恢复后重新出现。错题专项组卷使用 `exclude_hidden_wrong=true`，拒绝包含隐藏题的旧请求；共享材料组只要含隐藏题，整组退出专项和对应待办，不拆组，也不重新带入隐藏题。
- 普通随机抽题仍可选取隐藏题。普通 smart 抽题保留其候选资格，但不给予“需重做错题”优先级，`selected_hidden_wrong` 与 `selected_review` 分别统计。
- 隐藏题在普通模考再次答错仍写入作答、成绩和诊断，但不新建 `retake` 重点练习待办。

## 抽题策略

`selection_strategy=smart` 默认优先未作答题，其次为仍需重做的错题，再按最早练习时间补充旧题；`avoid_recent` 默认优先避开最近 3 场已完成模考，0 表示不避让。相同优先级保留随机顺序，`selection_strategy=random` 使用原完全随机算法。

`allow_repeat=false` 时，任何含作答记录的材料题组都排除，未做题组不足会减少题量或拒绝组卷。默认允许补充旧题时，结果中的 `selection` 明确记录新题、复习题、已做题和近期重复数量。共享材料题组始终完整保留，`retest_of` 不改变其再测关联语义。

## 删除、归档与恢复

`archived_at` 为空表示当前题目。默认检索和组卷只使用当前题目；`archived_only=true` 可单独检索归档题。已有 `attempts`、`mock_items`、`study_tasks`、`private_notes`、`card_question_links`、`favorite_questions` 或 `hidden_wrong_questions` 引用的题目只能归档，未被这些记录引用的题目可物理删除。按来源删除时，仍存在其他来源关联的题目只解除当前关联。

删除必须先取得 `preview_question_deletion` 或 `preview_source_deletion` 的预览，再凭预览令牌和 `confirmed=true` 执行。归档题可通过 `restore_question` 恢复；重复导入归档内容仍按重复处理，不会自动恢复。历史模考与错题记录不因归档改变。

## 来源属性批量编辑与具体考试名称

Web 来源列表支持按单个 `source_ref` 批量编辑 `origin`、`exam_type` 和 `exam_name`，每次最多 10000 道当前题。字段可独立选择“不修改”；`other` 必须提供具体考试名称。操作通过 `/api/sources/metadata/preview` 取得预览，再凭令牌和明确确认调用 `/api/sources/metadata`，同一事务执行。

默认按不同 `ref` 识别并跳过多来源题，已归档题不变；目标 `content_hash` 与现有题或批内其他题冲突时阻止整批确认。考试类型或名称变化会重算哈希，题目 UUID 和历史试卷快照保持稳定，原始文件不回写。再次导入的分类差异通过 `classification_policy` 和预览显式处理；题干、选项、材料或图片实质变化仍按同 UUID 不同内容冲突拒绝。

`start_mock` 支持可选 `exam_name` 精确筛选。Web 在考试类型为 `other` 时加载当前题库的独立名称，提供“全部其他考试”和具体名称二级下拉；学习目标为具体其他考试时，未显式指定范围的组卷及首页新题优先都沿用其名称。阶段再测按原卷题目 ID 组卷，不再叠加行动组的单一知识点过滤。共享材料题组仍按完整材料组规则处理。

## SM-2 类调度

评分映射为 `forgot/hard/good/easy`。首次 good 间隔 1 天，第二次 6 天；easy 略提高间隔；hard 使用较短增长；forgot 重置重复次数、增加 lapse、次日重学并回到 `learning`。重复至少 4 次且间隔达到 30 天才显示 `mastered`，之后 forgot 仍会重置。
