import unittest
from unittest import mock

import mt_agent_awn
import mt_agent_ours
import mt_agent_sage as sage
import mt_cases
import mt_tools

JANG = 'waste-collection-sim'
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


def agent(broker, neighborhood=None, llm=None, build=None):
    return mt_agent_ours.OursAgent('m', broker=broker, neighborhood=neighborhood or seq(), llm=llm or FakeLlm(),
                                   build=build or seq())


BUK = 'bukgu-district-waste-sim'
BUILT = dict(kind='UNCONFIRMED', decisions={'truckCount': 3, 'days': 28}, scenarioId='scn-7', state='UNCONFIRMED')


class OursTest(unittest.TestCase):
    def test_ours_retries_block_once_then_asks(self):
        broker, llm = seq(BLOCK, BLOCK), FakeLlm()
        a = agent(broker, llm=llm).step(dialog())
        self.assertEqual(a['kind'], 'ASK')
        self.assertEqual(a['serverAspects'], ['timeResolution'])
        self.assertEqual(len(broker.calls), 2)
        self.assertTrue(all(c['temperature'] == 0.5 for c in llm.calls))

    def test_ours_broker_error_ends_error_after_one_requery(self):
        err = dict(kind='ERROR', message='HTTP 500: x')
        broker = seq(err, err)
        a = agent(broker).step(dialog())
        self.assertEqual((a['kind'], a['message'], len(broker.calls)), ('ERROR', 'HTTP 500: x', 2))

    def test_ours_broker_error_then_match_continues(self):
        broker = seq(dict(kind='ERROR', message='HTTP 500: x'), MATCH)
        a = agent(broker, seq(dict(kind='UNCONFIRMED', decisions={}))).step(dialog())
        self.assertEqual((a['kind'], len(broker.calls)), ('READY', 2))

    def test_ours_block_retry_prompt_uses_transcript(self):
        llm = FakeLlm()
        d = dialog('좋아요')
        d['turns'][1]['action'] = {'kind': 'ASK', 'question': '간격은요?'}
        agent(seq(BLOCK, BLOCK), llm=llm).step(d)
        self.assertIn('질문: 간격은요?', llm.calls[1]['user'])

    def test_ours_extraction_sees_questions_and_declines(self):
        llm = FakeLlm()
        ag = agent(seq(MATCH), seq(dict(kind='UNCONFIRMED', decisions={})), llm=llm)
        d = dict(case=CASE, turns=[dict(role='user', text='앞 발화'),
                                   dict(role='agent', action={'kind': 'ASK', 'question': '어떤 결과를 볼까요?'}),
                                   dict(role='user', text='상관없어, 기본값으로')])
        ag.step(d)
        ext = next(c['user'] for c in llm.calls if 'domain' in c['schema'].get('properties', {}))
        self.assertIn('사용자: 앞 발화', ext)
        self.assertIn('질문: 어떤 결과를 볼까요?', ext)
        self.assertIn('사용자: 상관없어, 기본값으로', ext)

    def test_ours_choose_asks_choice(self):
        a = agent(seq(dict(kind='CHOOSE', serverIds=[JANG, 'bukgu-district-waste-sim'], adjustments=[]))).step(dialog())
        self.assertEqual((a['kind'], a['serverAspects']), ('ASK', ['choose']))

    def test_ours_needs_choice_is_one_turn(self):
        a = agent(seq(MATCH), seq(dict(kind='NEEDS_CHOICE', choices=CHOICES))).step(dialog())
        self.assertEqual(a['kind'], 'ASK')
        self.assertEqual(a['serverAspects'], ['decision:truckType', 'decision:truckCount', 'decision:seeds'])

    def test_ours_ready_on_unconfirmed(self):
        a = agent(seq(MATCH), seq(dict(kind='UNCONFIRMED', decisions={'days': 2}, scenarioId='scn-1'))).step(dialog())
        self.assertEqual(a['kind'], 'READY')
        self.assertEqual(a['outcome']['scenarioId'], 'scn-1')  # 드라이버가 확인 · 실행할 시나리오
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

    def test_ours_rejection_after_ready_restarts_with_corrected_decision(self):
        nb = seq(dict(kind='UNCONFIRMED', decisions={'truckCount': 1, 'seeds': 30}, scenarioId='scn-1'),
                 dict(kind='UNCONFIRMED', decisions={'truckCount': 2, 'seeds': 30}, scenarioId='scn-2'))
        broker, llm = seq(MATCH), FakeLlm(values={'truckCount': 2, 'seeds': None})
        ag = agent(broker, nb, llm)
        d = dialog()
        self.assertEqual(ag.step(d)['kind'], 'READY')
        d['turns'] += [dict(role='agent', action={'kind': 'READY'}), dict(role='user', text='차량은 2대로 해 줘')]
        a = ag.step(d)
        self.assertEqual(len(broker.calls), 2)  # 대화 전체에서 다시 추출 · 다시 질의
        values_calls = [c for c in llm.calls if 'values' in c['schema']['properties']]
        self.assertEqual(len(values_calls), 1)
        self.assertEqual(set(values_calls[0]['schema']['properties']['values']['properties']), {'truckCount', 'seeds'})
        self.assertIn('차량은 2대로 해 줘', values_calls[0]['user'])
        self.assertEqual(nb.calls[1][0]['values'], {'truckCount': 2})
        self.assertEqual(a['outcome']['scenarioId'], 'scn-2')

    def test_ours_rejection_with_region_name_clears_scope_consent(self):
        # 실제 M32: 거절 답 "장량동 말한 거야" 를 LLM 이 regionBasis='장량동' 으로 뽑았고, 그대로 보내 서버가 거절했다
        nb = seq(dict(kind='UNCONFIRMED', decisions={'regionBasis': 'ASSUMED_BLOCK', 'seeds': 30}, scenarioId='scn-1'),
                 dict(kind='UNCONFIRMED', decisions={'seeds': 30}, scenarioId='scn-2'))
        ag = agent(seq(MATCH, MATCH), nb, FakeLlm(values={'regionBasis': '장량동', 'seeds': None}))
        d = dialog()
        ag.step(d)
        ag.values['regionBasis'], ag.origins['regionBasis'] = 'ASSUMED_BLOCK', 'USER'  # 앞선 미확정 지역 동의
        d['turns'] += [dict(role='agent', action={'kind': 'READY'}), dict(role='user', text='아, 장량동 말한 거야')]
        ag.step(d)
        self.assertNotIn('regionBasis', nb.calls[1][0].get('values') or {})

    def test_ours_choose_reply_maps_to_server(self):
        choose = dict(kind='CHOOSE', serverIds=[JANG, 'pohang-parking-sim'], adjustments=[])
        llm, build = FakeLlm(server='pohang-parking-sim'), seq(dict(BUILT, scenarioId='scn-p'))
        ag = agent(seq(choose), llm=llm, build=build)
        ag.step(dialog())
        a = ag.step(dialog('주차로 해줘'))
        self.assertEqual((a['kind'], a['outcome']['serverId'], a['outcome']['scenarioId']), ('READY', 'pohang-parking-sim', 'scn-p'))
        self.assertEqual(build.calls[0][0], 8092)
        self.assertNotIn('selection', build.calls[0][1])  # CHOOSE 에는 선택 증명이 없다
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

    def test_ours_sibling_match_builds_asks_missing_then_ready(self):
        match = dict(kind='MATCH', serverIds=[BUK], adjustments=[], selection={'serverId': BUK})
        missing = dict(kind='NEEDS_INPUT', missing=[dict(answerKey='truckCount', question='차량은 몇 대? 기본값 2'),
                                                    dict(answerKey='scheduleMode', question='수거 일정? 기본값 POHANG_BUKGU')])
        build = seq(missing, BUILT)
        ag = agent(seq(match), llm=FakeLlm(values={'truckCount': 3, 'scheduleMode': None}), build=build)
        a = ag.step(dialog())
        self.assertEqual((a['kind'], a['serverAspects']), ('ASK', ['decision:truckCount', 'decision:scheduleMode']))
        port, args = build.calls[0]
        self.assertEqual(port, 8091)
        self.assertEqual((args['request'], args['userUtterances'], args['selection']),
                         (CASE['utterance'], [CASE['utterance']], {'serverId': BUK}))
        self.assertEqual(args['requirements']['regionId'], '덕명동')
        a = ag.step(dialog('3대로, 일정은 그대로'))
        args = build.calls[1][1]
        self.assertEqual(args['values'], {'truckCount': 3, 'scheduleMode': 'POHANG_BUKGU'})  # 넘긴 결정은 템플릿 기본값
        self.assertEqual(args['origins'], {'truckCount': 'USER', 'scheduleMode': 'MODEL_DEFAULT'})
        self.assertEqual(args['evidence'], {'truckCount': '3대로, 일정은 그대로', 'scheduleMode': '3대로, 일정은 그대로'})
        self.assertEqual(args['userUtterances'], [CASE['utterance'], '3대로, 일정은 그대로'])
        self.assertEqual((a['kind'], a['outcome']['serverId'], a['outcome']['scenarioId'], a['outcome']['decisions']),
                         ('READY', BUK, 'scn-7', BUILT['decisions']))

    def test_ours_sibling_rejection_restarts_with_corrected_decision(self):
        match = dict(kind='MATCH', serverIds=[BUK], adjustments=[])
        build = seq(BUILT, dict(BUILT, scenarioId='scn-8'))
        ag = agent(seq(match), llm=FakeLlm(values={'truckCount': 5, 'days': None}), build=build)
        d = dialog()
        self.assertEqual(ag.step(d)['kind'], 'READY')
        d['turns'] += [dict(role='agent', action={'kind': 'READY'}), dict(role='user', text='차량은 5대로')]
        a = ag.step(d)
        self.assertEqual(build.calls[1][1]['values'], {'truckCount': 5})
        self.assertEqual(a['outcome']['scenarioId'], 'scn-8')

    def test_ours_extracted_values_checked_against_template(self):
        # "MODEL_DEFAULT" · 범위 밖 · 선택지 밖 값은 null(기본값 동의)로, 숫자 문자열은 수로
        nb = seq(dict(kind='NEEDS_CHOICE', choices=CHOICES), dict(kind='UNCONFIRMED', decisions={'truckCount': 3}))
        ag = agent(seq(MATCH), nb, FakeLlm(values={'truckType': 'MODEL_DEFAULT', 'truckCount': '3', 'seeds': 500}))
        ag.step(dialog())
        ag.step(dialog('3대, 나머지는 기본값'))
        args = nb.calls[1][0]
        self.assertEqual((args['values'], args['origins']), ({'truckCount': 3}, {'truckCount': 'USER'}))
        self.assertEqual(set(args['evidence']), {'truckType', 'truckCount', 'seeds'})
        ag = agent(seq(MATCH), seq(dict(kind='NEEDS_CHOICE', choices=CHOICES), dict(kind='UNCONFIRMED', decisions={})),
                   FakeLlm(values={'truckType': 'HUGE_10TON', 'truckCount': '기본값', 'seeds': None}))
        ag.step(dialog())
        ag.step(dialog('그대로'))
        self.assertNotIn('values', ag.neighborhood.calls[1][0])

    def test_ours_region_scope_choice_value_checked_against_options(self):
        # 템플릿이 없는 '실행 범위' 선택지는 서버가 준 options 밖의 값(기본값 · MODEL_DEFAULT)을 기본값 동의로 본다
        scope = dict(answerKey='regionBasis', label='실행 범위', question='이 블록으로?', defaultValue='PUBLIC_MAP_BLOCK',
                     options=['PUBLIC_MAP_BLOCK', 'ASSUMED_BLOCK'])
        # 뚜렷한 동의어는 선택지로 옮기고("가정" → ASSUMED_BLOCK, "지도" · "블록" · "그대로" · "기본" → PUBLIC_MAP_BLOCK),
        # 말하지 않았으면(null) 기본값 동의, 알아볼 수 없는 값은 비워 두어 다시 묻게 한다(조용히 지도 블록으로 두지 않는다).
        for said, sent, consent in (('가정 기반', 'ASSUMED_BLOCK', True), ('가정 기반 블록으로', 'ASSUMED_BLOCK', True),
                                    ('ASSUMED_BLOCK', 'ASSUMED_BLOCK', True), ('지도 블록', 'PUBLIC_MAP_BLOCK', True),
                                    ('그대로', 'PUBLIC_MAP_BLOCK', True), ('기본값', 'PUBLIC_MAP_BLOCK', True),
                                    (None, None, True), ('글쎄요', None, False), ('가정 말고 지도 블록으로', None, False)):
            nb = seq(dict(kind='NEEDS_CHOICE', choices=[scope] + CHOICES), dict(kind='UNCONFIRMED', decisions={}))
            ag = agent(seq(MATCH), nb, FakeLlm(values={'regionBasis': said, 'truckType': None, 'truckCount': None, 'seeds': None}))
            ag.step(dialog())
            ag.step(dialog('가정 기반으로 해줘'))
            args = nb.calls[1][0]
            self.assertEqual(args.get('values', {}).get('regionBasis'), sent, said)
            self.assertEqual('regionBasis' in args['evidence'], consent, said)

    def test_ours_unconfirmed_region_choice_default_words_mean_its_default(self):
        # 지역 미확정 이름의 '실행 범위'는 선택지가 ASSUMED_BLOCK 하나다 — "기본값" · "그대로" · "가상 원룸촌 블록" 은 그 허용이다
        scope = dict(answerKey='regionBasis', label='실행 범위', question='가상 원룸촌으로?', defaultValue='ASSUMED_BLOCK',
                     options=['ASSUMED_BLOCK'])
        for said in ('기본값', '그대로', 'MODEL_DEFAULT', '가상 원룸촌 블록으로', '가정 기반'):
            nb = seq(dict(kind='NEEDS_CHOICE', choices=[scope] + CHOICES), dict(kind='UNCONFIRMED', decisions={}))
            ag = agent(seq(MATCH), nb, FakeLlm(values={'regionBasis': said, 'truckType': None, 'truckCount': None, 'seeds': None}))
            ag.step(dialog())
            ag.step(dialog('그대로 해줘'))
            args = nb.calls[1][0]
            self.assertEqual(args.get('values', {}).get('regionBasis'), 'ASSUMED_BLOCK', said)
            self.assertIn('regionBasis', args['evidence'], said)

    def test_ours_sibling_model_default_string_becomes_template_default(self):
        missing = dict(kind='NEEDS_INPUT', missing=[dict(answerKey='scheduleMode', question='일정? MODEL_DEFAULT 출처로 넣으십시오')])
        build = seq(missing, BUILT)
        ag = agent(seq(dict(kind='MATCH', serverIds=[BUK], adjustments=[])),
                   llm=FakeLlm(values={'scheduleMode': 'MODEL_DEFAULT'}), build=build)
        ag.step(dialog())
        ag.step(dialog('그대로'))
        args = build.calls[1][1]
        self.assertEqual((args['values'], args['origins']), ({'scheduleMode': 'POHANG_BUKGU'}, {'scheduleMode': 'MODEL_DEFAULT'}))

    def test_ours_correction_ignores_unfit_value(self):
        nb = seq(dict(kind='UNCONFIRMED', decisions={'truckCount': 1}, scenarioId='scn-1'))
        ag = agent(seq(MATCH), nb, FakeLlm(values={'truckCount': 'MODEL_DEFAULT'}))
        d = dialog()
        ag.step(d)
        d['turns'] += [dict(role='agent', action={'kind': 'READY'}), dict(role='user', text='기본값으로 해 줘')]
        ag.step(d)
        self.assertNotIn('values', nb.calls[1][0])

    def test_ours_decision_answers_are_not_sent_to_broker(self):
        # 결정 질문의 답("5대로")은 결정값으로 넘긴다. 거절 뒤 다시 부르는 브로커의 '말한 수 누락' 검사에는 보내지 않는다
        match = dict(kind='MATCH', serverIds=[BUK], adjustments=[])
        missing = dict(kind='NEEDS_INPUT', missing=[dict(answerKey='truckCount', question='차량은 몇 대?')])
        broker = seq(match)
        ag = agent(broker, llm=FakeLlm(values={'truckCount': 5, 'days': None}), build=seq(missing, BUILT, BUILT))
        d = dialog()
        self.assertEqual(ag.step(d)['kind'], 'ASK')
        d['turns'] += [dict(role='agent', action={'kind': 'ASK'}), dict(role='user', text='5대로')]
        self.assertEqual(ag.step(d)['kind'], 'READY')
        d['turns'] += [dict(role='agent', action={'kind': 'READY'}), dict(role='user', text='차량은 6대로')]
        llm = ag.llm
        ag.step(d)
        self.assertEqual(broker.calls[-1][1], [CASE['utterance'], '차량은 6대로'])  # 확인 화면의 고침은 요구일 수 있어 보낸다
        extract = [c['user'] for c in llm.calls if not {'question', 'values', 'serverId'} & set(c['schema'].get('properties', {}))]
        self.assertNotIn('5대로', extract[-1].replace('6대로', ''))  # 추출기도 결정 답을 요구로 옮기지 않게 그 턴을 보지 않는다
        self.assertIn('차량은 6대로', extract[-1])

    def test_ours_mismatch_pins_stated_constraint_and_rebuilds(self):
        cnt = 'pohang-counter-sim'
        raw = dict(RAW, domain='civil-service-counter', regionId=None, constraints=[dict(name='민원 창구 수', value=4, unit=None)],
                   evidence=[dict(field='constraints.민원 창구 수', quote='창구를 4개로')])
        llm = FakeLlm()
        llm.__class__ = type('L', (FakeLlm,), {'__call__': lambda self, m, sy, u, sc, t=0: dict(raw)
                             if 'question' not in sc.get('properties', {}) and 'values' not in sc.get('properties', {})
                             else FakeLlm.__call__(self, m, sy, u, sc, t)})
        build = seq(dict(kind='ERROR', message='constraints.counterCount: 요청과 실제 설정 불일치'), BUILT)
        a = agent(seq(dict(kind='MATCH', serverIds=[cnt], adjustments=[])), llm=llm, build=build).step(dialog())
        self.assertEqual(a['kind'], 'READY')
        args = build.calls[1][1]
        self.assertEqual((args['values'], args['origins'], args['evidence']),
                         ({'counterCount': 4}, {'counterCount': 'USER'}, {'counterCount': '창구를 4개로'}))

    def test_ours_scenario_error_is_retried_once(self):
        err = dict(kind='ERROR', message='HTTP 500: x')
        nb = seq(err, dict(kind='UNCONFIRMED', decisions={}, scenarioId='s'))
        a = agent(seq(MATCH), nb).step(dialog())
        self.assertEqual((a['kind'], len(nb.calls)), ('READY', 2))
        nb = seq(err, err)
        a = agent(seq(MATCH), nb).step(dialog())
        self.assertEqual((a['kind'], len(nb.calls)), ('ERROR', 2))
        match = dict(kind='MATCH', serverIds=[BUK], adjustments=[])
        build = seq(err, BUILT)
        a = agent(seq(match), build=build).step(dialog())
        self.assertEqual((a['kind'], len(build.calls)), ('READY', 2))

    def test_block_aspects(self):
        f = mt_agent_ours.block_aspects
        self.assertEqual(f("근거 검사(GUARD): constraints.배차 간격: 근거 구절 없음; requiredOutputs ['x'] 은(는) 측정값이"),
                         ['constraints.배차 간격', 'requiredOutputs'])
        self.assertEqual(f("근거 검사(GUARD): 사용자가 말한 [0일 동안, 평균 3개] 이(가) 요구에 없습니다"),
                         ['simulationDuration', 'requiredOutputs'])


