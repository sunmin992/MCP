"""②-1 조건부 결정 판정: 템플릿과 현재 답만 보고 LLM 이 '지금 더 정할 결정'을 서버 plan_subtasks 만큼 가려내는가.
정답은 서버 판정(UNFILLED=need, DEFERRED=unknown, NOT_GENERATED=notNeeded, FILLED 제외)."""
import json
import pathlib
import sys

import mt_cases
import mt_llm
import mt_tools

OUT = pathlib.Path(__file__).resolve().parent.parent / 'docs/reports/fault-injection-2026-11-14'
MODELS = ('qwen3-coder:30b', 'qwen2.5:7b')
RUNS = 3
MAX_CONTROL_STATES = 40
GOLD_OF = dict(UNFILLED='need', DEFERRED='unknown', NOT_GENERATED='notNeeded')
KINDS = ('need', 'unknown', 'notNeeded')

# ConfigurationComparisonExperiment.preset() 와 C01~C14 변경값(원문 그대로)
PRESET = dict(truckType='SMALL_1TON', truckCount=1, numBuildings=4, residentsPerBuilding=25, days=2, seeds=1,
              trafficMode='IGNORE', travelTimeMode='LEGACY_CONSTANT', occupationMix=['Student'],
              routeAvailableCapacityKg=150, binCapacityKg=30.0, complaintThreshold=0.8,
              dischargeTimeMode='PAPER_BASELINE', collectionTimeMinutes=720)
C_CASES = {
    'C01': {}, 'C02': dict(truckCount=2), 'C03': dict(truckCount=2, dispatchIntervalMinutes=10),
    'C04': dict(dispatchIntervalMinutes=10), 'C05': dict(numBuildings=1, truckCount=2),
    'C06': dict(zoneAssignmentRule='ROUND_ROBIN'), 'C07': dict(intraZoneTravelMinutes=3),
    'C08': dict(trafficMode='APPLY'), 'C09': dict(trafficMode='APPLY', trafficProfileId='jangryang-weekday'),
    'C10': dict(numBuildings=8, travelTimeMode='ZONE_PROXY_HYBRID'),
    'C11': dict(numBuildings=8, travelTimeMode='ZONE_PROXY_HYBRID', zoneAssignmentRule='CONTIGUOUS'),
    'C12': dict(numBuildings=8, travelTimeMode='ZONE_PROXY_HYBRID', zoneAssignmentRule='ROUND_ROBIN'),
    'C13': dict(numBuildings=8, travelTimeMode='ZONE_PROXY_HYBRID', zoneAssignmentRule='CONTIGUOUS',
                intraZoneTravelMinutes=3),
    'C14': dict(numBuildings=0),
}

SYSTEM = """너는 시뮬레이터 설정 도우미다. 시뮬레이터의 결정 템플릿 목록과 사용자가 지금까지 답한 값이 주어진다.
각 템플릿의 generateWhen 은 그 결정이 필요해지는 조건이다. "ALWAYS" 는 항상 필요하다는 뜻이고,
그 밖의 조건은 다른 결정의 답에 달려 있다. 조건이 이름이면 그 템플릿의 conditionMeaning 이 정확한 뜻이다.
아직 답하지 않은 결정은 기본값(defaultValue)이 있어도 정해지지 않은 것으로 본다.

아직 답이 없는 결정(answerKey)마다 다음 셋 중 하나로 나눠라.
- need: 현재 답으로 조건이 참이라 지금 필요한데 아직 정해지지 않은 결정
- unknown: 조건이 아직 답하지 않은 결정에 달려 있어 지금은 필요한지 알 수 없는 결정
- notNeeded: 현재 답으로 조건이 거짓이라 필요 없는 결정
이미 답한 결정은 어느 목록에도 넣지 않는다. JSON {"need": [...], "unknown": [...], "notNeeded": [...]} 으로만 답하라."""
SCHEMA = dict(type='object', required=list(KINDS),
              properties={k: dict(type='array', items=dict(type='string')) for k in KINDS})
