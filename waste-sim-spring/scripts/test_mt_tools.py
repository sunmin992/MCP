import io
import unittest
import urllib.error
import urllib.request
from unittest import mock

import mt_cases
import mt_llm
import mt_tools
import run_requirement_model_evaluation as rme


def fake(reply=None, exc=None):
    def f(port, name, args):
        f.calls.append((port, name, args))
        if exc:
            raise exc
        return reply
    f.calls = []
    return f


class MtToolsTest(unittest.TestCase):
    def setUp(self):
        self._orig, self._alive = mt_tools.tool, mt_tools._alive

    def tearDown(self):
        mt_tools.tool, mt_tools._alive = self._orig, self._alive

    def test_tool_docs_hide_roles(self):
        mt_tools.tool = fake({'candidates': [{'serverId': 'x', 'name': 'X', 'fictional': True}]})
        doc = mt_tools.tool_docs()
        self.assertNotIn('decisionRole', doc)
        self.assertNotIn('INTENT', doc)
        self.assertIn('collectionTimeMinutes', doc)
        self.assertIn('counterCount', doc)

    def test_requirements_doc_has_common_contract_conventions(self):
        doc = mt_tools.REQUIREMENTS_DOC
        for word in ('waste-collection', 'public-parking', 'civil-service-counter', 'public-bus',
                     '한 블록', '행정동', '도심', '민원실', '가능하면', '{name, value, unit'):
            self.assertIn(word, doc)
        self.assertIn('전체 실행 기간', doc)  # simulationDuration 과 timeResolution 의 뜻

    def test_broker_normalizes_block(self):
        text = '검증 실패: 근거 검사(GUARD): timeResolution: 근거 없음'
        mt_tools.tool = fake({'toolError': True, 'response': {'result': {'content': [{'text': text}]}}})
        r = mt_tools.broker({'domain': 'waste-collection', 'requirements': {}}, None)
        self.assertEqual(r['kind'], 'BLOCKED')
        self.assertIn(text, r['message'])

    def test_broker_normalizes_adjust_with_interpretation_check(self):
        ic = {'field': 'a', 'doubtful': 'b', 'unsaid': 'c', 'unblocks': 'd'}
        mt_tools.tool = fake({'verdict': 'ADJUST_REQUEST', 'interpretationCheck': ic, 'matches': [
            {'serverId': 's1', 'requestAdjustments': [{'axis': 'duration'}]}]})
        r = mt_tools.broker({'requirements': {}}, ['말'])
        self.assertEqual(r['kind'], 'ADJUST')
        self.assertEqual(r['interpretationCheck'], ic)
        self.assertEqual(r['serverIds'], ['s1'])
        self.assertEqual(r['adjustments'], [{'axis': 'duration', 'serverId': 's1'}])

    def test_broker_ids_are_the_brokers_pick_not_every_domain_match(self):
        # matches 는 서버 id 순으로 조건이 어긋난 후보까지 담는다(실제 덕명동 E01: bukgu 가 맨 앞)
        matches = [{'serverId': 'bukgu'}, {'serverId': 'fictional'}, {'serverId': 'waste'}]
        mt_tools.tool = fake({'verdict': 'MATCH', 'matches': matches, 'recommended': {'serverId': 'waste'}})
        self.assertEqual(['waste'], mt_tools.broker({'requirements': {}}, None)['serverIds'])
        mt_tools.tool = fake({'verdict': 'CHOOSE', 'matches': matches,
                              'candidates': [{'serverId': 'bukgu'}, {'serverId': 'waste'}]})
        self.assertEqual(['bukgu', 'waste'], mt_tools.broker({'requirements': {}}, None)['serverIds'])

    def test_utterances_omitted_when_none(self):
        f = fake({'verdict': 'NONE'})
        mt_tools.tool = f
        mt_tools.broker({'requirements': {}}, None)
        self.assertNotIn('userUtterances', f.calls[0][2])
        mt_tools.broker({'requirements': {}}, ['x'])
        self.assertEqual(f.calls[1][2]['userUtterances'], ['x'])

    def test_neighborhood_merges_decisions(self):
        mt_tools.tool = fake({'state': 'UNCONFIRMED', 'valid': True, 'scenarioId': 'scn-1', 'decisionRoles': {
            'intentGiven': {'a': 1}, 'intentDefaults': {'b': 2}, 'dataFromRegion': {}, 'dataGaps': {}, 'assumptions': {'c': 3}}})
        r = mt_tools.neighborhood({})
        self.assertEqual(r['kind'], 'UNCONFIRMED')
        self.assertEqual(r['decisions'], {'a': 1, 'b': 2, 'c': 3})
        self.assertEqual(r['scenarioId'], 'scn-1')

    def test_neighborhood_already_built_scenario_is_reviewable(self):
        # 같은 설정은 같은 scenarioId 다. 앞선 실행이 확인 · 실행했어도 다시 확인하면 다시 돌릴 수 있다
        for state in ('CONFIRMED', 'EXECUTED'):
            mt_tools.tool = fake({'state': state, 'valid': True, 'scenarioId': 'scn-1', 'decisionRoles': {'intentGiven': {'a': 1}}})
            r = mt_tools.neighborhood({})
            self.assertEqual((r['kind'], r['scenarioId'], r['decisions']), ('UNCONFIRMED', 'scn-1', {'a': 1}))

    def test_scenario_state_does_not_leak_to_agents(self):
        # 앞선 방식이 같은 설정을 승인 · 실행했는지(state · executedAt)는 에이전트 관찰에 없어야 한다
        for state in ('UNCONFIRMED', 'CONFIRMED', 'EXECUTED'):
            mt_tools.tool = fake({'state': state, 'valid': True, 'scenarioId': 's', 'executedAt': 't', 'decisionRoles': {}})
            self.assertEqual(set(mt_tools.neighborhood({})), {'kind', 'decisions', 'message', 'scenarioId'})
            r = mt_tools.build_scenario(8093, dict(request='x', values={}))
            self.assertEqual(set(r), {'kind', 'decisions', 'scenarioId'})

    def test_tool_docs_show_value_type_without_range(self):
        mt_tools.tool = fake({'candidates': []})
        doc = mt_tools.tool_docs()
        self.assertNotIn('None~None', doc)
        self.assertIn('routeAvailableCapacityKg', doc)
        line = next(l for l in doc.splitlines() if 'routeAvailableCapacityKg' in l)
        self.assertIn('NUMBER', line)

    def test_build_doc_says_undeclared_fields_are_refused(self):
        self.assertIn('카드가 선언하지 않은 요구 칸(예: 형제 시뮬레이터의 timeResolution)은 거절된다', mt_tools.BUILD_DOC)

    def test_4xx_and_jsonrpc_error_are_error_observations(self):
        for exc in (urllib.error.HTTPError('u', 400, 'bad', {}, io.BytesIO(b'bad arg')), KeyError('content'),
                    IndexError('list index out of range')):
            mt_tools.tool = fake(exc=exc)
            for port, f in ((8089, lambda: mt_tools.broker({'requirements': {}}, None)),
                            (8090, lambda: mt_tools.neighborhood({})),
                            (8093, lambda: mt_tools.build_scenario(8093, dict(request='x', values={})))):
                r = f()
                self.assertEqual(r['kind'], 'ERROR', repr(exc))
                self.assertIn(str(port), r['message'])

    # 형제 build_scenario 응답 모양(BuildScenarioTool.call): 결정이 비면 valid=false · state=INVALID · blocks 에 '물어야 할 결정 <키>'
    def test_build_scenario_missing_decisions_is_needs_input(self):
        f = fake({'sesId': 'pohang-counter-ses', 'scenarioId': 'scn-9', 'valid': False, 'state': 'INVALID',
                  'blocks': ['days=5: 물어야 할 결정 counterCount — 창구는 몇 개입니까? (사용자가 기본값 3 을(를) 받아들였으면 그 값을 MODEL_DEFAULT 출처로 넣으십시오)',
                             'days=5: 물어야 할 결정 queueDiscipline — 줄은 어떻게 섭니까? (사용자가 기본값 SINGLE_LINE 을(를) ...)',
                             'days=5: 보류된 결정 reservationShare — reservationMode 이(가) 정해져야 필요한지 알 수 있습니다'],
                  'requirementReport': {'ready': True, 'checks': [], 'errors': []}})
        mt_tools.tool = f
        r = mt_tools.build_scenario(8093, dict(request='창구', values={}, requirements={
            'simulationDuration': {'value': 5, 'unit': 'day'}}))
        self.assertEqual(r['kind'], 'NEEDS_INPUT')
        self.assertEqual([m['answerKey'] for m in r['missing']], ['counterCount', 'queueDiscipline'])
        self.assertIn('기본값 3', r['missing'][0]['question'])
        port, name, args = f.calls[0]
        self.assertEqual((port, name, args['variableAnswerKey'], args['variableValues']), (8093, 'build_scenario', 'days', [5]))

    def test_build_scenario_built_is_unconfirmed(self):
        mt_tools.tool = fake({'scenarioId': 'scn-1', 'valid': True, 'state': 'UNCONFIRMED', 'blocks': []})
        r = mt_tools.build_scenario(8091, dict(request='x', values={'truckCount': 2, 'days': 14}))
        self.assertEqual((r['kind'], r['scenarioId']), ('UNCONFIRMED', 'scn-1'))
        self.assertEqual(r['decisions'], {'truckCount': 2, 'days': 14})
        args = mt_tools.tool.calls[0][2]
        self.assertEqual((args['values'], args['variableValues']), ({'truckCount': 2}, [14]))

    def test_build_scenario_records_every_card_output(self):
        # 실서버: observations 가 없으면 requiredOutputs 가 '관측 설정 누락' 으로 INVALID 다. 세 방식 공통으로 카드의 결과 전부를 관측한다
        f = fake({'scenarioId': 's', 'valid': True, 'state': 'UNCONFIRMED'})
        mt_tools.tool = f
        mt_tools.build_scenario(8093, dict(request='x', values={}))
        self.assertEqual(f.calls[0][2]['observations'], mt_cases.card('pohang-counter-sim')['capabilities']['outputs'])
        self.assertIn('judgement.meanWaitMinutesAll', f.calls[0][2]['observations'])

    def test_build_scenario_duration_default_and_weeks(self):
        f = fake({'scenarioId': 's', 'valid': True, 'state': 'UNCONFIRMED'})
        mt_tools.tool = f
        mt_tools.build_scenario(8092, dict(request='x', values={}))
        mt_tools.build_scenario(8092, dict(request='x', values={}, requirements={'simulationDuration': {'value': 2, 'unit': 'week'}}))
        self.assertEqual([c[2]['variableValues'] for c in f.calls], [[14], [14]])  # 주차 기본 14일 · 2주

    def test_build_scenario_errors(self):
        mt_tools.tool = fake({'toolError': True, 'response': {'result': {'content': [{'text': '값 범위 밖'}]}}})
        self.assertEqual(mt_tools.build_scenario(8093, dict(request='x', values={})), dict(kind='ERROR', message='값 범위 밖'))
        mt_tools.tool = fake({'valid': False, 'state': 'INVALID', 'blocks': ['days=5: 창구 수가 0'],
                              'requirementReport': {'ready': False, 'errors': ['requiredOutputs 미지원']}})
        r = mt_tools.build_scenario(8093, dict(request='x', values={}))
        self.assertEqual(r['kind'], 'ERROR')
        self.assertIn('창구 수가 0', r['message'])
        self.assertIn('requiredOutputs 미지원', r['message'])
        self.assertEqual(mt_tools.build_scenario(8090, dict(request='x', values={}))['kind'], 'ERROR')  # 형제 포트 아님

    def test_server_error_raises(self):
        mt_tools.tool = fake(exc=urllib.error.HTTPError('u', 500, 'boom', {}, None))
        mt_tools._alive = lambda port: False
        with self.assertRaises(mt_tools.ServerDown) as c:
            mt_tools.neighborhood({})
        self.assertIn('8090', str(c.exception))

    def _http500(self, alive):
        mt_tools.tool = fake(exc=urllib.error.HTTPError('u', 500, 'boom', {}, io.BytesIO('내부 오류'.encode())))
        mt_tools._alive = lambda port: alive

    def test_500_with_live_server_is_error_observation(self):
        self._http500(True)
        r = mt_tools.broker({'requirements': {}}, None)
        self.assertEqual((r['kind'], r['message']), ('ERROR', 'HTTP 500: 내부 오류'))
        self.assertEqual(mt_tools.neighborhood({})['kind'], 'ERROR')

    def test_500_with_dead_server_raises(self):
        self._http500(False)
        with self.assertRaises(mt_tools.ServerDown):
            mt_tools.neighborhood({})

    def test_alive_probe_falls_back_to_root_on_404(self):
        seen = []

        def op(url, timeout):
            seen.append(url)
            if url.endswith('/actuator/health'):
                raise urllib.error.HTTPError(url, 404, 'nf', {}, None)
            return io.BytesIO()
        with mock.patch.object(mt_tools.urllib.request, 'urlopen', op):
            self.assertTrue(mt_tools._alive(8090))
        self.assertEqual(seen, ['http://127.0.0.1:8090/actuator/health', 'http://127.0.0.1:8090/'])
        with mock.patch.object(mt_tools.urllib.request, 'urlopen', side_effect=urllib.error.URLError('x')):
            self.assertFalse(mt_tools._alive(8090))

    def test_agents_never_call_approval_tools(self):
        # 승인 · 실행은 드라이버의 READY 뒤 단계만 부른다(mt_tools.confirm · run). 에이전트 코드에는 없어야 한다
        import mt_agent_awn, mt_agent_ours, mt_agent_sage
        for m in (mt_agent_awn, mt_agent_ours, mt_agent_sage):
            with open(m.__file__, encoding='utf-8') as f:
                src = f.read()
            for word in ('confirm', 'run_scenario', 'mt_tools.run', 'scenario_status'):
                self.assertNotIn(word, src, m.__name__)

    def test_timeout_with_live_server_is_error_observation(self):
        # 실연습: 장량동이 잘못된 인수에 20초 넘게 답하지 않아 평가 전체가 '서버 중단' 으로 멈췄다
        for exc in (TimeoutError('timed out'), urllib.error.URLError(TimeoutError('timed out'))):
            mt_tools.tool = fake(exc=exc)
            mt_tools._alive = lambda port: True
            r = mt_tools.neighborhood({})
            self.assertEqual(r['kind'], 'ERROR')
            self.assertIn('시간 초과', r['message'])
            mt_tools._alive = lambda port: False
            with self.assertRaises(mt_tools.ServerDown):
                mt_tools.neighborhood({})

    def test_connection_refused_raises(self):
        mt_tools.tool = fake(exc=urllib.error.URLError('refused'))
        with self.assertRaises(mt_tools.ServerDown) as c:
            mt_tools.broker({'requirements': {}}, None)
        self.assertIn('8089', str(c.exception))

    def test_adjustments_keep_server_and_order(self):
        sug = [{'serverId': 'b', 'requestAdjustments': [{'axis': 'x'}]},
               {'serverId': 'a', 'requestAdjustments': [{'axis': 'y'}, {'axis': 'z'}]}]
        mt_tools.tool = fake({'verdict': 'ADJUST_REQUEST', 'matches': sug, 'suggestions': sug})
        r = mt_tools.broker({'requirements': {}}, None)
        self.assertEqual([a['serverId'] for a in r['adjustments']], ['b', 'a', 'a'])
        self.assertEqual(r['adjustments'][0]['axis'], 'x')


