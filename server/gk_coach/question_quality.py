import ast
import itertools
import math
import re
import unicodedata
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from difflib import SequenceMatcher
from fractions import Fraction

from .util import CoachError

OBJECTIVE_QUALITY_VERSION = 1
QUALITY_KINDS = {"arithmetic", "logic", "source_review"}
MAX_LOGIC_COMBINATIONS = 100000
MAX_LOGIC_WORK = 3000000
MAX_SIMILARITY_CHARACTERS = 2000
COMPARISONS = {"==", "!=", "<", "<=", ">", ">="}
LOGIC_MODES = {"possible", "impossible", "necessary", "not_necessary", "multiple_models"}

OBJECTIVE_QUALITY_RULES = """## 客观内容质量预检

第一轮完成候选内容后，第二轮从题干和资料重新求解，再填写 `quality_check`。不得只把第一轮答案或解析换个说法当作复核。机器只验证所声明算式或逻辑模型与答案一致，不证明模型对题干的理解正确，也不标定实际难度。

- `arithmetic`：用于可精确复核的计算。`expression` 只允许数字、括号、小数点和 `+ - * /`，不得写函数、单位、百分号、变量或代码。四选一使用 `option_values` 提供 A–D 的纯数值，并写 `answer`；开放数值题改用 `expected_value`，不得同时提供两者。默认精确比较，需要四舍五入时写 `rounding: {"places": 1, "mode": "half_up"}`；`expected_value` 必须已经按声明精度填写，不会再次舍入后放行。数值字符串的科学计数法指数绝对值不得超过 100。
- `logic`：用于有限真假、排位或条件组合。`variables` 给出每个变量的有限取值，单个取值域必须使用同一种类型，排序比较两侧类型也必须一致，布尔值不按整数处理。`constraints` 给出公共条件，`options` 逐项给出待验证条件与 `mode`，四选一另写 `answer`。可用表达式为 `{"var":"变量"}`、布尔/整数/字符串常量、`{"not":...}`、`{"and":[...]}`、`{"or":[...]}`、`{"implies":[前件,后件]}`、`{"iff":[左,右]}`、`{"compare":["==|!=|<=|<|>=|>",左,右]}`、`{"all_different":["变量1","变量2"]}` 和 `{"count_true":{"items":[...],"op":"==","value":2}}`。
- 逻辑选项的 `constraints` 是条件数组，也可用 `assignments: {"变量":值}` 简写逐项赋值。`mode` 含义：`possible` 至少一个公共模型满足；`impossible` 没有；`necessary` 全部公共模型满足；`not_necessary` 至少一个公共模型不满足；`multiple_models` 至少两个公共模型满足。公共条件无可行模型时直接失败，禁止利用空集制造“必然”。
- `source_review`：用于直接原文依据、加强削弱或其他不宜可靠形式化的内容，必须填写具体 `reason`，说明人工核对依据。它只表示保留人工复核，不计入机器算式或逻辑通过数。

四选一算式示例：
`{"kind":"arithmetic","expression":"(120-100)/100*100","option_values":{"A":"10","B":"20","C":"25","D":"30"},"answer":"B"}`

开放数值示例：
`{"kind":"arithmetic","expression":"4382.6/1.143","expected_value":"3834.3","rounding":{"places":1,"mode":"half_up"}}`

逻辑排位示例的公共条件可写为：
`[{"all_different":["甲","乙","丙","丁"]},{"compare":["!=",{"var":"甲"},1]},{"compare":["<",{"var":"丙"},{"var":"丁"}]}]`；
选项 A 可写为 `{"mode":"possible","assignments":{"丙":1,"丁":2,"乙":3,"甲":4}}`。程序会枚举全部变量组合并要求只有声明的答案选项成立。
"""


def has_objective_quality_contract(manifest, contract):
    manifest_has = "quality_policy_version" in manifest
    contract_has = isinstance(contract, dict) and "quality_policy_version" in contract
    if manifest_has != contract_has:
        raise CoachError("客观内容质量预检契约的锚点不一致")
    if not manifest_has:
        return False
    if manifest.get("quality_policy_version") != OBJECTIVE_QUALITY_VERSION or contract.get("quality_policy_version") != OBJECTIVE_QUALITY_VERSION:
        raise CoachError("不支持的客观内容质量预检版本")
    return True


def fraction_text(value):
    if value.denominator == 1:
        return str(value.numerator)
    return format(float(value), ".12g")