PROFILE = dict(domain='waste-collection', requirements=dict(regionId='장량동'))


def step_json(action, **kw):
    return dict(dict(thought='', action=action, question=None, profile=None, serverId=None, values=None), **kw)


def awn(llm, broker=None, neighborhood=None, build=None):
    """가짜 llm 은 seq(...) 로 걸음 JSON 을 차례로 낸다. 도구 설명은 후보 목록만 가짜로 준다."""
    return mt_agent_awn.AwnAgent('m', broker=broker or seq(), neighborhood=neighborhood or seq(), llm=llm,
                                 build=build or seq())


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
                                              values={'truckCount': 2}, origins={'truckCount': 'USER'}))
        ag.step(dialog())
        self.assertIn('NEEDS_CHOICE', llm.calls[1][2])

    def test_awn_ready_from_last_unconfirmed(self):
        nb = seq(dict(kind='UNCONFIRMED', decisions={'days': 1}, scenarioId='scn-1'),
                 dict(kind='UNCONFIRMED', decisions={'days': 2}, scenarioId='scn-2'))
        llm = seq(step_json('CALL_SCENARIO', profile=PROFILE, values={}), step_json('CALL_SCENARIO', profile=PROFILE, values={}),
                  step_json('READY', serverId=JANG, profile=dict(domain='x', requirements={})))
        ag = awn(llm, neighborhood=nb)
        ag.step(dialog()), ag.step(dialog())
        a = ag.step(dialog())
        self.assertEqual(a['kind'], 'READY')
        self.assertEqual(a['outcome'], dict(serverId=JANG, requirements=PROFILE['requirements'], decisions={'days': 2},
                                            scenarioId='scn-2'))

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

    def test_awn_call_build_without_utterances_then_ready(self):
        cnt = 'pohang-counter-sim'
        build = seq(dict(kind='UNCONFIRMED', decisions={'counterCount': 2, 'days': 5}, scenarioId='scn-c'))
        llm = seq(step_json('CALL_BUILD', serverId=cnt, profile=PROFILE, values={'counterCount': 2}),
                  step_json('READY', serverId=cnt))
        ag = awn(llm, build=build)
        a = ag.step(dialog())
        self.assertEqual(a['kind'], 'CALL')
        # 값마다 출처 USER(컨트롤러 결정): 발화 · 근거는 없어 서버는 NOT_CHECKED 로 둔다
        self.assertEqual(build.calls[0], (8093, dict(request=CASE['utterance'], requirements=PROFILE['requirements'],
                                                     values={'counterCount': 2}, origins={'counterCount': 'USER'})))
        self.assertEqual(a['call']['tool'], 'build_scenario')
        a = ag.step(dialog())
        self.assertIn('UNCONFIRMED', llm.calls[1][2])
        self.assertEqual(a['outcome'], dict(serverId=cnt, requirements=PROFILE['requirements'],
                                            decisions={'counterCount': 2, 'days': 5}, scenarioId='scn-c'))
        self.assertIn('CALL_BUILD', llm.calls[0][1])
        self.assertIn('build_scenario', llm.calls[0][1])

    def test_awn_log_includes_assistant_prior_turn(self):
        llm = seq(step_json('ASK', question='?'))
        d = dict(case=CASE, turns=[dict(role='user', text='창구 시뮬레이션'), dict(role='agent', text='대기 한도 30분으로 정했습니다'),
                                   dict(role='user', text=CASE['utterance'])])
        awn(llm).step(d)
        log = llm.calls[0][2]
        self.assertIn('대기 한도 30분', log)
        self.assertLess(log.index('창구 시뮬레이션'), log.index('대기 한도 30분'))
        self.assertLess(log.index('대기 한도 30분'), log.index(CASE['utterance']))

    def test_awn_empty_question_is_not_asked(self):
        llm = seq(step_json('ASK', question=None), step_json('ASK', question=''), step_json('ASK', question='며칠요?'))
        ag = awn(llm)
        for _ in range(2):
            a = ag.step(dialog())
            self.assertEqual((a['kind'], a['calls']), ('CALL', []))
        self.assertIn('ERROR', llm.calls[1][2])
        self.assertEqual(ag.step(dialog())['kind'], 'ASK')

    def test_awn_refuse(self):
        a = awn(seq(step_json('REFUSE'))).step(dialog())
        self.assertEqual((a['kind'], a['calls']), ('REFUSE', []))


