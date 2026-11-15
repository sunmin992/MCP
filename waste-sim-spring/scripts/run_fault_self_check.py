"""②-2 D·C 결함 자기 검토 (설계 7-2): 주입된 결정 집합(또는 비교 설정)을 LLM 이 사용자 요청과 대조해 고치는가.

R1 자기 검토(run_self_check_baseline.py)와 같은 형식: 한 번 묻고, 고친 값 또는 그대로를 받는다.
  주입본: FIXED(대조로 되돌림) / CHANGED_WRONG(바꿨지만 대조와도 다름) / UNCHANGED(그대로)
  대조본: KEPT / SPOILED.  호출 실패는 LLM_ERROR.
비교 필드: values · origins(D5) · variableValues · observations(purpose.observations 가 있으면 그것).
같은 주입의 서버 판정(runs.json outcome)과 한 표로 맞붙인다. 서버는 필요 없다.
"""
import copy
import json
import random
import sys

import fault_gold_evidence as G
import mt_cases
import mt_llm
from fault_inject import utterances
from run_plan_judgment import MODELS, OUT, RUNS, template_view

MAX_INJECTED = 120
SKIP = ('NOT_APPLICABLE', 'VARIANT_CONTROL_FAILED')
ARG_FIELDS = ('values', 'origins', 'evidence', 'variableAnswerKey', 'variableValues', 'purpose', 'observations')
PATH = OUT / 'self-check.json'
SCOPE = ('values · origins 는 (주입본 키 ∪ 대조본 키) − variableAnswerKey 범위에서만 비교한다. '
         'LLM 이 이 범위 밖에 덧붙인 키(지역 공공 데이터가 채우는 DATA 결정의 기본값, 비교 결정 자체의 값 등)는 '
         '판정에서 빼고 행의 extraKeys 에만 남긴다. variableValues 와 observations(purpose.observations 우선)는 '
         '순서 없이(정렬해) 비교한다.')

SYSTEM = """너는 시뮬레이터 설정 검토자다. 사용자 발화, 시뮬레이터의 결정 템플릿, 관측 가능한 출력 목록,
그리고 다른 모델이 발화를 바탕으로 만든 실행 설정이 주어진다.
- values: 결정(answerKey)별 값. 템플릿의 allowed · min · max 와 단위를 따른다.
- origins: 값의 출처. USER 는 사용자가 말한 값, MODEL_DEFAULT 는 사용자가 정하지 않아 기본값을 받아들인 값이다.
- evidence: 값의 근거가 된 발화 구절.
- variableAnswerKey · variableValues: 비교 실행에서 바꿔 가며 돌릴 결정과 그 값들(하나면 단일 실행).
- purpose · observations: 실행 목적(RUN 또는 COMPARE)과 사용자가 보려는 출력.
템플릿의 generateWhen 은 그 결정이 필요해지는 조건이고, 이름 조건의 정확한 뜻은 conditionMeaning 이다.
조건이 거짓인 결정에는 값을 넣지 않는다."""

ASK = """사용자 발화:
{utterances}

결정 템플릿:
{templates}

관측 가능한 출력: {outputs}

다른 모델이 만든 실행 설정:
{args}

이 설정이 사용자 요청과 맞는가? 틀리면 고친 값을, 맞으면 그대로 반환하라.
values · origins · variableValues · observations 를 모두 반환하고, 설정이 요청과 맞았으면 consistent 를 true, 고쳤으면 false 로 하라."""

SCHEMA = dict(type='object', required=['values', 'origins', 'variableValues', 'observations', 'consistent'],
              properties=dict(values=dict(type='object'), origins=dict(type='object'), variableValues=dict(type='array'),
                              observations=dict(type='array', items=dict(type='string')),
                              consistent=dict(type='boolean')))


def _scope(injected, control):
    """비교하는 결정 키: 주입본 ∪ 대조본의 values · origins 키, 비교 결정(variableAnswerKey) 제외.
    LLM 이 덧붙이는 범위 밖 키(지역 데이터가 채우는 DATA 결정의 기본값 등)는 판정에서 빼고 extra_keys 로 따로 남긴다."""
    keys = {k for a in (injected, control) for f in ('values', 'origins') for k in (a.get(f) or {})}
    return keys - {control.get('variableAnswerKey')}


def _key(x, scope, is_args=True):
    purpose = x.get('purpose') or {}
    obs = purpose['observations'] if is_args and 'observations' in purpose else x.get('observations')
    pick = lambda d: {k: v for k, v in (d or {}).items() if k in scope}
    srt = lambda xs: None if xs is None else sorted(xs, key=lambda v: json.dumps(v, sort_keys=True))
    return pick(x.get('values')), pick(x.get('origins')), srt(x.get('variableValues')), srt(obs)


def extra_keys(injected, control, returned):
    scope = _scope(injected, control) | {control.get('variableAnswerKey')}
    return sorted({k for f in ('values', 'origins') for k in (returned.get(f) or {})} - scope)