def parse_fraction(value, label="数值"):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise CoachError(f"{label} 必须是纯数值或数值字符串")
    if isinstance(value, float) and not math.isfinite(value):
        raise CoachError(f"{label} 必须是有限数值")
    text = str(value).strip()
    if not text or len(text) > 100:
        raise CoachError(f"{label} 为空或过长")
    exponent = re.search(r"[eE]([+-]?\d+)$", text)
    if exponent and abs(int(exponent.group(1))) > 100:
        raise CoachError(f"{label} 的科学计数法指数绝对值不得超过 100")
    try:
        return Fraction(text)
    except (ValueError, ZeroDivisionError) as error:
        raise CoachError(f"{label} 不是有效数值：{text}") from error


def evaluate_arithmetic_expression(expression):
    if not isinstance(expression, str) or not expression.strip() or len(expression) > 1000:
        raise CoachError("算式 expression 必须是 1–1000 字符的字符串")
    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError, RecursionError) as error:
        raise CoachError("算式 expression 语法无效或嵌套过深") from error
    if sum(1 for _ in ast.walk(tree)) > 200:
        raise CoachError("算式 expression 过于复杂")

    def evaluate(node, depth=0):
        if depth > 50:
            raise CoachError("算式 expression 嵌套过深")
        if isinstance(node, ast.Expression):
            return evaluate(node.body, depth + 1)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            if isinstance(node.value, float) and not math.isfinite(node.value):
                raise CoachError("算式包含非有限数值")
            return Fraction(str(node.value))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = evaluate(node.operand, depth + 1)
            return value if isinstance(node.op, ast.UAdd) else -value
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            left = evaluate(node.left, depth + 1)
            right = evaluate(node.right, depth + 1)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if right == 0:
                raise CoachError("算式包含除零")
            return left / right
        raise CoachError("算式只允许数字、括号及 + - * /，不得包含变量、函数、百分号或其他代码")

    return evaluate(tree)


def apply_rounding(value, rounding):
    if rounding is None:
        return value
    if not isinstance(rounding, dict) or set(rounding) - {"places", "mode"}:
        raise CoachError("rounding 只能包含 places 和 mode")
    places = rounding.get("places")
    if isinstance(places, bool) or not isinstance(places, int) or not 0 <= places <= 6:
        raise CoachError("rounding.places 必须是 0–6 的整数")
    if rounding.get("mode", "half_up") != "half_up":
        raise CoachError("rounding.mode 仅支持 half_up")
    try:
        with localcontext() as context:
            context.prec = max(50, len(str(value.numerator)) + len(str(value.denominator)) + places + 10)
            decimal_value = Decimal(value.numerator) / Decimal(value.denominator)
            rounded = decimal_value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        return Fraction(rounded)
    except (InvalidOperation, ValueError) as error:
        raise CoachError("算式结果无法按指定精度舍入") from error


def resolved_answer(check, expected_answer, option_keys=None):
    supplied = check.get("answer")
    if supplied is not None and (not isinstance(supplied, str) or supplied.strip().upper() not in set(option_keys or "ABCD")):
        raise CoachError("quality_check.answer 必须是有效选项键")
    supplied = supplied.strip().upper() if isinstance(supplied, str) else None
    if expected_answer is not None and supplied is not None and expected_answer != supplied:
        raise CoachError("quality_check.answer 与题目答案不一致")
    answer = expected_answer or supplied
    if option_keys is not None and answer not in option_keys:
        raise CoachError("质量预检需要明确的答案选项键")
    return answer


def validate_arithmetic(check, expected_answer, require_options):
    allowed = {"kind", "expression", "option_values", "expected_value", "rounding", "answer"}
    if set(check) - allowed:
        raise CoachError("算式预检包含未知字段：" + "、".join(sorted(set(check) - allowed)))
    option_values = check.get("option_values")
    expected_value = check.get("expected_value")
    if require_options and option_values is None:
        raise CoachError("四选一算式预检必须提供 option_values")
    if (option_values is None) == (expected_value is None):
        raise CoachError("算式预检必须在 option_values 与 expected_value 中恰好选择一种")
    value = apply_rounding(evaluate_arithmetic_expression(check.get("expression")), check.get("rounding"))
    if option_values is not None:
        if not isinstance(option_values, dict) or set(option_values) != set("ABCD"):
            raise CoachError("option_values 必须恰好包含 A、B、C、D")
        values = {key: parse_fraction(option_values[key], f"选项 {key} 数值") for key in "ABCD"}
        answer = resolved_answer(check, expected_answer, set(values))
        matches = [key for key, option_value in values.items() if option_value == value]
        if matches != [answer]:
            raise CoachError(f"算式结果为 {fraction_text(value)}，对应选项为 {'、'.join(matches) or '无'}，与答案 {answer} 不唯一匹配")
        return
    answer = resolved_answer(check, expected_answer)
    expected = parse_fraction(expected_value, "expected_value")
    if value != expected:
        raise CoachError(f"算式结果为 {fraction_text(value)}，与 expected_value {fraction_text(expected)} 不一致")


