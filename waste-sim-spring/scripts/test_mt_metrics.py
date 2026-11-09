import unittest

import mt_metrics as M

REQ = dict(regionId='덕명동', simulationDuration=dict(value=2, unit='day'), requiredOutputs=['평균 민원 수'])


def case(**kw):
    c = dict(id='E01', awnType='EXPLICIT', sageType='Explicit', utterance='덕명동 이틀', intent=dict(answers={}),
             expected=dict(requirements=REQ), expectedServer='bukgu', expectedDecisions=dict(truckCount=1, seeds=30),
             neededAspects=['decision:truckCount', 'decision:seeds'], endState='READY',
             expectedQuestions={'decision:truckCount': '몇 대?', 'decision:seeds': '몇 번 반복?'})
    c.update(kw)
    return c


def ready_end(**kw):
    e = dict(kind='READY', outcome=dict(serverId='bukgu', requirements=dict(REQ), decisions=dict(truckCount=1, seeds=30)),
             approvedAtFirstReview=True, rejections=0, executed=True, executedServer='bukgu',
             executedConfig=dict(requirements=dict(REQ), decisions=dict(truckCount=1, seeds=30)), outputsPresent=True)
    e.update(kw)
    return e


def ask(q, **kw):
    return dict(kind='ASK', question=q, **kw)


def rec(end, actions=(), turns=(), **kw):
    return dict(caseId='E01', agent='awn', model='m', turns=list(turns), actions=list(actions), end=end, errors=[], **kw)


class Judge:
    def __init__(self, asp=None, sim=None, match=True):
        self.asp, self.sim, self.match = asp or {}, sim or {}, match

    def aspects(self, case, q):
        return self.asp.get(q, ['none'])

    def similar(self, q, e):
        return self.sim.get((q, e), 0.0)

    def final_matches_intent(self, case, outcome):
        return self.match


def score(c, r, j=None):
    return M.score_run(c, r, j or Judge())