class LlmTransportTest(unittest.TestCase):
    def test_transport_failures_are_unavailable(self):
        for exc in (urllib.error.URLError(ConnectionRefusedError('refused')), TimeoutError('timed out'),
                    urllib.error.URLError(TimeoutError('timed out')),
                    urllib.error.HTTPError('u', 503, 'busy', {}, None)):
            with mock.patch.object(mt_llm.urllib.request, 'urlopen', side_effect=exc):
                with self.assertRaises(mt_llm.LlmUnavailable, msg=repr(exc)):
                    mt_llm.chat_json('m', 's', 'u', {'type': 'object'})

    def test_unavailable_is_not_llm_error(self):
        # 사례 ERROR 로 삼키면 안 된다: 드라이버의 except LlmError 를 빠져나가야 한다
        self.assertFalse(issubclass(mt_llm.LlmUnavailable, mt_llm.LlmError))

    def test_bad_reply_and_4xx_stay_llm_error(self):
        with mock.patch.object(mt_llm.urllib.request, 'urlopen',
                               side_effect=urllib.error.HTTPError('u', 400, 'bad', {}, None)):
            with self.assertRaises(mt_llm.LlmError):
                mt_llm.chat_json('m', 's', 'u', {'type': 'object'})
        with mock.patch.object(mt_llm.urllib.request, 'urlopen',
                               lambda req, timeout: io.BytesIO(b'{"message": {"content": "not json"}}')):
            with self.assertRaises(mt_llm.LlmError):
                mt_llm.chat_json('m', 's', 'u', {'type': 'object'})


class SchemaCheckTest(unittest.TestCase):
    def test_union_types(self):
        s = rme.schema()
        nulls = {k: None for k in s['properties']}
        nulls['domain'] = 'waste-collection'
        mt_llm._check(nulls, s)
        full = dict(nulls, simulationDuration={'value': 2, 'unit': 'day'}, requiredOutputs=['a'],
                    constraints=[{'name': 'n', 'value': 1, 'unit': None}])
        mt_llm._check(full, s)

    def test_wrong_type_is_llm_error(self):
        s = rme.schema()
        bad = {k: None for k in s['properties']}
        bad['domain'] = 'x'
        bad['simulationDuration'] = 'two days'
        with self.assertRaises(mt_llm.LlmError):
            mt_llm._check(bad, s)


if __name__ == '__main__':
    unittest.main()
