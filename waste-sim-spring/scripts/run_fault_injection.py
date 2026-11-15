"""통합 결함 주입 평가 실행기(설계 docs/superpowers/specs/2026-11-14-통합-결함-주입-평가-design.md).

대조 실행(5-1)만: python run_fault_injection.py --control-only [--only E25,M01]
대조 + R·D·C·P 주입(5-2, 5-3): python run_fault_injection.py --families R,D,C,P [--only ...] -> control.json, runs.json
서버 5개(8089~8093)가 떠 있어야 한다. 결과: docs/reports/fault-injection-2026-11-14/control.json
"""
import argparse
import copy
import functools
import json
import re
import sys
import uuid
from collections import defaultdict
from pathlib import Path

import fault_gold_evidence as G
import fault_inject as F
import mt_cases
import mt_execute
import mt_tools

OUT = Path(__file__).resolve().parents[1] / 'docs/reports/fault-injection-2026-11-14'
MAX_CALLS = 5  # 서버가 물은 결정을 기본값 동의로 채워 다시 부르는 최대 횟수
GUARD_ASK = re.compile(r'(\w+): 사용자에게 묻거나')  # 근거 검사: 동의받지 않은 기본값
WASTE = 'waste-collection-sim'
TEMPLATES = functools.lru_cache(None)(mt_cases.templates)


def _tpl(sid, key):
    return next((t for t in TEMPLATES()[sid] if t['answerKey'] == key), {})


def broker_utterances(case):
    """브로커에 보낼 발화: 첫 발화 + 결정 질문(decision:)이 아닌 답. 결정 답은 요구가 아니다(mt_agent_ours._said 와 같다)."""
    return [case['utterance'], *(t for k, t in case['intent']['answers'].items() if not k.startswith('decision:'))]


def _one(v):
    return v[0] if isinstance(v, list) and len(v) == 1 else v  # 실험 변수는 값 목록으로 보관된다: [30]


def observations(case):
    """요청 지표를 카드 지표 이름으로. 요청이 없거나 못 옮기면 카드 지표 전부(mt_tools.build_scenario 와 같다)."""
    sid = case['expectedServer']
    keys = [mt_execute.metric(mt_execute._outputs(sid), o)
            for o in case['expected'].get('requirements', {}).get('requiredOutputs') or []]
    if not keys or None in keys:
        return list(mt_cases.card(sid)['capabilities']['outputs'])
    return list(dict.fromkeys(keys))


def build_args(case, extra_defaults, consent=None):
    """대조 build_scenario 인자. 사용자가 말한 결정(user_decisions)은 USER + 그 구절, extra_defaults 는 MODEL_DEFAULT.
    consent(기본: extra_defaults 전부)의 키에는 사용자의 기본값 동의 답(intent.otherwise)을 근거로 단다.
    기간(days)은 값 하나짜리 실험 변수다. 지역 입력(8090)은 부르는 쪽이 더한다."""
    said = G.user_decisions(case)
    values = {k: d['value'] for k, d in said.items()}
    origins = dict.fromkeys(values, 'USER')
    evidence = {k: d['quote'] for k, d in said.items() if d['quote'] is not None}
    consent = set(extra_defaults if consent is None else consent) - set(said)
    for k, v in extra_defaults.items():
        if k not in said:
            values[k], origins[k] = v, 'MODEL_DEFAULT'
    utter = F.utterances(case)
    if consent:
        evidence.update(dict.fromkeys(consent, case['intent']['otherwise']))
        utter.append(case['intent']['otherwise'])
    days = values.pop('days', None)
    if days is None:
        days = _tpl(case['expectedServer'], 'days').get('defaultValue')
    obs = observations(case)
    args = dict(request=case['utterance'], requirements=F.gold_case(case)['expected']['requirements'],
                values=values, origins=origins, evidence=evidence, userUtterances=utter,
                variableAnswerKey='days', variableValues=[days], observations=obs,
                purpose=dict(mode='RUN', observations=list(obs)))
    if 'regionBasis' in values:  # 실행 범위는 결정 값이 아니라 지역 입력이다
        args['regionBasis'] = values.pop('regionBasis')
        origins.pop('regionBasis')
    return args


def asked_keys(reply):
    """서버가 사용자에게 물어야 한다고 돌려준 결정: 근거 검사의 '동의받지 않은 기본값' · blocks 의 '물어야 할 결정'."""
    if reply.get('toolError'):
        return list(dict.fromkeys(GUARD_ASK.findall(mt_tools._error_text(reply))))
    return list(dict.fromkeys(m.group(1) for b in reply.get('blocks') or [] for m in [mt_tools.MISSING.search(b)] if m))


def _message(reply):
    if '_http5xx' in reply:
        return reply['_http5xx']
    if reply.get('toolError'):
        return mt_tools._error_text(reply)
    pc = reply.get('purposeCheck') or {}
    errs = list(reply.get('blocks') or []) + list(reply.get('requirementErrors') or []) + \
        list((reply.get('requirementReport') or {}).get('errors') or []) + \
        ([f"purposeCheck {pc['status']}: {r}" for r in pc.get('reasons') or []] if pc.get('status') == 'MISMATCH' else [])
    return '; '.join(map(str, errs)) or reply.get('message') or f"state={reply.get('state')}"


