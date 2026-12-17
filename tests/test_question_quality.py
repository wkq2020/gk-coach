import unittest

import helpers
from gk_coach.question_quality import (
    has_objective_quality_contract,
    near_duplicate_reason,
    validate_objective_check,
    validate_quality_entries,
)


def arithmetic(answer="B", result="20"):
    return {
        "kind": "arithmetic", "expression": "(120-100)/100*100",
        "option_values": {"A": "10", "B": result, "C": "25", "D": "30"}, "answer": answer,
    }


def arrangement(answer="B", exclude_last=False):
    common = [
        {"all_different": ["甲", "乙", "丙", "丁"]},
        {"compare": ["!=", {"var": "甲"}, 1]},
        {"compare": ["!=", {"var": "乙"}, 4]},
        {"compare": ["<", {"var": "丙"}, {"var": "丁"}]},
    ]
    if exclude_last:
        common.append({"compare": ["!=", {"var": "甲"}, 4]})
    return {
        "kind": "logic", "variables": {name: [1, 2, 3, 4] for name in "甲乙丙丁"},
        "constraints": common,
        "options": {
            "A": {"mode": "possible", "assignments": {"丙": 1, "丁": 2, "乙": 3, "甲": 4}},
            "B": {"mode": "possible", "assignments": {"乙": 1, "甲": 2, "丙": 3, "丁": 4}},
            "C": {"mode": "possible", "assignments": {"甲": 1, "丁": 2, "乙": 3, "丙": 4}},
            "D": {"mode": "possible", "assignments": {"丙": 1, "乙": 2, "丁": 3, "甲": 4}},
        },
        "answer": answer,
    }


def conditional_plan():
    return {
        "kind": "logic", "variables": {name: [False, True] for name in "甲乙丙"},
        "constraints": [
            {"count_true": {"items": [{"var": "甲"}, {"var": "乙"}, {"var": "丙"}], "op": "<=", "value": 1}},
            {"implies": [{"var": "甲"}, {"not": {"var": "乙"}}]},
            {"implies": [{"not": {"var": "乙"}}, {"var": "丙"}]},
            {"not": {"var": "甲"}},
        ],
        "options": {
            "A": {"mode": "multiple_models"},
            "B": {"mode": "necessary", "constraints": [{"var": "乙"}]},
            "C": {"mode": "necessary", "constraints": [{"var": "丙"}]},
            "D": {"mode": "possible", "assignments": {"甲": False, "乙": False, "丙": False}},
        },
        "answer": "A",
    }


class QuestionQualityTests(unittest.TestCase):
    def test_arithmetic_exact_result_rounding_and_unique_option(self):
        self.assertEqual(validate_objective_check(arithmetic()), "arithmetic")
        validate_objective_check({
            "kind": "arithmetic", "expression": "4382.6/1.143", "expected_value": "3834.3",
            "rounding": {"places": 1, "mode": "half_up"},
        })
        validate_objective_check({
            "kind": "arithmetic", "expression": "1000/3200*100", "expected_value": "31.3",
            "rounding": {"places": 1, "mode": "half_up"},
        })

    def test_arithmetic_rejects_wrong_answer_ambiguity_and_code(self):
        with self.assertRaisesRegex(ValueError, "与答案 A"):
            validate_objective_check(arithmetic(answer="A"))
        with self.assertRaisesRegex(ValueError, "不唯一匹配"):
            validate_objective_check(arithmetic(answer="B", result="20") | {"option_values": {"A": "20", "B": "20", "C": "25", "D": "30"}})
        with self.assertRaisesRegex(ValueError, "只允许"):
            validate_objective_check(arithmetic() | {"expression": "__import__('os').system('echo unsafe')"})
        with self.assertRaisesRegex(ValueError, "除零"):
            validate_objective_check(arithmetic() | {"expression": "1/0"})

    def test_logic_rejects_multiple_solutions_and_accepts_single_option_fix(self):
        with self.assertRaisesRegex(ValueError, "A、B、D"):
            validate_objective_check(arrangement())
        self.assertEqual(validate_objective_check(arrangement(exclude_last=True)), "logic")

    def test_conditional_models_distinguish_uncertainty_from_all_none(self):
        self.assertEqual(validate_objective_check(conditional_plan()), "logic")
        with self.assertRaisesRegex(ValueError, "与唯一答案 D 不一致"):
            validate_objective_check(conditional_plan() | {"answer": "D"})
        no_models = conditional_plan()
        no_models["constraints"].append({"compare": ["==", {"var": "甲"}, True]})
        with self.assertRaisesRegex(ValueError, "没有可行模型"):
            validate_objective_check(no_models)

    def test_shared_dialogue_is_near_duplicate_even_when_suffix_differs(self):
        first = "甲说：‘乙说的是真话。’乙说：‘丙说的是假话。’丙说：‘甲说的是假话。’已知三人中只有一人说真话，且丙说的是真话。由此可以确定："
        second = "甲说：‘乙说的是真话。’乙说：‘丙说的是假话。’丙说：‘甲说的是假话。’已知三人中恰有一人说了真话。下列判断正确的是："
        self.assertIsNotNone(near_duplicate_reason(first, second))
        self.assertIsNone(near_duplicate_reason("甲、乙两人合作完成工程，求所需时间", "某商品先提价再打折，求最终利润率"))
        entries = [
            {"id": "q1", "stem": first, "quality_check": {"kind": "source_review", "reason": "人工核对全部条件"}},
            {"id": "q2", "stem": second, "quality_check": {"kind": "source_review", "reason": "人工核对全部条件"}},
        ]
        with self.assertRaisesRegex(ValueError, "近似重复题干.*q1 与 q2"):
            validate_quality_entries(entries)

    def test_report_separates_machine_checks_from_source_review(self):
        report = validate_quality_entries([
            {"id": "q1", "stem": "计算同比增长率", "answer": "B", "require_options": True, "quality_check": arithmetic()},
            {"id": "q2", "stem": "根据原文识别作者", "quality_check": {"kind": "source_review", "reason": "原文第一行直接给出作者，选项无歧义"}},
        ])
        self.assertEqual(report["machine_checked"], 1)
        self.assertEqual(report["arithmetic_checked"], 1)
        self.assertEqual(report["source_review_required"], 1)
        self.assertEqual(report["status"], "manual_review_required")
        self.assertTrue(report["semantic_review_required"])
        self.assertFalse(report["difficulty_calibrated"])

    def test_contract_and_per_entry_requirements_are_enforced(self):
        self.assertFalse(has_objective_quality_contract({}, {}))
        self.assertTrue(has_objective_quality_contract({"quality_policy_version": 1}, {"quality_policy_version": 1}))
        with self.assertRaisesRegex(ValueError, "锚点不一致"):
            has_objective_quality_contract({"quality_policy_version": 1}, {})
        with self.assertRaisesRegex(ValueError, "q1 缺少 quality_check"):
            validate_quality_entries([{"id": "q1", "stem": "题"}])
        with self.assertRaisesRegex(ValueError, "符合当前练习类型"):
            validate_objective_check(arithmetic(), allowed_kinds={"source_review"})


if __name__ == "__main__":
    unittest.main()
