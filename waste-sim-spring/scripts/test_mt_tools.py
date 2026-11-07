import io
import unittest
import urllib.error
import urllib.request
from unittest import mock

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
            self.assertEqual((r['kind'], r['scenarioId'], r['decisions'], r['state']), ('UNCONFIRMED', 'scn-1', {'a': 1}, state))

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
