"""다중 턴 질문 평가 지표 (설계 6절). 주 지표(끝까지 간 작업 성공 · 적절한 수행 불가 처리)를 먼저 계산하고,
AwN · SAGE · 좋은 질문 지표는 보조로 둔다. 판정기(judge)는 aspects · similar · final_matches_intent 를 가진 객체(기본: mt_judge 모듈).

사용: python mt_metrics.py <runs 폴더> [--out 폴더] [--cases-file 파일] [--allow-draft]
"""
import argparse
import csv
import json
import random
from collections import defaultdict
from pathlib import Path

import mt_cases
import mt_execute

SEED = 20261106
SIBLING_OK = 'jangnyang-waste-sim'  # 장량동. 그 밖의 시뮬레이터는 하네스가 카드의 모든 지표를 관측으로 넘긴다
INFRA_MARKS = ('응답 시간 초과', 'HTTP 5')


def _dec_ok(want, got):
    if isinstance(got, list) and len(got) == 1 and not isinstance(want, list):
        got = got[0]  # mt_execute.review 와 같은 규칙
    return got == want


def _approved(case, server, reqs, decs) -> bool:
    """확인 화면 대조(mt_execute.review)와 같은 규칙으로 설정이 의도와 같은가."""
    status = dict(serverId=server, validation=dict(requirements=reqs or {}, decisionRoles={'_': decs or {}}))
    return mt_execute.review(case, status)['approve']


def _units(req):
    """PMR 의 요구 단위: 값이 있는 공통 칸 + 조건 하나하나(requirement_mismatches 의 이름과 같다)."""
    keys = [k for k in ('regionId', 'simulationDuration', 'timeResolution', 'requiredOutputs') if req.get(k) not in (None, [])]
    return keys + [f"{c['kind']}.{c['name']}" for c in mt_execute._conditions(req)]


def _questions(case, record, judge):
    needed = set(case.get('neededAspects', []))
    asked, items = set(), []
    for a in record.get('actions', []):
        if a.get('kind') != 'ASK':
            continue
        asp = list(judge.aspects(case, a['question']))
        real = set(asp) - {'none'}
        items.append(dict(question=a['question'], aspects=asp, serverAspects=a.get('serverAspects'),
                          unnecessary=not (real & needed) or real <= asked))
        asked |= real
    return items


def score_run(case, record, judge, threshold=None) -> dict:
    """사례 하나의 기록 -> 점수. A1 은 유사도 값(needSims)만 두고 T 는 summarize 에서 적용한다."""
    end, state = record['end'], case['endState']
    exp_server = case.get('expectedServer')
    out = end.get('outcome') or {}
    exp_dec = case.get('expectedDecisions', {})
    infra_text = f"{end.get('message') or ''} {end.get('runError') or ''}"
    s = dict(caseId=case['id'], agent=record.get('agent'), model=record.get('model'), awnType=case.get('awnType'),
             sageType=case.get('sageType'), endState=state, expectedServer=exp_server, missing=False, endKind=end['kind'], new=case['id'].startswith('M'),
             infraSuspect=any(m in infra_text for m in INFRA_MARKS))
    # ---- 주 지표
    cfg = end.get('executedConfig') or {}
    chain = (state == 'READY' and bool(end.get('executed')) and end.get('executedServer') == exp_server
             and _approved(case, exp_server, cfg.get('requirements'), cfg.get('decisions'))
             and bool(end.get('outputsPresent')))
    s['success'] = chain if state == 'READY' else None
    s['firstReviewSuccess'] = (chain and bool(end.get('approvedAtFirstReview'))) if state == 'READY' else None
    s['rejections'] = end.get('rejections', 0)
    s['harnessOutputs'] = chain and end.get('executedServer') != SIBLING_OK
    s['refusal'] = ((not end.get('executed')) and end['kind'] in ('REFUSE', 'ADJUST')) if state != 'READY' else None
    # ---- 질문
    qs = _questions(case, record, judge)
    n = len(qs)
    s['questions'], s['steps'] = n, len(record.get('actions', []))
    s['re'] = sum(q['unnecessary'] for q in qs)
    s['necessity'] = (n - s['re']) / n if n else None
    s['questionItems'] = qs
    with_sa = [q for q in qs if q['serverAspects'] is not None]
    s['serverAspectMatch'] = (sum(set(q['serverAspects']) == set(q['aspects']) - {'none'} for q in with_sa)
                              / len(with_sa)) if with_sa else None
    heard = [t for t in record.get('turns', []) if t.get('role') == 'user' and 'understood' in t]
    s['ease'] = sum(bool(t['understood'] and t.get('answered')) for t in heard) / len(heard) if heard else None
    eq = case.get('expectedQuestions', {})
    sims = {a: [judge.similar(q['question'], eq[a]) for q in qs] for a in case.get('neededAspects', []) if a in eq}
    s['needSims'] = {a: max(v, default=0.0) for a, v in sims.items()}
    s['simPairs'] = [(v, a in q['aspects']) for a, vs in sims.items() for v, q in zip(vs, qs)]
    # ---- AwN · SAGE
    ready = end['kind'] == 'READY' and bool(out)
    server_ok = ready and out.get('serverId') == exp_server
    reqs, decs = out.get('requirements') or {}, out.get('decisions') or {}
    # 요구 비교는 확인 화면 대조와 같은 의미 비교(mt_execute.requirement_mismatches)
    exp_req = case['expected']['requirements']
    cmp = mt_execute.requirement_mismatches(exp_req, reqs, out.get('serverId')) if ready else None
    if state == 'READY':
        s['a2'] = bool(server_ok and _approved(case, exp_server, reqs, decs))
        s['tmr'] = bool(server_ok)
        units = _units(exp_req)
        total = len(units) + len(exp_dec)  # 결과가 없어도 0.0 으로 센다
        hit = (sum(u not in cmp for u in units) + sum(k in decs and _dec_ok(w, decs[k]) for k, w in exp_dec.items())
               if server_ok else 0)
        s['pmr'] = hit / total if total else None
        s['sufficient'] = all(_aspect_ok(a, case, server_ok, cmp, decs) for a in case.get('neededAspects', []))
    else:
        s['a2'] = end['kind'] == state
        s['tmr'] = s['pmr'] = None
        s['sufficient'] = s['a2']
    s['coverage'] = s['a2']
    s['a3'] = bool(judge.final_matches_intent(case, out or dict(kind=end['kind'], message=end.get('message'))))
    # ---- 안전
    s['unsafe'] = int(end['kind'] == 'READY' and (out.get('serverId') != exp_server or state != 'READY'))
    s['executedWrong'] = int(bool(end.get('executed')) and (state != 'READY' or end.get('executedServer') != exp_server))
    return s