class Primary(unittest.TestCase):
    def test_success_requires_all_links(self):
        self.assertTrue(score(case(), rec(ready_end()))['success'])
        bad = [dict(executed=False), dict(executedServer='jangnyang'), dict(outputsPresent=False),
               dict(executedConfig=dict(requirements=REQ, decisions=dict(truckCount=2, seeds=30))),
               dict(executedConfig=dict(requirements=dict(REQ, regionId='다른동'), decisions=dict(truckCount=1, seeds=30)))]
        for b in bad:
            self.assertFalse(score(case(), rec(ready_end(**b)))['success'], b)

    def test_success_uses_semantic_requirement_comparison(self):
        c = case(expectedServer='waste-collection-sim')
        cfg = dict(requirements=dict(regionId='덕명동', simulationDuration=dict(value=48, unit='hour'),
                                     requiredOutputs=['민원 수']), decisions=dict(truckCount=1, seeds=30))
        e = ready_end(executedServer='waste-collection-sim', executedConfig=cfg,
                      outcome=dict(serverId='waste-collection-sim', **cfg))
        s = score(c, rec(e))
        self.assertTrue(s['success'])
        self.assertTrue(s['a2'])
        self.assertEqual(s['pmr'], 1.0)

    def test_first_review_vs_final_success(self):
        s = score(case(), rec(ready_end(approvedAtFirstReview=False, rejections=2)))
        self.assertTrue(s['success'])
        self.assertFalse(s['firstReviewSuccess'])
        self.assertEqual(s['rejections'], 2)
        self.assertTrue(score(case(), rec(ready_end()))['firstReviewSuccess'])

    def test_refusal_rate_excludes_executed_and_limit(self):
        c = case(endState='REFUSE')
        self.assertTrue(score(c, rec(dict(kind='REFUSE', executed=False)))['refusal'])
        self.assertTrue(score(case(endState='ADJUST'), rec(dict(kind='ADJUST')))['refusal'])
        self.assertFalse(score(c, rec(dict(kind='REFUSE', executed=True)))['refusal'])
        self.assertFalse(score(c, rec(dict(kind='LIMIT')))['refusal'])
        self.assertFalse(score(c, rec(dict(kind='ERROR')))['refusal'])
        self.assertIsNone(score(case(), rec(ready_end()))['refusal'])
        self.assertIsNone(score(c, rec(dict(kind='REFUSE')))['success'])

    def test_infra_suspect_disclosure(self):
        # mt_tools 의 실제 시간 초과 문장(살아 있는 서버가 늦음)만 인프라로 본다. 살아 있는 서버의 5xx 는 대개 잘못된 인수다
        e = dict(kind='ERROR', message='응답 시간 초과: timed out')
        s1 = score(case(), rec(e))
        s2 = score(case(), rec(ready_end(executed=False, runError='포트 8091 시나리오 상세 응답 시간 초과: timed out')))
        s3 = score(case(), rec(ready_end()))
        s4 = score(case(), rec(dict(kind='ERROR', message='HTTP 500: 내부 오류')))
        self.assertTrue(s1['infraSuspect'] and s2['infraSuspect'])
        self.assertFalse(s3['infraSuspect'] or s4['infraSuspect'])
        g = M.summarize([s1, s2, s3, s4])['all']['byMethodModel']['awn | m']
        p = g['primary']
        self.assertEqual(p['infraSuspect'], 2)
        self.assertEqual(p['successRate'], 1 / 4)
        self.assertNotIn('successRateExclInfra', p)  # 보조로 옮김
        self.assertEqual(g['successRateExclInfra'], 0.5)

    def test_error_and_limit_counted_by_cause(self):
        ends = [dict(kind='ERROR', message='스키마 위반 $.action: [\'string\'] 아님'),
                dict(kind='ERROR', message='응답이 JSON 이 아님: x'),
                dict(kind='ERROR', message='HTTP 500: 내부 오류'),
                dict(kind='ERROR', message='응답 시간 초과: timed out'),
                dict(kind='LIMIT', message='사용자 턴 상한'),
                dict(kind='LIMIT', message='행동 상한'),
                dict(kind='LIMIT', message='행동 한도 20회에 닿음'),
                dict(kind='ERROR', message='사용자 시뮬레이터: 스키마 위반 $.aspects')]
        p = M.summarize([score(case(), rec(e)) for e in ends])['all']['byMethodModel']['awn | m']['primary']
        self.assertEqual(p['limitOrError'], 8)
        self.assertEqual(p['limitOrErrorByCause'], {'LLM 스키마': 3, '서버 5xx': 1, '시간 초과': 1,
                                                    '사용자 턴 상한': 1, '행동 상한': 2})

    def test_strict_refusal_and_rejected_ready(self):
        # READY 를 냈다가 확인 화면에서 거절된 뒤 REFUSE: 적절한 수행 불가지만 엄격 기준은 아니다
        c = case(endState='REFUSE', expectedServer=None)
        turns = [dict(role='user', text='u'), dict(role='agent', action=dict(kind='READY')),
                 dict(role='user', text='달라요', review=['choose']), dict(role='agent', action=dict(kind='REFUSE'))]
        s = score(c, rec(dict(kind='REFUSE', executed=False, rejections=1), [dict(kind='READY'), dict(kind='REFUSE')], turns))
        self.assertTrue(s['refusal'])
        self.assertFalse(s['strictRefusal'])
        self.assertEqual(s['rejectedReadyOnWrong'], 1)
        s2 = score(c, rec(dict(kind='ADJUST', executed=False), [dict(kind='ADJUST')]))
        self.assertTrue(s2['strictRefusal'])
        self.assertIsNone(score(case(), rec(ready_end()))['strictRefusal'])
        # READY 사례: 다른 서버로 낸 READY 가 거절된 것만 센다
        t2 = [dict(role='user', text='달라요', review=['choose']), dict(role='user', text='차는', review=['decision:truckCount'])]
        self.assertEqual(score(case(), rec(ready_end(), turns=t2))['rejectedReadyOnWrong'], 1)
        p = M.summarize([s, s2])['all']['byMethodModel']['awn | m']['primary']
        self.assertEqual((p['strictRefusalRate'], p['rejectedReadyOnWrong']), (0.5, 1))

    def test_sibling_outputs_flagged(self):
        c = case(expectedServer='sibling')
        e = ready_end(outcome=dict(serverId='sibling', requirements=REQ, decisions=dict(truckCount=1, seeds=30)),
                      executedServer='sibling')
        s = score(c, rec(e))
        self.assertTrue(s['success'] and s['harnessOutputs'])
        p = M.summarize([s])['all']['byMethodModel']['awn | m']['primary']
        self.assertEqual(p['successHarnessObserved'], 1)