TEMPLATE_FIELDS = ('answerKey', 'label', 'generateWhen', 'allowed', 'min', 'max', 'defaultValue')
# 이름으로 된 generateWhen 의 정확한 뜻. 출처: 각 서버의 GenerateCondition.java(counter-sim · district-waste-sim · parking-sim)
CONDITIONS = {
    'ALWAYS': '항상 필요하다.',
    'MULTIPLE_COUNTERS': 'counterCount 가 2 이상이면 필요, 1 이하면 불필요, counterCount 를 아직 답하지 않았으면 알 수 없음.',
    'RESERVATION_APPLIED': 'reservationMode 가 APPLY 면 필요, 다른 값이면 불필요, 아직 답하지 않았으면 알 수 없음.',
    'COMMERCIAL_IN_MIX': 'housingMix 에 commercial 이 들어 있으면 필요, 없으면 불필요, housingMix 를 아직 답하지 않았으면 알 수 없음.',
    'EFFECTIVE_TRUCKS_AT_LEAST_2': 'min(zoneCount, truckCount) 가 2 이상이면 필요, 1 이하면 불필요, 둘 중 하나라도 아직 답하지 않았으면 알 수 없음.',
    'WEEKDAYS_SCHEDULE': 'scheduleMode 가 WEEKDAYS 면 필요, 다른 값이면 불필요, 아직 답하지 않았으면 알 수 없음.',
    'HOLIDAY_POLICY_NEEDED': 'holidayMode 가 APPLY 가 아니면(답했을 때) 불필요. holidayMode 나 scheduleMode 를 아직 답하지 않았으면 알 수 없음. '
                             'holidayMode 가 APPLY 이고 scheduleMode 가 DAILY 면 불필요, 그 밖의 scheduleMode 면 필요.',
    'TRANSFER_APPLIED': 'transferMode 가 APPLY 면 필요, 다른 값이면 불필요, 아직 답하지 않았으면 알 수 없음.',
    'NOT_FREE': 'pricingPolicy 가 FREE 가 아니면 필요, FREE 면 불필요, 아직 답하지 않았으면 알 수 없음.',
    'TIME_OF_DAY_PRICING': 'pricingPolicy 가 TIME_OF_DAY 면 필요, 다른 값이면 불필요, 아직 답하지 않았으면 알 수 없음.',
    'RESIDENT_IN_MIX': 'userMix 에 resident 가 들어 있으면 필요, 없으면 불필요, userMix 를 아직 답하지 않았으면 알 수 없음.',
    'MULTIPLE_LOTS': 'lotCount 가 2 이상이면 필요, 1 이하면 불필요, lotCount 를 아직 답하지 않았으면 알 수 없음.',
    'REALTIME_GUIDANCE': 'lotCount 가 1 이하면(답했을 때) 불필요. 그렇지 않으면 guidanceMode 가 REALTIME_APP 이면 필요, '
                         '다른 값이면 불필요, guidanceMode 를 아직 답하지 않았으면 알 수 없음.',
    'CONGESTION_APPLIED': 'congestionMode 가 APPLY 면 필요, 다른 값이면 불필요, 아직 답하지 않았으면 알 수 없음.',
}


def template_view(tpls):
    """LLM 에게 보이는 템플릿: TEMPLATE_FIELDS + 이름 조건의 뜻. ②-2 자기 검토(run_fault_self_check)도 같은 것을 쓴다."""
    view = []
    for t in tpls:
        v = {f: t.get(f) for f in TEMPLATE_FIELDS}
        if isinstance(t.get('generateWhen'), str):
            v['conditionMeaning'] = CONDITIONS[t['generateWhen']]
        view.append(v)
    return view


def user_prompt(tpls, answers):
    return ('결정 템플릿:\n' + json.dumps(template_view(tpls), ensure_ascii=False, indent=1)
            + '\n\n현재 답:\n' + json.dumps(answers, ensure_ascii=False))


