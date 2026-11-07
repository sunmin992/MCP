"""다중 턴 질문 평가 대화 드라이버. 사례마다 새 에이전트로 대화를 돌려 기록을 남긴다."""
import argparse
import json
from pathlib import Path

import mt_agent_awn
import mt_agent_ours
import mt_agent_sage
import mt_cases
import mt_llm
import mt_tools
from mt_user import reply

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / 'docs/reports/multiturn-eval'
MAX_USER, MAX_ACTIONS = 8, 20
FACTORIES = dict(
    ours=lambda m: mt_agent_ours.OursAgent(m),
    awn=lambda m: mt_agent_awn.AwnAgent(m),
    sage=lambda m: mt_agent_sage.SageAgent(m, mt_agent_sage.REPORT_CONFIG),
)


def _dialogue(case, agent, user):
    """질문 대화 단계. READY 이후 단계(승인 · 실행 · 결과 확인)는 run_case 에서 이 뒤에 붙인다."""
    prior = [dict(role='agent' if t['role'] == 'assistant' else t['role'], text=t['text'])
             for t in case.get('priorTurns', [])]
    turns = prior + [dict(role='user', text=case['utterance'])]
    dialog, actions, errors, replies = dict(case=case, turns=turns), [], [], 0
    end = dict(kind='LIMIT', message='에이전트 행동 상한')
    while len(actions) < MAX_ACTIONS:
        try:
            a = agent.step(dialog)
        except mt_llm.LlmError as e:  # 모델 오류는 사례만 끝낸다. ServerDown 은 그대로 올라간다
            errors.append(str(e))
            end = dict(kind='ERROR', message=str(e))
            break
        actions.append(a)
        turns.append(dict(role='agent', action=a))
        kind = a['kind']
        if kind == 'CALL':
            turns += [dict(role='tool', tool=c.get('tool'), observation=c.get('observation'))
                      for c in a.get('calls', [])]
        elif kind == 'ASK':
            if replies >= MAX_USER:
                end = dict(kind='LIMIT', message='사용자 턴 상한')
                break
            r = user(case, a['question'], a.get('offered'))
            replies += 1
            turns.append(dict(role='user', text=r['text'], answered=r.get('answered'),
                              understood=r.get('understood')))
        else:
            end = dict(kind=kind, **{k: a[k] for k in ('outcome', 'message') if a.get(k) is not None})
            break
    return turns, actions, errors, end


def run_case(case, agent, user=reply) -> dict:
    turns, actions, errors, end = _dialogue(case, agent, user)
    # 여기가 READY 이후 단계(Task 8b) 를 끼울 자리
    rec = dict(caseId=case['id'], agent=getattr(agent, 'name', '?'), model=getattr(agent, 'model', None),
               turns=turns, actions=actions, end=end, errors=errors)
    if hasattr(agent, 'config'):
        rec['config'] = agent.config
    if getattr(agent, 'name', '') == 'sage':
        rec['agentLog'] = agent.log
    return rec


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--agents', default='ours,awn,sage')
    p.add_argument('--model', required=True)
    p.add_argument('--cases')
    p.add_argument('--allow-draft', action='store_true')
    p.add_argument('--cases-file', default=str(EVAL / 'cases.jsonl'))
    a = p.parse_args(argv)
    cases = mt_cases.load_cases(a.cases_file, a.allow_draft)
    if a.cases:
        want = a.cases.split(',')
        cases = [c for c in cases if c['id'] in want]
    base = EVAL / ('draft' if a.allow_draft else 'runs')
    for name in a.agents.split(','):
        out = base / f"{name}-{a.model.replace(':', '-')}"
        out.mkdir(parents=True, exist_ok=True)
        for c in cases:
            f = out / f"{c['id']}.json"
            if f.exists():
                continue
            try:
                rec = run_case(c, FACTORIES[name](a.model))
            except mt_tools.ServerDown as e:
                raise SystemExit(f'서버 중단: {e}')
            f.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding='utf-8')
            n = sum(1 for t in rec['turns'] if t['role'] == 'user') - 1
            print(f"{name} {c['id']} end={rec['end']['kind']} 질문답={n}", flush=True)


if __name__ == '__main__':
    main()
