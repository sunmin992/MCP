import unittest

import mt_judge
import mt_user

CASE = dict(
    id='T1', utterance='쓰레기 수거를 돌려줘', expected={'requirements': {}}, expectedCandidates=['jangnyang-waste-sim'],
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