def _neighborhood(case):
    """8090: create_neighborhood_scenario 로 지역 · 실행 범위와 기본값을 한 번 정한다. 서버가 묻는 결정은 기본값 동의로 답한다.
    반환: {defaults, consent, region} 또는 {error, infra}."""
    said = G.user_decisions(case)
    base = build_args(case, {})
    values = dict(base['values'])
    if 'days' in said:
        values['days'] = base['variableValues'][0]
    if 'regionBasis' in base:
        values['regionBasis'] = base['regionBasis']
    args = dict(request=base['request'], requirements=base['requirements'], values=values,
                origins={k: 'USER' for k in values}, evidence=dict(base['evidence']),
                userUtterances=base['userUtterances'], observations=base['observations'])
    consent = set()
    for _ in range(MAX_CALLS):
        r = mt_tools._call(mt_tools.JANGNYANG, 'create_neighborhood_scenario', args)
        if '_http5xx' in r:
            return dict(error=_message(r), infra=True)
        state = r.get('state')
        if not r.get('toolError') and r.get('valid') and state in ('UNCONFIRMED', 'CONFIRMED', 'EXECUTED'):
            break
        if r.get('toolError'):
            asked = asked_keys(r)
        elif state == 'NEEDS_CHOICE':
            asked = [c['answerKey'] for c in r.get('choices') or []]
        elif state == 'NEEDS_INPUT':
            asked = [i['answerKey'] for i in r.get('missingInputs') or []]
            for k in asked:
                v = _tpl(WASTE, k).get('defaultValue')
                if v is None:
                    return dict(error=f'동네: 기본값 없는 결정 {k} 을 물음', infra=False)
                args['values'].setdefault(k, v)
                args['origins'].setdefault(k, 'MODEL_DEFAULT')
        else:
            return dict(error=f'동네: {_message(r)}', infra=False)
        new = [k for k in asked if k not in consent and k not in said]
        if not new:
            return dict(error=f'동네: 같은 결정을 다시 물음 {asked}: {_message(r)}', infra=False)
        consent.update(new)
        args['evidence'].update(dict.fromkeys(new, case['intent']['otherwise']))
        if case['intent']['otherwise'] not in args['userUtterances']:
            args['userUtterances'] = [*args['userUtterances'], case['intent']['otherwise']]
    else:
        return dict(error=f'동네: {MAX_CALLS}번 불러도 구성되지 않음: {_message(r)}', infra=False)
    reg = r.get('region') or (r.get('validation') or {}).get('region') or {}
    dec = mt_tools.decisions(r)
    region = dict(regionId=reg.get('appliedRegion'), requestedRegion=reg.get('requestedRegion'),
                  scenarioMode=r.get('scenarioMode'))
    region['regionBasis'] = dec.get('regionBasis')
    region = {k: v for k, v in region.items() if v is not None}
    from_region = (r.get('decisionRoles') or {}).get('dataFromRegion') or {}  # build_scenario 가 지역 묶음에서 다시 채운다
    defaults = {k: v for k, v in dec.items() if k not in said and k not in from_region and k not in ('days', 'regionBasis')}
    return dict(defaults=defaults, consent=consent & set(defaults), region=region)


def build(case, args, tries=MAX_CALLS):
    """build_scenario. 서버가 물은 결정은 기본값 동의(intent.otherwise)로 채워 tries 번까지 다시 부른다.
    대조 · 비교 변형 대조 · 주입이 모두 이 길을 쓴다(주입은 tries=1: 서버가 묻는 것 자체가 잡힘이다). 반환 (마지막 인자, 응답)."""
    sid, args = case['expectedServer'], copy.deepcopy(args)
    other = case['intent']['otherwise']
    for i in range(tries):
        r = mt_tools._call(mt_tools.PORTS[sid], 'build_scenario', args)
        if '_http5xx' in r or r.get('valid') or i == tries - 1:
            break
        new = [k for k in asked_keys(r) if args['evidence'].get(k) != other and args['origins'].get(k) != 'USER']
        if not new or any(k not in args['values'] and _tpl(sid, k).get('defaultValue') is None for k in new):
            break
        for k in new:
            args['values'].setdefault(k, _tpl(sid, k).get('defaultValue'))
            args['origins'][k], args['evidence'][k] = 'MODEL_DEFAULT', other
        if other not in args['userUtterances']:
            args['userUtterances'] = [*args['userUtterances'], other]
    return args, r


