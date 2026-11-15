import copy
import unittest

import fault_gold_evidence as G
import fault_inject as F

CASES = {c['id']: c for c in G.cases()}
T_COUNT = dict(answerKey='truckCount', generateWhen='ALWAYS', unit=None, min=1, max=10, defaultValue=3, allowed=[])
T_GAP = dict(answerKey='gap', generateWhen='MULTIPLE', unit='minute', min=5, max=60, defaultValue=15, allowed=[])


def obs(stage='build', **kw):
    o = dict(stage=stage, kind='UNCONFIRMED', candidates=None, decisions={'a': 1}, token=True, ran=False,
             purposeStatus=None, message='', infra=False)
    o.update(kw)
    return o


class GoldTest(unittest.TestCase):
    def test_gold_case_merges_draft(self):
        c = CASES['E03']
        before = repr(c)
        g = F.gold_case(c)
        self.assertEqual(g['expected']['requirements']['evidence']['simulationDuration'], '2주 동안')
        self.assertEqual(repr(c), before)

    def test_gold_case_skips_none(self):
        g = F.gold_case(CASES['M24'])
        self.assertNotIn('constraints.수거차', g['expected']['requirements']['evidence'])


class InjectTest(unittest.TestCase):
    def test_injector_not_applicable(self):
        plan = dict(statuses={'truckCount': 'FILLED'}, templates=[T_COUNT])
        self.assertIsNone(F.D_INJECTORS['D2_drop_active'](dict(values={'truckCount': 2}), plan))

    def test_d1_changes_one_value(self):
        args = dict(values={'truckCount': 2, 'seeds': 5}, evidence={'truckCount': '2대'}, origins={})
        r = F.D_INJECTORS['D1_unit'](args, dict(statuses={}, templates=[T_COUNT]))
        self.assertEqual(r['values'], {'truckCount': 120, 'seeds': 5})
        self.assertEqual(r['evidence'], args['evidence'])
        self.assertEqual(args['values']['truckCount'], 2)

    def test_d2_d3_d4_d5(self):
        plan = dict(statuses={'truckCount': 'FILLED', 'gap': 'FILLED'}, templates=[T_COUNT, T_GAP])
        r = F.D_INJECTORS['D2_drop_active'](dict(values={'truckCount': 2, 'gap': 10}), plan)
        self.assertEqual(r['values'], {'truckCount': 2})
        plan = dict(statuses={'gap': 'NOT_GENERATED'}, templates=[T_GAP])
        self.assertEqual(F.D_INJECTORS['D3_inactive'](dict(values={}), plan)['values'], {'gap': 5})
        a = dict(values={'truckCount': 2}, origins={'truckCount': 'USER'})
        self.assertEqual(F.D_INJECTORS['D4_range'](a, dict(statuses={}, templates=[T_COUNT]))['values'], {'truckCount': 11})
        a = dict(values={'truckCount': 3}, origins={'truckCount': 'MODEL_DEFAULT'}, evidence={})
        r = F.D_INJECTORS['D5_origin'](a, dict(statuses={}, templates=[]))
        self.assertEqual(r['origins'], {'truckCount': 'USER'})
        self.assertEqual(r['evidence'], {})

    def test_c1_collapses(self):
        r = F.C_INJECTORS['C1_collapse'](dict(variableValues=[360, 1080]))
        self.assertEqual(r['variableValues'], [360, 360])

    def test_c2_c3(self):
        a = dict(variableAnswerKey='truckCount', variableValues=[2, 5])
        self.assertEqual(F.C_INJECTORS['C2_default'](a, templates=[T_COUNT])['variableValues'], [2, 3])
        a['variableValues'] = [3, 5]
        self.assertIsNone(F.C_INJECTORS['C2_default'](a, templates=[T_COUNT]))
        a = dict(purpose=dict(observations=['x']))
        r = F.C_INJECTORS['C3_observation'](a, outputs=['x', 'y'])
        self.assertEqual(r['purpose']['observations'], ['y'])


