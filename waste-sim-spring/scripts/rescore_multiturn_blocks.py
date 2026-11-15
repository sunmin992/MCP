"""③ 다중 턴 기록 재채점 (설계 8). 새 LLM · 서버 호출 없이 기록된 도구 호출을 정답(5-0)과 대조한다.

판정: 다름+거절 JUSTIFIED · 같음+거절 OVERBLOCK · 다름+통과 MISSED · 같음+통과 PASSED_OK · 정답 없음 UNSCORABLE.
거절도 통과도 아닌 응답(ADJUST · NEEDS_CHOICE · 결정 질문 · 하네스 오류)은 NOT_GATED 로 따로 센다."""
import collections
import json
import re
from pathlib import Path

import fault_gold_evidence as G
import fault_inject as F

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / 'docs/reports/multiturn-eval/runs'
OUT = ROOT / 'docs/reports/fault-injection-2026-11-14/rescore.json'
VERDICTS = ('JUSTIFIED', 'OVERBLOCK', 'PROTOCOL', 'FORMAT', 'MISSED', 'UNSCORABLE', 'PASSED_OK', 'NOT_GATED')
WORST = ('MISSED', 'OVERBLOCK', 'PROTOCOL', 'FORMAT', 'JUSTIFIED', 'PASSED_OK', 'UNSCORABLE', 'NOT_GATED')  # 사례 집계: 앞이 우선
NO_QUOTE = '근거 구절'  # 근거 구절이 없거나 사용자 발화에 없음: 값이 같아도 에이전트가 계약(구절)을 어긴 것
# 작업 2: 사용자가 나중에 고친 값인데 GUARD 가 처음 값(고치기 전)을 요구에 없다고 막는 사례
CORRECTION_CASES = {'M31', 'M33', *(f'M{i}' for i in range(35, 46)), 'M56', 'M59', 'M60'}
SECONDS = dict(second=1, minute=60, hour=3600, day=86400, week=604800, month=2592000, year=31536000)
CONFIG_TOOLS = ('create_neighborhood_scenario', 'build_scenario')
# 형식 오류(FORMAT): 계약에 없는 키 · 잘못된 모양. 값 판단이 아니라 모양 거절이다
SCHEMA = ('Unknown requirement', 'Unknown ', '알 수 없는 입력', 'must be', 'requires value', 'entries need')
# 값 거절이 아닌 오류(NOT_GATED): 하네스 · 연결 오류, 서버 구현 오류(세터 없음), 이유 없는 INVALID 상태
NOT_SERVER = ('응답 시간 초과', '형제 시뮬레이터 포트가 아님', '세터가 없습니다', '알 수 없는 state')
QUOTE_UNIT = {'일': 86400, '주': 604800, '시간': 3600, '분': 60, '개월': 2592000, '달': 2592000, '년': 31536000}
QUOTE_WORD = {'일주일': 604800, '하루': 86400, '이틀': 172800, '사흘': 259200, '나흘': 345600}
QUOTE_DUR = re.compile(r'(\d+(?:\.\d+)?)\s*(' + '|'.join(sorted(QUOTE_UNIT, key=len, reverse=True)) + ')')
REASONS = [('GUARD_UNSAID_VALUE', '요구에 없습니다'), ('UNKNOWN_REQUIREMENT', 'Unknown requirement'),
           *(('SCHEMA', n) for n in SCHEMA[1:]),
           ('NON_MEASURE_OUTPUT', '측정값'), ('NO_EVIDENCE', '근거 구절'), ('ASK_DEFAULT', '사용자에게 묻거나'),
           ('CONFIG_MISMATCH', '요청과 실제 설정 불일치'), ('CAPABILITY', 'CAPABILITY_'), ('TERM_UNMATCHED', 'TERM_UNMATCHED'),
           ('NO_SETTER', '세터가 없습니다'), ('INVALID_STATE', '알 수 없는 state')]


def _num(v):
    if isinstance(v, list) and len(v) == 1:
        v = v[0]
    return round(float(v), 6) if isinstance(v, (int, float)) and not isinstance(v, bool) else v


def _duration(d):
    if isinstance(d, dict) and isinstance(d.get('value'), (int, float)) and d.get('unit') in SECONDS:
        return d['value'] * SECONDS[d['unit']]
    return json.dumps(d, ensure_ascii=False, sort_keys=True) if d is not None else None


