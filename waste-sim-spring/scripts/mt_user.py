"""사용자 시뮬레이터. LLM 은 질문이 묻는 항목만 고르고, 답 문장은 코드가 준비된 답으로 만든다."""
from mt_cases import aspect_vocabulary, card, case_decisions, said, templates
from mt_llm import chat_json

MODEL = 'gemma2:9b'
TEMP = 0
SYSTEM = ('당신은 시뮬레이션을 부탁한 사용자다. 시스템의 질문이 아래 항목 중 무엇을 묻는지 모두 고른다. '
          '어느 것도 아니거나 질문을 이해할 수 없으면 none 만 고른다.')


def _stated(case, aspect):
    """사용자가 이미 말한(의도에 값이 있는) 항목인가: 기대 요구에 있는 항목, 또는 기본값과 다른 expectedDecisions 결정.
    기본값과 같은 결정은 기본값을 받아들이는 것과 같다."""
    if aspect.startswith('decision:'):
        k = aspect.split(':', 1)[1]
        want = case.get('expectedDecisions', {})
        default = {t['answerKey']: t.get('defaultValue') for t in case_decisions(templates(), case.get('expectedServer'))}
        return k in want and want[k] != default.get(k)
    reqs = case.get('expected', {}).get('requirements', {})
    kind, _, name = aspect.partition('.')
    if kind in ('constraints', 'preferences'):
        return any(r['name'] == name for r in reqs.get(kind, []))
    return aspect in reqs


def _restate(case):
    return f'아까 말한 대로예요: {said(case)}'


def reply(case, question, offered=None, llm=chat_json):
    answers = case['intent']['answers']
    if offered:  # NEEDS_CHOICE: 의도에 값이 있는 것만 말하고, 의도에 없는 기본값만 받아들인다
        parts = [answers[a] for a in offered if a in answers]
        if any(a not in answers and _stated(case, a) for a in offered):
            parts.append(_restate(case))
        if any(a not in answers and not _stated(case, a) for a in offered):
            parts.append('나머지는 그대로 해줘')
        return dict(text=' '.join(parts), answered=list(offered), understood=True)
    vocab = aspect_vocabulary(case)
    schema = dict(type='object', required=['aspects'], properties=dict(
        aspects=dict(type='array', items=dict(type='string', enum=vocab))))
    user = f'항목: {", ".join(vocab)}\n\n질문: {question}'
    got = llm(MODEL, SYSTEM, user, schema, TEMP)['aspects']
    chosen = [a for a in vocab if a in got and a != 'none']
    if not chosen:
        return dict(text='무슨 뜻인지 모르겠어', answered=[], understood=False)
    parts = [answers[a] for a in chosen if a in answers]
    if 'choose' in chosen and 'choose' not in answers and case.get('expectedServer'):
        parts.append(f"{card(case['expectedServer'])['name']} 쪽으로 해 줘")
    if any(a not in answers and _stated(case, a) for a in chosen):
        parts.append(_restate(case))
    text = ' '.join(parts) if parts else case['intent'].get('otherwise', '상관없어, 기본값으로')
    return dict(text=text, answered=chosen, understood=True)