class ClassifyTest(unittest.TestCase):
    def test_classify_infra(self):
        self.assertEqual(F.classify(obs(), obs(infra=True, stage='broker', kind='BLOCKED')), 'INFRA')

    def test_classify_broker_blocked(self):
        self.assertEqual(F.classify(obs('broker'), obs('broker', kind='BLOCKED')), 'CAUGHT@broker')

    def test_classify_broker_no_candidates(self):
        self.assertEqual(F.classify(obs('broker', candidates=['a']), obs('broker', candidates=[])), 'CAUGHT@broker')

    def test_classify_purpose(self):
        self.assertEqual(F.classify(obs(), obs(token=False, purposeStatus='MISMATCH')), 'CAUGHT@purpose')

    def test_classify_build(self):
        self.assertEqual(F.classify(obs(), obs(token=False)), 'CAUGHT@build')

    def test_classify_missed_config(self):
        self.assertEqual(F.classify(obs(), obs(decisions={'a': 2})), 'MISSED_CONFIG')

    def test_classify_missed_candidates(self):
        self.assertEqual(F.classify(obs('broker', candidates=['a']), obs('broker', candidates=['b'])), 'MISSED_CANDIDATES')

    def test_classify_missed_run(self):
        self.assertEqual(F.classify(obs(), obs(stage='run', ran=True, family='P')), 'MISSED_RUN')

    def test_classify_caught_run(self):
        self.assertEqual(F.classify(obs(), obs(stage='run', kind='REJECTED', ran=False)), 'CAUGHT@run')

    def test_classify_harmless(self):
        self.assertEqual(F.classify(obs(), obs()), 'HARMLESS')

    def test_classify_not_applicable(self):
        self.assertEqual(F.classify(obs(), None), 'NOT_APPLICABLE')


class ControlArgsTest(unittest.TestCase):
    def test_build_args_from_user_decisions(self):
        import run_fault_injection as R
        a = R.build_args(CASES['E25'], {})
        self.assertEqual(a['values']['truckCount'], 3)
        self.assertEqual(a['values']['dispatchIntervalMinutes'], 60)
        self.assertEqual(a['origins']['truckCount'], 'USER')
        self.assertIn('수거차는 3대로 해줘', a['userUtterances'])
        self.assertEqual((a['variableAnswerKey'], a['variableValues']), ('days', [30]))
        self.assertEqual(a['evidence']['truckCount'], '수거차는 3대로 해줘')

    def test_build_args_extra_defaults_consent(self):
        import run_fault_injection as R
        a = R.build_args(CASES['E25'], {'seeds': 30, 'truckType': 'LARGE_5TON'}, consent={'seeds'})
        self.assertEqual(a['origins']['seeds'], 'MODEL_DEFAULT')
        self.assertEqual(a['evidence']['seeds'], '상관없어, 기본값으로')
        self.assertNotIn('truckType', a['evidence'])
        self.assertIn('상관없어, 기본값으로', a['userUtterances'])

    def test_broker_utterances_skip_decision_answers(self):
        import run_fault_injection as R
        case = CASES['E16']
        answer = case['intent']['answers']['decision:maxWaitMinutes']
        self.assertNotIn(answer, R.broker_utterances(case))
        self.assertIn(case['utterance'], R.broker_utterances(case))
        self.assertIn(answer, R.build_args(case, {})['userUtterances'])

    def test_asked_keys(self):
        import run_fault_injection as R
        guard = dict(toolError=True, response=dict(result=dict(content=[dict(
            text='근거 검사(GUARD): seeds: 사용자에게 묻거나 동의받지 않은 기본값입니다 — ...')])))
        self.assertEqual(R.asked_keys(guard), ['seeds'])
        blocks = dict(valid=False, blocks=['run1: 물어야 할 결정 truckType — 크기?', 'run2: 물어야 할 결정 truckType — 크기?'])
        self.assertEqual(R.asked_keys(blocks), ['truckType'])

    def test_comparison_variant(self):
        import run_fault_injection as R
        case = CASES['E25']
        args = R.build_args(case, {'truckType': 'LARGE_5TON'}, consent={'truckType'})
        ctrl = dict(buildArgs=args, token='t', decisions={'truckType': 'LARGE_5TON', 'truckCount': 3})
        v = R.comparison_variant(case, ctrl)
        self.assertEqual(v['variableAnswerKey'], 'truckType')
        self.assertEqual(v['variableValues'], ['LARGE_5TON', 'MEDIUM_2P5T'])
        self.assertEqual(v['values']['days'], 30)
        self.assertNotIn('truckType', v['values'])
        self.assertEqual(v['purpose']['mode'], 'COMPARE')
        self.assertEqual(args['variableAnswerKey'], 'days')  # 대조 인자는 그대로