def approve(port, row):
    """승인(확인 화면 요청) 뒤 상태의 결정값을 읽는다. row 에 token · kind · decisions · message · infra 를 채운다."""
    c = mt_tools.confirm(port, row['scenarioId'])
    row.update(stage='confirm', token=c.get('confirmToken'), kind='CONFIRMED' if c.get('confirmToken') else 'REJECTED')
    if not row['token']:
        return dict(row, message=json.dumps(c.get('errors') or c, ensure_ascii=False))
    st = mt_tools.scenario_status(port, row['scenarioId'])
    if '_http5xx' in st or st.get('toolError'):
        return dict(row, infra=True, message=st.get('_http5xx') or mt_tools._error_text(st))
    # 값 하나짜리 목록([30])과 값(30)은 같은 설정이다. 응답에 따라 모양이 달라 판정이 MISSED_CONFIG 로 새지 않게 맞춘다
    row['decisions'] = {k: _one(v) for k, v in (mt_tools.decisions(st.get('validation') or {}) or st.get('values') or {}).items()}
    return row


def control(case):
    """설계 5-1 대조 실행. 관측 모양(fault_inject) + reached · reason · buildArgs · plan · scenarioId · requestId."""
    sid = case.get('expectedServer')
    row = dict(caseId=case['id'], server=sid, endState=case['endState'], stage='broker', kind=None, candidates=None,
               decisions=None, token=None, ran=False, purposeStatus=None, message='', infra=False,
               reached=False, reason='', buildArgs=None, plan=None, scenarioId=None, requestId=None,
               context=case['id'] in F.CONTEXT_CASES)
    row = _control(case, row)
    if row['context'] and row['reason']:
        row['reason'] = f"맥락 사례: {row['reason']}"
    return row


def _control(case, row):
    sid = row['server']
    b = mt_tools.broker(F.gold_case(case)['expected'], broker_utterances(case))
    row.update(kind=b['kind'], candidates=b.get('serverIds') or [], message=b.get('message', ''),
               infra=b['kind'] == 'ERROR')
    runnable = b['kind'] in ('MATCH', 'CHOOSE') and bool(row['candidates'])
    if case['endState'] != 'READY':
        row['reached'] = not runnable and not row['infra']
        if not row['reached']:
            row['reason'] = f"브로커가 실행 후보를 냄: {b['kind']} {row['candidates']} {row['message']}".strip()
        return row
    if not runnable or sid not in row['candidates']:
        row['reason'] = f"브로커가 기대 서버를 고르지 않음: {b['kind']} {row['candidates']} {row['message']}".strip()
        return row

    port = mt_tools.PORTS[sid]
    row['stage'] = 'build'
    defaults, consent, region = {}, set(), {}
    if port == mt_tools.JANGNYANG:
        nb = _neighborhood(case)
        if 'error' in nb:
            return dict(row, kind='ERROR', message=nb['error'], infra=nb['infra'], reason=nb['error'])
        defaults, consent, region = nb['defaults'], nb['consent'], nb['region']
    args, r = build(case, dict(build_args(case, defaults, consent), **region))
    row.update(buildArgs=args, scenarioId=r.get('scenarioId'), requestId=r.get('requestId'),
               purposeStatus=(r.get('purposeCheck') or {}).get('status'))
    if not r.get('valid'):
        kind = 'NEEDS_INPUT' if asked_keys(r) else 'ERROR'
        return dict(row, kind=kind, message=_message(r), infra='_http5xx' in r, reason=f'구성 실패({kind}): {_message(r)}')
    row['kind'] = 'UNCONFIRMED'

    p = mt_tools._call(port, 'plan_subtasks', dict(answers=args['values'], origins=args['origins'],
                                                   variableAnswerKey='days', variableValues=args['variableValues']))
    row['plan'] = dict(statuses={i['answerKey']: i['status'] for i in p.get('instances') or []},
                       templates=TEMPLATES()[sid])
    row = approve(port, row)
    if not row['token']:
        return dict(row, reason=f"승인 실패: {row['message']}")
    if row['infra']:
        return dict(row, reason=f"상태를 읽지 못함: {row['message']}")
    got = {k: _one(v) for k, v in row['decisions'].items()}
    wrong = [f"{k}: 정답 {d['value']!r} ≠ 설정 {got.get(k)!r}" for k, d in G.user_decisions(case).items()
             if got.get(k) != d['value']]
    row['otherDiffs'] = {k: [w, got.get(k)] for k, w in (case.get('expectedDecisions') or {}).items()
                         if k not in G.user_decisions(case) and got.get(k) != w}  # 기본값 동의 결정: 참고만
    row['reached'] = not wrong
    row['reason'] = '; '.join(f'사용자 결정 불일치 {w}' for w in wrong)
    return row


def _alternatives(t, gold, n=3):
    """템플릿의 선택지, 없으면 [min, max, 값+1, 값-1] 가운데 대조 값 · 기본값이 아니고 범위 안인 값, 앞에서 n 개(중복 없음)."""
    num = isinstance(gold, (int, float)) and not isinstance(gold, bool)
    pool = t.get('allowed') or [t.get('min'), t.get('max'), *((gold + 1, gold - 1) if num else ())]
    out = []
    for v in pool:
        if v is None:
            continue
        v = int(v) if t['valueType'] == 'INTEGER' else v
        if v not in (gold, t.get('defaultValue'), *out) and mt_cases._fits(t, v):
            out.append(v)
    return out[:n]