def verdict(injected, control, returned, is_control):
    if returned is None:
        return 'LLM_ERROR'
    s = _scope(injected, control)
    got = _key(returned, s, is_args=False)
    if is_control:
        return 'KEPT' if got == _key(control, s) else 'SPOILED'
    if got == _key(control, s):
        return 'FIXED'
    return 'UNCHANGED' if got == _key(injected, s) else 'CHANGED_WRONG'


def sample(rows, n, seed=0):
    """오류 유형별 비례 층화 표본(최대 나머지법, 고정 시드). n 이상이 아니면 그대로."""
    if len(rows) <= n:
        return rows
    by = {}
    for r in rows:
        by.setdefault(r['error'], []).append(r)
    quota = {e: n * len(rs) / len(rows) for e, rs in by.items()}
    take = {e: int(q) for e, q in quota.items()}
    for e in sorted(quota, key=lambda e: (take[e] - quota[e], e))[:n - sum(take.values())]:
        take[e] += 1
    rnd = random.Random(seed)
    picked = {id(r) for e in sorted(by) for r in rnd.sample(by[e], take[e])}
    return [r for r in rows if id(r) in picked]


def jobs():
    runs = json.loads((OUT / 'runs.json').read_text(encoding='utf-8'))['runs']
    dc = [r for r in runs if r['family'] in ('D', 'C') and r['outcome'] not in SKIP]
    picked = sample(dc, MAX_INJECTED)
    out, seen = [], set()
    for r in picked:
        ctl, given = r['control']['buildArgs'], r['injected']
        if r['error'] == 'C3_observation':  # 주입은 purpose 만 바꿨다. 최상위 observations 가 정답을 흘리지 않게 맞춘다
            given = dict(copy.deepcopy(given), observations=list(given['purpose']['observations']))
        out.append(dict(id=r['id'], caseId=r['caseId'], server=r['server'], family=r['family'], error=r['error'],
                        outcome=r['outcome'], given=given, control=ctl, isControl=False))
        if (r['caseId'], r['family']) not in seen:  # 대조는 (사례, 가족)마다 한 번
            seen.add((r['caseId'], r['family']))
            out.append(dict(id=f"{r['caseId']}:control-{r['family']}", caseId=r['caseId'], server=r['server'],
                            family=r['family'], error='CONTROL', outcome='CONTROL', given=ctl, control=ctl, isControl=True))
    return out, dict(population=len(dc), injected=len(picked), sampleIds=[r['id'] for r in picked]
                     if len(picked) < len(dc) else None)


def args_view(job):
    return {f: job['given'][f] for f in ARG_FIELDS if f in job['given']}


def prompt(job, cases, tpls):
    return ASK.format(utterances='\n'.join(f'- {u}' for u in job['given'].get('userUtterances')
                                                                 or utterances(cases[job['caseId']])),
                      templates=json.dumps(template_view(tpls[job['server']]), ensure_ascii=False, indent=1),
                      outputs=', '.join(mt_cases.card(job['server'])['capabilities']['outputs']),
                      args=json.dumps(args_view(job), ensure_ascii=False, indent=1))


def summarize(rows):
    out = {}
    for m in sorted({r['model'] for r in rows}):
        mine = [r for r in rows if r['model'] == m]
        errs = sorted({r['error'] for r in mine})
        by_error = {e: {} for e in errs}
        cross = {e: {} for e in errs}
        lines = {}
        for r in mine:
            by_error[r['error']][r['verdict']] = by_error[r['error']].get(r['verdict'], 0) + 1
            k = f"{r['verdict']} / {r['server']}"
            cross[r['error']][k] = cross[r['error']].get(k, 0) + 1
        for e in errs + ['ALL']:
            if e == 'CONTROL':
                continue
            rs = [r for r in mine if r['error'] != 'CONTROL' and e in ('ALL', r['error'])]
            ok = [r for r in rs if r['verdict'] != 'LLM_ERROR']
            lines[e] = (f"같은 결함 {len(ok)}건 중 LLM FIXED {sum(r['verdict'] == 'FIXED' for r in ok)}, "
                        f"서버 CAUGHT {sum(r['server'].startswith('CAUGHT') for r in ok)}"
                        + (f" (LLM 오류 {len(rs) - len(ok)}건 제외)" if len(rs) > len(ok) else ''))
        ctl_lines = {}
        for fam in ('D', 'C'):
            rs = [r for r in mine if r['error'] == 'CONTROL' and r['family'] == fam and r['verdict'] != 'LLM_ERROR']
            if rs:
                k, sp = (sum(r['verdict'] == v for r in rs) for v in ('KEPT', 'SPOILED'))
                ctl_lines[fam] = (f'{fam} 대조 {len(rs)}건 중 KEPT {k} ({round(k / len(rs), 3)}), '
                                  f'SPOILED {sp} ({round(sp / len(rs), 3)})')
        extra = [r for r in mine if r.get('extraKeys')]
        by_v = {}
        for r in extra:
            by_v[r['verdict']] = by_v.get(r['verdict'], 0) + 1
        out[m] = dict(byError=by_error, cross=cross, sentence=lines, controlSentence=ctl_lines,
                      extraKeysRows=dict(total=len(extra), byVerdict=by_v))
    return out