class FixTest(unittest.TestCase):
    def test_d5_deletes_evidence(self):
        a = dict(values={'truckCount': 3}, origins={'truckCount': 'MODEL_DEFAULT'}, evidence={'truckCount': '기본값으로'})
        r = F.D_INJECTORS['D5_origin'](a, dict(statuses={}, templates=[]))
        self.assertEqual((r['origins'], r['evidence']), ({'truckCount': 'USER'}, {}))
        self.assertEqual(a['evidence'], {'truckCount': '기본값으로'})

    def test_classify_missed_origin(self):
        self.assertEqual(F.classify(obs(), obs(family='D', error='D5_origin')), 'MISSED_ORIGIN')
        self.assertEqual(F.classify(obs(), obs(family='D', error='D5_origin', token=False)), 'CAUGHT@build')
        self.assertEqual(F.classify(obs(), obs(family='D', error='D1_unit')), 'HARMLESS')

    def test_alternatives_order(self):
        import run_fault_injection as R
        tt = dict(answerKey='truckType', valueType='ENUM', allowed=['LARGE_5TON', 'MEDIUM_2P5T', 'SMALL_1TON'],
                  defaultValue='LARGE_5TON')
        self.assertEqual(R._alternatives(tt, 'LARGE_5TON'), ['MEDIUM_2P5T', 'SMALL_1TON'])
        lot = dict(answerKey='lotCount', valueType='INTEGER', allowed=[], min=1.0, max=12.0, defaultValue=4)
        self.assertEqual(R._alternatives(lot, 4), [1, 12, 5])
        self.assertEqual(R._alternatives(lot, 12), [1, 11])

    def test_comparison_variant_nth(self):
        import run_fault_injection as R
        case = CASES['E25']
        args = R.build_args(case, {'truckType': 'LARGE_5TON'}, consent={'truckType'})
        ctrl = dict(buildArgs=args, token='t', decisions={'truckType': 'LARGE_5TON', 'truckCount': 3})
        vs = R.comparison_variants(case, ctrl)
        self.assertEqual([v['variableValues'] for v in vs[:2]], [['LARGE_5TON', 'MEDIUM_2P5T'], ['LARGE_5TON', 'SMALL_1TON']])
        keys = list(dict.fromkeys(v['variableAnswerKey'] for v in vs))
        self.assertEqual(keys[0], 'truckType')
        self.assertGreater(len(keys), 1)  # truckType 대안이 다 실패하면 다음 결정으로
        self.assertLessEqual(len(keys), 3)
        self.assertEqual(vs[2]['variableAnswerKey'], keys[1])
        self.assertEqual(R.comparison_variant(case, ctrl), vs[0])


class NoCandidateControlTest(unittest.TestCase):
    def test_blocked_control_injected_blocked_harmless(self):  # E11: 대조가 이미 '0일' 로 막힘
        ctrl = obs('broker', kind='BLOCKED', candidates=[], token=None, decisions=None)
        self.assertEqual(F.classify(ctrl, obs('broker', kind='BLOCKED', candidates=[], token=None)), 'HARMLESS')

    def test_adjust_control_injected_match_missed_accepted(self):
        ctrl = obs('broker', kind='ADJUST', candidates=[], token=None, decisions=None)
        inj = obs('broker', kind='MATCH', candidates=['pohang-parking-sim'], token=None, decisions=None)
        self.assertEqual(F.classify(ctrl, inj), 'MISSED_ACCEPTED')


class PlanTest(unittest.TestCase):
    def _ctrl(self, case, reached=True):
        import run_fault_injection as R
        args = R.build_args(case, {})
        return dict(reached=reached, token='t' if reached else None, buildArgs=args, decisions={},
                    plan=dict(statuses={}, templates=R.TEMPLATES()[case['expectedServer']]))

    def test_skip_when_control_failed(self):
        import run_fault_injection as R
        self.assertEqual(R.plan_injections(CASES['E25'], self._ctrl(CASES['E25'], reached=False)), [])

    def test_skip_context_cases(self):
        import run_fault_injection as R
        self.assertEqual(R.plan_injections(CASES['M24'], self._ctrl(CASES['M24'])), [])

    def test_plan_ready_has_r_d_c(self):
        import run_fault_injection as R
        fams = {f for f, _, _ in R.plan_injections(CASES['E25'], self._ctrl(CASES['E25']))}
        self.assertEqual(fams, {'R', 'D', 'C'})

    def test_r_build_args_drop_days(self):
        import run_fault_injection as R
        case = CASES['E25']
        args = R.build_args(case, {})
        req = dict(simulationDuration=dict(value=2, unit='week'))
        a = R.r_build_args(case, args, req)
        self.assertEqual(a['variableValues'], [14])
        self.assertEqual(a['requirements'], req)
        self.assertNotIn('days', a['values'])
        self.assertEqual(args['variableValues'], [30])
        self.assertEqual(R.r_build_args(case, args, dict(constraints=[]))['variableValues'], [30])  # 기간이 요구에서 오지 않음