# ── SAGE (B) ──
A, B = 'a-sim', 'b-sim'
DOM = {(A, 'x'): frozenset({1, 2, 3}), (A, 'mode'): frozenset({'APPLY', 'IGNORE'}),
       (A, 'profile'): frozenset({'p1', 'p2'}), (A, 'k'): frozenset(range(1, 11)), (B, 'y'): frozenset({1, 2})}
UNK = sage.UNK


def rm(sid, param):
    return DOM.get((sid, param), sage.CONT)


def cfg(**kw):
    return dict(dict(gate=dict(kind='tau_exec', threshold=0.9), continuous_mode='perfect_resolution'), **kw)


def cand(cid, sid, **args):
    return dict(id=cid, serverId=sid, args=args)


def que(*aspects, qid='q1', target='c1'):
    return dict(id=qid, text='?', targetCandidateId=target, aspects=[list(a) for a in aspects])


def bel(*cs):
    return dict(candidates=list(cs), restrict={})


def score(belief, q, history=None, config=None):
    return sage.score_question(belief, q, history or {}, rm, config or cfg())


HALF = bel(cand('c1', A, x=1), cand('c2', B, y=2))  # 서로 다른 도구 · 완전 지정 · 0.5/0.5


class SageMathTest(unittest.TestCase):
    def test_dynamic_stop_boundary(self):
        # π_max=0.6, α=0.1 → 기준 0.06. 등호는 질문.
        for s, stop in ((0.05, True), (0.06, False), (0.08, False)):
            self.assertEqual(sage.should_stop(s, 0.6, 0.1), stop, s)

    def test_select_action_uses_dynamic_threshold(self):
        act = sage.select_action(HALF, [que((A, 'x')), que(('c-sim', 'z'), qid='q2')], {}, rm, cfg()['gate'], cfg())
        self.assertEqual((act['kind'], act['question']['id']), ('ASK', 'q1'))
        self.assertAlmostEqual(act['threshold'], 0.05)
        act = sage.select_action(HALF, [que(('c-sim', 'z'))], {}, rm, cfg()['gate'], cfg())  # 무정보 → 0 < 0.05
        self.assertEqual((act['kind'], act['reason']), ('CALL', 'stop'))

    def test_body_gate_alone(self):
        gate = dict(kind='tau_exec', threshold=0.9)
        full = sage.select_action(bel(cand('c1', A, x=1)), [], {}, rm, gate, cfg(gate=gate))
        self.assertEqual((full['kind'], full['reason']), ('CALL', 'gate'))
        part = sage.select_action(bel(cand('c1', A, x=UNK)), [que((A, 'x'))], {}, rm, gate, cfg(gate=gate))
        self.assertEqual(part['kind'], 'ASK')  # π=1/3 < 0.9

    def test_algorithm1_gate_alone(self):
        b = bel(cand('c1', A, x=UNK))  # π=1/3 → U = 1−π = 2/3
        for tau, kind in ((0.7, 'CALL'), (0.6, 'ASK')):
            gate = dict(kind='algorithm1', threshold=tau, uncertainty='one_minus_pi')
            act = sage.select_action(b, [que((A, 'x'))], {}, rm, gate, cfg(gate=gate))
            self.assertEqual(act['kind'], kind, tau)
            self.assertAlmostEqual(act['gateValue'], 2 / 3)

    def test_missing_gate_or_mode_is_config_error(self):
        bad = [(None, cfg()), (dict(kind='tau_exec'), cfg()), (dict(kind='x', threshold=0.5), cfg()),
               (dict(kind='algorithm1', threshold=0.5), cfg()),
               (dict(kind='tau_exec', threshold=0.9), dict(gate=dict(kind='tau_exec', threshold=0.9)))]
        for gate, config in bad:
            with self.assertRaises(sage.ConfigError, msg=str((gate, config))):
                sage.select_action(HALF, [que((A, 'x'))], {}, rm, gate, config)
        with self.assertRaises(sage.ConfigError):
            sage.select_action(HALF, [que((A, 'x'))], {}, rm, cfg()['gate'], cfg(continuous_mode='guess'))

    def test_multi_aspect_cost(self):
        r = score(bel(cand('c1', A, x=UNK, k=UNK)), que((A, 'x'), (A, 'k')), {(A, 'x'): 1, (A, 'k'): 2})
        self.assertAlmostEqual(r['cost'], 1.5)
        self.assertAlmostEqual(r['score'], r['evpi'] - 1.5)

    def test_same_param_name_on_other_tool_is_other_aspect(self):
        b, hist = bel(cand('c1', A, days=UNK), cand('c2', B, days=UNK)), {}
        sage.update_domains(b, que((A, 'days')), [dict(tool=A, param='days', op='eq', value=3)], hist, rm)
        self.assertEqual(hist, {(A, 'days'): 1})
        self.assertAlmostEqual(score(b, que((A, 'days')), hist)['cost'], 0.5)
        self.assertEqual(score(b, que((B, 'days')), hist)['cost'], 0)

    def test_response_mass_covers_whole_domain(self):
        # 결정 3: N=10 에서 명시값 하나 + 나머지. 옛 OTHER=1/N 우도식은 0.2 였다.
        b = bel(cand('c1', A, k=4), cand('c2', A, k=UNK))
        r = score(b, que((A, 'k')))
        self.assertAlmostEqual(r['responseMass'], 1.0)
        self.assertAlmostEqual(r['evpi'], 0.95 - 0.5)
        for q in (que((A, 'x')), que((A, 'k'), (B, 'y')), que((B, 'y')), que()):
            self.assertAlmostEqual(score(HALF, q)['responseMass'], 1.0)
            self.assertAlmostEqual(score(b, q)['responseMass'], 1.0)

    def test_uninformative_question_is_zero(self):
        self.assertEqual(score(HALF, que(('c-sim', 'z')))['evpi'], 0)  # 어느 후보의 도구도 아님 → 모두 NA
        self.assertEqual(score(bel(cand('c1', A, x=1), cand('c2', A, x=1)), que((A, 'x')))['evpi'], 0)
        self.assertEqual(score(HALF, que())['evpi'], 0)

    def test_evpi_bounds(self):
        b = bel(cand('c1', A, x=UNK, k=UNK), cand('c2', A, x=2, k=UNK), cand('c3', B, y=UNK), cand('c4', A, x=1))
        for mode in ('perfect_resolution', 'no_partition'):
            pi_max = sage.beliefs(b, rm, cfg(continuous_mode=mode))['piMax']
            for q in (que((A, 'x')), que((A, 'k')), que((A, 'x'), (A, 'k')), que((B, 'y')), que((A, 'x'), (B, 'y')),
                      que((A, 'w'))):
                r = score(b, q, config=cfg(continuous_mode=mode))
                self.assertGreaterEqual(r['evpi'], 0)
                self.assertLessEqual(r['evpi'], 1 - pi_max + 1e-12)
                self.assertAlmostEqual(r['responseMass'], 1.0)

    def test_fully_distinguishing_half_half(self):
        r = score(HALF, que((A, 'x')))
        self.assertAlmostEqual(r['piMax'], 0.5)
        self.assertAlmostEqual(r['evpi'], 0.5)

    def test_single_candidate_with_unknown_is_not_certain(self):
        # 결정 5: 후보 하나여도 미정 인수가 있으면 π<1
        self.assertAlmostEqual(sage.beliefs(bel(cand('c1', A, x=UNK)), rm, cfg())['piMax'], 1 / 3)
        self.assertAlmostEqual(sage.beliefs(bel(cand('c1', A, w=UNK)), rm, cfg())['piMax'], 1e-4)  # 연속 ε

    def test_continuous_modes(self):
        b = bel(cand('c1', A, w=UNK))
        self.assertAlmostEqual(score(b, que((A, 'w')), config=cfg(continuous_mode='perfect_resolution'))['evpi'], 1 - 1e-4)
        self.assertEqual(score(b, que((A, 'w')), config=cfg(continuous_mode='no_partition'))['evpi'], 0)

    def test_template_domains_without_cutoff(self):
        d = sage.domain_model(mt_cases.templates())
        self.assertEqual(len(d(JANG, 'days')), 365)
        self.assertEqual(len(d(JANG, 'dispatchIntervalMinutes')), 1440)
        self.assertEqual(len(d(JANG, 'truckType')), 3)
        self.assertEqual(len(d('pohang-parking-sim', 'userMix')), 15)  # 비지 않은 부분집합
        self.assertIs(d(JANG, 'truckCount'), sage.CONT)  # 상한 없음
        self.assertIs(d(JANG, 'binCapacityKg'), sage.CONT)  # 실수
        self.assertIs(d(JANG, 'regionId'), sage.CONT)
        self.assertNotEqual(d(JANG, 'days'), d('bukgu-district-waste-sim', 'days'))


