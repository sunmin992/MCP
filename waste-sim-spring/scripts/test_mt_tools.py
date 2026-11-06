import unittest
import urllib.error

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
        self._orig = mt_tools.tool

    def tearDown(self):
        mt_tools.tool = self._orig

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
        mt_tools.tool = fake({'state': 'UNCONFIRMED', 'valid': True, 'decisionRoles': {
            'intentGiven': {'a': 1}, 'intentDefaults': {'b': 2}, 'dataFromRegion': {}, 'dataGaps': {}, 'assumptions': {'c': 3}}})
        r = mt_tools.neighborhood({})
        self.assertEqual(r['kind'], 'UNCONFIRMED')
        self.assertEqual(r['decisions'], {'a': 1, 'b': 2, 'c': 3})

    def test_server_error_raises(self):
        mt_tools.tool = fake(exc=urllib.error.HTTPError('u', 500, 'boom', {}, None))
        with self.assertRaises(mt_tools.ServerDown) as c:
            mt_tools.neighborhood({})
        self.assertIn('8090', str(c.exception))

    def test_never_calls_approval_tools(self):
        src = open(mt_tools.__file__, encoding='utf-8').read()
        self.assertNotIn('confirm', src)
        self.assertNotIn('run_scenario', src)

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
