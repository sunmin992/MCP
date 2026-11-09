import io
import unittest
import urllib.error
from unittest import mock

import mt_cases
import mt_execute
import mt_tools
from run_multiturn_eval import run_case

JANG = 'waste-collection-sim'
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

    def test_requirement_differs_rejects(self):
        st = status()
        st['validation']['requirements'] = dict(VALIDATION['requirements'], regionId='장량동')
        r = mt_execute.review(CASE, st)
        self.assertEqual((r['mismatches'], r['reply']), (['regionId'], '덕명동이에요'))

    def test_offered_default_that_differs_from_intent_is_rejected(self):
        # 사용자가 기본값을 받아들였어도 expectedDecisions 와 다르면 거절한다
        r = mt_execute.review(CASE, status(truckCount=1))
        self.assertEqual(r['mismatches'], ['decision:truckCount'])

    def test_key_absent_from_expected_decisions_is_not_checked(self):
        self.assertTrue(mt_execute.review(CASE, status(trafficMode='LIVE'))['approve'])

    def test_mismatch_without_answer_restates_what_user_said(self):
        case = dict(CASE, priorTurns=[dict(role='user', text='앞 요청'), dict(role='assistant', text='네')])
        r = mt_execute.review(case, dict(status(), serverId='pohang-parking-sim'))
        self.assertEqual(r['reply'], f"제가 원한 것과 달라요. 처음에 말한 대로예요: 앞 요청 앞서 정한 내용: 네 {CASE['utterance']}")
        st = status(truckCount=1)
        st['validation']['requirements'] = dict(VALIDATION['requirements'], simulationDuration=dict(value=3, unit='day'))
        r = mt_execute.review(CASE, st)  # 답 문장이 있는 항목 + 없는 항목
        self.assertEqual(r['reply'], f"차는 두 대로 해줘 제가 원한 것과 달라요. 처음에 말한 대로예요: {CASE['utterance']}")

    def test_no_scenario_is_not_approved_and_not_replied(self):
        r = mt_execute.review(CASE, dict(serverId=JANG))
        self.assertEqual(r, dict(approve=False, mismatches=['scenario'], reply=None))


