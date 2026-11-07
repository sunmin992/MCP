"""사용자 시뮬레이터. LLM 은 질문이 묻는 항목만 고르고, 답 문장은 코드가 준비된 답으로 만든다."""
from mt_cases import aspect_vocabulary
from mt_llm import chat_json

MODEL = 'gemma2:9b'
SYSTEM = ('당신은 시뮬레이션을 부탁한 사용자다. 시스템의 질문이 아래 항목 중 무엇을 묻는지 모두 고른다. '
          '어느 것도 아니거나 질문을 이해할 수 없으면 none 만 고른다.')


def _stated(case, aspect):
    """사용자가 이미 말한 항목인가: 기대 요구에 있거나, 앞선 대화가 있는 요구 항목."""
    reqs = case.get('expected', {}).get('requirements', {})
    kind, _, name = aspect.partition('.')
    if kind in ('constraints', 'preferences'):
        if any(r['name'] == name for r in reqs.get(kind, [])):
            return True
    elif aspect in reqs:
        return True
    # ponytail: 앞선 대화(priorTurns)가 있으면 요구 항목은 모두 말한 것으로 본다. 턴별 내용을 읽지는 않는다.
    return bool(case.get('priorTurns')) and not aspect.startswith(('decision:', 'adjust:')) and aspect != 'choose'


def reply(case, question, offered=None, llm=chat_json):
    answers = case['intent']['answers']
    if offered:  # NEEDS_CHOICE: 기본값 목록을 한꺼번에 받아들이고 의도에 값이 있는 것만 말한다
        parts = [answers[a] for a in offered if a in answers]
        if any(a not in answers for a in offered):
            parts.append('나머지는 그대로 해줘')
        return dict(text=' '.join(parts), answered=list(offered), understood=True)
    vocab = aspect_vocabulary(case)
    schema = dict(type='object', required=['aspects'], properties=dict(
        aspects=dict(type='array', items=dict(type='string', enum=vocab))))
    user = f'항목: {", ".join(vocab)}\n\n질문: {question}'
    got = llm(MODEL, SYSTEM, user, schema, 0)['aspects']
    chosen = [a for a in vocab if a in got and a != 'none']
    if not chosen:
        return dict(text='무슨 뜻인지 모르겠어', answered=[], understood=False)
    parts = [answers[a] for a in chosen if a in answers]
    if any(a not in answers and _stated(case, a) for a in chosen):
        parts.append(f"아까 말한 대로예요: {case['utterance']}")
    text = ' '.join(parts) if parts else case['intent'].get('otherwise', '상관없어, 기본값으로')
    return dict(text=text, answered=chosen, understood=True)