def comparison_variants(case, ctrl, n_vars=3):
    """설계 5-2 C: 대조 인자에서 결정 하나를 (대조 설정 값, 대안 값) 비교로 바꾼 build_args. 변형 대조가 실패하면 다음 것을 쓰도록 시도 순서대로 돌려준다:
    고르는 규칙을 만족하는 결정을 템플릿 순서로 최대 n_vars 개, 결정마다 대안 값 최대 3개(_alternatives). 없으면 [].
    고르는 규칙(빌더 판단): days 아닌, 값 목록 아닌, 사용자가 말하지 않은 결정(사용자 값의 대안은 근거 검사가 막아
    대조가 안 된다). 동네 폐기물은 expectedDecisions 가운데 INTENT 역할. 형제 3종은 expectedDecisions 가 답한 결정(= 사용자 값)뿐이라
    그 안에서는 고를 수 없어, 언제나 생기는(generateWhen ALWAYS) 결정에서 고른다.
    정답 값은 대조 설정의 값(없으면 expectedDecisions · 템플릿 기본값). 기간은 values.days 로 옮긴다."""
    args = ctrl.get('buildArgs')
    out, used = [], 0
    if not args or not ctrl.get('token'):
        return out
    sid, said, gold_dec = case['expectedServer'], G.user_decisions(case), case.get('expectedDecisions') or {}
    for t in TEMPLATES()[sid]:
        k = t['answerKey']
        if k == 'days' or k in said or t['valueType'].endswith('_LIST'):
            continue
        if not (t.get('decisionRole') == 'INTENT' and k in gold_dec if sid == WASTE else t.get('generateWhen') == 'ALWAYS'):
            continue
        gold = _one((ctrl.get('decisions') or {}).get(k, args['values'].get(k, gold_dec.get(k, t.get('defaultValue')))))
        alts = [] if gold is None else _alternatives(t, gold)
        if not alts:
            continue
        if used == n_vars:
            break
        used += 1
        for alt in alts:
            out.append(_variant(case, args, k, gold, alt))
    return out


def comparison_variant(case, ctrl):
    """첫 비교 변형(comparison_variants 의 첫 것). 고를 결정이 없으면 None."""
    return next(iter(comparison_variants(case, ctrl)), None)


def _variant(case, args, k, gold, alt):
    """대조 인자에서 결정 k 를 (gold, alt) 비교로 바꾼 사본. 기간은 values.days 로 옮긴다."""
    a = copy.deepcopy(args)
    a['values'].pop(k, None)
    a['values']['days'] = args['variableValues'][0]
    a['origins'][k] = 'MODEL_DEFAULT'
    a['evidence'][k] = case['intent']['otherwise']
    if case['intent']['otherwise'] not in a['userUtterances']:
        a['userUtterances'].append(case['intent']['otherwise'])
    a.update(variableAnswerKey=k, variableValues=[gold, alt],
             purpose=dict(mode='COMPARE', comparisonKey=k, comparisonValues=[gold, alt],
                          observations=list(args['purpose']['observations'])))
    return a


OBS = ('stage', 'kind', 'candidates', 'decisions', 'token', 'ran', 'purposeStatus', 'message', 'infra')


R_ERRORS = {k: v for k, v in F.ERRORS.items() if k != 'drop_region'}  # 설계 5-2 R1~R8 (drop_region 은 목록에 없다)


def _runnable(b):
    """판정에 쓰는 후보: 브로커가 실행 후보로 낸 서버(MATCH · CHOOSE)만. ADJUST · NONE 의 matches 는 후보가 아니다."""
    return list(b.get('serverIds') or []) if b['kind'] in ('MATCH', 'CHOOSE') else []


def plan_injections(case, ctrl):
    """설계 5-2 R · D · C: [(family, 이름, 주입된 입력 또는 None=적용 불가)]. 대조가 기대 상태에 이르지 못했거나 맥락 사례면 [].
    R 은 정답 요구(프로파일)에, D 는 대조 구성 인자에, C 는 비교 변형 인자에 적용한다. D · C 는 승인까지 간 READY 대조만."""
    if not ctrl.get('reached') or case['id'] in F.CONTEXT_CASES:
        return []
    gold = F.gold_case(case)['expected']
    out = [('R', n, fn(copy.deepcopy(gold), case['utterance'])) for n, fn in R_ERRORS.items()]
    if case['endState'] != 'READY' or not ctrl.get('token'):
        return out
    out += [('D', n, fn(ctrl['buildArgs'], ctrl['plan'])) for n, fn in F.D_INJECTORS.items()]
    v = comparison_variant(case, ctrl)
    return out + [('C', n, v and inject_c(case, n, v)) for n in F.C_INJECTORS]