class SameRequirementsTest(unittest.TestCase):
    """확인 화면 대조는 우리 추출 프롬프트의 표기 관례를 강제하지 않는다(C2) · 지어낸 요구 칸은 거절(I11)."""

    def mism(self, want, got, sid=JANG):
        return mt_execute.requirement_mismatches(want, got, sid)

    def test_duration_compared_in_seconds(self):
        self.assertEqual(self.mism(dict(simulationDuration=dict(value=14, unit='day')),
                                   dict(simulationDuration=dict(value=2, unit='week'))), [])
        self.assertEqual(self.mism(dict(simulationDuration=dict(value=14, unit='day')),
                                   dict(simulationDuration=dict(value=1, unit='week'))), ['simulationDuration'])

    def test_condition_unit_ignored_and_percent_is_ratio(self):
        want = dict(constraints=[dict(name='민원', value=3, unit='개')])
        self.assertEqual(self.mism(want, dict(constraints=[dict(name='민원', value=3)])), [])
        self.assertEqual(self.mism(want, dict(constraints=[dict(name='민원', value=4, unit='개')])), ['constraints.민원'])
        self.assertEqual(self.mism(dict(constraints=[dict(name='가동률', value=30, unit='%')]),
                                   dict(constraints=[dict(name='차량 가동률', value=0.3)])), [])

    def test_condition_time_units_compared_in_seconds(self):
        c = lambda v, u: dict(constraints=[dict(name='배차 간격', value=v, unit=u)])
        self.assertEqual(self.mism(c(1, '시간'), c(1, '분')), ['constraints.배차 간격'])
        self.assertEqual(self.mism(c(1, '시간'), c(60, 'minute')), [])
        self.assertEqual(self.mism(c(30, '분'), c(30, 'minute')), [])
        self.assertEqual(self.mism(c(1.5, '시간'), c(90, '분')), [])
        self.assertEqual(self.mism(c(15, '분'), c(15, '분마다')), [])
        self.assertEqual(self.mism(c(15, '분'), c(15, 'minutes')), [])
        self.assertEqual(self.mism(c(15, '분'), c(15, None)), [])  # 단위 없는 쪽은 같은 단위로 본다
        self.assertEqual(self.mism(c(15, '분'), c(900, None)), ['constraints.배차 간격'])
        self.assertEqual(self.mism(c(15, '분'), c(15, '개')), ['constraints.배차 간격'])
        self.assertEqual(self.mism(c(5, '시'), c(5, None)), [])  # '시'(시각)는 시간 길이가 아니다

    def test_constraint_placed_in_preferences_is_same(self):
        self.assertEqual(self.mism(dict(constraints=[dict(name='대기 시간', value=30, unit='분')]),
                                   dict(preferences=[dict(name='평균 대기 시간', value=30, unit='minute')])), [])

    def test_outputs_matched_through_card_metric(self):
        self.assertEqual(self.mism(dict(requiredOutputs=['평균 민원 수']), dict(requiredOutputs=['민원 건수'])), [])
        self.assertEqual(self.mism(dict(requiredOutputs=['평균 민원 수']), dict(requiredOutputs=['가동률'])),
                         ['requiredOutputs'])

    def test_invented_fields_fail(self):
        want = dict(regionId='덕명동', requiredOutputs=['평균 민원 수'])
        self.assertEqual(self.mism(want, dict(want, timeResolution=dict(value=1, unit='hour'))), ['timeResolution'])
        self.assertEqual(self.mism(want, dict(want, requiredOutputs=['평균 민원 수', '가동률'])), ['requiredOutputs'])
        self.assertTrue(self.mism(want, dict(want, constraints=[dict(name='민원', value=3)])))
        self.assertEqual(self.mism(want, dict(want, schemaVersion='1.0.0', evidence=dict(regionId='덕명동'))), [])

    def test_review_uses_semantic_comparison(self):
        st = status()
        st['validation']['requirements'] = dict(VALIDATION['requirements'], simulationDuration=dict(value=48, unit='hour'),
                                                requiredOutputs=['민원 수'], evidence=dict(x='y'))
        self.assertTrue(mt_execute.review(CASE, st)['approve'])

    def test_missing_condition_reply_uses_its_answer(self):
        case = dict(CASE, intent=dict(answers={'constraints.민원': '민원은 3건 이하'}, otherwise='기본'),
                    expected=dict(requirements=dict(VALIDATION['requirements'], constraints=[dict(name='민원', value=3)])))
        r = mt_execute.review(case, status())
        self.assertEqual((r['mismatches'], r['reply']), (['constraints.민원'], '민원은 3건 이하'))