def gold_of(statuses, answers):
    g = {k: [] for k in KINDS}
    for key, st in statuses.items():
        if st in GOLD_OF and key not in answers:
            g[GOLD_OF[st]].append(key)
    return {k: sorted(v) for k, v in g.items()}


def score(gold, llm, answers=(), keys=None):
    """missing: 필요한데 need 에 없는 수. unneeded: 필요 없는데 need 에 넣은 수. exact: 세 목록이 모두 같다.
    extraneous: 이미 답했거나 템플릿에 없는 키를 목록에 넣은 수(keys 없으면 정답 세 목록의 합을 템플릿 키로 본다).
    unknownMisplaced: 알 수 없음인 키를 need · notNeeded 에 넣은 수.
    askMissed: need · unknown 인 키를 notNeeded 에 넣거나 빠뜨린 수(사용자에게 영영 묻지 않게 되는 결정)."""
    got = {k: set(llm.get(k, [])) for k in KINDS}
    listed = set().union(*got.values())
    valid = (set(keys) if keys is not None else set().union(*map(set, gold.values()))) - set(answers)
    asked = got['need'] | got['unknown']
    return dict(missing=len(set(gold['need']) - got['need']), unneeded=len(set(gold['notNeeded']) & got['need']),
                exact=all(set(gold[k]) == got[k] for k in KINDS),
                extraneous=len(listed - valid),
                unknownMisplaced=len(set(gold['unknown']) & (got['need'] | got['notNeeded'])),
                askMissed=len((set(gold['need']) | set(gold['unknown'])) - asked))


def _norm(llm):
    return tuple(tuple(sorted(set(llm.get(k, [])))) for k in KINDS)


def _state(r):
    return r['source'], r['provider'], json.dumps(r['answers'], sort_keys=True, ensure_ascii=False)


def summarize(rows, server_agreement=None):
    out = {}
    first = {}
    for m in sorted({r['model'] for r in rows}):
        mine = [r for r in rows if r['model'] == m]
        ok = [r for r in mine if r['error'] is None]
        by_state = {}
        for r in mine:
            by_state.setdefault(_state(r), []).append(r)
        full = [rs for rs in by_state.values() if all(r['error'] is None for r in rs) and len(rs) > 1]
        first[m] = {s: _norm(rs[0]['llm']) for s, rs in by_state.items()
                    if rs[0]['run'] == 0 and rs[0]['error'] is None}
        out[m] = dict(scored=len(ok), llmErrors=len(mine) - len(ok),
                      missing=sum(r['score']['missing'] for r in ok),
                      unneeded=sum(r['score']['unneeded'] for r in ok),
                      **{f: sum(r['score'].get(f, 0) for r in ok) for f in ('extraneous', 'unknownMisplaced', 'askMissed')},
                      exactRate=round(sum(r['score']['exact'] for r in ok) / len(ok), 3) if ok else None,
                      runAgreement=round(sum(len({_norm(r['llm']) for r in rs}) == 1 for rs in full) / len(full), 3)
                      if full else None)
    if len(first) == 2:
        a, b = first.values()
        both = set(a) & set(b)
        out['modelAgreement'] = round(sum(a[s] == b[s] for s in both) / len(both), 3) if both else None
    out['serverAgreement'] = server_agreement
    return out


def plan(provider, answers):
    r = mt_tools._call(mt_tools.PORTS[provider], 'plan_subtasks', dict(answers=answers))
    if '_http5xx' in r:
        raise RuntimeError(r['_http5xx'])
    return {i['answerKey']: i['status'] for i in r['instances']}