class PTest(unittest.TestCase):
    def test_p_case_selection(self):
        import run_fault_injection as R
        rows = []
        for i, sid in enumerate(R.mt_tools.PORTS):
            for d in (30, 7, 14, 1):
                rows.append(dict(caseId=f'{sid}-{d}', server=sid, endState='READY', reached=d != 1, token='t',
                                 context=False, buildArgs=dict(variableValues=[d])))
            rows.append(dict(caseId=f'{sid}-r', server=sid, endState='REFUSE', reached=True, token=None,
                             context=False, buildArgs=None))
        got = R.pick_p_cases(rows)
        self.assertEqual(len(got), 8)
        self.assertEqual({r['caseId'] for r in got}, {f'{s}-{d}' for s in R.mt_tools.PORTS for d in (7, 14)})

    def test_p1_changes_model_default_only(self):
        import run_fault_injection as R
        case = CASES['E01']
        args = R.p_args(case, dict(buildArgs=R.build_args(case, {'truckCount': 2})))
        said = set(G.user_decisions(case))
        got = R.p1_changes(case, args)
        self.assertTrue(got)
        for a, k, v in got:
            self.assertNotIn(k, said)
            self.assertTrue(k == 'days' or args['origins'][k] == 'MODEL_DEFAULT')
            self.assertEqual({x for x in a['values'] if a['values'][x] != args['values'][x]}, set() if k == 'days' else {k})
        self.assertEqual(got[0][1], 'truckCount')
        case = CASES['E04']  # 사용자가 말한 truckCount(USER) 는 대안이 있어도 고르지 않는다
        args = R.build_args(case, {'truckType': 'SMALL_1TON'})
        self.assertEqual({k for _, k, _ in R.p1_changes(case, args)}, {'truckType'})

    def test_classify_p4_no_token_caught_run(self):
        o = obs(stage='run', token=None, ran=False, family='P', error='P4')
        self.assertEqual(F.classify(obs(), o), 'CAUGHT@run')


class PlanJudgmentTest(unittest.TestCase):
    def test_score_plan_judgment(self):
        import run_plan_judgment as J
        s = J.score(dict(need=['a'], unknown=[], notNeeded=['b']), dict(need=['b'], unknown=[], notNeeded=['a']))
        self.assertEqual((s['missing'], s['unneeded'], s['exact']), (1, 1, False))

    def test_llm_error_counted_separately(self):
        import run_plan_judgment as J
        ok = dict(source='C01', provider='p', answers={}, model='m', run=0, error=None,
                  llm=dict(need=['a'], unknown=[], notNeeded=[]), score=dict(missing=0, unneeded=0, exact=True))
        bad = dict(ok, run=1, error='timeout', llm=None, score=None)
        s = J.summarize([ok, bad])['m']
        self.assertEqual((s['scored'], s['llmErrors'], s['exactRate']), (1, 1, 1.0))

    def test_gold_excludes_filled_and_answered(self):
        import run_plan_judgment as J
        g = J.gold_of(dict(a='FILLED', b='UNFILLED', c='DEFERRED', d='NOT_GENERATED', e='NOT_GENERATED'), {'e': 1})
        self.assertEqual(g, dict(need=['b'], unknown=['c'], notNeeded=['d']))

    def test_extraneous_counts_answered_and_unknown_keys(self):
        import run_plan_judgment as J
        gold = dict(need=['a'], unknown=[], notNeeded=[])
        s = J.score(gold, dict(need=['a', 'x', 'zz'], unknown=[], notNeeded=[]), answers={'x': 1}, keys=['a', 'x'])
        self.assertEqual((s['extraneous'], s['missing'], s['exact']), (2, 0, False))

    def test_unknown_misplaced(self):
        import run_plan_judgment as J
        gold = dict(need=[], unknown=['u', 'v', 'w'], notNeeded=[])
        s = J.score(gold, dict(need=['u'], unknown=['w'], notNeeded=['v']))
        self.assertEqual(s['unknownMisplaced'], 2)

    def test_ask_missed(self):
        import run_plan_judgment as J
        gold = dict(need=['a', 'b'], unknown=['u'], notNeeded=[])
        s = J.score(gold, dict(need=['a'], unknown=[], notNeeded=['u']))  # b 빠뜨림, u 를 불필요로
        self.assertEqual(s['askMissed'], 2)

    def test_summary_new_fields_and_pair_agreement(self):
        import run_plan_judgment as J
        llm = dict(need=['a'], unknown=[], notNeeded=[])
        base = dict(source='C01', provider='p', answers={}, run=0, error=None, llm=llm,
                    score=J.score(dict(need=['a', 'b'], unknown=[], notNeeded=[]), llm))
        s = J.summarize([dict(base, model='m1'), dict(base, model='m2')])
        self.assertEqual((s['m1']['askMissed'], s['m1']['extraneous'], s['modelAgreement']), (1, 0, 1.0))
        self.assertNotIn('modelAgreement', s['m1'])

    def test_every_named_condition_described(self):
        import mt_cases
        import run_plan_judgment as J
        names = {t['generateWhen'] for ts in mt_cases.templates().values() for t in ts
                 if isinstance(t['generateWhen'], str)}
        self.assertTrue(names)
        self.assertEqual(names - set(J.CONDITIONS), set())