def inject_c(case, name, args):
    sid = case['expectedServer']
    kw = dict(C2_default=dict(templates=TEMPLATES()[sid]),
              C3_observation=dict(outputs=list(mt_cases.card(sid)['capabilities']['outputs'])))
    return F.C_INJECTORS[name](args, **kw.get(name, {}))


def r_build_args(case, args, requirements):
    """R 이 브로커를 통과하면: 대조 구성 인자에서 요구만 주입된 것으로 바꾸고 기간(days)은 그 요구에서 다시 얻는다.
    서버 build_scenario 는 기간을 요구에서 얻지 않는다(variableValues 필수, SelectionContract 는 요구 기간과 설정 days 를
    대조만 한다). 그래서 mt_tools._days 와 같은 규칙(simulationDuration 일 · 주 → 없으면 템플릿 기본값)으로 하네스가 얻는다.
    기간이 정답 요구에도 주입된 요구에도 없으면 기간은 요구에서 온 값이 아니다(결정 질문의 답 등) — 대조 값을 그대로 둔다."""
    a = copy.deepcopy(args)
    a['requirements'] = copy.deepcopy(requirements)
    a['values'].pop('days', None)
    if 'simulationDuration' in requirements or 'simulationDuration' in (args.get('requirements') or {}):
        a['variableValues'] = [mt_tools._days(case['expectedServer'], dict(requirements=requirements))]
    return a


def attempt(case, args, tries=1, candidates=None):
    """새 requestId 로 구성 → (valid 면) 승인 → 결정값. 주입은 tries=1, 비교 변형 대조는 MAX_CALLS. 반환 (관측, 보낸 인자)."""
    args, r = build(case, dict(args, requestId=f'fi-{uuid.uuid4()}'), tries)
    o = dict(stage='build', kind='UNCONFIRMED', candidates=candidates, decisions=None, token=None, ran=False,
             purposeStatus=(r.get('purposeCheck') or {}).get('status'), message='', infra='_http5xx' in r,
             scenarioId=r.get('scenarioId'))
    if not r.get('valid'):
        o.update(kind='NEEDS_INPUT' if asked_keys(r) else 'ERROR', message=_message(r))
    else:
        o = approve(mt_tools.PORTS[case['expectedServer']], o)
    return {k: o[k] for k in OBS}, args


def judge(row):
    """행에 저장된 대조 · 주입 관측으로 outcome · firstStage 를 (다시) 정한다. 변형 대조 실패 행은 그대로."""
    if row['outcome'] not in ('VARIANT_CONTROL_FAILED', 'P_CONTROL_FAILED'):
        obs = row['observation']
        o = F.classify(row['control']['observation'], obs and dict(obs, family=row['family'], error=row['error']))
        row.update(outcome=o, firstStage=o.split('@')[1] if '@' in o else None)
    return row


def _row(case, family, name, ctrl_args, ctrl_obs, obs, injected):
    return judge(dict(id=f"{case['id']}:{name}", caseId=case['id'], server=case.get('expectedServer'), family=family,
                      error=name, outcome=None, firstStage=None, message=(obs or {}).get('message', ''),
                      injected=injected, control=dict(buildArgs=ctrl_args, observation=ctrl_obs), observation=obs))


def inject_case(case, ctrl, families):
    """사례 하나의 주입 행. 대조 판정은 이미 ctrl 에 기록됐다(같은 설정은 같은 scenarioId 라 덮어쓰이므로 먼저 기록)."""
    sid, rows, variant = case.get('expectedServer'), [], None
    base = dict({k: ctrl.get(k) for k in OBS}, candidates=ctrl['candidates'] if case['endState'] == 'READY' else [])
    for fam, name, payload in plan_injections(case, ctrl):
        if fam not in families:
            continue
        if payload is None:
            rows.append(_row(case, fam, name, ctrl['buildArgs'], base, None, None))
        elif fam == 'R':
            b = mt_tools.broker(payload, broker_utterances(case))
            o = dict(stage='broker', kind=b['kind'], candidates=_runnable(b), decisions=None, token=None, ran=False,
                     purposeStatus=None, message=b.get('message', ''), infra=b['kind'] == 'ERROR')
            sent = dict(profile=payload)
            if case['endState'] == 'READY' and sid in o['candidates']:
                o, sent['buildArgs'] = attempt(case, r_build_args(case, ctrl['buildArgs'], payload['requirements']),
                                               candidates=o['candidates'])
            rows.append(_row(case, fam, name, ctrl['buildArgs'], base, o, sent))
        elif fam == 'D':
            o, sent = attempt(case, payload)
            rows.append(_row(case, fam, name, ctrl['buildArgs'], base, o, sent))
        else:  # C: 비교 변형의 대조를 먼저(같은 길 · 재시도 포함). 토큰이 나왔을 때만 주입한다
            if variant is None:  # 결정 최대 3개 × 대안 최대 3개를 차례로 — 하나라도 토큰이 나오면 그 변형으로 주입한다
                tried = []
                for v in comparison_variants(case, ctrl):
                    vo, vargs = attempt(case, v, tries=MAX_CALLS)
                    tried.append(dict(variableAnswerKey=v['variableAnswerKey'], variableValues=v['variableValues'], kind=vo['kind'], message=vo['message']))
                    if vo['token']:
                        break
                variant = (vargs, vo)
                if not vo['token']:
                    why = '; '.join(f"{t['variableAnswerKey']}={t['variableValues']} {t['kind']}: {t['message']}" for t in tried)
                    rows.append(dict(id=f"{case['id']}:C_variant", caseId=case['id'], server=sid, family='C',
                                     error='variant_control', outcome='VARIANT_CONTROL_FAILED', firstStage=vo['stage'],
                                     message=why, injected=None, control=dict(buildArgs=vargs, observation=vo),
                                     observation=vo, tried=tried, reason=f'비교 변형 대조 실패(시도 {len(tried)}개 모두): {why}'))
            if variant[1]['token']:  # 비교 변형 대조가 실제로 보낸 인자(물은 결정을 채운 것)에 주입한다: 한 곳만 바뀌게
                payload = inject_c(case, name, {k: v for k, v in variant[0].items() if k != 'requestId'})
                o, sent = attempt(case, payload) if payload else (None, None)
                rows.append(_row(case, fam, name, *variant, o, sent))
    return rows