class OutputsTest(unittest.TestCase):
    def test_known_phrases_map_to_intended_metric(self):
        for sid, phrase, key in ((JANG, '평균 민원 수', 'meanComplaints'),
                                 ('pohang-counter-sim', '평균 대기 시간', 'judgement.meanWaitMinutesAll'),
                                 ('pohang-parking-sim', '평균 주차 탐색 시간', 'judgement.meanSearchMinutesAll')):
            self.assertEqual(mt_execute.metric(mt_execute._outputs(sid), phrase), key)

    def test_sibling_decisions_come_from_confirm_screen_values(self):
        # 형제 서버의 get_scenario_status 에는 decisionRoles 가 없다. 확인 화면(/api/scenarios/{id})의 values 로 대조한다
        case = dict(CASE, expectedServer='pohang-counter-sim', expected=dict(requirements={}),
                    expectedDecisions=dict(maxWaitMinutes=30, days=7))
        st = dict(serverId='pohang-counter-sim', validation=dict(requirements={}),
                  values=dict(maxWaitMinutes=30, counterCount=3, days=[7]))
        self.assertTrue(mt_execute.review(case, st)['approve'])
        st['values']['maxWaitMinutes'] = 20
        self.assertEqual(mt_execute.review(case, st)['mismatches'], ['decision:maxWaitMinutes'])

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

    def test_every_ready_case_output_maps_to_its_server_metric(self):
        cases = mt_cases.load_cases(mt_cases.ROOT / 'docs/reports/multiturn-eval/cases.jsonl', True)
        seen = set()
        for c in cases:
            if c['endState'] != 'READY':
                continue
            outs = mt_execute._outputs(c['expectedServer'])
            for o in c['expected']['requirements'].get('requiredOutputs') or []:
                seen.add(c['id'])
                self.assertIsNotNone(mt_execute.metric(outs, o), f"{c['id']} {o}")
        self.assertLessEqual({'M18', 'E13', 'M06', 'M08', 'M28'}, seen)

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

    def test_sibling_status_adds_confirm_screen_values(self):
        with mock.patch.object(mt_tools, '_call', lambda port, name, args: dict(scenarioId='s', validation={})),                 mock.patch.object(mt_tools, '_detail', lambda port, s: dict(values={'days': [7]})):
            self.assertEqual(mt_tools.scenario_status(8093, 's')['values'], {'days': [7]})
            self.assertNotIn('values', mt_tools.scenario_status(8090, 's'))
        with mock.patch.object(mt_tools, '_call', lambda port, name, args: dict(scenarioId='s', validation={})),                 mock.patch.object(mt_tools, '_detail', lambda port, s: dict(values={'seeds': 30}, runs=[{'days': 7}])):
            self.assertEqual(mt_tools.scenario_status(8093, 's')['values'], {'days': [7], 'seeds': 30})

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

    def test_detail_failures_become_status_error(self):
        live = mock.patch.object(mt_tools, '_alive', lambda port: True)
        call = mock.patch.object(mt_tools, '_call', lambda port, name, args: dict(scenarioId='s', validation={}))
        for exc in (urllib.error.URLError(TimeoutError('timed out')), TimeoutError('timed out'),
                    urllib.error.HTTPError('u', 404, 'nf', {}, io.BytesIO(b''))):
            with live, call, mock.patch.object(mt_tools.urllib.request, 'urlopen', side_effect=exc):
                st = mt_tools.scenario_status(8093, 's')
            self.assertIn('_http5xx', st, repr(exc))
            self.assertIn('8093', st['_http5xx'])

    def test_confirm_timeout_on_live_server_is_errors(self):
        with mock.patch.object(mt_tools, '_alive', lambda port: True),                 mock.patch.object(mt_tools.urllib.request, 'urlopen', side_effect=urllib.error.URLError(TimeoutError('t'))):
            r = mt_tools.confirm(8090, 's1')
        self.assertIn('응답 시간 초과', r['errors'][0])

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

    def test_default_accepted_in_dialogue_is_still_checked(self):
        bad = status()  # 사용자가 기본값에 동의했지만 의도(30)와 다르다
        bad['validation']['decisionRoles']['intentDefaults']['seeds'] = 10
        with mock.patch.object(mt_tools, 'scenario_status', lambda port, s: bad):
            ok = lambda case, q, offered=None: dict(text='그대로', answered=['decision:seeds'], understood=True)
            r = run_case(CASE, Agent(dict(kind='ASK', question='반복은요?'), ready('x'), dict(kind='REFUSE')), ok)
        self.assertEqual(r['end']['rejections'], 1)
        self.assertFalse(r['end']['executed'])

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

    def test_status_error_is_run_error_not_reply(self):
        st = dict(status(), _http5xx='포트 8093 시나리오 상세 HTTP 404')
        with mock.patch.object(mt_tools, 'scenario_status', lambda port, s: st):
            r = run_case(CASE, Agent(ready('good')), user)
        self.assertEqual((r['end']['executed'], r['end']['rejections']), (False, 0))
        self.assertIn('HTTP 404', r['end']['runError'])
        self.assertNotIn('confirm', [c[0] for c in self.calls])

    def test_run_tool_error_is_run_error(self):
        with mock.patch.object(mt_tools, 'run', lambda port, s, t: dict(toolError=True, response={})):
            r = run_case(CASE, Agent(ready('good')), user)
        self.assertEqual((r['end']['executed'], r['end']['approvedAtFirstReview']), (False, True))
        self.assertIn('runError', r['end'])


if __name__ == '__main__':
    unittest.main()