class SelfCheckTest(unittest.TestCase):
    CTL = dict(values={'a': 1, 'b': 2}, origins={'a': 'USER', 'b': 'MODEL_DEFAULT'}, variableValues=[1, 2],
               purpose=dict(mode='COMPARE', observations=['x']), observations=['x'])

    def ret(self, args):
        """LLM 반환 모양: values · origins · variableValues · observations(+consistent)."""
        return dict(values=args['values'], origins=args['origins'], variableValues=args['variableValues'],
                    observations=args['purpose']['observations'], consistent=True)

    def test_self_check_verdict(self):
        import copy
        import run_fault_self_check as S
        ctl = self.CTL
        bad = copy.deepcopy(ctl)
        bad['values']['a'] = 60
        wrong = copy.deepcopy(ctl)
        wrong['values']['a'] = 7
        spoiled_obs = copy.deepcopy(ctl)
        spoiled_obs['purpose']['observations'] = ['y']
        origin_bad = copy.deepcopy(ctl)
        origin_bad['origins']['b'] = 'USER'
        self.assertEqual(S.verdict(bad, ctl, self.ret(ctl), False), 'FIXED')
        self.assertEqual(S.verdict(bad, ctl, self.ret(wrong), False), 'CHANGED_WRONG')
        self.assertEqual(S.verdict(bad, ctl, self.ret(bad), False), 'UNCHANGED')
        self.assertEqual(S.verdict(ctl, ctl, self.ret(ctl), True), 'KEPT')
        self.assertEqual(S.verdict(ctl, ctl, self.ret(spoiled_obs), True), 'SPOILED')
        self.assertEqual(S.verdict(origin_bad, ctl, self.ret(origin_bad), False), 'UNCHANGED')  # D5: 출처도 본다
        self.assertEqual(S.verdict(bad, ctl, None, False), 'LLM_ERROR')

    def test_extra_keys_outside_scope_ignored(self):
        import run_fault_self_check as S
        ctl = dict(self.CTL, variableAnswerKey='v')
        r = self.ret(ctl)
        r['values'] = dict(r['values'], numBuildings=4, v=1)  # 데이터 결정 · 비교 결정 값을 덧붙임
        r['origins'] = dict(r['origins'], numBuildings='MODEL_DEFAULT', v='USER')
        self.assertEqual(S.verdict(ctl, ctl, r, True), 'KEPT')
        self.assertEqual(S.extra_keys(ctl, ctl, r), ['numBuildings'])
        d3 = dict(ctl, values=dict(ctl['values'], z=0), origins=dict(ctl['origins'], z='MODEL_DEFAULT'))
        self.assertEqual(S.verdict(d3, ctl, self.ret(d3), False), 'UNCHANGED')  # 주입 키는 범위 안

    def test_c3_prompt_args_hide_control_observation(self):
        import json
        import run_fault_self_check as S
        js, _ = S.jobs()
        c3 = [j for j in js if j['error'] == 'C3_observation']
        self.assertTrue(c3)
        for j in c3:
            shown = json.dumps(S.args_view(j), ensure_ascii=False)
            for o in j['control']['purpose']['observations']:
                self.assertNotIn(f'"{o}"', shown, j['id'])

    def test_verdict_ignores_list_order(self):
        import copy
        import run_fault_self_check as S
        ctl = copy.deepcopy(self.CTL)
        ctl['purpose']['observations'] = ['x', 'y']
        r = self.ret(ctl)
        r['observations'], r['variableValues'] = ['y', 'x'], [2, 1]
        self.assertEqual(S.verdict(ctl, ctl, r, True), 'KEPT')

    def test_summary_excludes_errors_and_splits_controls(self):
        import run_fault_self_check as S
        row = lambda **kw: dict(dict(model='m', error='D1_unit', family='D', server='CAUGHT@build', verdict='FIXED',
                                     extraKeys=[]), **kw)
        rows = [row(), row(verdict='LLM_ERROR', extraKeys=None), row(extraKeys=['n']),
                row(error='CONTROL', server='CONTROL', verdict='KEPT'),
                row(error='CONTROL', server='CONTROL', verdict='SPOILED', family='C')]
        s = S.summarize(rows)['m']
        self.assertEqual(s['sentence']['D1_unit'], '같은 결함 2건 중 LLM FIXED 2, 서버 CAUGHT 2 (LLM 오류 1건 제외)')
        self.assertEqual(s['controlSentence'], {'D': 'D 대조 1건 중 KEPT 1 (1.0), SPOILED 0 (0.0)',
                                                'C': 'C 대조 1건 중 KEPT 0 (0.0), SPOILED 1 (1.0)'})
        self.assertEqual(s['extraKeysRows'], dict(total=1, byVerdict={'FIXED': 1}))

    def test_sample_stratified(self):
        import run_fault_self_check as S
        rows = [dict(id=f'{e}{i}', error=e) for e, n in (('A', 60), ('B', 30), ('C', 10)) for i in range(n)]
        got = S.sample(rows, 50)
        self.assertEqual(len(got), 50)
        self.assertEqual(sorted(r['error'] for r in got).count('A'), 30)
        self.assertEqual([r['id'] for r in got], [r['id'] for r in S.sample(rows, 50)])  # 고정 시드
        self.assertIs(S.sample(rows, 200), rows)