class SageUpdateTest(unittest.TestCase):
    def test_only_asked_aspects_increment(self):
        b, hist = bel(cand('c1', A, mode=UNK, profile=UNK)), {}
        resp = [dict(tool=A, param='mode', op='eq', value='APPLY'), dict(tool=A, param='profile', op='eq', value='p1')]
        sage.update_domains(b, que((A, 'mode')), resp, hist, rm)  # profile 은 의존 제약
        self.assertEqual(hist, {(A, 'mode'): 1})
        self.assertEqual(b['restrict'][(A, 'profile')], frozenset({'p1'}))
        self.assertAlmostEqual(sage.beliefs(b, rm, cfg())['piMax'], 1.0)

    def test_negative_answer_shrinks_domain(self):
        b, hist = bel(cand('c1', A, x=UNK)), {}
        bad = sage.update_domains(b, que((A, 'x')), [dict(tool=A, param='x', op='ne', value=1)], hist, rm)
        self.assertEqual((b['restrict'][(A, 'x')], bad, hist), (frozenset({2, 3}), [], {(A, 'x'): 1}))
        self.assertAlmostEqual(sage.beliefs(b, rm, cfg())['piMax'], 0.5)

    def test_contradiction_empties_domain(self):
        b, hist = bel(cand('c1', A, k=UNK), cand('c2', B, y=1)), {}
        resp = [dict(tool=A, param='k', op='min', value=8), dict(tool=A, param='k', op='max', value=3)]
        bad = sage.update_domains(b, que((A, 'k')), resp, hist, rm)
        self.assertEqual((bad, b['restrict'][(A, 'k')]), ([(A, 'k')], frozenset()))
        r = sage.beliefs(b, rm, cfg())
        self.assertEqual(r['pi']['c1'], 0)
        self.assertAlmostEqual(r['pi']['c2'], 1.0)  # 남은 후보로 질량 재정규화

    def test_specified_value_outside_domain_is_zero(self):
        b = bel(cand('c1', A, x=1), cand('c2', A, x=2))
        sage.update_domains(b, que((A, 'x')), [dict(tool=A, param='x', op='ne', value=1)], {}, rm)
        self.assertEqual(sage.beliefs(b, rm, cfg())['pi'], {'c1': 0, 'c2': 1.0})

    def test_structured_values_are_hashable(self):
        dur = {'value': 2, 'unit': 'day'}
        b = bel(cand('c1', A, simulationDuration=dur), cand('c2', A, simulationDuration=UNK),
                cand('c3', B, constraints=[{'name': '배차', 'value': 3}]))
        r = score(b, que((A, 'simulationDuration'), (B, 'constraints')))
        self.assertAlmostEqual(r['responseMass'], 1.0)
        sage.update_domains(b, que((A, 'simulationDuration')),
                            [dict(tool=A, param='simulationDuration', op='eq', value={'unit': 'day', 'value': 2})], {}, rm)
        self.assertEqual(b['restrict'][(A, 'simulationDuration')], frozenset({sage.norm(dur)}))
        self.assertGreater(sage.beliefs(b, rm, cfg())['pi']['c1'], 0)

    def test_value_outside_base_domain_is_dropped_not_contradiction(self):
        b, dropped = bel(cand('c1', A, x=UNK)), []
        bad = sage.update_domains(b, que((A, 'x')), [dict(tool=A, param='x', op='eq', value='소형'),
                                                      dict(tool=A, param='x', op='in', value=['큰', '작은'])],
                                  {}, rm, dropped)
        self.assertEqual((bad, b['restrict'].get((A, 'x'))), ([], None))
        self.assertEqual(len(dropped), 2)
        self.assertAlmostEqual(sage.beliefs(b, rm, cfg())['piMax'], 1 / 3)

    def test_non_finite_numbers_are_not_numbers(self):
        for v in ('nan', 'inf', '-inf', float('nan'), float('inf')):
            self.assertIsNone(sage._num(v), v)
        self.assertEqual(sage._num('3'), 3)

    def test_numeric_strings_are_coerced(self):
        b = bel(cand('c1', A, k=UNK), cand('c2', A, k='7'))
        self.assertAlmostEqual(sage.beliefs(b, rm, cfg())['pi']['c2'], 0.5)  # '7' 은 정수 도메인의 7
        sage.update_domains(b, que((A, 'k')), [dict(tool=A, param='k', op='eq', value='7')], {}, rm)
        self.assertEqual(b['restrict'][(A, 'k')], frozenset({7}))

    def test_string_range_is_coerced_or_dropped(self):
        b, dropped = bel(cand('c1', A, k=UNK)), []
        sage.update_domains(b, que((A, 'k')), [dict(tool=A, param='k', op='min', value='8'),
                                                dict(tool=A, param='k', op='max', value='많이')], {}, rm, dropped)
        self.assertEqual(b['restrict'][(A, 'k')], frozenset({8, 9, 10}))
        self.assertEqual(len(dropped), 1)

    def test_malformed_aspects_are_skipped(self):
        bad = dict(id='q', text='?', targetCandidateId='c1', aspects=[['a-sim'], [A, 'x', 'z'], [A, 'x']])
        r = score(bel(cand('c1', A, x=UNK)), bad)
        self.assertAlmostEqual(r['evpi'], 2 / 3)
        hist = {}
        sage.update_domains(bel(cand('c1', A, x=UNK)), bad, [], hist, rm)
        self.assertEqual(hist, {(A, 'x'): 1})
        items = sage.Q_SCHEMA['properties']['questions']['items']['properties']['aspects']['items']
        self.assertEqual((items['minItems'], items['maxItems']), (2, 2))

    def test_overlapping_candidates_exact_evpi(self):
        # π: 1/3, 1/9, 1/3. 응답 1→1/3, 2→1/3, 3→1/9 → E=7/9, EVPI=4/9
        r = score(bel(cand('c1', A, x=1), cand('c2', A, x=UNK), cand('c3', A, x=2)), que((A, 'x')))
        self.assertAlmostEqual(r['evpi'], 4 / 9)


