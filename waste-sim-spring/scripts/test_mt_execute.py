import io
import unittest
import urllib.error
from unittest import mock

import mt_execute
import mt_tools
from run_multiturn_eval import run_case

JANG = 'jangnyang-waste-sim'
CASE = dict(id='T1', utterance='덕명동 쓰레기 수거를 이틀 동안 돌리고 평균 민원 수를 보여줘', endState='READY',
            expectedServer=JANG,
            intent=dict(answers={'decision:truckCount': '차는 두 대로 해줘', 'regionId': '덕명동이에요'},
                        otherwise='상관없어, 기본값으로'),
            expected=dict(requirements=dict(regionId='덕명동', simulationDuration=dict(value=2, unit='day'),
                                            requiredOutputs=['평균 민원 수'], evidence=dict(regionId='덕명동'))),
            expectedDecisions=dict(truckCount=2, days=2, seeds=30))
VALIDATION = dict(requirements=dict(regionId='덕명동', simulationDuration=dict(value=2, unit='day'),
                                    requiredOutputs=['평균 민원 수']),
                  decisionRoles=dict(intentGiven=dict(days=[2], truckCount=2), intentDefaults=dict(seeds=30)))


def status(**over):
    v = dict(VALIDATION, decisionRoles=dict(intentGiven=dict(days=[2], truckCount=2), intentDefaults=dict(seeds=30)))
    for k, x in over.items():
        v['decisionRoles']['intentGiven'][k] = x
    return dict(serverId=JANG, state='UNCONFIRMED', validation=v)


class ReviewTest(unittest.TestCase):
    def test_match_approves(self):
        r = mt_execute.review(CASE, status())
        self.assertEqual(r, dict(approve=True, mismatches=[], reply=None))

    def test_one_decision_differs_rejects_with_that_answer(self):
        r = mt_execute.review(CASE, status(truckCount=1))
        self.assertFalse(r['approve'])
        self.assertEqual(r['mismatches'], ['decision:truckCount'])
        self.assertEqual(r['reply'], '차는 두 대로 해줘')

    def test_wrong_server_rejects(self):
        r = mt_execute.review(CASE, dict(status(), serverId='pohang-parking-sim'))
        self.assertEqual((r['approve'], r['mismatches']), (False, ['choose']))
        self.assertEqual(r['reply'], '이 설정은 제가 원한 것과 달라요')  # choose 답이 없으면 대체 문장

    def test_requirement_differs_rejects(self):
        st = status()
        st['validation']['requirements'] = dict(VALIDATION['requirements'], regionId='장량동')
        r = mt_execute.review(CASE, st)
        self.assertEqual((r['mismatches'], r['reply']), (['regionId'], '덕명동이에요'))

    def test_consented_default_is_not_checked(self):
        r = mt_execute.review(CASE, status(truckCount=1), consented={'truckCount'})
        self.assertTrue(r['approve'])

    def test_no_scenario_is_not_approved_and_not_replied(self):
        r = mt_execute.review(CASE, dict(serverId=JANG))
        self.assertEqual(r, dict(approve=False, mismatches=['scenario'], reply=None))

    def test_consented_reads_default_answers_from_turns(self):
        turns = [dict(role='user', text='x'), dict(role='user', text='y', answered=['decision:seeds', 'decision:truckCount'])]
        self.assertEqual(mt_execute.consented(CASE, turns), {'seeds'})  # truckCount 는 의도 답이 있다


class OutputsTest(unittest.TestCase):
    def test_requested_metric_maps_through_card(self):
        res = dict(runs=[dict(meanComplaints=1.5), dict(meanComplaints=2.0)])
        self.assertTrue(mt_execute.requested_outputs_present(CASE, JANG, res))

    def test_missing_metric_is_false(self):
        self.assertFalse(mt_execute.requested_outputs_present(CASE, JANG, dict(runs=[dict(stdComplaints=1)])))
        self.assertFalse(mt_execute.requested_outputs_present(CASE, JANG, dict(runs=[])))

    def test_no_request_uses_default_observation(self):
        case = dict(CASE, expected=dict(requirements={}))
        self.assertTrue(mt_execute.requested_outputs_present(case, JANG, dict(runs=[dict(peakFillKg=3)])))
        self.assertFalse(mt_execute.requested_outputs_present(case, JANG, dict(runs=[dict(x=1)])))

    def test_sibling_dotted_metric(self):
        case = dict(CASE, expected=dict(requirements=dict(requiredOutputs=['최대 대기 일수'])))
        card = mt_execute._outputs('bukgu-district-waste-sim')
        key = 'judgement.maxWaitDays'
        case['expected']['requirements']['requiredOutputs'] = [card[key][0]]
        self.assertTrue(mt_execute.requested_outputs_present(
            case, 'bukgu-district-waste-sim', dict(runs=[dict(judgement=dict(maxWaitDays=2))])))