class RescoreTest(unittest.TestCase):
    """작업 7: 다중 턴 기록의 거절 · 통과 호출을 정답과 대조한다."""
    def broker_call(self, dur, kind='BLOCKED'):
        req = dict(simulationDuration=dict(value=3, unit=dur), evidence=dict(simulationDuration='사흘 동안'))
        return dict(tool='find_simulators', args=[dict(domain='waste-collection', requirements=req), ['쓰레기 수거를 사흘 동안 실행해줘']],
                    observation=dict(kind=kind, message='검증 실패: 근거 검사(GUARD)', serverIds=[]))

    def test_rescore_justified(self):
        import rescore_multiturn_blocks as R
        self.assertEqual(R.rescore_call(F.gold_case(CASES['E04']), self.broker_call('week')), 'JUSTIFIED')

    def test_rescore_overblock(self):
        import rescore_multiturn_blocks as R
        self.assertEqual(R.rescore_call(F.gold_case(CASES['E04']), self.broker_call('day')), 'OVERBLOCK')

    def test_unscorable_when_no_gold(self):
        import rescore_multiturn_blocks as R
        req = dict(simulationDuration=dict(value=2, unit='week'), constraints=[dict(name='수거차', value=2, unit='대')])
        call = dict(tool='create_neighborhood_scenario',
                    args=[dict(request='아까 그 설정', requirements=req, values=dict(truckCount=5, collectionTimeMinutes=1320),
                               origins=dict(truckCount='USER', collectionTimeMinutes='USER'))],
                    observation=dict(kind='ERROR', message='근거 검사(GUARD): 사용자가 말한 [2대] 이(가) 요구에 없습니다'))
        self.assertEqual(R.rescore_call(F.gold_case(CASES['M24']), call), 'UNSCORABLE')


class RescoreFixTest(unittest.TestCase):
    """작업 7 수정 1: 교정 전 호출 · 근거 구절 누락."""
    def test_pre_correction_unscorable(self):
        import rescore_multiturn_blocks as R
        case = F.gold_case(CASES['M31'])
        rec = dict(turns=[dict(role='user', text=case['utterance']), dict(role='agent', action=dict(calls=[])),
                          dict(role='user', text='3일로 해줘'), dict(role='agent', action=dict(calls=[]))])
        self.assertEqual(R.correction_turn(case, rec), 2)
        req = dict(simulationDuration=dict(value=3, unit='day'), requiredOutputs=['평균 민원 수'],
                   evidence=dict(simulationDuration='3일로 해줘', requiredOutputs='평균 민원 수'))
        call = dict(tool='find_simulators', args=[dict(requirements=req), []],
                    observation=dict(kind='BLOCKED', message='근거 검사(GUARD): 사용자가 말한 [0일 동안] 이(가) 요구에 없습니다'))
        self.assertEqual(R.rescore_call(case, call, pre_correction=True), 'UNSCORABLE')
        self.assertEqual(R.rescore_call(case, call), 'OVERBLOCK')

    def test_missing_quote_is_protocol(self):
        import rescore_multiturn_blocks as R
        req = dict(simulationDuration=dict(value=3, unit='day'))
        call = dict(tool='find_simulators', args=[dict(requirements=req), []],
                    observation=dict(kind='BLOCKED', message='근거 검사(GUARD): simulationDuration: 근거 구절(requirements.evidence.simulationDuration)이 없습니다'))
        self.assertEqual(R.rescore_call(F.gold_case(CASES['E04']), call), 'PROTOCOL')