SAGE_CASE = dict(id='T1', utterance='덕명동 쓰레기 수거를 돌려줘', intent='SECRET_INTENT', expected={'x': 'SECRET_GOLD'})
PARK = 'pohang-parking-sim'


class SageLlm:
    """스키마의 칸으로 어느 호출인지 가린다. 줄마다 마지막 답은 계속 낸다."""

    def __init__(self, cands, questions=(), parses=()):
        self.q = dict(candidates=list(cands), questions=list(questions), constraints=list(parses))
        self.calls = []

    def __call__(self, model, system, user, schema, temperature=0):
        self.calls.append(dict(system=system, user=user, schema=schema, temperature=temperature))
        items = self.q[next(k for k in self.q if k in schema['properties'])]
        return items.pop(0) if len(items) > 1 else items[0]


def cands(*cs, out=False):
    return dict(outOfScope=out, candidates=list(cs))


def sage_agent(llm, broker=None, neighborhood=None, build=None, **config):
    return sage.SageAgent('m', cfg(**config), broker=broker or seq(), neighborhood=neighborhood or seq(), llm=llm,
                          build=build or seq())


def sdialog(*texts):
    d = dialog(*texts)
    d['case'] = SAGE_CASE
    return d


JANG_UNK = dict(id='c1', serverId=JANG, domain='waste-collection', args=dict(regionId='덕명동', truckType=UNK))
JANG_SET = dict(JANG_UNK, args=dict(regionId='덕명동', truckType='SMALL_1TON'))
PARK_SET = dict(id='c1', serverId=PARK, domain='parking', args=dict(regionId='장량동'))
ASK_TRUCK = dict(questions=[dict(id='q1', text='트럭 종류는요?', targetCandidateId='c1', aspects=[[JANG, 'truckType']])])