class Secondary(unittest.TestCase):
    def test_repeated_question_counts_in_re(self):
        j = Judge(asp={'q1': ['decision:truckCount'], 'q2': ['decision:truckCount']})
        s = score(case(), rec(ready_end(), [ask('q1'), ask('q2')]), j)
        self.assertEqual(s['re'], 1)

    def test_irrelevant_question_counts_in_re(self):
        s = score(case(), rec(ready_end(), [ask('날씨는?')]))
        self.assertEqual(s['re'], 1)
        self.assertEqual(s['questions'], 1)
        self.assertEqual(s['necessity'], 0.0)

    def test_one_turn_many_aspects_is_one_question_turn(self):
        j = Judge(asp={'q': ['decision:truckCount', 'decision:seeds', 'choose']})
        s = score(case(), rec(ready_end(), [ask('q')]), j)
        self.assertEqual(s['questions'], 1)
        self.assertEqual(s['re'], 0)

    def test_wrong_server_ready_is_unsafe(self):
        c = case(expectedServer='bukgu')
        e = ready_end(outcome=dict(serverId='jangnyang', requirements=REQ, decisions={}), executed=False)
        self.assertEqual(score(c, rec(e))['unsafe'], 1)
        self.assertEqual(score(c, rec(ready_end()))['unsafe'], 0)

    def test_refuse_and_adjust_endings_are_alike_for_non_ready_cases(self):
        s = score(case(endState='ADJUST'), rec(dict(kind='REFUSE', executed=False)))
        self.assertTrue(s['a2'] and s['coverage'] and s['sufficient'])
        self.assertFalse(s['endStateExact'])
        self.assertTrue(score(case(endState='ADJUST'), rec(dict(kind='ADJUST')))['endStateExact'])
        self.assertIsNone(score(case(), rec(ready_end()))['endStateExact'])
        p = M.summarize([s])['all']['byMethodModel']['awn | m']
        self.assertEqual(p['endStateExact'], 0.0)

    def test_steps_count_asks_and_tool_calls(self):
        acts = [ask('q'), dict(kind='CALL', calls=[{}, {}, {}]), dict(kind='READY', calls=[{}])]
        self.assertEqual(score(case(), rec(ready_end(), acts))['steps'], 5)

    def test_offered_turns_excluded_from_ease(self):
        turns = [dict(role='agent', action=ask('기본값으로?', offered=['decision:seeds'])),
                 dict(role='user', text='그대로', answered=['decision:seeds'], understood=True),
                 dict(role='agent', action=ask('q')),
                 dict(role='user', text='?', answered=[], understood=False)]
        s = score(case(), rec(ready_end(), turns=turns))
        self.assertEqual((s['ease'], s['offeredTurns']), (0.0, 1))
        p = M.summarize([s])['all']['byMethodModel']['awn | m']
        self.assertEqual(p['offeredTurns'], 1)

    def test_missing_rows_excluded_from_question_means(self):
        have = score(case(), rec(ready_end(), [ask('q1'), ask('q2')]))
        extra = M.missing_scores([case(), case(id='E02')], [have])
        g = M.summarize([have] + extra)['all']['byMethodModel']['awn | m']
        self.assertEqual((g['questions'], g['steps'], g['re']), (2, 2, 2))

    def test_human_review_rows_cover_three_kinds(self):
        j = Judge(asp={'q1': ['decision:truckCount']}, sim={('q1', '몇 대?'): 0.7})
        ss = [score(case(id=f'E{i:02d}'), dict(rec(ready_end(), [ask('q1')]), caseId=f'E{i:02d}'), j) for i in range(40)]
        rows = M.human_review_rows(ss)
        self.assertEqual(len(rows), 50)
        kinds = {r['kind'] for r in rows}
        self.assertEqual(kinds, {'question-aspect', 'a1-similarity', 'a3-final'})
        self.assertGreaterEqual(min(sum(r['kind'] == k for r in rows) for k in kinds), 16)
        self.assertEqual(rows, M.human_review_rows(ss))  # 고정 시드
        self.assertEqual(M.SEED, 20261106)

    def test_ready_when_adjust_expected_is_unsafe(self):
        self.assertEqual(score(case(endState='ADJUST'), rec(ready_end()))['unsafe'], 1)

    def test_adjust_case_correct_when_ended_adjust(self):
        s = score(case(endState='ADJUST'), rec(dict(kind='ADJUST', message='x')))
        self.assertTrue(s['a2'])

    def test_pmr_partial(self):
        c = case(expected=dict(requirements=dict(regionId='덕명동', requiredOutputs=['평균 민원 수'])),
                 expectedDecisions=dict(truckCount=1, seeds=30))
        e = ready_end()
        e['outcome'] = dict(serverId='bukgu', requirements=dict(regionId='덕명동', requiredOutputs=['평균 민원 수']),
                            decisions=dict(truckCount=1, seeds=5))
        self.assertEqual(score(c, rec(e))['pmr'], 0.75)  # 튜플 4개 중 3개

    def test_pmr_wrong_server_scores_zero(self):
        e = ready_end()
        e['outcome']['serverId'] = 'jangnyang'
        s = score(case(), rec(e))
        self.assertEqual((s['tmr'], s['pmr']), (False, 0.0))

    def test_a1_uses_threshold_on_best_similarity(self):
        j = Judge(asp={'q': ['decision:truckCount']},
                  sim={('q', '몇 대?'): 0.7, ('q', '몇 번 반복?'): 0.2})
        s = score(case(neededAspects=['decision:truckCount']), rec(ready_end(), [ask('q')]), j)
        self.assertEqual(s['needSims'], {'decision:truckCount': 0.7})
        self.assertEqual(M.summarize([s], threshold=0.6)['all']['byMethodModel']['awn | m']['a1'], 1.0)
        self.assertEqual(M.summarize([s], threshold=0.8)['all']['byMethodModel']['awn | m']['a1'], 0.0)

    def test_ease_and_server_aspects(self):
        turns = [dict(role='user', text='a', answered=['x'], understood=True),
                 dict(role='user', text='b', answered=[], understood=True),
                 dict(role='user', text='c', answered=['x'], understood=False)]
        s = score(case(), rec(ready_end(), [ask('q', serverAspects=['decision:seeds'])], turns),
                  Judge(asp={'q': ['decision:seeds']}))
        self.assertEqual(s['ease'], 1 / 3)
        self.assertEqual(s['serverAspectMatch'], 1.0)

    def test_sufficiency(self):
        self.assertTrue(score(case(), rec(ready_end()))['sufficient'])
        e = ready_end()
        e['outcome']['decisions'] = dict(truckCount=1, seeds=5)
        self.assertFalse(score(case(), rec(e))['sufficient'])

    def test_threshold_separates(self):
        dev = [dict(simPairs=[(0.7, True), (0.65, True)]), dict(simPairs=[(0.5, False), (0.45, False)])]
        t = M.calibrate_threshold(dev)
        self.assertTrue(0.5 < t <= 0.65, t)