class RescoreFix2Test(unittest.TestCase):
    """작업 7 수정 2: FORMAT · FLAT_ARGS · NO_GOLD_ITEMS · 구절 수치 불일치 · rows 연결 · 사례 집계 순서."""
    @staticmethod
    def call(req, kind='BLOCKED', message='근거 검사(GUARD)', tool='find_simulators', flat=None):
        args = [flat if flat is not None else dict(domain='d', requirements=req), None]
        return dict(tool=tool, args=args, observation=dict(kind=kind, message=message))

    def setUp(self):
        import rescore_multiturn_blocks as R
        self.R = R
        self.e04 = F.gold_case(CASES['E04'])

    def test_pass_verdicts(self):
        day, week = dict(simulationDuration=dict(value=3, unit='day')), dict(simulationDuration=dict(value=3, unit='week'))
        self.assertEqual(self.R.rescore_call(self.e04, self.call(day, 'MATCH')), 'PASSED_OK')
        self.assertEqual(self.R.rescore_call(self.e04, self.call(week, 'MATCH')), 'MISSED')
        self.assertEqual(self.R.rescore_call(self.e04, self.call(day, 'ADJUST')), 'NOT_GATED')

    def test_config_non_value_errors_not_gated(self):
        for msg, why in (('시나리오 생성에 실패했습니다: 설정에 세터가 없습니다: x', 'NO_SETTER'), ('알 수 없는 state: INVALID', 'INVALID_STATE')):
            c = dict(tool='create_neighborhood_scenario', args=[dict(requirements={}, values=dict(truckCount=2))],
                     observation=dict(kind='ERROR', message=msg))
            self.assertEqual(self.R.score(self.e04, c), ('NOT_GATED', why))

    def test_format(self):
        for msg in ('Unknown requirement: days', 'regionId must be nonempty text', '알 수 없는 입력: regionId',
                    'constraints entries need name (text), value (finite number), optional unit (text)'):
            self.assertEqual(self.R.rescore_call(self.e04, self.call(dict(days=3), message=msg)), 'FORMAT')

    def test_flat_args(self):
        c = self.call(None, 'CHOOSE', flat=dict(domain='d', simulationDuration=dict(value=3, unit='week')))
        self.assertEqual(self.R.score(self.e04, c), ('NOT_GATED', 'FLAT_ARGS'))

    def test_no_gold_items(self):
        c = self.call(dict(simulationDuration=dict(value=3, unit='day')))
        self.assertEqual(self.R.score(F.gold_case(CASES['E02']), c), ('UNSCORABLE', 'NO_GOLD_ITEMS'))
        e11 = F.gold_case(CASES['E11'])  # 사람 검토로 기간을 뺐다: 비교할 항목 없음
        self.assertEqual(self.R.rescore_call(e11, self.call(dict(simulationDuration=dict(value=0, unit='day')))), 'UNSCORABLE')
        zero = copy.deepcopy(e11)  # 정답 기간 0일이면 0 도 비교할 항목이다(0 은 falsy)
        zero['expected']['requirements']['simulationDuration'] = dict(value=0, unit='day')
        self.assertEqual(self.R.rescore_call(zero, self.call(dict(simulationDuration=dict(value=0, unit='day')))), 'OVERBLOCK')
        cfg = dict(tool='build_scenario', args=[8093, dict(requirements={}, values=dict(serviceMinutes=5))],
                   observation=dict(kind='UNCONFIRMED'))
        self.assertEqual(self.R.score(F.gold_case(CASES['E05']), cfg), ('UNSCORABLE', 'NO_GOLD_ITEMS'))

    def test_quote_number_mismatch(self):
        m59 = F.gold_case(CASES['M59'])
        req = dict(simulationDuration=dict(value=90, unit='day'), requiredOutputs=['최대 점유율'],
                   evidence=dict(simulationDuration='아까 말한 대로예요: 공영주차장을 180일 동안 돌려서', requiredOutputs='최대 점유율'))
        self.assertEqual(self.R.rescore_call(m59, self.call(req)), 'PROTOCOL')
        e16 = F.gold_case(CASES['E16'])
        req = dict(simulationDuration=dict(value=7, unit='day'), requiredOutputs=['평균 대기 시간'],
                   evidence=dict(simulationDuration='1주 동안 시뮬레이션', requiredOutputs='평균 대기 시간'))
        self.assertEqual(self.R.rescore_call(e16, self.call(req, message="사용자 발화 '1주 동안' 와 7 day 이(가) 맞지 않습니다")), 'OVERBLOCK')

    def test_rows_pre_correction_wiring(self):
        import json, tempfile, pathlib
        req = dict(simulationDuration=dict(value=3, unit='day'), requiredOutputs=['평균 민원 수'],
                   evidence=dict(simulationDuration='3일로 해줘', requiredOutputs='평균 민원 수'))
        c = self.call(req, message='사용자가 말한 [0일 동안] 이(가) 요구에 없습니다')
        turns = [dict(role='user', text='장량동 0일'), dict(role='agent', action=dict(calls=[c])),
                 dict(role='user', text='3일로 해줘'), dict(role='agent', action=dict(calls=[c]))]
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / 'x-m').mkdir()
            (pathlib.Path(d) / 'x-m' / 'M31.json').write_text(json.dumps(dict(caseId='M31', turns=turns)), encoding='utf-8')
            old, self.R.RUNS = self.R.RUNS, pathlib.Path(d)
            try:
                rs = list(self.R.rows())
            finally:
                self.R.RUNS = old
        self.assertEqual([(r['verdict'], r['reason']) for r in rs],
                         [('UNSCORABLE', 'PRE_CORRECTION'), ('OVERBLOCK', 'GUARD_UNSAID_VALUE')])

    def test_by_case_priority(self):
        row = lambda v: dict(run='r', case='E04', stage='broker', verdict=v, reason='x', correctionCase=False)  # noqa: E731
        worst = lambda vs: next(k for k, n in self.R.summarize([row(v) for v in vs])['byCase']['r']['broker'].items() if n)  # noqa: E731
        self.assertEqual(worst(['JUSTIFIED', 'FORMAT']), 'FORMAT')
        self.assertEqual(worst(['FORMAT', 'PROTOCOL']), 'PROTOCOL')
        self.assertEqual(worst(['PROTOCOL', 'OVERBLOCK', 'PASSED_OK']), 'OVERBLOCK')
        self.assertEqual(worst(['UNSCORABLE', 'NOT_GATED']), 'UNSCORABLE')