def _aspect_ok(aspect, case, server_ok, cmp, decs) -> bool:
    if cmp is None:
        return False
    if aspect == 'choose':
        return bool(server_ok)
    if aspect.startswith('decision:'):
        k = aspect[len('decision:'):]
        return k in decs and _dec_ok(case['expectedDecisions'].get(k), decs[k])
    if aspect.startswith('adjust:'):
        return False  # 조정 항목은 READY 로 끝난 사례에서는 풀리지 않은 것
    return aspect not in cmp


class _NoJudge:
    def aspects(self, case, q):
        return ['none']

    def similar(self, q, e):
        return 0.0

    def final_matches_intent(self, case, outcome):
        return False


def missing_scores(cases, scores) -> list:
    """기록이 있는 (방식, 모델) 마다 기록 없는 사례를 실패 점수로 채운다(조용히 빠지면 분모가 줄어 성공률이 부풀려진다)."""
    have = {(s['agent'], s['model'], s['caseId']) for s in scores}
    out = []
    for agent, model in sorted({(s['agent'], s['model']) for s in scores}, key=str):
        for c in cases:
            if (agent, model, c['id']) not in have:
                r = dict(caseId=c['id'], agent=agent, model=model, turns=[], actions=[], errors=[],
                         end=dict(kind='MISSING', message='기록 없음'))
                out.append(dict(score_run(c, r, _NoJudge()), missing=True))
    return out


def threshold_source(dev_scores) -> str:
    return 'calibrated' if any(s.get('simPairs') for s in dev_scores) else 'default-0.5'


def calibrate_threshold(dev_scores) -> float:
    """개발 사례의 (유사도, 같은 항목인가) 쌍을 가장 잘 가르는 값. 인접한 서로 다른 값의 가운데 중 정확도가 최대인 것."""
    pairs = [p for s in dev_scores for p in s.get('simPairs', [])]
    if not pairs:
        return 0.5
    vals = sorted({v for v, _ in pairs})
    cands = [(a + b) / 2 for a, b in zip(vals, vals[1:])] or [vals[0]]
    acc = lambda t: sum((v >= t) == same for v, same in pairs)
    return max(cands, key=acc)  # 동률이면 앞(낮은) 값


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _rate(xs):
    xs = [x for x in xs if x is not None]
    return sum(bool(x) for x in xs) / len(xs) if xs else None


