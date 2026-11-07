"""READY 뒤 단계: 확인 화면 대조(사용자 시뮬레이터의 승인) · 승인 · 실행 · 결과 확인.

대조는 코드로 한다. 사용자 시뮬레이터는 자기 의도(expectedServer · expected · expectedDecisions)를 안다.
"""
import json

import mt_cases
import mt_tools
from score_requirement_model_evaluation import item_equal, items, same_output, same_phrase


def _outputs(server_id):
    """카드의 지표 이름 → 사용자 표현 목록."""
    return mt_cases.card(server_id)['capabilities']['terms']['outputs']


def decisions(validation):
    out = {}
    for group in (validation.get('decisionRoles') or {}).values():
        out.update(group)
    return out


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
        want = items(dict(requirements=case.get('expected', {}).get('requirements', {})))
        got = items(dict(requirements=v.get('requirements') or {}))
        mism += [k for k, w in want.items() if k not in got or not item_equal(k, w, got[k])]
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
    r = review(case, status)
    if r['reply']:
        return r
    if not r['approve']:
        why = status.get('_http5xx') or (status.get('response') if status.get('toolError') else None)
        return dict(r, fields=dict(executed=False, runError=f'확인할 시나리오가 없음: {why or scn}'))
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