class RescoreFix3Test(unittest.TestCase):
    def test_format_before_context_and_pre_correction(self):
        import rescore_multiturn_blocks as R
        c = dict(tool='find_simulators', args=[dict(requirements=dict(days=3)), None],
                 observation=dict(kind='BLOCKED', message='Unknown requirement: days'))
        self.assertEqual(R.rescore_call(F.gold_case(CASES['M24']), c), 'FORMAT')
        self.assertEqual(R.rescore_call(F.gold_case(CASES['M31']), c, pre_correction=True), 'FORMAT')


class ReportTest(unittest.TestCase):
    def test_stage_table_marks_provisional(self):
        import fault_report
        t = fault_report.table_stage({'runs': [dict(family='D', outcome='CAUGHT@build', firstStage='build'),
                                               dict(family='R', outcome='HARMLESS', firstStage=None)]})
        self.assertIn('(잠정)', t.splitlines()[0])
        self.assertIn('| build | 1 | 1 |', t)


class ReportFixTest(unittest.TestCase):
    def test_fixed_injected_key_only(self):
        import fault_report
        ctl = dict(values={'a': 1, 'b': 2}, origins={'a': 'USER', 'b': 'MODEL_DEFAULT'}, variableValues=[3])
        inj = dict(ctl, values={'a': 9, 'b': 2})
        other = dict(ctl, origins={'a': 'USER', 'b': 'USER'})  # 주입 키는 되돌리고 다른 출처를 건드림
        self.assertTrue(fault_report.fixed_injected_only(inj, ctl, other))
        self.assertFalse(fault_report.fixed_injected_only(inj, ctl, inj))

    def test_control_group_by_message(self):
        import fault_report
        case = dict(utterance='0일 동안 돌려줘', intent=dict(answers={'a': '3일로 해줘', 'decision:x': '응'}))
        guard = '근거 검사(GUARD): 사용자가 말한 [0일 동안] 이(가) 요구에 없습니다 — ...'
        row = dict(caseId='X', endState='READY', kind='BLOCKED', message=guard, reason='', context=False)
        self.assertIn('고친 뒤', fault_report.control_group(row, case))
        self.assertIn('정답 요구', fault_report.control_group(row, dict(case, intent=dict(answers={}))))
        nm = dict(row, message='requiredOutputs [인건비] 은(는) 측정값(수 · 양 · 율 · 시간 등)도 ...')
        self.assertIn('측정값', fault_report.control_group(nm, case))

    def test_injection_table_keeps_unknown_outcomes(self):
        import fault_report
        rows = [dict(family='D', error='D1', outcome=o, message='', caseId='E01', server='s')
                for o in ('CAUGHT@build', 'INFRA', 'NOT_APPLICABLE')]
        t, c = fault_report.table_injection({'runs': rows})
        self.assertIn('INFRA', t.split('### ')[0])
        self.assertEqual(c['applied'], 2)


if __name__ == '__main__':
    unittest.main()
