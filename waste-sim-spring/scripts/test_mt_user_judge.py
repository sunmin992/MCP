import unittest

import mt_judge
import mt_user

CASE = dict(
    id='T1', utterance='쓰레기 수거를 돌려줘', expected={'requirements': {}}, expectedCandidates=['waste-collection-sim'],
    intent=dict(answers={'simulationDuration': '이틀 동안', 'decision:collectionTimeMinutes': '오전 6시에'},
                otherwise='상관없어, 기본값으로'))


def fake(aspects):
    return lambda model, system, user, schema, temperature=0: {'aspects': aspects}


class UserTest(unittest.TestCase):
    def test_reply_uses_only_prepared_answers(self):
        r = mt_user.reply(CASE, '기간은요?', None, llm=fake(['simulationDuration']))
        self.assertEqual(r['text'], '이틀 동안')
        self.assertNotIn('오전 6시에', r['text'])
        self.assertTrue(r['understood'])

    def test_reply_unknown_aspect_uses_otherwise(self):
        r = mt_user.reply(CASE, '차량 종류는요?', None, llm=fake(['decision:truckType']))
        self.assertEqual(r['text'], '상관없어, 기본값으로')

    def test_reply_not_understood(self):
        r = mt_user.reply(CASE, '???', None, llm=fake(['none']))
        self.assertIs(r['understood'], False)

    def test_reply_offered_defaults(self):
        r = mt_user.reply(CASE, '기본값으로 갈까요?',
                          ['decision:truckType', 'decision:collectionTimeMinutes'], llm=fake([]))
        self.assertEqual(r['text'], '오전 6시에 나머지는 그대로 해줘')


STATED = dict(CASE, expected={'requirements': {'regionId': '덕명동', 'constraints': [{'name': 'n', 'value': 1}]}})


class StatedTest(unittest.TestCase):
    def test_already_stated_aspect_restates_utterance(self):
        for a in ('regionId', 'constraints.n'):
            r = mt_user.reply(STATED, '?', None, llm=fake([a]))
            self.assertEqual(r['text'], '아까 말한 대로예요: 쓰레기 수거를 돌려줘')

    def test_prior_turns_alone_do_not_make_aspect_stated(self):
        case = dict(CASE, priorTurns=[dict(role='user', text='x')], expected={'requirements': {'simulationDuration': {}}})
        r = mt_user.reply(case, '?', None, llm=fake(['timeResolution']))
        self.assertEqual(r['text'], '상관없어, 기본값으로')

    def test_mixed_answers_then_restatement_once(self):
        r = mt_user.reply(STATED, '?', None, llm=fake(['simulationDuration', 'regionId', 'constraints.n']))
        self.assertEqual(r['text'], '이틀 동안 아까 말한 대로예요: 쓰레기 수거를 돌려줘')

    def test_unstated_aspect_still_otherwise(self):
        r = mt_user.reply(STATED, '?', None, llm=fake(['timeResolution']))
        self.assertEqual(r['text'], '상관없어, 기본값으로')


M24 = dict(id='M24', utterance='아까 그 설정에서 수거 시각만 밤 10시로 바꿔줘',
           priorTurns=[dict(role='user', text='장량동 수거를 2대로 2주 돌려줘'), dict(role='assistant', text='준비했습니다')],
           expected={'requirements': {}}, expectedCandidates=['waste-collection-sim'], expectedServer='waste-collection-sim',
           expectedDecisions={'truckCount': 2, 'collectionTimeMinutes': 1320},
           intent=dict(answers={}, otherwise='상관없어, 기본값으로'))
SAID = '아까 말한 대로예요: 장량동 수거를 2대로 2주 돌려줘 앞서 정한 내용: 준비했습니다 아까 그 설정에서 수거 시각만 밤 10시로 바꿔줘'


class IntendedDecisionTest(unittest.TestCase):
    def test_asked_intended_decision_restates_not_default(self):
        r = mt_user.reply(M24, '차는 몇 대요?', None, llm=fake(['decision:truckCount']))
        self.assertEqual(r['text'], SAID)

    def test_offered_intended_decision_restates_without_keep_rest(self):
        r = mt_user.reply(M24, '기본값으로 갈까요?', ['decision:truckCount'], llm=fake([]))
        self.assertEqual(r['text'], SAID)
        r = mt_user.reply(M24, '?', ['decision:truckCount', 'decision:seeds'], llm=fake([]))
        self.assertEqual(r['text'], SAID + ' 나머지는 그대로 해줘')  # seeds 는 의도에 없다

    def test_intended_decision_equal_to_default_is_accepting_default(self):
        e01 = dict(M24, priorTurns=[], expectedDecisions={'truckType': 'LARGE_5TON', 'truckCount': 2})  # 5톤 = 기본값
        r = mt_user.reply(e01, '차량 크기는요?', None, llm=fake(['decision:truckType']))
        self.assertEqual(r['text'], '상관없어, 기본값으로')
        r = mt_user.reply(e01, '?', ['decision:truckType'], llm=fake([]))
        self.assertEqual(r['text'], '나머지는 그대로 해줘')
        r = mt_user.reply(e01, '?', ['decision:truckType', 'decision:truckCount'], llm=fake([]))
        self.assertEqual(r['text'], f"아까 말한 대로예요: {M24['utterance']} 나머지는 그대로 해줘")

    def test_choose_without_answer_names_expected_server(self):
        r = mt_user.reply(M24, '어느 시뮬레이터로 할까요?', None, llm=fake(['choose']))
        self.assertEqual(r['text'], '생활폐기물 수거 시뮬레이터 (요청한 지역의 공개 지도 블록 구성 지원) 쪽으로 해 줘')


class JudgeTest(unittest.TestCase):
    def test_judge_drops_none_with_others(self):
        self.assertEqual(mt_judge.aspects(CASE, '질문', llm=fake(['choose', 'none'])), ['choose'])

    def test_judge_keeps_lone_none(self):
        self.assertEqual(mt_judge.aspects(CASE, '질문', llm=fake(['none'])), ['none'])

    def test_similar_uses_injected_embed(self):
        self.assertAlmostEqual(mt_judge.similar('a', 'b', emb=lambda t: [[1, 0], [1, 0]]), 1.0)

    def test_final_matches_intent(self):
        llm = lambda model, system, user, schema, temperature=0: {'matches': True}
        self.assertIs(mt_judge.final_matches_intent(CASE, {'endState': 'READY'}, llm=llm), True)


if __name__ == '__main__':
    unittest.main()
