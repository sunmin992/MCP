import unittest

import mt_agent_ours

JANG = 'jangnyang-waste-sim'
RAW = dict(domain='waste-collection', spatialScale=None, regionId='덕명동', simulationDuration=None,
           timeResolution=None, requiredOutputs=None, constraints=None, preferences=None,
           evidence=[dict(field='regionId', quote='덕명동')])
CASE = dict(id='T1', utterance='덕명동 쓰레기 수거를 돌려줘')


class FakeLlm:
    """스키마 모양으로 어느 호출인지 가려 정해 둔 답을 낸다."""

    def __init__(self, values=None, server=None):
        self.values, self.server, self.calls = values or {}, server, []

    def __call__(self, model, system, user, schema, temperature=0):
        self.calls.append(dict(user=user, schema=schema, temperature=temperature))
        props = schema.get('properties', {})
        if 'question' in props:
            return {'question': '무엇으로 할까요?'}
        if 'values' in props:
            return {'values': self.values}
        if 'serverId' in props:
            return {'serverId': self.server}
        return dict(RAW)


def seq(*replies):
    """부를 때마다 다음 답을 낸다. 받은 인수는 calls 에 남긴다."""
    calls = []

    def f(*args):
        calls.append(args)
        return replies[min(len(calls), len(replies)) - 1]
    f.calls = calls
    return f


def dialog(*texts):
    turns = [dict(role='user', text=CASE['utterance'])]
    for t in texts:
        turns += [dict(role='agent', action={'kind': 'ASK'}), dict(role='user', text=t)]
    return dict(case=CASE, turns=turns)


BLOCK = dict(kind='BLOCKED', message="근거 검사(GUARD): timeResolution: 근거 구절 '하루' 에 결과를 볼 간격을 뜻하는 말이 없습니다",
             serverIds=[], adjustments=[])
MATCH = dict(kind='MATCH', serverIds=[JANG], adjustments=[], selection={'serverId': JANG})
CHOICES = [dict(answerKey=k, label=k, question=f'{k}?', defaultValue=1) for k in ('truckType', 'truckCount', 'seeds')]


def agent(broker, neighborhood=None, llm=None):
    return mt_agent_ours.OursAgent('m', broker=broker, neighborhood=neighborhood or seq(), llm=llm or FakeLlm())


