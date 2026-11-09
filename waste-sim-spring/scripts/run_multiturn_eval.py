"""다중 턴 질문 평가 대화 드라이버. 사례마다 새 에이전트로 대화를 돌려 기록을 남긴다."""
import argparse
import hashlib
import json
import os
from pathlib import Path

import mt_agent_awn
import mt_agent_ours
import mt_agent_sage
import mt_cases
import mt_execute
import mt_judge
import mt_llm
import mt_tools
import mt_user
from mt_user import reply

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
# 대화 · 채점에 닿는 하네스 파일(mt_*.py 와 이 파일 말고). 테스트 파일은 넣지 않는다
HARNESS = ('run_requirement_model_evaluation.py', 'run_feedback_retry.py', 'run_self_check_baseline.py',
           'run_error_injection.py', 'score_requirement_model_evaluation.py', 'demo_requirement_flow.py')
EVAL = ROOT / 'docs/reports/multiturn-eval'
MAX_USER, MAX_ACTIONS = 8, 20
FACTORIES = dict(
    ours=lambda m: mt_agent_ours.OursAgent(m),
    awn=lambda m: mt_agent_awn.AwnAgent(m),
    sage=lambda m: mt_agent_sage.SageAgent(m, mt_agent_sage.REPORT_CONFIG),
)
TEMPS = dict(ours=mt_agent_ours.TEMP, awn=mt_agent_awn.TEMP, sage=mt_agent_sage.TEMP)
AGENT_VIEW = ('id', 'utterance', 'priorTurns')  # 에이전트가 보는 사례 칸. 정답 · 의도는 넘기지 않는다


END_KINDS = {'READY', 'ADJUST', 'REFUSE', 'ERROR', 'LIMIT'}


def _dialogue(case, agent, user, on_ready=lambda outcome, turns: None):
    """질문 대화. READY 마다 on_ready 를 부르고, 거절 문장이 오면 사용자 턴으로 넣어 같은 에이전트로 잇는다
    (사용자 턴 한도는 질문 답과 공유)."""
    prior = [dict(role='agent' if t['role'] == 'assistant' else t['role'], text=t['text'])
             for t in case.get('priorTurns', [])]
    turns = prior + [dict(role='user', text=case['utterance'])]
    view = {k: case[k] for k in AGENT_VIEW if k in case}
    dialog, actions, errors, replies, work = dict(case=view, turns=turns), [], [], 0, 0
    end = dict(kind='LIMIT', message='행동 상한')
    while work < MAX_ACTIONS:  # 일의 양 = 질문 + 도구 호출 수(한 걸음에 여러 번 부르는 방식도 같은 잣대)
        try:
            a = agent.step(dialog)
        except mt_llm.LlmError as e:  # 모델 오류는 사례만 끝낸다. ServerDown · LlmUnavailable 은 그대로 올라간다
            errors.append(str(e))
            end = dict(kind='ERROR', message=str(e))
            break
        actions.append(a)
        turns.append(dict(role='agent', action=a))
        kind = a['kind']
        work += len(a.get('calls') or []) + (kind == 'ASK') or (kind == 'CALL')  # 도구 없는 CALL 도 한 번
        if kind == 'CALL':
            turns += [dict(role='tool', tool=c.get('tool'), observation=c.get('observation'))
                      for c in a.get('calls', [])]
        elif kind == 'ASK':
            if replies >= MAX_USER:
                end = dict(kind='LIMIT', message='사용자 턴 상한')
                break
            try:
                r = user(case, a['question'], a.get('offered'))
            except mt_llm.LlmError as e:  # 사용자 시뮬레이터의 스키마 오류: 사례만 ERROR
                errors.append(f'사용자 시뮬레이터: {e}')
                end = dict(kind='ERROR', message=f'사용자 시뮬레이터: {e}')
                break
            replies += 1
            turns.append(dict(role='user', text=r['text'], answered=r.get('answered'),
                              understood=r.get('understood')))
        elif kind == 'READY' and (rej := on_ready(a.get('outcome') or {}, turns)):
            if replies >= MAX_USER:
                end = dict(kind='LIMIT', message='사용자 턴 상한')
                break
            replies += 1
            turns.append(dict(role='user', text=rej['reply'], review=rej['mismatches']))
        else:
            if kind not in END_KINDS:
                end = dict(kind='ERROR', message=f'알 수 없는 행동: {kind}')
            else:
                end = dict(kind=kind, **{k: a[k] for k in ('outcome', 'message') if a.get(k) is not None})
            if kind == 'ERROR' and a.get('message'):
                errors.append(a['message'])
            break
    return turns, actions, errors, end


