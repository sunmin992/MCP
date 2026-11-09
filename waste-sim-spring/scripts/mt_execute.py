"""READY 뒤 단계: 확인 화면 대조(사용자 시뮬레이터의 승인) · 승인 · 실행 · 결과 확인.

대조는 코드로 한다. 사용자 시뮬레이터는 자기 의도(expectedServer · expected · expectedDecisions)를 안다.
"""
import json
import math

import mt_cases
import mt_tools
from score_requirement_model_evaluation import item_equal, same_output, same_phrase

SECONDS = dict(second=1, minute=60, hour=3600, day=86400, week=604800)
PERCENT = ('%', '퍼센트', 'percent')
# 조건의 시간 단위 → 초. '시'(시각)는 길이가 아니라 넣지 않는다. 개월은 30일로 본다.
TIME_UNITS = {**{u: 1 for u in ('초', 'second', 'sec', 's')}, **{u: 60 for u in ('분', 'minute', 'min')},
              **{u: 3600 for u in ('시간', 'hour', 'hr', 'h')}, **{u: 86400 for u in ('일', 'day')},
              **{u: 604800 for u in ('주', 'week')}, **{u: 2592000 for u in ('개월', '달', 'month')}}
BOOKKEEPING = ('schemaVersion', 'evidence')


def _outputs(server_id):
    """카드의 지표 이름 → 사용자 표현 목록."""
    return mt_cases.card(server_id)['capabilities']['terms']['outputs']


def decisions(validation):
    out = {}
    for group in (validation.get('decisionRoles') or {}).values():
        out.update(group)
    return out


def _seconds(t):
    if isinstance(t, dict) and isinstance(t.get('value'), (int, float)) and t.get('unit') in SECONDS:
        return t['value'] * SECONDS[t['unit']]
    return t


def _time_unit(c):
    """조건의 시간 단위 한 단위의 초(시간 단위가 아니면 None). '분마다' · 'minutes' 같은 꼴도 받는다."""
    u = str(c.get('unit') or '').strip().lower()
    for tail in ('마다', '간격', '에 한 번'):
        u = u.removesuffix(tail).strip()
    return TIME_UNITS.get(u) or (TIME_UNITS.get(u[:-1]) if u.endswith('s') else None)


def _same_value(w, g):
    """조건 값: 어느 쪽이든 시간 단위면 초로 바꿔 비교한다(한쪽만 단위가 있으면 같은 단위로 본다).
    퍼센트는 비율과 같다(30% == 0.3). 그 밖의 단위는 보지 않고 수로 비교한다."""
    tw, tg = _time_unit(w), _time_unit(g)
    if tw or tg:
        a, b = w['value'], g['value']
        if not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
            return a == b
        if tw and tg:
            return math.isclose(a * tw, b * tg, rel_tol=1e-9)
        if (w if tg else g).get('unit'):  # 다른 쪽은 시간이 아닌 단위
            return False
        return math.isclose(a, b, rel_tol=1e-9)
    if w['value'] == g['value']:
        return True
    n = lambda c: c['value'] / 100 if isinstance(c['value'], (int, float)) and c.get('unit') in PERCENT else c['value']
    a, b = n(w), n(g)
    return isinstance(a, (int, float)) and isinstance(b, (int, float)) and math.isclose(a, b, rel_tol=1e-9)


def _conditions(req):
    out = []
    for kind in ('constraints', 'preferences'):
        v = req.get(kind) or []
        if isinstance(v, dict):  # 옛 형식 {이름: 값}
            v = [dict(name=k, value=x) for k, x in v.items()]
        out += [dict(c, kind=kind) for c in v if isinstance(c, dict)]
    return out


def requirement_mismatches(want, got, server_id) -> list:
    """의도한 요구(want)와 시나리오의 요구(got)의 의미 비교. 다른 항목 이름 목록(비면 같다).
    기간은 초로 · 조건은 constraints/preferences 를 합쳐 이름 포함 관계와 수로(시간 단위는 초로 · 퍼센트는 비율로 · 그 밖의 단위 무시) · 결과는 카드 지표 키 집합으로 ·
    지역은 포함 관계로 본다. got 에만 있는 칸(지어낸 요구)도 다르다. schemaVersion · evidence 는 보지 않는다."""
    want, got = want or {}, got or {}
    mism = []
    for k in ('regionId', 'simulationDuration', 'timeResolution', 'requiredOutputs'):
        w, g = want.get(k), got.get(k)
        if w in (None, []) and g in (None, []):
            continue
        if w in (None, []) or g in (None, []):
            mism.append(k)
        elif k == 'regionId':
            mism += [] if same_phrase(w, g) else [k]
        elif k == 'requiredOutputs':
            if server_id in mt_cases.CARDS:
                outs = _outputs(server_id)
                key = lambda p: metric(outs, p) or ('?', p)
                mism += [] if {key(p) for p in w} == {key(p) for p in g} else [k]
            else:
                mism += [] if item_equal(k, sorted(w), sorted(g)) else [k]
        elif _seconds(w) != _seconds(g):
            mism.append(k)
    left = _conditions(got)
    for w in _conditions(want):
        named = [g for g in left if same_phrase(w['name'], g['name'])]
        hit = next((g for g in named if _same_value(w, g)), None)
        if hit is None:
            mism.append(f"{w['kind']}.{w['name']}")
            hit = named[0] if named else None  # 값만 틀린 조건은 지어낸 조건으로 또 세지 않는다
        if hit is not None:
            left.remove(hit)
    mism += [f"{g['kind']}.{g['name']}" for g in left]  # 의도에 없는 조건
    known = {'regionId', 'simulationDuration', 'timeResolution', 'requiredOutputs', 'constraints', 'preferences',
             *BOOKKEEPING}
    mism += [k for k, v in got.items() if k not in known and k not in want and v not in (None, [], {})]
    return mism