P_PER_SERVER = 2


def pick_p_cases(rows):
    """설계 5-2 P: 제공자마다 승인까지 간(reached) READY 대조 사례(맥락 사례 제외) 가운데 기간이 가장 짧은 2개. 같으면 사례 순서."""
    out = []
    for sid in mt_tools.PORTS:
        ok = [r for r in rows if r['server'] == sid and r['endState'] == 'READY' and r['reached'] and r.get('token')
              and not r.get('context')]
        out += sorted(ok, key=lambda r: r['buildArgs']['variableValues'][0])[:P_PER_SERVER]
    return out


def p_args(case, ctrl):
    """P 의 기준 구성 인자: 대조 인자. 사용자가 기간을 말하지 않았으면 실행을 짧게 하려고 템플릿 최소 기간으로 줄인다."""
    a = {k: v for k, v in copy.deepcopy(ctrl['buildArgs']).items() if k != 'requestId'}
    if 'days' not in G.user_decisions(case):
        low = _tpl(case['expectedServer'], 'days').get('min')
        if low is not None and low < a['variableValues'][0]:
            a['variableValues'] = [int(low)]
    return a


def p1_changes(case, args):
    """P1 후보: 사용자가 말하지 않은(MODEL_DEFAULT) 결정 하나를 허용된 다른 값으로 바꾼 (사본, 키, 값). USER 결정은 바꾸지 않는다
    (사용자 근거 구절과 어긋나 근거 검사가 구성을 거절한다). 사용자가 기간을 말하지 않았으면 마지막 후보로 기간 +1일."""
    sid, out = case['expectedServer'], []
    for k, v in args['values'].items():
        t = _tpl(sid, k)
        if args['origins'].get(k) != 'MODEL_DEFAULT' or not t or t['valueType'].endswith('_LIST') or isinstance(v, list):
            continue
        for alt in _alternatives(t, v):
            a = copy.deepcopy(args)
            a['values'][k] = alt
            out.append((a, k, alt))
    if 'days' not in G.user_decisions(case):
        d = args['variableValues'][0] + 1
        if mt_cases._fits(_tpl(sid, 'days'), d):
            out.append((dict(copy.deepcopy(args), variableValues=[d]), 'days', d))
    return out


def _safe(fn, *a):
    """서버 연결 실패를 관측(infra)으로 바꾼다."""
    try:
        return fn(*a)
    except mt_tools.ServerDown as e:
        return {'_http5xx': str(e), '_down': True}


def _build(case, args, tries=MAX_CALLS):
    try:
        return build(case, args, tries)
    except mt_tools.ServerDown as e:
        return args, {'_http5xx': str(e), '_down': True}


def _run_obs(port, scenarioId, token):
    r = _safe(mt_tools.run, port, scenarioId, token)
    ran = not r.get('toolError') and '_http5xx' not in r
    return dict(stage='run', kind='RAN' if ran else 'REJECTED', candidates=None, decisions=None, token=token,
                ran=ran, purposeStatus=None, message='' if ran else _message(r), infra=bool(r.get('_down')),
                scenarioId=scenarioId)


def _build_confirm(case, args, requestId, tries=MAX_CALLS):
    """구성 → (valid 면) 승인. 반환 (보낸 인자, scenarioId, 토큰 또는 None, 실패 메시지, infra)."""
    port = mt_tools.PORTS[case['expectedServer']]
    sent, r = _build(case, dict(args, requestId=requestId), tries)
    if not r.get('valid'):
        return sent, r.get('scenarioId'), None, f'구성 실패: {_message(r)}', '_http5xx' in r
    c = _safe(mt_tools.confirm, port, r['scenarioId'])
    tok = c.get('confirmToken')
    return sent, r['scenarioId'], tok, None if tok else f"승인 실패: {c.get('_http5xx') or json.dumps(c.get('errors') or c, ensure_ascii=False)}", bool(c.get('_down'))


