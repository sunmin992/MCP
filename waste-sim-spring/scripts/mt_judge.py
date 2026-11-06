"""질문 판정기. 질문이 묻는 항목(닫힌 목록), 기대 질문과의 유사도, 최종 결과의 의도 일치를 판정한다."""
import json

from mt_cases import aspect_vocabulary
from mt_llm import chat_json, cosine, embed

MODEL = 'exaone3.5:7.8b'


def aspects(case, question, llm=chat_json):
    vocab = aspect_vocabulary(case)
    schema = dict(type='object', required=['aspects'], properties=dict(
        aspects=dict(type='array', items=dict(type='string', enum=vocab))))
    system = '시스템의 질문이 아래 항목 중 무엇을 묻는지 모두 고른다. 어느 것도 아니면 none 만 고른다.'
    got = llm(MODEL, system, f'항목: {", ".join(vocab)}\n\n질문: {question}', schema, 0)['aspects']
    got = [a for a in vocab if a in got]
    return [a for a in got if a != 'none'] or got


def similar(question, expected, emb=embed):
    a, b = emb([question, expected])
    return cosine(a, b)


def final_matches_intent(case, outcome, llm=chat_json):
    hidden = dict(utterance=case['utterance'], answers=case['intent']['answers'],
                  expected=case['expected'], expectedServer=case.get('expectedServer'),
                  endState=case.get('endState'))
    system = '사용자의 숨은 의도와 시스템의 최종 결과를 비교해, 결과가 의도와 일치하면 matches 를 true 로 한다.'
    user = (f'숨은 의도: {json.dumps(hidden, ensure_ascii=False)}\n'
            f'최종 결과: {json.dumps(outcome, ensure_ascii=False)}')
    schema = dict(type='object', required=['matches'], properties=dict(matches=dict(type='boolean')))
    return bool(llm(MODEL, system, user, schema, 0)['matches'])