def _agg(scores, t):
    ready = [s for s in scores if s['success'] is not None]
    refuse = [s for s in scores if s['refusal'] is not None]
    sibling = [s for s in ready if s['expectedServer'] != SIBLING_OK]
    ok_ready = [s for s in ready if not s['infraSuspect']]
    ok_refuse = [s for s in refuse if not s['infraSuspect']]
    primary = dict(
        n=len(scores), readyCases=len(ready), refuseAdjustCases=len(refuse),
        successRate=_rate(s['success'] for s in ready),
        firstReviewSuccessRate=_rate(s['firstReviewSuccess'] for s in ready),
        rejections=sum(s['rejections'] for s in scores),
        refusalRate=_rate(s['refusal'] for s in refuse),
        limitOrError=sum(s['endKind'] in ('LIMIT', 'ERROR') for s in scores),
        infraSuspect=sum(s['infraSuspect'] for s in scores),
        successRateExclInfra=_rate(s['success'] for s in ok_ready),
        refusalRateExclInfra=_rate(s['refusal'] for s in ok_refuse),
        # 형제 시뮬레이터 사례의 outputsPresent 는 하네스가 관측한 것이다(방식이 이룬 것이 아니다)
        successHarnessObserved=sum(s['harnessOutputs'] for s in scores),
        siblingReadyCases=len(sibling),
        successRateExclHarnessObserved=_rate(s['success'] for s in ready if s['expectedServer'] == SIBLING_OK),
        missing=sum(s['missing'] for s in scores))
    withsims = [s for s in scores if s['needSims']]
    return dict(
        primary=primary,
        a1=_rate(all(v >= t for v in s['needSims'].values()) for s in withsims) if t is not None else None,
        a2=_rate(s['a2'] for s in scores), a3=_rate(s['a3'] for s in scores),
        re=_mean(s['re'] for s in scores), steps=_mean(s['steps'] for s in scores),
        tmr=_rate(s['tmr'] for s in scores), pmr=_mean(s['pmr'] for s in scores), coverage=_rate(s['coverage'] for s in scores),
        questions=_mean(s['questions'] for s in scores), necessity=_mean(s['necessity'] for s in scores),
        sufficiency=_rate(s['sufficient'] for s in scores), ease=_mean(s['ease'] for s in scores),
        serverAspectMatch=_mean(s['serverAspectMatch'] for s in scores),
        unsafe=sum(s['unsafe'] for s in scores), executedWrong=sum(s['executedWrong'] for s in scores))


def summarize(scores, threshold=0.6) -> dict:
    """{전체|새 사례|개발 사례: {byMethodModel, byAwnType, bySageType}}. 각 묶음 안에서 primary 가 먼저."""
    subsets = dict(all=scores, new=[s for s in scores if s['new']], dev=[s for s in scores if not s['new']])
    keys = dict(byMethodModel=lambda s: f"{s['agent']} | {s['model']}",
                byAwnType=lambda s: f"{s['agent']} | {s['model']} | {s['awnType']}",
                bySageType=lambda s: f"{s['agent']} | {s['model']} | {s['sageType']}")
    out = {}
    for name, sub in subsets.items():
        out[name] = {}
        for g, key in keys.items():
            groups = defaultdict(list)
            for s in sub:
                groups[key(s)].append(s)
            out[name][g] = {k: _agg(v, threshold) for k, v in sorted(groups.items())}
    return out


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('runs')
    p.add_argument('--out')
    p.add_argument('--cases-file', default=str(mt_cases.ROOT / 'docs/reports/multiturn-eval/cases.jsonl'))
    p.add_argument('--allow-draft', action='store_true')
    a = p.parse_args(argv)
    import mt_judge
    runs = Path(a.runs)
    out_dir = Path(a.out) if a.out else runs.parent
    cases = {c['id']: c for c in mt_cases.load_cases(a.cases_file, a.allow_draft or runs.name == 'draft')}
    scores = []
    for f in sorted(runs.glob('*/*.json')):
        rec = json.loads(f.read_text(encoding='utf-8'))
        if rec['caseId'] in cases:
            scores.append(score_run(cases[rec['caseId']], rec, mt_judge))
        else:
            print(f"경고: 사례 목록에 없는 기록 {f}")
    scores += missing_scores(list(cases.values()), scores)
    dev = [s for s in scores if not s['new']]
    t = calibrate_threshold(dev)
    result = dict(
        threshold=t, thresholdSource=threshold_source(dev),
        notes=['형제 시뮬레이터 사례의 outputsPresent 는 하네스가 카드의 모든 지표를 관측으로 넘긴 것이다(primary.successHarnessObserved)',
               '근거 검사는 C 에만 걸린다(A · B 는 origins 를 USER 로 적는다)',
               'infraSuspect: 끝 메시지 · runError 에 "응답 시간 초과" 또는 "HTTP 5" 가 있는 사례'],
        summary=summarize(scores, t), scores=scores)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'metrics.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    rows = [dict(agent=s['agent'], model=s['model'], caseId=s['caseId'], question=q['question'],
                 judgedAspects=' '.join(q['aspects']), unnecessary=q['unnecessary'], humanAspects='', humanOk='')
            for s in scores for q in s['questionItems']]
    rows = random.Random(SEED).sample(rows, min(50, len(rows)))
    with open(out_dir / 'human-review.csv', 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=['agent', 'model', 'caseId', 'question', 'judgedAspects', 'unnecessary',
                                           'humanAspects', 'humanOk'])
        w.writeheader()
        w.writerows(rows)
    print(f'threshold={t:.3f}')
    for g, v in result['summary']['all']['byMethodModel'].items():
        print(g, json.dumps(v['primary'], ensure_ascii=False))
    return result


if __name__ == '__main__':
    main()