class ToolWrapperTest(unittest.TestCase):
    def setUp(self):
        self._orig = mt_tools.tool

    def tearDown(self):
        mt_tools.tool = self._orig

    def test_status_and_run_go_to_local_port(self):
        calls = []
        mt_tools.tool = lambda port, name, args, **kw: calls.append((port, name, args, kw)) or {'ok': 1}
        mt_tools.scenario_status(8090, 's1')
        mt_tools.run(8091, 's1', 'tok')
        self.assertEqual(calls[0][:3], (8090, 'get_scenario_status', {'scenarioId': 's1'}))
        self.assertEqual(calls[1][:3], (8091, 'run_scenario_by_token', {'scenarioId': 's1', 'confirmToken': 'tok'}))
        self.assertGreater(calls[1][3]['timeout'], 20)  # 반복 30회 실행은 오래 걸린다

    def test_non_simulator_port_is_refused(self):
        for f, args in ((mt_tools.scenario_status, (8089, 's')), (mt_tools.confirm, (80, 's')),
                        (mt_tools.run, (8089, 's', 't'))):
            with self.assertRaises(ValueError):
                f(*args)

    def test_confirm_posts_with_spoken_acknowledged(self):
        seen = []

        def urlopen(req, timeout):
            seen.append((req.full_url, req.get_method()))
            return io.BytesIO(b'{"scenarioId": "s1", "confirmToken": "tok"}')
        with mock.patch.object(mt_tools.urllib.request, 'urlopen', urlopen):
            r = mt_tools.confirm(8090, 's1')
        self.assertEqual(r['confirmToken'], 'tok')
        self.assertEqual(seen, [('http://127.0.0.1:8090/api/scenarios/s1/confirm?spokenAcknowledged=true', 'POST')])

    def test_confirm_400_returns_errors(self):
        err = urllib.error.HTTPError('u', 400, 'bad', {}, io.BytesIO('{"errors": ["거절"]}'.encode()))
        with mock.patch.object(mt_tools.urllib.request, 'urlopen', side_effect=err):
            self.assertEqual(mt_tools.confirm(8090, 's1'), {'errors': ['거절']})

    def test_confirm_connection_refused_raises(self):
        with mock.patch.object(mt_tools.urllib.request, 'urlopen', side_effect=urllib.error.URLError('x')):
            with self.assertRaises(mt_tools.ServerDown):
                mt_tools.confirm(8090, 's1')


class Agent:
    name, model = 'fake', 'm'

    def __init__(self, *actions):
        self.actions, self.dialogs = list(actions), []

    def step(self, dialog):
        self.dialogs.append([dict(t) for t in dialog['turns']])
        return self.actions.pop(0) if len(self.actions) > 1 else self.actions[0]


def user(case, question, offered=None):
    return dict(text='답', answered=[], understood=True)


def ready(scn):
    return dict(kind='READY', outcome=dict(serverId=JANG, requirements={}, decisions={}, scenarioId=scn))


class StageTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        statuses = dict(bad=status(truckCount=1), good=status())
        run_result = dict(runs=[dict(meanComplaints=1.0)], validation=status()['validation'])
        p = [mock.patch.object(mt_tools, 'scenario_status', lambda port, s: self.calls.append(('status', port, s)) or statuses[s]),
             mock.patch.object(mt_tools, 'confirm', lambda port, s: self.calls.append(('confirm', port, s)) or {'confirmToken': 't-' + s}),
             mock.patch.object(mt_tools, 'run', lambda port, s, t: self.calls.append(('run', port, s, t)) or run_result)]
        for x in p:
            x.start()
            self.addCleanup(x.stop)

    def test_approved_runs_and_records(self):
        r = run_case(CASE, Agent(ready('good')), user)
        e = r['end']
        self.assertEqual(self.calls, [('status', 8090, 'good'), ('confirm', 8090, 'good'), ('run', 8090, 'good', 't-good')])
        self.assertEqual((e['approvedAtFirstReview'], e['rejections'], e['executed'], e['outputsPresent']), (True, 0, True, True))
        self.assertEqual(e['executedServer'], JANG)
        self.assertEqual(e['executedConfig']['requirements']['regionId'], '덕명동')
        self.assertEqual(e['executedConfig']['decisions']['truckCount'], 2)

    def test_rejection_goes_back_and_second_ready_is_reviewed_again(self):
        agent = Agent(ready('bad'), ready('good'))
        r = run_case(CASE, agent, user)
        e = r['end']
        self.assertEqual((e['approvedAtFirstReview'], e['rejections'], e['executed']), (False, 1, True))
        self.assertEqual([c[0] for c in self.calls], ['status', 'status', 'confirm', 'run'])
        self.assertEqual(agent.dialogs[1][-1], dict(role='user', text='차는 두 대로 해줘', review=['decision:truckCount']))

    def test_rejections_share_user_turn_cap(self):
        r = run_case(CASE, Agent(ready('bad')), user)
        self.assertEqual((r['end']['kind'], r['end']['executed'], r['end']['rejections']), ('LIMIT', False, 8))
        self.assertNotIn('confirm', [c[0] for c in self.calls])

    def test_adjust_and_refuse_are_not_approved_or_run(self):
        for kind in ('ADJUST', 'REFUSE'):
            r = run_case(CASE, Agent(dict(kind=kind)), user)
            self.assertEqual((r['end']['executed'], r['end']['approvedAtFirstReview']), (False, False))
        self.assertEqual(self.calls, [])

    def test_ready_without_scenario_is_not_run(self):
        r = run_case(CASE, Agent(ready(None)), user)
        self.assertEqual((r['end']['executed'], r['end']['rejections']), (False, 0))
        self.assertIn('runError', r['end'])
        self.assertEqual(self.calls, [])

    def test_run_tool_error_is_run_error(self):
        with mock.patch.object(mt_tools, 'run', lambda port, s, t: dict(toolError=True, response={})):
            r = run_case(CASE, Agent(ready('good')), user)
        self.assertEqual((r['end']['executed'], r['end']['approvedAtFirstReview']), (False, True))
        self.assertIn('runError', r['end'])


if __name__ == '__main__':
    unittest.main()