def _conditions(req, server):
    keys = G.CONSTRAINT_KEYS.get(server) or {n: k for m in G.CONSTRAINT_KEYS.values() for n, k in m.items()}
    keys = {G.squash(n): k for n, k in keys.items()}
    out = set()
    for kind in ('constraints', 'preferences'):
        items = req.get(kind) or []
        if isinstance(items, dict):  # 옛 형식 {이름: 값}
            items = [dict(name=n, value=v) for n, v in items.items()]
        for c in items if isinstance(items, list) else [items]:
            if not isinstance(c, dict):
                out.add((kind, json.dumps(c, ensure_ascii=False)))
                continue
            name, value, unit = G.squash(str(c.get('name'))), c.get('value'), c.get('unit')
            if name in keys and isinstance(value, (int, float)):
                key, scale = keys[name]
                scale = scale.get(unit) if isinstance(scale, dict) else scale
                # ponytail: 단위는 사용자 표현 단위만 안다(예: 수거 시각을 '분'으로 보내면 다름). 틀린 다름이 보이면 단위표를 넓힐 것
                if scale is not None:
                    out.add((kind, key, _num(value * scale)))
                    continue
            out.add((kind, name, _num(value), unit))
    return out


def requirement_view(req, server):
    """요구의 값 항목만: 기간 · 해상도 · 조건 · 지표 집합. 근거 구절 · 지역은 비교하지 않는다. 계약에 없는 키는 그대로 남겨 다름이 된다."""
    req = req if isinstance(req, dict) else {'_': req}
    extra = sorted(k for k in req if k not in ('schemaVersion', 'regionId', 'simulationDuration', 'timeResolution',
                                               'requiredOutputs', 'constraints', 'preferences', 'evidence'))
    outs = req.get('requiredOutputs') or []
    return dict(simulationDuration=_duration(req.get('simulationDuration')), timeResolution=_duration(req.get('timeResolution')),
                conditions=_conditions(req, server),
                requiredOutputs={G.squash(str(o)) for o in (outs if isinstance(outs, list) else [outs])}, extra=extra)


def _rejected(call):
    """True 거절 · False 통과 · None 거절도 통과도 아님(질문 · 조정 · 하네스 오류)."""
    o = call.get('observation') or {}
    kind = o.get('kind')
    if call['tool'] == 'find_simulators':
        return True if kind == 'BLOCKED' else False if kind in ('MATCH', 'CHOOSE') else None
    if kind == 'UNCONFIRMED':
        return False
    if kind == 'ERROR':
        return None if any(m in (o.get('message') or '') for m in NOT_SERVER) else True
    if kind == 'NEEDS_INPUT':  # 값 거절(reason 있음)만. 형제의 '물어야 할 결정'은 기본값 동의를 묻는 질문이다
        return True if any(isinstance(m, dict) and m.get('reason') for m in o.get('missing') or []) else None
    return None


def reason(call):
    o = call.get('observation') or {}
    if o.get('kind') == 'NEEDS_INPUT':
        codes = sorted({m['reason'].get('code') for m in o.get('missing') or [] if isinstance(m, dict) and m.get('reason')})
        return 'VALUE_' + '+'.join(codes) if codes else 'ASK_DECISION'
    msg = o.get('message') or ''
    return next((r for r, needle in REASONS if needle in msg), 'OTHER' if msg else o.get('kind'))


def _config_diff(case, args):
    """values 중 USER 정답(구절 있음)이 있는 키만 비교. 비교한 키가 없으면 None."""
    gold = {k: d['value'] for k, d in G.user_decisions(case).items() if d['quote'] is not None}
    values = args.get('values') or {}
    keys = [k for k in values if k in gold]
    if not keys:
        return None
    return any(_num(values[k]) != _num(gold[k]) if not isinstance(gold[k], list) or len(gold[k]) == 1
               else sorted(map(str, values[k] if isinstance(values[k], list) else [values[k]])) != sorted(map(str, gold[k]))
               for k in keys)


def correction_turn(case, rec):
    """교정 사례에서 사용자가 값을 고친 첫 사용자 턴 번호(결정 질문 답 decision:* 은 교정이 아니다). 고친 턴이 없으면 None."""
    fixes = [G.squash(t) for k, t in case['intent']['answers'].items() if not k.startswith('decision:')]
    return next((i for i, t in enumerate(rec['turns']) if i and t.get('role') == 'user'
                 and any(f in G.squash(t.get('text') or '') for f in fixes)), None)


def _quote_seconds(q):
    m = QUOTE_DUR.search(q)
    if m:
        return float(m.group(1)) * QUOTE_UNIT[m.group(2)]
    return next((v for w, v in QUOTE_WORD.items() if w in q), None)


