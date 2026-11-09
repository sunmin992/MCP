import copy
import json
import tempfile
import unittest
from pathlib import Path

from mt_cases import load_cases, templates, aspect_vocabulary, said

BASE = {
    "id": "t1", "awnType": "IMKI", "sageType": "Ambiguous",
    "utterance": "쓰레기 수거 시각을 바꾸면 민원이 줄어?",
    "intent": {"answers": {"decision:collectionTimeMinutes": "14시"}, "otherwise": "상관없어, 기본값으로"},
    "expected": {"requirements": {"constraints": [{"name": "complaintCount", "value": 3, "unit": "개"}]}},
    "expectedCandidates": ["waste-collection-sim"],
    "expectedDecisions": {"collectionTimeMinutes": 14},
    "neededAspects": ["decision:collectionTimeMinutes"],
    "expectedQuestions": {"decision:collectionTimeMinutes": "수거 시각을 몇 시로 할까요?"},
    "endState": "READY", "expectedServer": "waste-collection-sim", "reviewed": True,
}


def load(**over):
    c = copy.deepcopy(BASE)
    c.update(over)
    c = {k: v for k, v in c.items() if not (k == "expectedServer" and v is None)}
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "c.jsonl"
        p.write_text(json.dumps(c, ensure_ascii=False) + "\n", encoding="utf-8")
        return load_cases(p, allow_draft=over.get("_draft", False))


class MtCasesTest(unittest.TestCase):
    def test_valid_case_loads(self):
        self.assertEqual(load(), [BASE])

    def test_unreviewed_is_rejected_unless_draft(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.jsonl"
            p.write_text(json.dumps(dict(BASE, reviewed=False), ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_cases(p, allow_draft=False)
            self.assertEqual(len(load_cases(p, allow_draft=True)), 1)

    def test_needed_aspect_must_be_in_vocabulary(self):
        with self.assertRaises(ValueError):
            load(neededAspects=["decision:noSuchKey"])

    def test_expected_decision_must_fit_template(self):
        load(expectedDecisions={"collectionTimeMinutes": 14})
        for bad in ({"truckType": "BIG"}, {"collectionTimeMinutes": 2000}):
            with self.assertRaises(ValueError):
                load(expectedDecisions=bad)

    def test_every_needed_aspect_has_expected_question(self):
        with self.assertRaises(ValueError):
            load(expectedQuestions={})

    def test_end_state_values(self):
        load(endState="READY")
        for s in ("ADJUST", "REFUSE"):
            load(endState=s, expectedServer=None)
        with self.assertRaises(ValueError):
            load(endState="DONE")

    def test_ready_needs_expected_server(self):
        with self.assertRaisesRegex(ValueError, "t1: .*expectedServer"):
            load(expectedServer=None)

    def test_expected_server_must_be_candidate(self):
        with self.assertRaisesRegex(ValueError, "t1: .*expectedServer"):
            load(expectedServer="pohang-parking-sim")

    def test_expected_server_only_on_ready(self):
        with self.assertRaisesRegex(ValueError, "t1: .*expectedServer"):
            load(endState="ADJUST")

    def test_vocabulary(self):
        v = aspect_vocabulary(BASE)
        for a in ("regionId", "constraints.complaintCount", "choose", "adjust:regionId",
                  "decision:truckType", "none"):
            self.assertIn(a, v)
        self.assertIn("waste-collection-sim", templates())
        self.assertNotIn("preferences.complaintCount", v)

    def test_old_server_id_is_read_as_renamed(self):
        # 사례 파일(docs/reports)은 기록이라 고치지 않는다 — 옛 serverId 는 새 이름으로 읽는다.
        got = load(expectedCandidates=["jangnyang-waste-sim"], expectedServer="jangnyang-waste-sim")
        self.assertEqual(got[0]["expectedCandidates"], ["waste-collection-sim"])
        self.assertEqual(got[0]["expectedServer"], "waste-collection-sim")

    def test_unknown_candidate_rejected(self):
        with self.assertRaisesRegex(ValueError, "알 수 없는 시뮬레이터"):
            load(expectedCandidates=["no-such-sim"], neededAspects=[], expectedQuestions={},
                 expectedDecisions={})

    def test_none_not_a_need_but_empty_ok(self):
        with self.assertRaises(ValueError):
            load(neededAspects=["none"], expectedQuestions={"none": "x"})
        load(neededAspects=[], expectedQuestions={}, expectedDecisions={})
        self.assertIn("none", aspect_vocabulary(BASE))

    def test_intent_answers_required_and_keys_in_vocabulary(self):
        with self.assertRaisesRegex(ValueError, "t1: .*intent.answers"):
            load(intent={"otherwise": "x"})
        with self.assertRaisesRegex(ValueError, "t1: .*decision:noSuchKey"):
            load(intent={"answers": {"decision:noSuchKey": "x"}})
        load(intent={"answers": {}})

    def test_said_includes_assistant_prior_turns_in_order(self):
        c = dict(utterance="그걸로 돌려줘", priorTurns=[{"role": "user", "text": "창구 시뮬레이션"},
                                                     {"role": "assistant", "text": "대기 한도 30분으로 정했습니다"}])
        self.assertEqual(said(c), "창구 시뮬레이션 앞서 정한 내용: 대기 한도 30분으로 정했습니다 그걸로 돌려줘")


if __name__ == "__main__":
    unittest.main()


class RegionBasisTest(unittest.TestCase):
    """'실행 범위'(regionBasis)는 템플릿 밖의 결정이지만 사례 · 대조 · 응답 읽기에서 결정으로 다룬다."""

    def test_vocabulary_and_value_check(self):
        case = dict(expectedCandidates=["waste-collection-sim"])
        self.assertIn("decision:regionBasis", aspect_vocabulary(case))
        import mt_cases
        keys = {t["answerKey"]: t for t in mt_cases.case_decisions(templates(), "waste-collection-sim")}
        self.assertTrue(mt_cases._fits(keys["regionBasis"], "ASSUMED_BLOCK"))
        self.assertFalse(mt_cases._fits(keys["regionBasis"], "WHOLE_DONG"))

    def test_decisions_reads_region_basis(self):
        import mt_tools
        view = dict(decisionRoles=dict(intentDefaults=dict(truckCount=1)),
                    validation=dict(region=dict(regionBasis="PUBLIC_MAP_BLOCK")))
        self.assertEqual(dict(truckCount=1, regionBasis="PUBLIC_MAP_BLOCK"), mt_tools.decisions(view))
        self.assertEqual(dict(truckCount=1), mt_tools.decisions(dict(decisionRoles=view["decisionRoles"])))
