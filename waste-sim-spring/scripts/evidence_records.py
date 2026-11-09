"""교수님 지적 대응 증거 기록: 실제 입력 → 판정 → 최종 설정(→ 짧은 실행 결과).

묶음 1 지역 비교(create_neighborhood_scenario), 묶음 2 SES 대안 전후 비교(plan_subtasks · build_scenario · 실행),
묶음 3 브로커 복수 후보 판정(find_simulators). 서버(8089~8093)는 이미 떠 있어야 한다.
승인 · 실행은 이 컴퓨터의 8090 에서만, days 2 · seeds 2 로 짧게 한다.
출력: docs/reports/evidence-2026-11-09/records.json
"""
import copy
import json
import re
import sys
from pathlib import Path

from demo_requirement_flow import tool
import mt_tools

OUT = Path(__file__).resolve().parents[1] / 'docs/reports/evidence-2026-11-09'
SIM = 8090
DEFAULTS = '나머지는 기본값으로 해줘'
GUARD = re.compile(r'(\w+): 사용자에게 묻거나')
METRICS = ('meanComplaints', 'stdComplaints', 'truckUtilizationPercent', 'uncollectedDemandKg', 'peakFillRatio',
           'residualWasteKg', 'avgRouteDurationMinutes', 'allTotals', 'complaintsByOccupation')
CALLS = []  # 호출 원문 기록


def call(port, name, args, **kw):
    r = tool(port, name, args, **kw)
    CALLS.append(dict(port=port, tool=name, arguments=copy.deepcopy(args), state=r.get('state'),
                      verdict=r.get('verdict'), toolError=_error(r)))
    return r


def _error(r):
    return r['response']['result']['content'][0]['text'] if r.get('toolError') else None


def guard_keys(text):
    """근거 검사(GUARD) 오류 문장에서 사용자에게 아직 묻지 않은 답변키를 뽑는다."""
    return GUARD.findall(text or '')


def diff(a, b):
    """두 dict 에서 값이 다른 키만 {키: [a값, b값]}."""
    return {k: [a.get(k), b.get(k)] for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)}


def metrics(run_reply):
    runs = run_reply.get('runs') or []
    return [{k: r.get(k) for k in METRICS} for r in runs] if runs else dict(error=_error(run_reply) or run_reply)


def confirm_and_run(scenario_id):
    c = mt_tools.confirm(SIM, scenario_id)
    if not c.get('confirmToken'):
        return dict(confirm=c)
    CALLS.append(dict(port=SIM, tool='POST /api/scenarios/{id}/confirm', arguments=dict(scenarioId=scenario_id),
                      state=c.get('state')))
    r = call(SIM, 'run_scenario_by_token', dict(scenarioId=scenario_id, confirmToken=c['confirmToken']),
             timeout=600)
    return dict(confirm={k: c.get(k) for k in ('state', 'runCount')}, state=r.get('state'), metrics=metrics(r))