class OursTest(unittest.TestCase):
    def test_ours_retries_block_once_then_asks(self):
        broker, llm = seq(BLOCK, BLOCK), FakeLlm()
        a = agent(broker, llm=llm).step(dialog())
        self.assertEqual(a['kind'], 'ASK')
        self.assertEqual(a['serverAspects'], ['timeResolution'])
        self.assertEqual(len(broker.calls), 2)
        self.assertTrue(all(c['temperature'] == 0.5 for c in llm.calls))

    def test_ours_choose_asks_choice(self):
        a = agent(seq(dict(kind='CHOOSE', serverIds=[JANG, 'bukgu-district-waste-sim'], adjustments=[]))).step(dialog())
        self.assertEqual((a['kind'], a['serverAspects']), ('ASK', ['choose']))

    def test_ours_needs_choice_is_one_turn(self):
        a = agent(seq(MATCH), seq(dict(kind='NEEDS_CHOICE', choices=CHOICES))).step(dialog())
        self.assertEqual(a['kind'], 'ASK')
        self.assertEqual(a['serverAspects'], ['decision:truckType', 'decision:truckCount', 'decision:seeds'])

    def test_ours_ready_on_unconfirmed(self):
        a = agent(seq(MATCH), seq(dict(kind='UNCONFIRMED', decisions={'days': 2}))).step(dialog())
        self.assertEqual(a['kind'], 'READY')
        self.assertEqual(a['outcome']['serverId'], JANG)
        self.assertEqual(a['outcome']['decisions'], {'days': 2})
        self.assertEqual(a['outcome']['requirements']['regionId'], '덕명동')

    def test_ours_none_refuses(self):
        self.assertEqual(agent(seq(dict(kind='NONE', serverIds=[], adjustments=[]))).step(dialog())['kind'], 'REFUSE')

    def test_ours_needs_input_asks_missing_keys(self):
        nb = seq(dict(kind='NEEDS_INPUT', missing=[{'answerKey': 'collectionTimeMinutes'}, 'days']))
        a = agent(seq(MATCH), nb).step(dialog())
        self.assertEqual(a['serverAspects'], ['decision:collectionTimeMinutes', 'decision:days'])

    def test_ours_needs_choice_reply_sends_values_and_consent(self):
        nb = seq(dict(kind='NEEDS_CHOICE', choices=CHOICES), dict(kind='UNCONFIRMED', decisions={'truckCount': 2}))
        ag = agent(seq(MATCH), nb, FakeLlm(values={'truckType': None, 'truckCount': 2, 'seeds': None}))
        ag.step(dialog())
        a = ag.step(dialog('2대로, 나머지는 그대로 해줘'))
        self.assertEqual(a['kind'], 'READY')
        args = nb.calls[1][0]
        self.assertEqual(args['values'], {'truckCount': 2})
        self.assertEqual(args['origins'], {'truckCount': 'USER'})
        self.assertEqual(set(args['evidence']), {'truckType', 'truckCount', 'seeds'})
        self.assertEqual(args['evidence']['seeds'], '2대로, 나머지는 그대로 해줘')
        self.assertEqual(args['userUtterances'], [CASE['utterance'], '2대로, 나머지는 그대로 해줘'])
        self.assertEqual(args['request'], CASE['utterance'])
        self.assertEqual(args['selection'], {'serverId': JANG})

    def test_ours_choose_reply_maps_to_server(self):
        choose = dict(kind='CHOOSE', serverIds=[JANG, 'pohang-parking-sim'], adjustments=[])
        llm = FakeLlm(server='pohang-parking-sim')
        ag = agent(seq(choose), llm=llm)
        ag.step(dialog())
        a = ag.step(dialog('주차로 해줘'))
        self.assertEqual((a['kind'], a['outcome']['serverId'], a['outcome']['decisions']), ('READY', 'pohang-parking-sim', {}))
        self.assertEqual(llm.calls[-1]['schema']['properties']['serverId']['enum'], [JANG, 'pohang-parking-sim'])

    def test_ours_same_adjustment_twice_ends(self):
        adj = dict(kind='ADJUST', serverIds=[JANG], adjustments=[dict(axis='simulationDuration', current='0', serverId=JANG)])
        ag = agent(seq(adj))
        first = ag.step(dialog())
        self.assertEqual((first['kind'], first['serverAspects']), ('ASK', ['adjust:simulationDuration']))
        self.assertEqual(ag.step(dialog('그대로 해줘'))['kind'], 'ADJUST')

    def test_ours_asks_only_first_server_adjustments(self):
        adj = dict(kind='ADJUST', serverIds=[], adjustments=[
            dict(axis='requiredOutputs.탄소 배출량', current='x', serverId='bukgu-district-waste-sim'),
            dict(axis='spatialScale', current='행정동', serverId='bukgu-district-waste-sim'),
            dict(axis='simulationDuration', current='0', serverId=JANG)])
        a = agent(seq(adj)).step(dialog())
        self.assertEqual(a['serverAspects'], ['adjust:requiredOutputs.탄소 배출량', 'adjust:spatialScale'])

    def test_block_aspects(self):
        f = mt_agent_ours.block_aspects
        self.assertEqual(f("근거 검사(GUARD): constraints.배차 간격: 근거 구절 없음; requiredOutputs ['x'] 은(는) 측정값이"),
                         ['constraints.배차 간격', 'requiredOutputs'])
        self.assertEqual(f("근거 검사(GUARD): 사용자가 말한 [0일 동안, 평균 3개] 이(가) 요구에 없습니다"),
                         ['simulationDuration', 'requiredOutputs'])


if __name__ == '__main__':
    unittest.main()