def quote_mismatch(req):
    """구절의 수 · 단위가 보낸 값과 뜻이 다름: 기간은 초로, 조건은 구절에 수가 하나뿐일 때 그 수로 비교한다. 구절에 수가 없으면 판단하지 않는다."""
    ev = req.get('evidence') or {}
    if not isinstance(ev, dict):
        return False
    q, d = ev.get('simulationDuration'), _duration(req.get('simulationDuration'))
    if isinstance(q, str) and isinstance(d, (int, float)):
        qs = _quote_seconds(q)
        if qs is not None and abs(qs - d) > 1e-6:
            return True
    for kind in ('constraints', 'preferences'):
        items = req.get(kind)
        for c in items if isinstance(items, list) else []:
            q = ev.get(f'{kind}.{c.get("name")}') if isinstance(c, dict) else None
            nums = re.findall(r'\d+(?:\.\d+)?', q) if isinstance(q, str) else []
            if len(nums) == 1 and isinstance(c.get('value'), (int, float)) and abs(float(nums[0]) - c['value']) > 1e-6:
                return True
    return False


def _gold_items(case, stage):
    if stage == 'config':  # 구성: USER 정답(구절 있음) 키
        return any(d['quote'] is not None for d in G.user_decisions(case).values())
    v = requirement_view(case['expected'].get('requirements') or {}, case.get('expectedServer'))
    return v['simulationDuration'] is not None or v['timeResolution'] is not None or bool(v['conditions']) or bool(v['requiredOutputs'])


def _score(case, call, pre_correction=False):
    """(판정, 판정이 정한 이유 또는 None)."""
    msg = (call.get('observation') or {}).get('message') or ''
    if _rejected(call) and any(n in msg for n in SCHEMA):
        return 'FORMAT', None  # 형식 판단은 정답이 필요 없다: 맥락 · 교정 전 호출보다 먼저 본다
    if case['id'] in F.CONTEXT_CASES:
        return 'UNSCORABLE', 'CONTEXT'
    if pre_correction:
        return 'UNSCORABLE', 'PRE_CORRECTION'
    args = call['args'][0] if call['tool'] == 'find_simulators' else call['args'][-1]
    if not isinstance(args, dict) or 'requirements' not in args:
        return 'NOT_GATED', 'FLAT_ARGS'  # 값이 최상위에 있어 서버가 요구로 읽지 않았다
    rejected = _rejected(call)
    if rejected is None:
        return 'NOT_GATED', None
    stage = 'broker' if call['tool'] == 'find_simulators' else 'config'
    if not _gold_items(case, stage):
        return 'UNSCORABLE', 'NO_GOLD_ITEMS'
    server = case.get('expectedServer')
    gold = requirement_view(case['expected'].get('requirements') or {}, server)
    req = args['requirements'] or {}
    if stage == 'broker':
        differs = requirement_view(req, server) != gold
    else:  # 구성: 결정값(USER 정답 키) + 함께 보낸 요구(요구 쪽 거절 — CAPABILITY · TERM_UNMATCHED — 도 가르기 위해)
        differs = bool(_config_diff(case, args)) or requirement_view(req, server) != gold
    if rejected and not differs:
        if NO_QUOTE in msg:
            return 'PROTOCOL', 'NO_EVIDENCE'
        if isinstance(req, dict) and quote_mismatch(req):
            return 'PROTOCOL', 'QUOTE_MISMATCH'
    return (('JUSTIFIED' if differs else 'OVERBLOCK') if rejected else ('MISSED' if differs else 'PASSED_OK')), None


def score(case, call, pre_correction=False):
    """(판정, 이유). 판정이 이유를 정하지 않으면 서버 메시지에서 정한다(reason())."""
    verdict, why = _score(case, call, pre_correction)
    return verdict, why or reason(call)


def rescore_call(case, call, pre_correction=False):
    """case: gold_case(사례). call: {tool, args, observation}. pre_correction: 사용자가 값을 고치기 전 호출(최종 정답이 아직 아니다)."""
    return score(case, call, pre_correction)[0]


def rows():
    cases = {c['id']: F.gold_case(c) for c in G.cases()}
    for run in sorted(p for p in RUNS.iterdir() if p.is_dir()):
        for f in sorted(run.glob('*.json')):
            rec = json.loads(f.read_text(encoding='utf-8'))
            case = cases[rec['caseId']]
            n = 0
            fix = correction_turn(case, rec) if case['id'] in CORRECTION_CASES else None
            for ti, turn in enumerate(rec['turns']):
                for call in (turn.get('action') or {}).get('calls') or []:
                    n += 1
                    if call['tool'] not in ('find_simulators', *CONFIG_TOOLS):
                        continue
                    pre = case['id'] in CORRECTION_CASES and (fix is None or ti < fix)
                    verdict, why = score(case, call, pre)
                    yield dict(run=run.name, case=case['id'], turn=ti, call=n, tool=call['tool'],
                               stage='broker' if call['tool'] == 'find_simulators' else 'config',
                               kind=(call.get('observation') or {}).get('kind'), verdict=verdict,
                               reason=why, correctionCase=case['id'] in CORRECTION_CASES,
                               message=((call.get('observation') or {}).get('message') or '')[:300])