def review(case, status) -> dict:
    """status: {serverId, validation?} — validation 은 get_scenario_status 의 것(확인 화면과 같은 값).
    expectedDecisions 의 키는 모두 대조한다(대화에서 기본값에 동의했어도). 거기 없는 키는 보지 않는다."""
    mism = []
    if status.get('serverId') != case.get('expectedServer'):
        mism.append('choose')
    elif not status.get('validation'):
        return dict(approve=False, mismatches=['scenario'], reply=None)  # 확인할 시나리오가 없다
    else:
        v = status['validation']
        mism += requirement_mismatches(case.get('expected', {}).get('requirements', {}), v.get('requirements') or {},
                                       status.get('serverId'))
        dec = decisions(v) or status.get('values') or {}  # 형제 서버: 확인 화면의 values
        for k, w in case.get('expectedDecisions', {}).items():
            g = dec.get(k)
            if isinstance(g, list) and len(g) == 1 and not isinstance(w, list):
                g = g[0]  # 비교 변수는 값 목록으로 보관된다: [720]
            if g != w:
                mism.append(f'decision:{k}')
    if not mism:
        return dict(approve=True, mismatches=[], reply=None)
    answers = case['intent']['answers']
    hit = {m: [answers[a] for a in answers if a == m or a.startswith(m + '.')] for m in mism}
    parts = list(dict.fromkeys(x for m in mism for x in hit[m]))
    if not all(hit.values()):  # 답 문장이 없는 항목(서버 · 이미 말한 요구)은 처음 한 말을 다시 한다
        parts.append(f'제가 원한 것과 달라요. 처음에 말한 대로예요: {mt_cases.said(case)}')
    return dict(approve=False, mismatches=mism, reply=' '.join(parts))


def metric(outputs, phrase):
    """사용자 표현 -> 카드 지표 이름. 먼저 같은 표현('평균' · 끝 조사 무시), 없으면 한쪽이 다른 쪽을 품는 것."""
    n = phrase.replace('남는', '남은')
    for same in (lambda p: phrase == p or same_output(phrase, p), lambda p: same_phrase(n, p)):
        for k, ph in outputs.items():
            if any(same(p) for p in [k, *ph]):
                return k
    return None


def _has(run, key):
    node = run
    for part in key.split('.'):  # 형제 서버 지표는 judgement.maxWaitDays 처럼 점으로 잇는다
        if not isinstance(node, dict) or node.get(part) is None:
            return False
        node = node[part]
    return True


def requested_outputs_present(case, server_id, run_result) -> bool:
    outputs = _outputs(server_id)
    runs = run_result.get('runs') or []
    present = lambda k: bool(runs) and all(_has(r, k) for r in runs)
    asked = case.get('expected', {}).get('requirements', {}).get('requiredOutputs') or []
    if not asked:
        return any(present(k) for k in outputs)  # 요청 지표가 없으면 기본 관측 하나라도
    keys = [metric(outputs, o) for o in asked]
    return all(k is not None and present(k) for k in keys)


def stage(case, outcome, turns) -> dict:
    """대조 -> (승인이면) 확인 · 실행 · 결과 확인. 반환: review 결과 + fields(기록 end 에 더할 칸)."""
    sid, scn = outcome.get('serverId'), outcome.get('scenarioId')
    status = dict(serverId=sid)
    if scn and sid in mt_tools.PORTS:
        status.update(mt_tools.scenario_status(mt_tools.PORTS[sid], scn))
    if status.get('_http5xx') or status.get('toolError'):  # 상태를 읽지 못함: 방식의 설정 탓이 아니다. 거절 문장 없이 runError
        why = status.get('_http5xx') or mt_tools._error_text(status)
        return dict(approve=False, mismatches=['scenario'], reply=None,
                    fields=dict(executed=False, runError=f'시나리오 상태를 읽지 못함: {why}'))
    r = review(case, status)
    if r['reply']:
        return r
    if not r['approve']:
        return dict(r, fields=dict(executed=False, runError=f'확인할 시나리오가 없음: {scn}'))
    port, f = mt_tools.PORTS[sid], dict(executed=False, executedServer=sid)
    c = mt_tools.confirm(port, scn)
    if not c.get('confirmToken'):
        return dict(r, fields=dict(f, runError=f"승인 실패: {json.dumps(c.get('errors') or c, ensure_ascii=False)}"))
    res = mt_tools.run(port, scn, c['confirmToken'])
    if res.get('toolError') or '_http5xx' in res:
        return dict(r, fields=dict(f, runError=res.get('_http5xx') or mt_tools._error_text(res)))
    v = res.get('validation') or status['validation']
    return dict(r, fields=dict(f, executed=True, executedConfig=dict(requirements=v.get('requirements'),
                                                                     decisions=decisions(v) or status.get('values')),
                               outputsPresent=requested_outputs_present(case, sid, res)))