@mock.patch.object(mt_tools, '_call', lambda port, name, args: {'candidates': [{'serverId': JANG, 'name': '장량동'}]})
class SageAgentTest(unittest.TestCase):
    def test_ask_update_call_ready(self):
        nb = seq(dict(kind='UNCONFIRMED', decisions={'truckType': 'SMALL_1TON', 'days': 30}, scenarioId='scn-1'))
        llm = SageLlm([cands(JANG_UNK), cands(JANG_SET)], [ASK_TRUCK],
                      [dict(constraints=[dict(tool=JANG, param='truckType', op='eq', value='SMALL_1TON')])])
        ag = sage_agent(llm, neighborhood=nb)
        a = ag.step(sdialog())
        self.assertEqual((a['kind'], a['question'], a['calls']), ('ASK', '트럭 종류는요?', []))
        self.assertNotIn('serverAspects', a)
        self.assertNotIn('offered', a)
        a = ag.step(sdialog('작은 트럭'))
        self.assertEqual(a['kind'], 'CALL')
        self.assertEqual(nb.calls[0][0], dict(request=SAGE_CASE['utterance'], requirements={'regionId': '덕명동'},
                                              values={'truckType': 'SMALL_1TON'}, origins={'truckType': 'USER'}))
        self.assertEqual(a['calls'][0]['observation']['kind'], 'UNCONFIRMED')
        a = ag.step(sdialog('작은 트럭'))
        self.assertEqual(a['outcome'], dict(serverId=JANG, requirements={'regionId': '덕명동'},
                                            decisions={'truckType': 'SMALL_1TON', 'days': 30}, scenarioId='scn-1'))
        self.assertEqual(ag.history, {(JANG, 'truckType'): 1})
        self.assertTrue(all(c['temperature'] == 0.5 for c in llm.calls))
        self.assertEqual(ag.log['end'], 'READY')

    def test_rejection_after_ready_is_reevaluated(self):
        nb = seq(dict(kind='UNCONFIRMED', decisions={'truckType': 'SMALL_1TON'}, scenarioId='scn-1'))
        llm = SageLlm([cands(JANG_SET)])
        ag = sage_agent(llm, neighborhood=nb)
        d = sdialog()
        self.assertEqual(ag.step(d)['kind'], 'CALL')
        ready = ag.step(d)
        self.assertEqual(ready['kind'], 'READY')
        n = len(llm.calls)
        d['turns'] += [dict(role='agent', action=ready), dict(role='user', text='이 설정은 제가 원한 것과 달라요')]
        a = ag.step(d)
        self.assertGreater(len(llm.calls), n)  # 같은 READY 를 되풀이하지 않고 다시 판단한다
        self.assertFalse(a['kind'] == 'READY' and a['calls'] == [] and a['outcome'] == ready['outcome'])

    def test_neighborhood_args_have_contract_shape(self):
        bad = dict(id='c1', serverId=JANG, domain='waste-collection', args=dict(
            regionId='덕명동', truckType='SMALL_1TON', values=dict(truckCount=2), evidence=dict(regionId='덕명동'),
            origins=dict(truckType='MODEL_DEFAULT')))  # 실연습 E16: 모델이 낸 origins 가 requirements 로 가 'Unknown requirement'
        nb = seq(dict(kind='UNCONFIRMED', decisions={}))
        sage_agent(SageLlm([cands(bad)]), neighborhood=nb).step(sdialog())
        self.assertEqual(nb.calls[0][0], dict(request=SAGE_CASE['utterance'], requirements={'regionId': '덕명동'},
                                              values={'truckType': 'SMALL_1TON', 'truckCount': 2},
                                              origins={'truckType': 'USER', 'truckCount': 'USER'}))

    def test_region_scope_choice_goes_to_values(self):
        # 서버가 기본값 목록에 '실행 범위'(regionBasis)를 넣는다 — 템플릿 키가 아니어도 요구(requirements)가 아니라 값으로 보낸다
        c = dict(id='c1', serverId=JANG, domain='waste-collection', args=dict(regionId='장량동', regionBasis='PUBLIC_MAP_BLOCK'))
        nb = seq(dict(kind='UNCONFIRMED', decisions={}))
        sage_agent(SageLlm([cands(c)]), neighborhood=nb).step(sdialog())
        self.assertEqual(nb.calls[0][0]['requirements'], {'regionId': '장량동'})
        self.assertEqual(nb.calls[0][0]['values'], {'regionBasis': 'PUBLIC_MAP_BLOCK'})

    def test_nested_requirements_and_request_are_lifted(self):
        # 실연습(E13 · E14 · E16): 모델이 args 안에 requirements · request 를 중첩해 requirements.requirements 로 보냈다
        nested = dict(id='c1', serverId=PARK, domain='parking', args=dict(
            request='x', requirements=dict(regionId=UNK, simulationDuration={'value': 10, 'unit': 'day'}), lotCount=4))
        build = seq(dict(kind='UNCONFIRMED', decisions={}, scenarioId='s'))
        sage_agent(SageLlm([cands(nested)]), build=build).step(sdialog())
        self.assertEqual(build.calls[0][1], dict(request=SAGE_CASE['utterance'], values={'lotCount': 4}, origins={'lotCount': 'USER'},
                                                 requirements={'simulationDuration': {'value': 10, 'unit': 'day'}}))

    def test_hidden_intent_never_reaches_llm(self):
        llm = SageLlm([cands(JANG_UNK)], [ASK_TRUCK])
        sage_agent(llm).step(sdialog())
        for c in llm.calls:
            self.assertNotIn('SECRET', c['system'] + c['user'])

    def test_sibling_build_without_utterances_then_ready(self):
        build = seq(dict(kind='UNCONFIRMED', decisions={'lotCount': 4, 'days': 14}, scenarioId='scn-p'))
        park = dict(PARK_SET, args=dict(regionId='장량동', lotCount=4))
        ag = sage_agent(SageLlm([cands(park)]), build=build)
        a = ag.step(sdialog())
        self.assertEqual(a['call'], dict(tool='build_scenario', args=[8092, dict(
            request=SAGE_CASE['utterance'], requirements={'regionId': '장량동'}, values={'lotCount': 4},
            origins={'lotCount': 'USER'})]))
        self.assertEqual(ag.step(sdialog())['outcome'], dict(serverId=PARK, requirements={'regionId': '장량동'},
                                                             decisions={'lotCount': 4, 'days': 14}, scenarioId='scn-p'))

    def test_failure_goes_to_observation_and_is_reevaluated(self):
        none = dict(kind='ERROR', message='NONE: 지역 없음')
        build = seq(none, dict(kind='UNCONFIRMED', decisions={}, scenarioId='scn-p'))
        llm = SageLlm([cands(PARK_SET), cands(dict(PARK_SET, args=dict(regionId=UNK))), cands(PARK_SET)],
                      [dict(questions=[dict(id='e1', text='어느 지역인가요?', targetCandidateId='c1',
                                            aspects=[[PARK, 'regionId']])])],
                      [dict(constraints=[dict(tool=PARK, param='regionId', op='eq', value='장량동')])])
        ag = sage_agent(llm, build=build)
        self.assertEqual(ag.step(sdialog())['kind'], 'CALL')
        a = ag.step(sdialog())  # 실패 관찰 → 오류 질문
        self.assertEqual((a['kind'], a['question']), ('ASK', '어느 지역인가요?'))
        self.assertIn('NONE', llm.calls[1]['user'])
        self.assertEqual(ag.step(sdialog('장량동이요'))['kind'], 'CALL')  # 수정 호출
        self.assertEqual(ag.step(sdialog('장량동이요'))['kind'], 'READY')
        self.assertTrue(any('NONE' in o for o in ag.observations))
        self.assertEqual(ag.history, {(PARK, 'regionId'): 1})

    def test_action_cap_is_limit_not_success_or_refusal(self):
        none = dict(kind='ERROR', message='NONE')
        ag = sage_agent(SageLlm([cands(PARK_SET)]), build=seq(none), max_actions=2)
        kinds = [ag.step(sdialog())['kind'] for _ in range(3)]
        self.assertEqual(kinds, ['CALL', 'CALL', 'LIMIT'])
        self.assertEqual(sum('NONE' in o for o in ag.observations), 2)
        self.assertEqual(ag.log['end'], 'LIMIT')

    def test_context_includes_assistant_prior_turn(self):
        llm = SageLlm([cands(out=True)])
        d = sdialog()
        d['turns'] = [dict(role='user', text='창구 시뮬레이션'), dict(role='agent', text='대기 한도 30분으로 정했습니다')] + d['turns']
        sage_agent(llm).step(d)
        ctx = llm.calls[0]['user']
        self.assertIn('대기 한도 30분', ctx)
        self.assertLess(ctx.index('대기 한도 30분'), ctx.index(SAGE_CASE['utterance']))

    def test_refuse_only_when_out_of_scope(self):
        ag = sage_agent(SageLlm([cands(out=True)]))
        self.assertEqual(ag.step(sdialog())['kind'], 'REFUSE')

    def test_missing_gate_config_raises(self):
        ag = sage.SageAgent('m', dict(continuous_mode='no_partition'), broker=seq(), neighborhood=seq(),
                            llm=SageLlm([cands(JANG_UNK)], [ASK_TRUCK]))
        with self.assertRaises(sage.ConfigError):
            ag.step(sdialog())

    def test_log_records_settings_and_scores(self):
        ag = sage_agent(SageLlm([cands(JANG_UNK)], [ASK_TRUCK]))
        ag.step(sdialog())
        c = ag.log['config']
        self.assertEqual(c['gate'], dict(kind='tau_exec', threshold=0.9))
        self.assertEqual(c['continuous_mode'], 'perfect_resolution')
        self.assertEqual((c['lambda'], c['alpha'], c['epsilon'], c['temperature']), (0.5, 0.1, 1e-4, 0.5))
        self.assertIn('Findings of ACL 2026', c['paper'])
        step = ag.log['steps'][0]
        self.assertEqual(step['action'], 'ASK')
        q = step['questions'][0]
        self.assertEqual(q['aspects'], [[JANG, 'truckType']])
        self.assertAlmostEqual(q['evpi'], 2 / 3)
        self.assertEqual(q['cost'], 0)

    def test_report_config_is_accepted_and_logged(self):
        rc = sage.REPORT_CONFIG
        act = sage.select_action(HALF, [que((A, 'x'))], {}, rm, rc['gate'], rc)
        self.assertEqual(act['kind'], 'ASK')  # τ_exec=1.0: 0.5 에서 조기 호출 안 함
        full = sage.select_action(bel(cand('c1', A, x=1)), [], {}, rm, rc['gate'], rc)
        self.assertEqual(full['reason'], 'gate')  # π=1 이면 ≥ 1.0
        ag = sage.SageAgent('m', rc, broker=seq(), neighborhood=seq(), llm=SageLlm([cands(JANG_UNK)], [ASK_TRUCK]))
        ag.step(sdialog())
        c = ag.log['config']
        self.assertEqual((c['gate'], c['continuous_mode'], c['epsilon']),
                         (dict(kind='tau_exec', threshold=1.0), 'perfect_resolution', 1e-4))
        self.assertIn('§5.2 Step 3', c['sources']['continuous_mode'])
        self.assertIn('사용자 결정', c['sources']['gate'])
        self.assertEqual(c['candidate_mass'], 'completion_space')

    def test_parse_prompt_shows_domain_and_misparse_is_logged(self):
        llm = SageLlm([cands(JANG_UNK)], [ASK_TRUCK],
                      [dict(constraints=[dict(tool=JANG, param='truckType', op='eq', value='소형')])])
        ag = sage_agent(llm)
        ag.step(sdialog())
        a = ag.step(sdialog('소형이요'))
        parse = next(c for c in llm.calls if 'constraints' in c['schema']['properties'])
        self.assertIn('SMALL_1TON', parse['user'])
        self.assertNotEqual(a['kind'], 'ERROR')  # 도메인을 비우지 않음
        self.assertNotIn((JANG, 'truckType'), ag.restrict)
        self.assertTrue(any('소형' in o for o in ag.observations))
        self.assertTrue(ag.log['dropped'])


if __name__ == '__main__':
    unittest.main()
