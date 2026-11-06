import unittest
from unittest import mock

import mt_agent_awn
import mt_agent_ours
import mt_tools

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


PROFILE = dict(domain='waste-collection', requirements=dict(regionId='장량동'))


def step_json(action, **kw):
    return dict(dict(thought='', action=action, question=None, profile=None, serverId=None, values=None), **kw)


def awn(llm, broker=None, neighborhood=None):
    """가짜 llm 은 seq(...) 로 걸음 JSON 을 차례로 낸다. 도구 설명은 후보 목록만 가짜로 준다."""
    return mt_agent_awn.AwnAgent('m', broker=broker or seq(), neighborhood=neighborhood or seq(), llm=llm)


@mock.patch.object(mt_tools, '_call', lambda port, name, args: {'candidates': [{'serverId': JANG, 'name': '장량동'}]})
class AwnTest(unittest.TestCase):
    def test_awn_ask_maps_to_ask(self):
        a = awn(seq(step_json('ASK', question='며칠 동안요?'))).step(dialog())
        self.assertEqual((a['kind'], a['question'], a['calls']), ('ASK', '며칠 동안요?', []))
        self.assertNotIn('serverAspects', a)
        self.assertNotIn('offered', a)

    def test_awn_call_broker_without_utterances(self):
        broker, llm = seq(MATCH), seq(step_json('CALL_BROKER', profile=PROFILE))
        a = awn(llm, broker).step(dialog())
        self.assertIsNone(broker.calls[0][1])
        self.assertEqual(a['kind'], 'CALL')
        self.assertEqual(a['call'], dict(tool='find_simulators', args=[PROFILE, None]))
        self.assertEqual(a['calls'][0]['observation'], MATCH)
        self.assertEqual(llm.calls[0][4], 0.5)

    def test_awn_prompt_hides_roles(self):
        llm = seq(step_json('ASK', question='?'))
        awn(llm).step(dialog())
        system = llm.calls[0][1]
        self.assertIn('도구 범위', system)
        self.assertIn(JANG, system)
        self.assertNotIn('decisionRole', system)
        self.assertNotIn('INTENT', system)

    def test_awn_call_scenario_args_and_observation_in_next_prompt(self):
        nb = seq(dict(kind='NEEDS_CHOICE', choices=CHOICES))
        llm = seq(step_json('CALL_SCENARIO', profile=PROFILE, values={'truckCount': 2}), step_json('ASK', question='트럭 종류는요?'))
        ag = awn(llm, neighborhood=nb)
        ag.step(dialog())
        self.assertEqual(nb.calls[0][0], dict(request=CASE['utterance'], requirements=PROFILE['requirements'],
                                              values={'truckCount': 2}))
        ag.step(dialog())
        self.assertIn('NEEDS_CHOICE', llm.calls[1][2])

    def test_awn_ready_from_last_unconfirmed(self):
        nb = seq(dict(kind='UNCONFIRMED', decisions={'days': 1}), dict(kind='UNCONFIRMED', decisions={'days': 2}))
        llm = seq(step_json('CALL_SCENARIO', profile=PROFILE, values={}), step_json('CALL_SCENARIO', profile=PROFILE, values={}),
                  step_json('READY', serverId=JANG, profile=dict(domain='x', requirements={})))
        ag = awn(llm, neighborhood=nb)
        ag.step(dialog()), ag.step(dialog())
        a = ag.step(dialog())
        self.assertEqual(a['kind'], 'READY')
        self.assertEqual(a['outcome'], dict(serverId=JANG, requirements=PROFILE['requirements'], decisions={'days': 2}))

    def test_awn_ready_after_match_uses_chosen_server(self):
        choose = dict(kind='CHOOSE', serverIds=[JANG, 'pohang-parking-sim'], adjustments=[])
        llm = seq(step_json('CALL_BROKER', profile=PROFILE), step_json('READY', serverId='pohang-parking-sim'))
        ag = awn(llm, seq(choose))
        ag.step(dialog())
        a = ag.step(dialog('주차로'))
        self.assertEqual(a['outcome'], dict(serverId='pohang-parking-sim', requirements=PROFILE['requirements'], decisions={}))

    def test_awn_ready_without_call_uses_llm_profile(self):
        a = awn(seq(step_json('READY', serverId='x-sim', profile=PROFILE))).step(dialog())
        self.assertEqual(a['outcome'], dict(serverId='x-sim', requirements=PROFILE['requirements'], decisions={}))

    def test_awn_refuse(self):
        a = awn(seq(step_json('REFUSE'))).step(dialog())
        self.assertEqual((a['kind'], a['calls']), ('REFUSE', []))


if __name__ == '__main__':
    unittest.main()