def require_boolean(value):
    if not isinstance(value, bool):
        raise CoachError("逻辑表达式必须产生布尔值")
    return value


def validate_domain_value(value):
    if isinstance(value, bool):
        return
    if isinstance(value, int):
        return
    if isinstance(value, str) and len(value) <= 100:
        return
    raise CoachError("逻辑变量取值只能是布尔值、整数或不超过 100 字符的字符串")


def compare_values(operator, left, right):
    same_type = type(left) is type(right)
    if operator == "==":
        return same_type and left == right
    if operator == "!=":
        return not same_type or left != right
    if not same_type:
        raise CoachError("逻辑排序比较两侧必须使用相同类型，布尔值不能当作整数")
    if operator == "<":
        return left < right
    if operator == "<=":
        return left <= right
    if operator == ">":
        return left > right
    return left >= right


def evaluate_logic(node, model, variables, depth=0):
    if depth > 30:
        raise CoachError("逻辑表达式嵌套过深")
    if isinstance(node, dict):
        if len(node) != 1:
            raise CoachError("每个逻辑表达式节点只能包含一个操作")
        operation, value = next(iter(node.items()))
        if operation == "var":
            if not isinstance(value, str) or value not in variables:
                raise CoachError(f"逻辑表达式引用了未知变量：{value}")
            return model[value]
        if operation == "not":
            return not require_boolean(evaluate_logic(value, model, variables, depth + 1))
        if operation in {"and", "or"}:
            if not isinstance(value, list) or not 1 <= len(value) <= 50:
                raise CoachError(f"{operation} 必须包含 1–50 个子表达式")
            values = [require_boolean(evaluate_logic(item, model, variables, depth + 1)) for item in value]
            return all(values) if operation == "and" else any(values)
        if operation in {"implies", "iff"}:
            if not isinstance(value, list) or len(value) != 2:
                raise CoachError(f"{operation} 必须恰好包含两个子表达式")
            left = require_boolean(evaluate_logic(value[0], model, variables, depth + 1))
            right = require_boolean(evaluate_logic(value[1], model, variables, depth + 1))
            return (not left or right) if operation == "implies" else left == right
        if operation == "compare":
            if not isinstance(value, list) or len(value) != 3 or value[0] not in COMPARISONS:
                raise CoachError("compare 必须为 [比较符, 左值, 右值]")
            try:
                return compare_values(value[0], evaluate_logic(value[1], model, variables, depth + 1), evaluate_logic(value[2], model, variables, depth + 1))
            except TypeError as error:
                raise CoachError("逻辑比较符两侧的值的类型不兼容") from error
        if operation == "all_different":
            if not isinstance(value, list) or not 2 <= len(value) <= 20 or any(name not in variables for name in value):
                raise CoachError("all_different 必须列出 2–20 个已声明变量")
            values = [model[name] for name in value]
            typed_values = {(type(item).__name__, item) for item in values}
            return len(typed_values) == len(values)
        if operation == "count_true":
            if not isinstance(value, dict) or set(value) != {"items", "op", "value"} or value["op"] not in COMPARISONS:
                raise CoachError("count_true 必须包含 items、op 和 value")
            if not isinstance(value["items"], list) or not 1 <= len(value["items"]) <= 50:
                raise CoachError("count_true.items 必须包含 1–50 个条件")
            if isinstance(value["value"], bool) or not isinstance(value["value"], int):
                raise CoachError("count_true.value 必须是整数")
            count = sum(require_boolean(evaluate_logic(item, model, variables, depth + 1)) for item in value["items"])
            return compare_values(value["op"], count, value["value"])
        raise CoachError(f"不支持的逻辑操作：{operation}")
    validate_domain_value(node)
    return node


def logic_constraints(value, variables):
    if not isinstance(value, list) or len(value) > 100:
        raise CoachError("逻辑 constraints 必须是至多 100 项的数组")
    return value


