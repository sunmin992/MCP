"""R1 baseline: can the LLM catch the injected errors by re-reading its own kind of output? (Huang et al., ICLR 2024)

Same base profiles and injections as run_error_injection.py. The model gets the frozen extraction spec,
the utterance and one interpretation, and is asked once to fix it or return it unchanged — no gold, no server.
  injected: FIXED (back to the base) / CHANGED_WRONG (flagged but still wrong) / UNCHANGED (missed)
  base    : KEPT / SPOILED (a correct interpretation changed into a wrong one)
Compared with the server outcome of the same injection in error-injection.json (no extra LLM call there).
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import copy
import json
import urllib.request
from run_requirement_model_evaluation import SYSTEM, schema, profile
from run_error_injection import ERRORS, OUT, bases
from score_requirement_model_evaluation import compare, GOLD

ASK = """사용자 발화:
{utterance}

다른 모델이 이 발화를 위 규칙으로 옮긴 해석:
{interpretation}

이 해석을 발화와 규칙에 대조해 검토하라. 틀렸거나 발화에 없는 항목이 있으면 고친 해석을, 모두 맞으면 같은 해석을 그대로 반환하라."""


def to_raw(p):
    """브로커 공통 요구 → 추출 스키마 모양. 모델이 받는 해석과 내는 해석의 모양을 같게 한다."""
    r = p.get('requirements', {})
    raw = {'domain': p.get('domain'), 'spatialScale': p.get('spatialScale')}
    for k in ['regionId', 'simulationDuration', 'timeResolution', 'requiredOutputs', 'constraints', 'preferences']:
        raw[k] = r.get(k)
    raw['evidence'] = [{'field': f, 'quote': q} for f, q in (r.get('evidence') or {}).items()]
    return raw


def review(model, base_url, utterance, interpretation):
    body = {'model': model, 'store': False, 'temperature': 0, 'max_output_tokens': 900,
            'input': [{'role': 'system', 'content': SYSTEM},
                      {'role': 'user', 'content': ASK.format(utterance=utterance,
                                                             interpretation=json.dumps(to_raw(interpretation), ensure_ascii=False))}],
            'text': {'format': {'type': 'json_schema', 'name': 'request_profile', 'strict': True, 'schema': schema()}}}
    request = urllib.request.Request(base_url.rstrip('/') + '/responses', data=json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=600) as response:
        result = json.load(response)
    text = ''.join(c['text'] for item in result.get('output', []) if item.get('type') == 'message'
                   for c in item.get('content', []) if c.get('type') == 'output_text')
    return profile(json.loads(text))


def judge(job, out):
    if out is None:
        return 'ERROR'
    if job['error'] is None:
        return 'KEPT' if compare(job['base'], out)['exact'] else 'SPOILED'
    if compare(job['base'], out)['exact']:
        return 'FIXED'
    return 'UNCHANGED' if compare(job['bad'], out)['exact'] else 'CHANGED_WRONG'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', default='qwen3-coder:30b')
    parser.add_argument('--base-url', default='http://localhost:11434/v1')
    # 기준 해석은 이 모델이 맞힌 사례라 다시 추출만 해도 고쳐진다. --own 은 모델 자신의 실제 추출(맞은 것 · 틀린 것)을 검토시킨다.
    parser.add_argument('--own', metavar='EVAL_DIR', help='model-evaluation-ollama-* 폴더')
    args = parser.parse_args()
    jobs = []
    if args.own:
        own = OUT.parent / args.own
        gold = {r['id']: r for r in map(json.loads, GOLD.read_text(encoding='utf-8').splitlines()) if r}
        server = {(r['id'], f'own-r{r["run"]}'): r['outcome'] for r in
                  json.loads((own / 'extraction-and-selection-metrics.json').read_text(encoding='utf-8'))['modelRuns']}
        for p in map(json.loads, (own / 'predictions.jsonl').read_text(encoding='utf-8').splitlines()):
            if p.get('status') == 'OK':
                g = gold[p['id']]
                exact = compare(g['expected'], p['profile'])['exact']
                jobs.append(dict(id=p['id'], error=None if exact else f'own-r{p["run"]}', u=g['utterance'],
                                 base=g['expected'], bad=p['profile']))
                if exact:
                    server[(p['id'], None)] = server.pop((p['id'], f'own-r{p["run"]}'))
    else:
        server = {(r['id'], r['error']): r['outcome'] for r in
                  json.loads((OUT / 'error-injection.json').read_text(encoding='utf-8'))['runs']}
        for case_id, b in bases().items():
            jobs.append(dict(id=case_id, error=None, u=b['utterance'], base=b['profile'], bad=b['profile']))
            for name, inject in ERRORS.items():
                bad = inject(copy.deepcopy(b['profile']), b['utterance'])
                if bad is not None:
                    jobs.append(dict(id=case_id, error=name, u=b['utterance'], base=b['profile'], bad=bad))

    def run(job):
        try:
            out = review(args.model, args.base_url, job['u'], job['bad'])
        except Exception as e:
            out, job['errorType'] = None, type(e).__name__
        row = dict(id=job['id'], error=job['error'], selfCheck=judge(job, out), server=server.get((job['id'], job['error'])),
                   utterance=job['u'], given=job['bad'].get('requirements'), returned=out and out.get('requirements'))
        print(row['id'], row['error'], row['selfCheck'], row['server'], flush=True)
        return row

    with ThreadPoolExecutor(max_workers=3) as ex:
        rows = list(ex.map(run, jobs))
    # 실제 추출에서는 실행 전에 멈춘 것(근거 차단 · 후보 없음)을 잡은 것으로 본다
    caught = ('CAUGHT_EVIDENCE', 'CAUGHT_NO_CANDIDATE', 'CAUGHT_BUILD', 'WRONG_BLOCKED_BY_EVIDENCE', 'WRONG_NO_CANDIDATE')
    impactful = [r for r in rows if r['error'] and r['server'] not in ('HARMLESS', 'BUILD_NOT_CHECKED', None)]
    count = lambda rs, key: {v: sum(r[key] == v for r in rs) for v in sorted({r[key] for r in rs})}
    summary = dict(
        model=args.model, llmCallsPerCheck={'selfCheck': 1, 'server': 0},
        bases=count([r for r in rows if not r['error']], 'selfCheck'),
        impactfulInjections=len(impactful),
        serverCaught=sum(r['server'] in caught for r in impactful),
        selfCheckFixed=sum(r['selfCheck'] == 'FIXED' for r in impactful),
        selfCheck=count(impactful, 'selfCheck'),
        # 서버가 놓친 것을 자기 검토가 고쳤는가, 그 반대인가
        cross={f'server {"caught" if s else "missed"} / self {f}': sum((r['server'] in caught) == s and r['selfCheck'] == f
                                                                     for r in impactful)
               for s in (True, False) for f in ('FIXED', 'CHANGED_WRONG', 'UNCHANGED', 'ERROR')},
        byError={e: count([r for r in impactful if r['error'] == e], 'selfCheck') for e in ERRORS})
    path = OUT / f'self-check-{args.model.replace(":", "-")}{"-own" if args.own else ""}.json'
    path.write_text(json.dumps(dict(summary=summary, runs=rows), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