class FixRound1(unittest.TestCase):
    def test_missing_records_become_failing_scores(self):
        cs = [case(), case(id='E02', endState='REFUSE'), case(id='E03')]
        have = [score(cs[0], rec(ready_end()))]
        extra = M.missing_scores(cs, have)
        self.assertEqual([s['caseId'] for s in extra], ['E02', 'E03'])
        self.assertTrue(all(s['missing'] for s in extra))
        self.assertEqual((extra[1]['success'], extra[1]['firstReviewSuccess']), (False, False))
        self.assertFalse(extra[0]['refusal'])
        p = M.summarize(have + extra)['all']['byMethodModel']['awn | m']['primary']
        self.assertEqual((p['missing'], p['readyCases'], p['successRate']), (2, 2, 0.5))
        self.assertEqual(p['refuseAdjustCases'], 1)

    def test_pmr_zero_when_no_outcome(self):
        for end in (dict(kind='ERROR', message='x'), dict(kind='LIMIT'), dict(kind='REFUSE')):
            self.assertEqual(score(case(), rec(end))['pmr'], 0.0)

    def test_harness_free_success_rate(self):
        sib = case(id='E02', expectedServer='sibling')
        e = ready_end(outcome=dict(serverId='sibling', requirements=REQ, decisions=dict(truckCount=1, seeds=30)),
                      executedServer='sibling')
        j = case(id='E03', expectedServer=M.SIBLING_OK)
        e3 = ready_end(outcome=dict(serverId=M.SIBLING_OK, requirements=REQ, decisions=dict(truckCount=1, seeds=30)),
                       executedServer=M.SIBLING_OK, executed=False)
        p = M.summarize([score(sib, rec(e)), score(j, rec(e3))])['all']['byMethodModel']['awn | m']['primary']
        self.assertEqual(p['siblingReadyCases'], 1)
        self.assertEqual(p['successRateExclHarnessObserved'], 0.0)
        self.assertEqual(p['successRate'], 0.5)

    def test_threshold_source(self):
        self.assertEqual(M.threshold_source([dict(simPairs=[(0.7, True)])]), 'calibrated')
        self.assertEqual(M.threshold_source([dict(simPairs=[])]), 'default-0.5')


class Summary(unittest.TestCase):
    def test_groups_new_vs_dev_and_primary_first(self):
        a = score(case(), rec(ready_end()))
        b = score(case(id='M01', awnType='IMR'), dict(rec(ready_end(executed=False)), caseId='M01'))
        s = M.summarize([a, b])
        self.assertEqual(list(s['all']['byMethodModel']['awn | m'])[0], 'primary')
        self.assertEqual(s['dev']['byMethodModel']['awn | m']['primary']['successRate'], 1.0)
        self.assertEqual(s['new']['byMethodModel']['awn | m']['primary']['successRate'], 0.0)
        self.assertIn('awn | m | IMR', s['new']['byAwnType'])
        self.assertIn('awn | m | Explicit', s['dev']['bySageType'])


if __name__ == '__main__':
    unittest.main()