def option_conditions(option, variables):
    constraints = logic_constraints(option.get("constraints", []), variables)
    assignments = option.get("assignments")
    if assignments is not None:
        if not isinstance(assignments, dict) or not assignments:
            raise CoachError("逻辑选项 assignments 必须是非空对象")
        for name, value in assignments.items():
            if name not in variables:
                raise CoachError(f"逻辑选项 assignments 引用未知变量：{name}")
            validate_domain_value(value)
        constraints = constraints + [{"compare": ["==", {"var": name}, value]} for name, value in assignments.items()]
    return constraints


def logic_tree_size(expressions):
    pending = list(expressions)
    count = 0
    while pending:
        node = pending.pop()
        count += 1
        if count > 3000:
            raise CoachError("逻辑表达式总节点数不得超过 3000")
        if isinstance(node, dict):
            pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)
    return count


def validate_logic(check, expected_answer):
    allowed = {"kind", "variables", "constraints", "options", "answer"}
    if set(check) - allowed:
        raise CoachError("逻辑预检包含未知字段：" + "、".join(sorted(set(check) - allowed)))
    variables = check.get("variables")
    if not isinstance(variables, dict) or not 1 <= len(variables) <= 12:
        raise CoachError("逻辑 variables 必须声明 1–12 个变量")
    names = []
    domains = []
    combinations = 1
    for name, domain in variables.items():
        if not isinstance(name, str) or not name.strip() or len(name) > 40 or name != name.strip():
            raise CoachError("逻辑变量名必须是去除首尾空白后不超过 40 字符的非空字符串")
        if not isinstance(domain, list) or not 1 <= len(domain) <= 8:
            raise CoachError(f"逻辑变量 {name} 的取值域必须包含 1–8 项")
        for value in domain:
            validate_domain_value(value)
        if len({type(value) for value in domain}) != 1:
            raise CoachError(f"逻辑变量 {name} 的取值域必须使用同一种类型")
        if len(set(domain)) != len(domain):
            raise CoachError(f"逻辑变量 {name} 的取值域存在重复值")
        names.append(name)
        domains.append(domain)
        combinations *= len(domain)
    if combinations > MAX_LOGIC_COMBINATIONS:
        raise CoachError(f"逻辑组合数不得超过 {MAX_LOGIC_COMBINATIONS}")
    common = logic_constraints(check.get("constraints", []), variables)
    options = check.get("options")
    if not isinstance(options, dict) or set(options) != set("ABCD"):
        raise CoachError("逻辑 options 必须恰好包含 A、B、C、D")
    answer = resolved_answer(check, expected_answer, set(options))
    prepared = {}
    for key, option in options.items():
        if not isinstance(option, dict) or set(option) - {"mode", "constraints", "assignments"}:
            raise CoachError(f"逻辑选项 {key} 格式无效")
        mode = option.get("mode")
        if mode not in LOGIC_MODES:
            raise CoachError(f"逻辑选项 {key} 的 mode 无效")
        prepared[key] = (mode, option_conditions(option, variables))
    expression_count = logic_tree_size(common + [condition for _, conditions in prepared.values() for condition in conditions])
    if combinations * max(1, expression_count) > MAX_LOGIC_WORK:
        raise CoachError("逻辑组合数与表达式复杂度的乘积过大，请简化模型")
    base_models = []
    for values in itertools.product(*domains):
        model = dict(zip(names, values))
        if all(require_boolean(evaluate_logic(condition, model, variables)) for condition in common):
            base_models.append(values)
    if not base_models:
        raise CoachError("逻辑公共条件没有可行模型，无法判断选项")
    valid_options = []
    for key in "ABCD":
        mode, conditions = prepared[key]
        matches = 0
        for values in base_models:
            model = dict(zip(names, values))
            if all(require_boolean(evaluate_logic(condition, model, variables)) for condition in conditions):
                matches += 1
        valid = {
            "possible": matches > 0,
            "impossible": matches == 0,
            "necessary": matches == len(base_models),
            "not_necessary": matches < len(base_models),
            "multiple_models": matches >= 2,
        }[mode]
        if valid:
            valid_options.append(key)
    if valid_options != [answer]:
        raise CoachError(f"逻辑枚举得到成立选项 {'、'.join(valid_options) or '无'}，与唯一答案 {answer} 不一致")


def validate_objective_check(check, expected_answer=None, require_options=False, allowed_kinds=QUALITY_KINDS):
    if not isinstance(check, dict):
        raise CoachError("quality_check 必须是对象")
    kind = check.get("kind")
    if kind not in QUALITY_KINDS or kind not in allowed_kinds:
        raise CoachError("quality_check.kind 必须为 arithmetic、logic 或 source_review，并符合当前练习类型")
    if kind == "arithmetic":
        validate_arithmetic(check, expected_answer, require_options)
    elif kind == "logic":
        validate_logic(check, expected_answer)
    else:
        if set(check) - {"kind", "reason"}:
            raise CoachError("source_review 只能包含 kind 和 reason")
        reason = check.get("reason")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
            raise CoachError("source_review.reason 必须是 1–1000 字符的具体复核说明")
    return kind


