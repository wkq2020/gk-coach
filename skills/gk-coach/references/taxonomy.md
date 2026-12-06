# 分类与来源规则

首版行测主类：`xingce.common`、`xingce.verbal`、`xingce.quantity`、`xingce.judgment`、`xingce.data`。申论分类只作数据预留，不用于自动官方评分。

考试类型：`national` 国考、`provincial` 省考、`xuanxiao` 选调生、`linxuan` 公务员遴选、`public_institution` 事业单位、`other` 其他。`other` 必须提供具体 `exam_name`。选调生与公务员遴选不得混为一类。`syllabus_version` 记录考纲版本；模考默认使用档案目标考试，避免无意混合考试类型。

内置分类版本为 `2026.1`，是项目原创工作分类，不代表永久考纲。政治理论等内容须按目标年份考纲复核。跨知识包通过稳定 ID、版本和别名映射，不因名称相似强行合并。

题目可有多个知识点，但最多一个主考点。共享材料题用相同 `material_id`，模考不得拆散。

来源字段必须能回到链接或本地文件。答案性质：`official`、`institution`、`ai`、`unknown`。只有可追溯考试官方发布的答案才用 `official`；项目原创模拟题不得借“项目官方”名义冒充考试官方答案。