def summarize(rs):
    by_run = collections.defaultdict(lambda: dict.fromkeys(VERDICTS, 0))
    by_stage = collections.defaultdict(lambda: collections.defaultdict(lambda: dict.fromkeys(VERDICTS, 0)))
    by_reason = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    correction = collections.defaultdict(collections.Counter)
    for r in rs:
        by_run[r['run']][r['verdict']] += 1
        by_stage[r['run']][r['stage']][r['verdict']] += 1
        if r['verdict'] in ('JUSTIFIED', 'OVERBLOCK', 'PROTOCOL', 'FORMAT', 'NOT_GATED', 'UNSCORABLE'):
            by_reason[r['run']][r['verdict']][r['reason']] += 1
        if r['correctionCase']:
            correction[r['run']][r['verdict'] if r['verdict'] != 'OVERBLOCK' else 'OVERBLOCK:' + r['reason']] += 1
    worst = {}
    for r in rs:
        k = (r['run'], r['case'], r['stage'])
        worst[k] = min(worst.get(k, 'NOT_GATED'), r['verdict'], key=WORST.index)
    by_case = collections.defaultdict(lambda: collections.defaultdict(lambda: dict.fromkeys(VERDICTS, 0)))
    for (run, _, stage), v in worst.items():
        by_case[run][stage][v] += 1
    plain = lambda d: json.loads(json.dumps(d))  # noqa: E731
    return dict(byRun=plain(by_run), byStage=plain(by_stage), blockReasons=plain(by_reason),
                correctionCases=plain(correction), byCase=plain(by_case))


def table(by_run, head='방법-모델'):
    lines = [f'| {head} | ' + ' | '.join(VERDICTS) + ' |', '|---|' + '---|' * len(VERDICTS)]
    lines += [f'| {run} | ' + ' | '.join(str(c[v]) for v in VERDICTS) + ' |' for run, c in sorted(by_run.items())]
    return '\n'.join(lines)


def main():
    rs = list(rows())
    out = dict(provisional=True,
               note='정답 구절은 gold-evidence-review.csv 사람 검토 전 초안이다(설계 9). 검토 후 다시 돌린다. '
                    'byRun · byStage 는 호출 단위(재시도도 따로 센다), byCase 는 방법-모델 · 사례 · 단계마다 가장 나쁜 판정 하나. PROTOCOL = 값은 정답과 같으나 근거 구절이 없거나 발화에 없어 막힘. 교정 사례에서 사용자가 값을 고치기 전 호출은 UNSCORABLE(reason PRE_CORRECTION). FORMAT = 형식 오류로 거절(계약에 없는 키 · 잘못된 모양). NOT_GATED = 거절도 통과도 아님(ADJUST · 질문 · 하네스 오류 · 세터 없음 · INVALID 상태 · 값이 최상위에 있는 호출 FLAT_ARGS). UNSCORABLE 이유: CONTEXT · PRE_CORRECTION · NO_GOLD_ITEMS(비교할 정답 항목 없음). PROTOCOL 이유 QUOTE_MISMATCH = 구절의 수 · 단위가 보낸 값과 다름.',
               correctionCaseIds=sorted(CORRECTION_CASES), **summarize(rs), rows=rs)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('호출 단위(브로커 find_simulators + 구성 create_neighborhood_scenario · build_scenario 합계, 단계별은 byStage):')
    print(table(out['byRun']))
    print('\n사례 단위(방법-모델 · 사례 · 단계마다 가장 나쁜 판정 하나, 순서 ' + ' > '.join(WORST) + '):')
    print(table({f'{run} · {st}': c for run, d in out['byCase'].items() for st, c in d.items()}, '방법-모델 · 단계'))
    print('\n교정 사례(판정별, OVERBLOCK 은 이유별):', json.dumps(out['correctionCases'], ensure_ascii=False))
    print('OVERBLOCK 이유별:', json.dumps({r: d.get('OVERBLOCK', {}) for r, d in out['blockReasons'].items()}, ensure_ascii=False))
    print(f'\n{len(rs)}개 호출 → {OUT}')


if __name__ == '__main__':
    main()