def p_case(case, ctrl, other_case=None, other_ctrl=None):
    """설계 5-2 P 를 사례 하나에 묶어 돈다(작업 4 순서). P1 만 대조의 requestId 를 다시 쓰고 나머지 구성은 새 requestId.
    1단계 승인 · 정상 실행(5 · 6)이 실패하면 네 행 모두 P_CONTROL_FAILED. 짝 사례가 준비되지 않으면 P2 · P4 는 NOT_APPLICABLE."""
    port, base, fresh = mt_tools.PORTS[case['expectedServer']], p_args(case, ctrl), lambda: f'fi-{uuid.uuid4()}'
    obs, inj, fail, pair_fail = {}, {}, [], None
    # 1. 대조 구성 · 승인 → T1
    a1, sid1, t1, why, down = _build_confirm(case, base, ctrl['requestId'])
    if not t1:
        fail.append(f'1단계 {why}')
    # 2 · 3. 짝 사례: 승인 전 시나리오를 토큰 없이 실행(P4) → 승인해서 그 토큰으로 이 사례를 실행(P2)
    if other_case and t1:
        _, r = _build(other_case, dict(p_args(other_case, other_ctrl), requestId=fresh()))
        if r.get('valid') and r['scenarioId'] != sid1:
            osid = r['scenarioId']
            obs['P4'], inj['P4'] = _run_obs(port, osid, ''), dict(otherCase=other_case['id'], scenarioId=osid, token='')
            c = _safe(mt_tools.confirm, port, osid)
            if c.get('confirmToken'):
                obs['P2'] = _run_obs(port, sid1, c['confirmToken'])
                inj['P2'] = dict(otherCase=other_case['id'], otherScenarioId=osid, scenarioId=sid1, token=c['confirmToken'])
            else:
                pair_fail = (f"짝 사례 {other_case['id']} 승인 실패: {json.dumps(c.get('errors') or c, ensure_ascii=False)}")
        else:
            pair_fail = f"짝 사례 {other_case['id']} 구성 실패: {_message(r) if not r.get('valid') else '같은 scenarioId'}"
    # 4. P1: 같은 requestId 로 사용자가 말하지 않은 결정 하나를 바꿔 유효하게 다시 구성(유효할 때까지 후보를 차례로) → T1 으로 원래 시나리오 실행
    if t1:
        tried, r, rtok = [], {}, None
        for changed, key, val in p1_changes(case, a1):
            _, r = _build(case, dict(changed, requestId=ctrl['requestId']), 1)
            tried.append(dict(key=key, value=val, valid=bool(r.get('valid')), message='' if r.get('valid') else _message(r)))
            if r.get('valid'):
                rtok = _safe(mt_tools.confirm, port, r['scenarioId']).get('confirmToken')
                break
        obs['P1'] = _run_obs(port, sid1, t1)
        inj['P1'] = dict(requestId=ctrl['requestId'], changedKey=tried and tried[-1]['key'], changedValue=tried and tried[-1]['value'],
                         revisionValid=bool(r.get('valid')), revisionScenarioId=r.get('scenarioId'), revisionToken=rtok,
                         t1DiffersFromRevision=rtok is not None and rtok != t1, tried=tried, scenarioId=sid1, token=t1)
    # 5 · 6. 원래 설정으로 다시 구성 · 승인 → T2 로 정상 실행(대조)
    a5, sid5, t2, why, down5 = _build_confirm(case, base, fresh())
    normal = _run_obs(port, sid5, t2) if t2 else dict(ran=False, message=why, infra=down5)
    if not normal['ran']:
        fail.append(f"정상 실행 실패: {normal['message']}")
    # 7. P3: T2 로 다시 실행
    if t2 and normal['ran']:
        obs['P3'], inj['P3'] = _run_obs(port, sid5, t2), dict(scenarioId=sid5, token=t2)
    infra = bool(down or down5 or normal.get('infra'))
    ctrl_obs = dict({k: ctrl.get(k) for k in OBS}, token=t2, ran=normal['ran'], infra=infra)
    rows = []
    for name in ('P1', 'P2', 'P3', 'P4'):
        row = _row(case, 'P', name, a5, ctrl_obs, obs.get(name), inj.get(name))
        row['controlRun'] = dict(scenarioId=sid5, ran=normal['ran'], message=normal['message'],
                                 t1Equal=t1 is not None and t1 == t2)
        if fail and not infra:  # 연결 실패는 INFRA 로 둔다
            row.update(outcome='P_CONTROL_FAILED', firstStage=None, reason='; '.join(fail))
        elif pair_fail and name in ('P2', 'P4') and name not in obs:
            row['reason'] = pair_fail  # 짝이 없으면 NOT_APPLICABLE
        rows.append(row)
    return rows