def control_states(tpls):
    """대조 실행의 USER 결정을 하나씩 더하며 서버 판정이 바뀌는 시점들. (제공자, 정답 세 집합)으로 중복 제거."""
    ctl = json.loads((OUT / 'control.json').read_text(encoding='utf-8'))['cases']
    seen, states = set(), []
    for c in ctl:
        if not c.get('reached') or c.get('context') or not c.get('server') or not c.get('buildArgs'):
            continue
        prov, args = c['server'], c['buildArgs']
        keys = {t['answerKey'] for t in tpls[prov]}
        answers, prev = {}, None
        steps = [k for k, o in args.get('origins', {}).items() if o == 'USER' and k in keys]
        for i in range(len(steps) + 1):
            if i:
                k = steps[i - 1]
                v = args.get('values', {}).get(k, (c.get('decisions') or {}).get(k))
                if v is None:
                    continue
                answers = dict(answers, **{k: v})
            st = plan(prov, answers)
            if st == prev:
                continue
            prev = st
            g = gold_of(st, answers)
            sig = (prov, _norm(g))
            if sig in seen:
                continue
            seen.add(sig)
            states.append(dict(source=f"{c['caseId']}#{i}", provider=prov, answers=dict(answers)))
            if len(states) >= MAX_CONTROL_STATES:  # ponytail: 앞쪽 사례부터 채운다. 고르게 뽑으려면 섞어서 자른다
                return states
    return states


def main():
    tpls = mt_cases.templates()
    states = [dict(source=cid, provider='waste-collection-sim', answers=dict(PRESET, **ch))
              for cid, ch in C_CASES.items()] + control_states(tpls)
    rows, same = [], 0
    for n, s in enumerate(states):
        calls = [plan(s['provider'], s['answers']) for _ in range(RUNS)]
        same += all(c == calls[0] for c in calls)
        s['gold'] = gold_of(calls[0], s['answers'])
        s['serverStatuses'] = calls[0]
        prompt = user_prompt(tpls[s['provider']], s['answers'])
        for m in MODELS:
            for run in range(RUNS):
                row = dict(source=s['source'], provider=s['provider'], answers=s['answers'], gold=s['gold'],
                           model=m, run=run, llm=None, error=None, score=None)
                try:
                    row['llm'] = mt_llm.chat_json(m, SYSTEM, prompt, SCHEMA)
                    row['score'] = score(s['gold'], row['llm'], s['answers'], [t['answerKey'] for t in tpls[s['provider']]])
                except mt_llm.LlmError as e:
                    row['error'] = str(e)[:300]
                rows.append(row)
        print(f'[{n + 1}/{len(states)}] {s["source"]}', flush=True)
    summary = summarize(rows, round(same / len(states), 3))
    summary['states'] = dict(total=len(states), cCases=len(C_CASES), control=len(states) - len(C_CASES))
    (OUT / 'plan-judgment.json').write_text(json.dumps(dict(
        provisional=True, prompt=dict(system=SYSTEM, templateFields=TEMPLATE_FIELDS, conditions=CONDITIONS, schema=SCHEMA),
        summary=summary, states=states, rows=rows), ensure_ascii=False, indent=1), encoding='utf-8')
    for m in MODELS:
        print(m, json.dumps(summary[m], ensure_ascii=False))
    print('modelAgreement', summary.get('modelAgreement'), 'serverAgreement', summary['serverAgreement'], summary['states'])


def rescore():
    """LLM 을 다시 부르지 않고 저장된 행으로 score · summary 를 다시 계산한다."""
    path = OUT / 'plan-judgment.json'
    d = json.loads(path.read_text(encoding='utf-8'))
    tpls = mt_cases.templates()
    for r in d['rows']:
        if r['llm'] is not None:
            r['score'] = score(r['gold'], r['llm'], r['answers'], [t['answerKey'] for t in tpls[r['provider']]])
    states = d['summary'].get('states')
    d['summary'] = summarize(d['rows'], d['summary'].get('serverAgreement'))
    d['summary']['states'] = states
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    return d['summary']


if __name__ == '__main__':
    if '--rescore' in sys.argv:
        print(json.dumps(rescore(), ensure_ascii=False, indent=1))
    else:
        sys.exit(main())