# ── 묶음 1 ─────────────────────────────────────────────────────────────
def neighborhood(region, extra_text='', values=None, evidence=None, run=False):
    """사용자는 묻는 결정마다 '나머지는 기본값으로' 답한다(run_error_injection 과 같은 동의 방식)."""
    place = region or '아무 동네'
    utter = f'{place}에서 이틀 동안 {extra_text}쓰레기 수거 시각별 평균 민원 수를 보고 싶어. 반복은 2번'
    req = {'simulationDuration': {'value': 2, 'unit': 'day'}, 'requiredOutputs': ['평균 민원 수'],
           'evidence': {'simulationDuration': '이틀 동안', 'requiredOutputs': '평균 민원 수'}}
    if region:
        req['regionId'] = region
        req['evidence']['regionId'] = region
    args = dict(request=utter, requirements=req, userUtterances=[utter, DEFAULTS],
                values=dict(seeds=2, **(values or {})))
    if region:
        args['regionName'] = region
    consent = dict(seeds='반복은 2번', **(evidence or {}))
    asked = []
    for _ in range(6):
        args['evidence'] = dict(consent)
        r = call(SIM, 'create_neighborhood_scenario', args, timeout=180)
        if r.get('toolError'):
            keys = guard_keys(_error(r))
            asked.append(dict(kind='GUARD', keys=keys, message=_error(r)))
        elif r.get('state') == 'NEEDS_CHOICE':
            keys = [c['answerKey'] for c in r['choices']]
            asked.append(dict(kind='NEEDS_CHOICE', choices=[
                dict(answerKey=c['answerKey'], label=c['label'], defaultValue=c.get('defaultValue'),
                     options=c.get('options'), question=c['question']) for c in r['choices']]))
        else:
            break
        if not keys or all(k in consent for k in keys):
            break
        consent.update({k: DEFAULTS for k in keys})
    reg = r.get('region') or {}
    out = dict(request=utter, values=args['values'], userEvidence=evidence or {}, asked=asked,
               state=r.get('state'), valid=r.get('valid'), scenarioId=r.get('scenarioId'), blocks=r.get('blocks'),
               missingInputs=r.get('missingInputs'), toolError=_error(r),
               region={k: reg.get(k) for k in ('requestedRegion', 'appliedRegion', 'regionKind', 'regionBasis', 'label',
                                               'synthetic', 'mapBased', 'trafficAvailable', 'trafficReason',
                                               'supportedTravelModes', 'extent', 'osm', 'dataGrade')},
               scenarioMode=r.get('scenarioMode'), dataNotice=r.get('dataNotice'),
               provenance=r.get('provenance'), decisionRoles=r.get('decisionRoles'),
               unapprovedDefaults=r.get('unapprovedDefaults'))
    if out['scenarioId']:
        detail = mt_tools._detail(SIM, out['scenarioId'])
        cfg = (detail.get('runs') or [{}])[0]
        out['engineConfig'] = {k: cfg.get(k) for k in (
            'regionId', 'numBuildings', 'residentsPerBuilding', 'capacity', 'routeTravelMinutes', 'travelTimeMode',
            'zoneAssignmentRule', 'trafficEnabled', 'trafficProfileId', 'dischargeTimeMode', 'days', 'seeds')}
        if run and r.get('valid'):
            out['run'] = confirm_and_run(out['scenarioId'])
    return out


def bundle1():
    return {
        'jangnyang': neighborhood('장량동', run=True),
        'deokmyeong': neighborhood('덕명동', run=True),
        'jangnyang_assumed': neighborhood('장량동', values=dict(regionBasis='ASSUMED_BLOCK'),
                                          evidence=dict(regionBasis='가정 기반 블록으로')),
        'no_region': neighborhood(None),
        'deokmyeong_traffic': neighborhood('덕명동', '교통량을 반영해서 ', dict(trafficMode='APPLY'),
                                           dict(trafficMode='교통량을 반영해서')),
        'jangnyang_traffic': neighborhood('장량동', '교통량을 반영해서 ', dict(trafficMode='APPLY'),
                                          dict(trafficMode='교통량을 반영해서')),
        # 공개 지도 블록의 supportedTravelModes 는 LEGACY_CONSTANT 뿐인데 구역 근사를 요청하면 어떻게 되는가
        'jangnyang_zone_proxy': neighborhood('장량동', '구역 근사로 이동시간을 계산하고 구역은 번갈아 배정해서 ',
                                             dict(travelTimeMode='ZONE_PROXY_HYBRID', zoneAssignmentRule='ROUND_ROBIN'),
                                             dict(travelTimeMode='구역 근사로 이동시간을 계산하고',
                                                  zoneAssignmentRule='구역은 번갈아 배정해서'), run=True),
    }


# ── 묶음 2 ─────────────────────────────────────────────────────────────
BASE = dict(truckType='SMALL_1TON', truckCount=1, days=2, seeds=2, trafficMode='IGNORE',
            travelTimeMode='LEGACY_CONSTANT', occupationMix=['BlueCollar', 'Student', 'Housewife'],
            routeAvailableCapacityKg=150, binCapacityKg=25, complaintThreshold=0.8,
            dischargeTimeMode='PAPER_BASELINE', numBuildings=6, residentsPerBuilding=25)