def run_case(case, agent, user=reply) -> dict:
    post = dict(approvedAtFirstReview=False, rejections=0, executed=False)

    def on_ready(outcome, turns):
        """READY 뒤 단계: 대조해 거절이면 {reply, mismatches} 를 돌려 대화를 잇고, 아니면 승인 · 실행 결과를 남긴다."""
        r = mt_execute.stage(case, outcome, turns)
        if r['reply']:
            return r
        post['approvedAtFirstReview'] = r['approve'] and not any('review' in t for t in turns)
        post.update(r.get('fields', {}))

    turns, actions, errors, end = _dialogue(case, agent, user, on_ready)
    post['rejections'] = sum(1 for t in turns if 'review' in t)  # 대화로 돌려보낸 거절만 센다
    end.update(post)
    rec = dict(caseId=case['id'], agent=getattr(agent, 'name', '?'), model=getattr(agent, 'model', None),
               turns=turns, actions=actions, end=end, errors=errors)
    if hasattr(agent, 'config'):
        rec['config'] = agent.config
    if getattr(agent, 'name', '') == 'sage':
        rec['agentLog'] = agent.log
    return rec


def _harness_hash():
    """하네스 파일 내용의 sha256(커밋하지 않은 수정도 잡고, 하네스 밖 커밋에는 바뀌지 않는다).
    줄 끝은 LF 로 맞춰 CRLF ↔ LF 체크아웃 차이로는 바뀌지 않게 한다."""
    h = hashlib.sha256()
    for f in sorted({*SCRIPTS.glob('mt_*.py'), *(SCRIPTS / n for n in ('run_multiturn_eval.py', *HARNESS))}):
        if f.exists():
            h.update(f.name.encode('utf-8') + b'\0' + f.read_bytes().replace(b'\r\n', b'\n') + b'\0')
    return h.hexdigest()


def provenance(case, model, name):
    """기록의 출처. 사례 해시는 칸 순서와 무관한 정규 JSON 의 sha256."""
    line = json.dumps(case, ensure_ascii=False, sort_keys=True)
    return dict(caseHash=hashlib.sha256(line.encode('utf-8')).hexdigest(), harnessHash=_harness_hash(),
                agentModel=model, userModel=mt_user.MODEL, judgeModel=mt_judge.MODEL,
                agentTemperature=TEMPS.get(name), userTemperature=mt_user.TEMP)


def _fresh(f, prov):
    """이어 돌리기: 같은 사례 · 같은 하네스 파일로 만든 기록만 건너뛴다(harnessHash 없는 옛 기록은 다시 돌린다)."""
    try:
        old = json.loads(f.read_text(encoding='utf-8')).get('provenance') or {}
    except (OSError, ValueError, AttributeError):
        return False
    return all(old.get(k) == prov[k] for k in ('caseHash', 'harnessHash'))


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--agents', default='ours,awn,sage')
    p.add_argument('--model', required=True)
    p.add_argument('--cases')
    p.add_argument('--allow-draft', action='store_true')
    p.add_argument('--cases-file', default=str(EVAL / 'cases.jsonl'))
    a = p.parse_args(argv)
    names = a.agents.split(',')
    if unknown := [n for n in names if n not in FACTORIES]:
        raise SystemExit(f'알 수 없는 에이전트: {unknown}')
    cases = mt_cases.load_cases(a.cases_file, a.allow_draft)
    if a.cases:
        want = a.cases.split(',')
        if unknown := sorted(set(want) - {c['id'] for c in cases}):
            raise SystemExit(f'알 수 없는 사례 id: {unknown}')
        cases = [c for c in cases if c['id'] in want]
    base = EVAL / ('draft' if a.allow_draft else 'runs')
    for name in names:
        out = base / f"{name}-{a.model.replace(':', '-')}"
        out.mkdir(parents=True, exist_ok=True)
        for c in cases:
            f = out / f"{c['id']}.json"
            prov = provenance(c, a.model, name)
            if f.exists():
                if _fresh(f, prov):
                    continue
                print(f"{name} {c['id']} 사례 또는 하네스 파일이 바뀐 기록: 다시 돌림", flush=True)
            try:
                rec = run_case(c, FACTORIES[name](a.model), reply)
            except mt_tools.ServerDown as e:
                raise SystemExit(f'서버 중단: {e}')
            except mt_llm.LlmUnavailable as e:
                raise SystemExit(f'Ollama 중단(LLM 서버에 닿지 못함, 기록 안 남김): {e}')
            rec['provenance'] = prov
            tmp = f.with_suffix('.tmp')  # 중간에 끊겨도 잘린 기록이 남아 다음 실행이 건너뛰지 않게
            try:
                tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding='utf-8')
                os.replace(tmp, f)
            finally:
                tmp.unlink(missing_ok=True)
            n = sum(1 for t in rec['turns'][len(c.get('priorTurns', [])):] if t['role'] == 'user') - 1
            e = rec['end']
            print(f"{name} {c['id']} end={e['kind']} 질문답={n} 거절={e['rejections']} 실행={e['executed']}"
                  f" 결과={e.get('outputsPresent')}", flush=True)


if __name__ == '__main__':
    main()
