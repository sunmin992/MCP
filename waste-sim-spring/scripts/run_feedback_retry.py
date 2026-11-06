"""R1: when the server blocks an interpretation, can the model fix it from the server's message alone (no user turn)?

Contrast with run_self_check_baseline.py (re-read without external feedback, fixed 0 of 43 own errors).
For every model run the broker blocks (evidence guard), the model gets the extraction spec, the utterance,
its own interpretation and the broker's block message, and answers once. The answer is sent to the broker again.
  FIXED_CORRECT : now exact and not blocked
  STILL_BLOCKED : blocked again (the user would be asked)
  PASSED_WRONG  : no longer blocked but still wrong (reached candidates or none)
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import urllib.request
from demo_requirement_flow import tool
from run_requirement_model_evaluation import SYSTEM, schema, profile
from run_self_check_baseline import to_raw
from run_error_injection import OUT
from score_requirement_model_evaluation import compare, candidates, GOLD

ASK = """사용자 발화:
{utterance}

이 발화를 위 규칙으로 옮긴 해석:
{interpretation}

시뮬레이터 브로커가 이 해석을 다음 이유로 돌려보냈다:
{message}

이유를 반영해 해석을 고쳐 반환하라. 발화에 없는 것은 넣지 않는다."""


def broker(p, u):
    request = dict(p)
    request['userUtterances'] = [u]
    reply = tool(8089, 'find_simulators', request)
    if reply.get('toolError'):
        return None, reply['response']['result']['content'][0]['text']
    return candidates(reply), None


def retry(model, base_url, u, p, message):
    body = {'model': model, 'store': False, 'temperature': 0, 'max_output_tokens': 900,
            'input': [{'role': 'system', 'content': SYSTEM},
                      {'role': 'user', 'content': ASK.format(utterance=u, message=message,
                                                             interpretation=json.dumps(to_raw(p), ensure_ascii=False))}],
            'text': {'format': {'type': 'json_schema', 'name': 'request_profile', 'strict': True, 'schema': schema()}}}
    request = urllib.request.Request(base_url.rstrip('/') + '/responses', data=json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=600) as response:
        result = json.load(response)
    text = ''.join(c['text'] for item in result.get('output', []) if item.get('type') == 'message'
                   for c in item.get('content', []) if c.get('type') == 'output_text')
    return profile(json.loads(text))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', default='qwen3-coder:30b')
    parser.add_argument('--base-url', default='http://localhost:11434/v1')
    parser.add_argument('--eval-dir', required=True, help='model-evaluation-ollama-* 폴더')
    args = parser.parse_args()
    gold = {r['id']: r for r in map(json.loads, GOLD.read_text(encoding='utf-8').splitlines()) if r}
    preds = [json.loads(l) for l in (OUT.parent / args.eval_dir / 'predictions.jsonl').read_text(encoding='utf-8').splitlines()]

    def run(p):
        g = gold[p['id']]
        cands, message = broker(p['profile'], g['utterance'])
        if message is None:
            return None
        row = dict(id=p['id'], run=p['run'], wasExact=compare(g['expected'], p['profile'])['exact'], message=message)
        try:
            fixed = retry(args.model, args.base_url, g['utterance'], p['profile'], message)
        except Exception as e:
            row.update(result='ERROR', errorType=type(e).__name__)
            return row
        cands, again = broker(fixed, g['utterance'])
        exact = compare(g['expected'], fixed)['exact']
        row.update(returned=fixed.get('requirements'), candidates=cands,
                   result='STILL_BLOCKED' if again else 'FIXED_CORRECT' if exact else 'PASSED_WRONG',
                   expectedCandidates=sorted(g['expectedCandidates']))
        print(row['id'], row['run'], row['result'], flush=True)
        return row

    with ThreadPoolExecutor(max_workers=3) as ex:
        rows = [r for r in ex.map(run, [p for p in preds if p.get('status') == 'OK']) if r]
    wrong = [r for r in rows if not r['wasExact']]
    count = lambda rs: {v: sum(r['result'] == v for r in rs) for v in sorted({r['result'] for r in rs})}
    summary = dict(model=args.model, blocked=len(rows), blockedWrong=len(wrong), blockedCorrect=len(rows) - len(wrong),
                   wrongAfterOneRetry=count(wrong), correctAfterOneRetry=count([r for r in rows if r['wasExact']]),
                   passedWrongReachedOtherCandidates=sum(bool(r['result'] == 'PASSED_WRONG' and r['candidates']
                                                              and r['candidates'] != r['expectedCandidates']) for r in wrong))
    path = OUT / f'feedback-retry-{args.model.replace(":", "-")}.json'
    path.write_text(json.dumps(dict(summary=summary, runs=rows), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