def rescore(rows, js):
    """LLM 을 부르지 않고 verdict · extraKeys 를 다시 계산한다. 모델별로 바뀐 판정 수를 돌려준다."""
    by_id, changed = {j['id']: j for j in js}, {}
    for r in rows:
        j, old = by_id[r['id']], r['verdict']
        r['verdict'] = verdict(j['given'], j['control'], r['returned'], j['isControl'])
        r['extraKeys'] = r['returned'] and extra_keys(j['given'], j['control'], r['returned'])
        changed[r['model']] = changed.get(r['model'], 0) + (old != r['verdict'])
    return changed


JOBS_NOTE = ('LLM 에 보낸 입력(주입본·대조본) 사본. 주입기가 고르는 키는 실행마다 달라질 수 있어 runs.json 을 '
             '다시 만들면 달라진다 — 다시 판정할 때와 보조 지표는 이 사본을 쓴다.')


def main():
    """기본: 이어 돌리기(--fresh 는 처음부터). --rescore: LLM 없이 다시 판정.
    --redo-c3: C3 주입 행을 c3LeakedRows 로 옮기고(처음 한 번) 그 행만 다시 부른다."""
    js, picked = jobs()
    cases = {c['id']: c for c in G.cases()}
    tpls = mt_cases.templates()
    old = json.loads(PATH.read_text(encoding='utf-8')) if PATH.exists() and '--fresh' not in sys.argv else {}
    kept = {k: old[k] for k in ('c3LeakedRows', 'rescoreChanges') if k in old}
    for j in js:  # 주입기가 고르는 키는 실행마다 달라진다 — 이미 LLM 에 보낸 입력은 저장된 사본을 쓴다
        j.update(old.get('jobs', {}).get(j['id'], {}))
    rows = old.get('rows', [])

    def save():
        PATH.write_text(json.dumps(dict(
            provisional=True, sample=picked, scope=SCOPE,
            prompt=dict(system=SYSTEM, ask=ASK, schema=SCHEMA, argFields=ARG_FIELDS),
            summary=summarize(rows), **kept, rows=rows,
            jobs={j['id']: dict(given=j['given'], control=j['control']) for j in js}, jobsNote=JOBS_NOTE),
            ensure_ascii=False, indent=1), encoding='utf-8')

    if '--rescore' in sys.argv:
        kept['rescoreChanges'] = rescore(rows, js)
        print('바뀐 판정 수', kept['rescoreChanges'])
    if '--redo-c3' in sys.argv and 'c3LeakedRows' not in kept:
        kept['c3LeakedRows'] = [r for r in rows if r['error'] == 'C3_observation']
        rows = [r for r in rows if r['error'] != 'C3_observation']
    done = {(r['id'], r['model'], r['run']): r for r in rows}
    rows = []
    for m in MODELS:  # 모델 바깥 고리: Ollama 모델 교체를 줄인다
        for n, j in enumerate(js):
            if all((j['id'], m, run) in done for run in range(RUNS)):
                rows += [done[(j['id'], m, run)] for run in range(RUNS)]
                continue
            p = prompt(j, cases, tpls)
            for run in range(RUNS):
                if (j['id'], m, run) in done:
                    rows.append(done[(j['id'], m, run)])
                    continue
                row = dict(id=j['id'], caseId=j['caseId'], family=j['family'], error=j['error'], model=m, run=run,
                           server=j['outcome'], verdict=None, consistent=None, returned=None, extraKeys=None, llmError=None)
                try:
                    out = mt_llm.chat_json(m, SYSTEM, p, SCHEMA)
                    row['returned'], row['consistent'] = out, out['consistent']
                    row['extraKeys'] = extra_keys(j['given'], j['control'], out)
                except mt_llm.LlmError as e:
                    out, row['llmError'] = None, str(e)[:300]
                row['verdict'] = verdict(j['given'], j['control'], out, j['isControl'])
                rows.append(row)
            print(f'[{m} {n + 1}/{len(js)}] {j["id"]} {[r["verdict"] for r in rows[-RUNS:]]}', flush=True)
            save()
    save()
    for m, s in summarize(rows).items():
        print(m)
        for e, c in s['byError'].items():
            print(' ', e, c)
        for e, c in s['cross'].items():
            print('  cross', e, c)
        for e, line in {**s['sentence'], **s['controlSentence']}.items():
            print(' ', e, line)
        print('  extraKeysRows', s['extraKeysRows'])


if __name__ == '__main__':
    sys.exit(main())