PAIRS = {
    'travelTimeMode': ({}, dict(travelTimeMode='ZONE_PROXY_HYBRID', zoneAssignmentRule='ROUND_ROBIN')),
    'truckCount': ({}, dict(truckCount=2, dispatchIntervalMinutes=30)),
    'dischargeTimeMode': ({}, dict(dischargeTimeMode='POHANG_ACTUAL')),
}
CONFIG_KEYS = ('numTrucks', 'dispatchIntervalMinutes', 'travelTimeMode', 'zoneAssignmentRule',
               'intraZoneTravelMinutes', 'routeTravelMinutes', 'dischargeTimeMode', 'dischargeWindowStartMinutes',
               'dischargeWindowEndMinutes', 'trafficEnabled', 'numBuildings', 'residentsPerBuilding', 'capacity',
               'routeAvailableCapacityKg', 'truckType', 'collectionTimeMinutes', 'days', 'seeds')


def variant(change, run=True):
    values = dict(BASE, **change)
    plan = call(SIM, 'plan_subtasks', dict(answers=values))
    statuses = {i['answerKey']: i['status'] for i in plan['instances']}
    build = call(SIM, 'build_scenario', dict(
        request='장량동 블록에서 이틀간 수거 설정 비교', regionId='jangnyang', values=values,
        variableAnswerKey='collectionTimeMinutes', variableValues=[720],
        observations=['meanComplaints', 'avgRouteDurationMinutes', 'truckUtilizationPercent']))
    selection = {d['input']['answerKey']: dict(selected=d['selected'], status=d['input']['status'],
                                               value=d['input']['value'], sesPath=d['sesPath'],
                                               nodeKind=d['nodeKind'])
                 for d in build['structureSelection'][0]['decisions']} if build.get('structureSelection') else None
    out = dict(values=values, planStatuses=statuses, mustAskNoDefault=plan.get('mustAskNoDefault'),
               waitingOn=plan.get('waitingOn'), valid=build.get('valid'), state=build.get('state'),
               blocks=build.get('blocks'), scenarioId=build.get('scenarioId'), structureSelection=selection)
    if build.get('scenarioId'):
        cfg = (mt_tools._detail(SIM, build['scenarioId']).get('runs') or [{}])[0]
        out['engineConfig'] = {k: cfg.get(k) for k in CONFIG_KEYS}
        if run and build.get('valid'):
            out['run'] = confirm_and_run(build['scenarioId'])
    return out


def compare(a, b):
    sel = lambda v: {k: (x['selected'], x['status'], x['value']) for k, x in (v['structureSelection'] or {}).items()}
    m = lambda v: ((v.get('run') or {}).get('metrics') or [{}])[0]
    return dict(planStatusDiff=diff(a['planStatuses'], b['planStatuses']),
                structureSelectionDiff=diff(sel(a), sel(b)),
                engineConfigDiff=diff(a.get('engineConfig') or {}, b.get('engineConfig') or {}),
                metricsDiff=diff(m(a), m(b)))


def bundle2():
    out = dict(sesDecisions=[{k: d.get(k) for k in ('at', 'answerKey', 'allowed', 'generateWhen', 'decisionRole',
                                                     'defaultValue')}
                             for d in call(SIM, 'get_ses', {})['decisions']])
    base = variant({})
    out['determinism'] = dict(first=base['run'], second=confirm_and_run(base['scenarioId']))
    out['pairs'] = {}
    for name, (_, change) in PAIRS.items():
        b = variant(change)
        out['pairs'][name] = dict(before=base, after=b, diff=compare(base, b))
    # 구역 근사 + 건물 4동 이하: zoneAssignmentRule 이 생기지 않는다(plan 만)
    small = variant(dict(numBuildings=4, travelTimeMode='ZONE_PROXY_HYBRID'), run=False)
    small_legacy = variant(dict(numBuildings=4), run=False)
    out['zoneProxySmallBlock'] = dict(planStatusDiff=diff(small_legacy['planStatuses'], small['planStatuses']),
                                      valid=small['valid'], blocks=small['blocks'])
    # 구역 근사인데 구역 배정 방식을 답하지 않으면
    out['zoneProxyMissingRule'] = variant(dict(travelTimeMode='ZONE_PROXY_HYBRID'), run=False)
    return out