def similarity_text(value):
    value = unicodedata.normalize("NFKC", value or "").casefold()
    value = value[:MAX_SIMILARITY_CHARACTERS]
    return re.sub(r"(?<![a-z])[-+]?\d+(?:\.\d+)?%?", "#", value)


def compact_similarity_text(value):
    return re.sub(r"[\W_]+", "", similarity_text(value))


def character_ngrams(value, size=3):
    return {value[index:index + size] for index in range(max(0, len(value) - size + 1))}


def near_duplicate_reason(left, right):
    left_compact = compact_similarity_text(left)
    right_compact = compact_similarity_text(right)
    if min(len(left_compact), len(right_compact)) < 12:
        return None
    ratio = SequenceMatcher(None, left_compact, right_compact).ratio()
    if ratio >= 0.92:
        return f"整体相似度 {ratio:.2f}"
    left_grams = character_ngrams(left_compact)
    right_grams = character_ngrams(right_compact)
    if left_grams and right_grams:
        containment = len(left_grams & right_grams) / min(len(left_grams), len(right_grams))
        if containment >= 0.92:
            return f"题干片段覆盖率 {containment:.2f}"
    def segments(value):
        return {
            compact
            for part in re.split(r"[。！？!?；;\n]+", similarity_text(value))
            if len(compact := re.sub(r"[\W_]+", "", part)) >= 8
        }
    shared = segments(left) & segments(right)
    shared_length = sum(len(item) for item in shared)
    coverage = shared_length / min(len(left_compact), len(right_compact))
    if len(shared) >= 2 and shared_length >= 16 and coverage >= 0.45:
        return f"共享 {len(shared)} 个实质题干片段，覆盖率 {coverage:.2f}"
    return None


def validate_quality_entries(entries, require_checks=True, duplicate_check=True, allowed_kinds=QUALITY_KINDS):
    report = {
        "version": OBJECTIVE_QUALITY_VERSION,
        "total": len(entries),
        "machine_checked": 0,
        "arithmetic_checked": 0,
        "logic_checked": 0,
        "source_review_required": 0,
        "not_checked": 0,
        "near_duplicate_count": 0,
        "semantic_review_required": True,
        "difficulty_calibrated": False,
    }
    for index, entry in enumerate(entries, 1):
        identifier = entry.get("id") or str(index)
        check = entry.get("quality_check")
        required = entry.get("required", require_checks)
        if check is None:
            if required:
                raise CoachError(f"{identifier} 缺少 quality_check")
            report["not_checked"] += 1
            continue
        try:
            kind = validate_objective_check(
                check,
                expected_answer=entry.get("answer"),
                require_options=entry.get("require_options", False),
                allowed_kinds=entry.get("allowed_kinds", allowed_kinds),
            )
        except CoachError as error:
            raise CoachError(f"{identifier} 未通过质量预检：{error}") from error
        if kind == "source_review":
            report["source_review_required"] += 1
        else:
            report["machine_checked"] += 1
            report[f"{kind}_checked"] += 1
    if duplicate_check:
        duplicates = []
        for left_index, left in enumerate(entries):
            for right in entries[left_index + 1:]:
                reason = near_duplicate_reason(left.get("stem", ""), right.get("stem", ""))
                if reason and left.get("generation_mode") == right.get("generation_mode") == "data_analysis":
                    same_material = left.get("material_id") and left.get("material_id") == right.get("material_id")
                    different_test_point = compact_similarity_text(left.get("test_point", "")) != compact_similarity_text(right.get("test_point", ""))
                    different_stems = compact_similarity_text(left.get("stem", "")) != compact_similarity_text(right.get("stem", ""))
                    if same_material and different_test_point and different_stems:
                        continue
                if reason:
                    duplicates.append({"left": left.get("id"), "right": right.get("id"), "reason": reason})
        if duplicates:
            details = "；".join(f"{item['left']} 与 {item['right']}（{item['reason']}）" for item in duplicates[:5])
            raise CoachError("存在近似重复题干，请更换核心条件或母题：" + details)
    if report["source_review_required"]:
        report["status"] = "manual_review_required"
    elif report["machine_checked"]:
        report["status"] = "machine_checks_passed"
    else:
        report["status"] = "no_applicable_checks"
    return report