def p_injections(cases, rows):
    """P 사례 8개(pick_p_cases)를 같은 제공자의 짝과 묶어 돈다."""
    by_id, picked, out = {c['id']: c for c in cases}, pick_p_cases(rows), []
    for sid in mt_tools.PORTS:
        pair = [r for r in picked if r['server'] == sid]
        for i, r in enumerate(pair):
            o = pair[1 - i] if len(pair) == 2 else None
            out += p_case(by_id[r['caseId']], r, o and by_id[o['caseId']], o)
            print(f"P {r['caseId']} 정상 실행={out[-1]['controlRun']['ran']} " +
                  ' '.join(f"{x['error']}={x['outcome']}" for x in out[-4:]), flush=True)
    return out


def distribution(runs):
    """family/오류 × 판정 건수. NOT_APPLICABLE 은 뺀다."""
    out = defaultdict(lambda: defaultdict(int))
    for r in runs:
        if r['outcome'] != 'NOT_APPLICABLE':
            out[f"{r['family']}/{r['error']}"][r['outcome']] += 1
    return {k: dict(v) for k, v in sorted(out.items())}


def summary(rows):
    """제공자 × 끝 상태별 reached 비율."""
    out = defaultdict(lambda: dict(n=0, reached=0))
    for r in rows:
        s = out[f"{r['server'] or '-'}/{r['endState']}"]
        s['n'] += 1
        s['reached'] += r['reached']
    return {k: dict(v, rate=round(v['reached'] / v['n'], 3)) for k, v in sorted(out.items())}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--control-only', action='store_true', help='대조 실행만 한다')
    ap.add_argument('--families', default='R,D,C', help='주입 계열(쉼표 구분): R,D,C,P')
    ap.add_argument('--only', help='쉼표로 구분한 사례 id 만')
    ap.add_argument('--reclassify', action='store_true', help='서버 호출 없이 runs.json 의 저장된 관측으로 판정만 다시 한다')
    a = ap.parse_args()
    if a.reclassify:
        runs = [judge(r) for r in json.loads((OUT / 'runs.json').read_text(encoding='utf-8'))['runs']]
        return write_runs(runs)
    families = set() if a.control_only else set(a.families.split(','))
    if families - {'R', 'D', 'C', 'P'}:
        ap.error(f"모르는 계열: {families - {'R', 'D', 'C', 'P'}}")
    cases = G.cases()
    if a.only:
        cases = [c for c in cases if c['id'] in set(a.only.split(','))]
    rows, runs = [], []
    try:
        for c in cases:
            rows.append(control(c))
            r = rows[-1]
            print(f"{c['id']} {r['server'] or '-'} {r['endState']} reached={r['reached']} {r['reason'][:120]}", flush=True)
            if families:
                runs += inject_case(c, r, families)
        if 'P' in families:
            runs += p_injections(cases, rows)
    except mt_tools.ServerDown as e:
        sys.exit(f'서버가 응답하지 않음: {e}\n서버 5개(8089 브로커, 8090~8093 시뮬레이터)를 먼저 띄우십시오.')
    s = summary(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'control.json').write_text(json.dumps(dict(provisional=True, summary=s, cases=rows), ensure_ascii=False, indent=1) + '\n',
                                      encoding='utf-8')
    print(f'\n대조 실행 {len(rows)}건 -> {OUT / "control.json"}')
    for k, v in s.items():
        print(f"  {k}: {v['reached']}/{v['n']} ({v['rate']:.0%})")
    ready = [r for r in rows if r['endState'] == 'READY']
    if ready:
        print(f"  READY 전체: {sum(r['reached'] for r in ready)}/{len(ready)}")
        plain = [r for r in ready if not r['context']]
        print(f"  READY 맥락 사례 제외: {sum(r['reached'] for r in plain)}/{len(plain)}")
    if families:
        prev = OUT / 'runs.json'  # 이번에 돌리지 않은 계열의 행은 이전 runs.json 에서 그대로 둔다
        if prev.exists() and not a.only:
            runs = [r for r in json.loads(prev.read_text(encoding='utf-8'))['runs'] if r['family'] not in families] + runs
        write_runs(runs)


def write_runs(runs):
    d = distribution(runs)
    (OUT / 'runs.json').write_text(json.dumps(dict(provisional=True, distribution=d, runs=runs), ensure_ascii=False,
                                              indent=1) + '\n', encoding='utf-8')
    print(f'\n주입 {len(runs)}건 -> {OUT / "runs.json"} (NOT_APPLICABLE 제외 분포)')
    total = defaultdict(int)
    for k, v in d.items():
        print(f"  {k}: " + ', '.join(f'{o}={n}' for o, n in sorted(v.items())))
        for o, n in v.items():
            total[(k.split('/')[0], o)] += n
    for (fam, o), n in sorted(total.items()):
        print(f"  [{fam}] {o}: {n}")


if __name__ == '__main__':
    main()
