from .util import EXAM_TYPES


TAXONOMY_VERSION = "2026.1"

TAXONOMY = [
    ("xingce.common", None, "常识判断", "行测", ["常识"]),
    ("xingce.verbal", None, "言语理解与表达", "行测", ["言语理解"]),
    ("xingce.quantity", None, "数量关系", "行测", ["数量"]),
    ("xingce.judgment", None, "判断推理", "行测", ["判断"]),
    ("xingce.data", None, "资料分析", "行测", ["资料"]),
    ("xingce.common.politics", "xingce.common", "政治理论", "行测", ["政治理论"]),
    ("xingce.verbal.main_idea", "xingce.verbal", "主旨概括", "行测", ["主旨题"]),
    ("xingce.verbal.fill", "xingce.verbal", "逻辑填空", "行测", ["选词填空"]),
    ("xingce.quantity.proportion", "xingce.quantity", "比例问题", "行测", ["比例"]),
    ("xingce.judgment.logic", "xingce.judgment", "逻辑判断", "行测", ["逻辑"]),
    ("xingce.judgment.graphic", "xingce.judgment", "图形推理", "行测", ["图推"]),
    ("xingce.data.growth", "xingce.data", "增长量与增长率", "行测", ["增长率", "基期量"]),
    ("xingce.data.proportion", "xingce.data", "比重与平均数", "行测", ["比重", "平均数"]),
    ("shenlun.summary", None, "归纳概括", "申论", []),
    ("shenlun.analysis", None, "综合分析", "申论", []),
    ("shenlun.measures", None, "提出对策", "申论", []),
    ("shenlun.execution", None, "贯彻执行", "申论", []),
    ("shenlun.writing", None, "文章写作", "申论", []),
]


def seed_taxonomy(connection):
    from .util import json_text

    for identifier, parent, name, module, aliases in TAXONOMY:
        connection.execute(
            """INSERT OR IGNORE INTO taxonomy(id, version, parent_id, name, module, aliases_json, source, license, revision)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)""",
            (identifier, TAXONOMY_VERSION, parent, name, module, json_text(aliases),
             "gk-coach 原创基础分类；使用时须按目标年份考纲复核", "CC-BY-4.0"),
        )