# ── 묶음 3 ─────────────────────────────────────────────────────────────
BROKER_CASES = [
    ('single_block', '원룸촌 한 블록에서 이틀 동안 수거 시각별 평균 민원 수를 보고 싶어',
     dict(domain='waste-collection', spatialScale='한 블록', requirements={
         'simulationDuration': {'value': 2, 'unit': 'day'}, 'requiredOutputs': ['평균 민원 수']})),
    ('scale_district', '북구 행정동 전체의 구역별 쓰레기 수거를 2주 동안 보고 싶어',
     dict(domain='waste-collection', spatialScale='행정동', requirements={
         'simulationDuration': {'value': 14, 'unit': 'day'}})),
    ('scale_block', '원룸촌 한 블록의 쓰레기 수거를 2주 동안 보고 싶어',
     dict(domain='waste-collection', spatialScale='한 블록', requirements={
         'simulationDuration': {'value': 14, 'unit': 'day'}})),
    ('choose_both', '쓰레기 수거를 2주 동안 돌려 보고 싶어',
     dict(domain='waste-collection', requirements={'simulationDuration': {'value': 14, 'unit': 'day'}})),
    ('duration_split', '쓰레기 수거를 이틀 동안 돌려 보고 싶어',
     dict(domain='waste-collection', requirements={'simulationDuration': {'value': 2, 'unit': 'day'}})),
    ('adjust_carbon', '쓰레기 수거 방식별 탄소 배출량을 보고 싶어',
     dict(domain='waste-collection', requirements={'requiredOutputs': ['탄소 배출량']})),
    ('other_domain', '교차로 교통 신호 주기를 최적화하고 싶어',
     dict(domain='traffic-signal', objective='교통 신호 최적화')),
    ('conditional_region', '덕명동에서 이틀 동안 쓰레기 수거를 보고 싶어',
     dict(domain='waste-collection', requirements={'regionId': '덕명동',
                                                    'simulationDuration': {'value': 2, 'unit': 'day'}})),
    ('time_resolution', '쓰레기 수거 결과를 1시간 간격으로 보고 싶어',
     dict(domain='waste-collection', requirements={'timeResolution': {'value': 1, 'unit': 'hour'}})),
    ('duration_vs_resolution', '쓰레기 수거를 2주 동안 1일 간격으로 보고 싶어',
     dict(domain='waste-collection', requirements={'simulationDuration': {'value': 14, 'unit': 'day'},
                                                    'timeResolution': {'value': 1, 'unit': 'day'}})),
]


def broker_summary(r):
    per = {}
    for m in (r.get('matches') or []) + (r.get('suggestions') or []):
        per.setdefault(m['serverId'], dict(
            fictional=m.get('fictional'),
            conditionChecks=[dict(field=c.get('field'), status=c.get('status'), code=c.get('code'))
                             for c in m.get('conditionChecks') or []],
            mismatches=m.get('mismatches'),
            requestAdjustments=[{k: a.get(k) for k in ('axis', 'classification', 'changesPurpose', 'reason')}
                                for a in m.get('requestAdjustments') or []]))
    return dict(verdict=r.get('verdict'), noneReason=r.get('noneReason'),
                recommended=(r.get('recommended') or {}).get('serverId'),
                candidates=[c.get('serverId') for c in r.get('candidates') or []],
                suggestions=[s['serverId'] for s in r.get('suggestions') or []],
                differences=r.get('differences'), note=r.get('note'), perServer=per)


def bundle3():
    out = dict(registered=call(8089, 'list_candidates', {})['candidates'], cases={})
    for name, text, profile in BROKER_CASES:
        out['cases'][name] = dict(request=text, structured=profile, **broker_summary(call(8089, 'find_simulators',
                                                                                          profile)))
    OTHER = next(c for c in BROKER_CASES if c[0] == "other_domain")
    # NONE: 다른 도메인 요청을 matchId 로 고쳐 다시 조회하다 한도(5번)를 넘기면
    first = call(8089, 'find_simulators', OTHER[2])
    mid, rounds = first['round']['matchId'], []
    for _ in range(6):
        r = call(8089, 'find_simulators', dict(OTHER[2], matchId=mid))
        rounds.append(dict(round=r['round']['round'], verdict=r['verdict'], noneReason=r.get('noneReason')))
    out['none_revision_limit'] = dict(request=OTHER[1], rounds=rounds, note=r.get('note'))
    return out


def main():
    which = sys.argv[1:] or ['1', '2', '3']
    path = OUT / 'records.json'
    records = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    for b in which:
        CALLS.clear()
        records[f'bundle{b}'] = dict(result=globals()[f'bundle{b}'](), calls=list(CALLS))
        print(f'bundle{b} done: {len(CALLS)} calls', flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
