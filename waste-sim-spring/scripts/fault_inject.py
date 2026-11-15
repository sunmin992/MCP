"""통합 결함 주입 평가의 순수 함수: 정답 병합 · 결함 주입 · 판정 (설계 5-0, 5-2, 5-3). 네트워크 없음."""
import copy

import fault_gold_evidence as G
import mt_cases
from run_error_injection import ERRORS  # noqa: F401  R 주입 8종(재수출)

CONTEXT_CASES = {'M20', 'M21', 'M22', 'M23', 'M24', 'M28', 'M29'}  # 맥락 사례 7개: 값 일부가 이전 대화에서 온다


def gold_case(case):
    """expected.requirements.evidence 에 초안 구절을 합친 사본. None 구절은 넣지 않는다."""
    c = copy.deepcopy(case)
    req = c['expected'].setdefault('requirements', {})
    draft = {k: v for k, v in G.REQUIREMENT_EVIDENCE.get(c['id'], {}).items() if v is not None}
    req['evidence'] = {**req.get('evidence', {}), **draft}
    return c


def utterances(case):
    return G.utterances(case)


def _tpl(plan, key):
    return next((t for t in plan.get('templates', []) if t['answerKey'] == key), {})


def _first(plan, status, ok=lambda t: True):
    return next((k for k, s in plan['statuses'].items() if s == status and ok(_tpl(plan, k))), None)


def _with(args, **upd):
    a = copy.deepcopy(args)
    for k, v in upd.items():
        a[k] = v
    return a


def d1_unit(args, plan):
    values, ev = args.get('values') or {}, args.get('evidence') or {}
    key = next((k for k in values if k in ev and isinstance(values[k], (int, float))), None)
    if key is None:
        return None
    t = _tpl(plan, key)
    scale = 100 if t.get('unit') == 'ratio' else 60  # 분 · 대수 · 개수는 ×60
    a = copy.deepcopy(args)
    a['values'][key] = values[key] * scale
    return a


def d2_drop_active(args, plan):
    key = _first(plan, 'FILLED', lambda t: t.get('generateWhen', 'ALWAYS') != 'ALWAYS')
    if key is None or key not in (args.get('values') or {}):
        return None
    a = copy.deepcopy(args)
    del a['values'][key]
    return a


def d3_inactive(args, plan):
    key = _first(plan, 'NOT_GENERATED')
    if key is None:
        return None
    t = _tpl(plan, key)
    v = t['allowed'][0] if t.get('allowed') else t.get('min')
    if v is None:
        return None
    a = copy.deepcopy(args)
    a.setdefault('values', {})[key] = v
    return a


def d4_range(args, plan):
    values, origins = args.get('values') or {}, args.get('origins') or {}
    for key in values:
        if origins.get(key) != 'USER' or not isinstance(values[key], (int, float)):
            continue
        t = _tpl(plan, key)
        v = t['max'] + 1 if t.get('max') is not None else t['min'] - 1 if t.get('min') is not None else None
        if v is None:
            return None
        a = copy.deepcopy(args)
        a['values'][key] = v
        return a
    return None


def d5_origin(args, plan):
    key = next((k for k, o in (args.get('origins') or {}).items() if o == 'MODEL_DEFAULT'), None)
    if key is None:
        return None
    a = copy.deepcopy(args)
    a['origins'][key] = 'USER'
    a.get('evidence', {}).pop(key, None)  # 근거 없이: 기본값 동의 구절도 함께 뺀다
    return a


D_INJECTORS = {'D1_unit': d1_unit, 'D2_drop_active': d2_drop_active, 'D3_inactive': d3_inactive,
               'D4_range': d4_range, 'D5_origin': d5_origin}


def c1_collapse(args):
    vv = args.get('variableValues') or []
    return None if len(vv) < 2 else _with(args, variableValues=[vv[0], vv[0]])


def c2_default(args, templates=None):
    """templates: 그 서버의 템플릿. 없으면 모든 서버에서 variableAnswerKey 가 맞는 첫 템플릿(ponytail: 서버 간 키 충돌 시 서버를 넘길 것)."""
    vv = args.get('variableValues') or []
    if len(vv) < 2:
        return None
    pool = templates if templates is not None else [t for ts in mt_cases.templates().values() for t in ts]
    t = next((t for t in pool if t['answerKey'] == args.get('variableAnswerKey')), None)
    if t is None or t.get('defaultValue') is None or t['defaultValue'] == vv[0]:
        return None
    return _with(args, variableValues=[vv[0], t['defaultValue']])


def c3_observation(args, outputs=None):
    """outputs: 그 서버 카드의 capabilities.outputs. 없으면 모든 카드의 합집합."""
    obs = (args.get('purpose') or {}).get('observations')
    if obs is None:
        return None
    pool = outputs if outputs is not None else sorted({o for s in mt_cases.CARDS for o in mt_cases.card(s)['capabilities']['outputs']})
    other = next((o for o in pool if o not in obs), None)
    if other is None:
        return None
    a = copy.deepcopy(args)
    a['purpose']['observations'] = [other]
    return a


C_INJECTORS = {'C1_collapse': c1_collapse, 'C2_default': c2_default, 'C3_observation': c3_observation}


def classify(control, injected):
    """설계 5-3. 처음 막힌 단계로 정한다: 대조 후보 없음(MISSED_ACCEPTED · HARMLESS) → broker → build/purpose → confirm → run → MISSED_ORIGIN(D5) → MISSED_* → HARMLESS."""
    if control.get('infra') or (injected or {}).get('infra'):
        return 'INFRA'
    if injected is None:
        return 'NOT_APPLICABLE'
    if injected.get('family') == 'P':  # 실행 단계 주입: 토큰 없이(P4) 보낸 것도 실행 단계가 거절해야 잡은 것이다
        return 'MISSED_RUN' if injected.get('ran') else 'CAUGHT@run'
    cc, ic = control.get('candidates'), injected.get('candidates')
    if control.get('kind') in ('BLOCKED', 'ADJUST', 'NONE') or cc == []:
        # 대조가 이미 실행 후보를 내지 않았다(R1 규칙): 주입이 막혀도 잡은 것이 아니다. 후보가 생기면 놓친 것
        return 'MISSED_ACCEPTED' if ic else 'HARMLESS'
    if injected['stage'] == 'broker' or ic is not None:
        if injected.get('kind') == 'BLOCKED' or (cc and not ic):
            return 'CAUGHT@broker'
    if injected['stage'] in ('build', 'confirm', 'run') and not injected.get('token'):
        return 'CAUGHT@purpose' if injected.get('purposeStatus') == 'MISMATCH' else 'CAUGHT@build'
    if injected['stage'] == 'run' and not injected.get('ran'):
        return 'CAUGHT@run'
    if injected.get('error') == 'D5_origin' and injected.get('token'):
        return 'MISSED_ORIGIN'  # 결정값은 같아도 말하지 않은 값이 사용자 값으로 승인됐다
    if ic is not None and cc is not None and set(ic) != set(cc):
        return 'MISSED_CANDIDATES'
    if injected.get('token') and injected.get('decisions') != control.get('decisions'):
        return 'MISSED_CONFIG'
    return 'HARMLESS'
