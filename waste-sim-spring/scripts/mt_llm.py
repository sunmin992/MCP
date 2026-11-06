"""Ollama 호출 래퍼. 표준 라이브러리만 쓴다."""
import json
import math
import urllib.request

OLLAMA = 'http://localhost:11434'


class LlmError(Exception):
    pass


def _post(path, body, timeout=300):
    req = urllib.request.Request(OLLAMA + path, data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except Exception as e:
        raise LlmError(f'{path} 호출 실패: {e}') from e


def _check(value, schema, path='$'):
    """스키마 위반 검사. type · required · enum · properties · items 만 본다."""
    t = schema.get('type')
    kinds = {'object': dict, 'array': list, 'string': str, 'boolean': bool, 'null': type(None)}
    if t in ('number', 'integer'):
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif t in kinds:
        ok = isinstance(value, kinds[t])
    else:
        ok = True
    if not ok:
        raise LlmError(f'스키마 위반 {path}: {t} 아님')
    if 'enum' in schema and value not in schema['enum']:
        raise LlmError(f'스키마 위반 {path}: {value!r} 는 허용값이 아님')
    if t == 'object':
        for k in schema.get('required', []):
            if k not in value:
                raise LlmError(f'스키마 위반 {path}: {k} 없음')
        for k, sub in schema.get('properties', {}).items():
            if k in value:
                _check(value[k], sub, f'{path}.{k}')
    if t == 'array' and 'items' in schema:
        for i, v in enumerate(value):
            _check(v, schema['items'], f'{path}[{i}]')


def chat_json(model, system, user, schema, temperature=0):
    body = dict(model=model, stream=False, options=dict(temperature=temperature), format=schema,
                messages=[dict(role='system', content=system), dict(role='user', content=user)])
    reply = _post('/api/chat', body)
    try:
        value = json.loads(reply['message']['content'])
    except (KeyError, TypeError, ValueError) as e:
        raise LlmError(f'응답이 JSON 이 아님: {e}') from e
    _check(value, schema)
    return value


def embed(texts):
    reply = _post('/api/embed', dict(model='bge-m3', input=texts))
    vectors = reply.get('embeddings')
    if not vectors or len(vectors) != len(texts):
        raise LlmError('임베딩 개수가 맞지 않음')
    return vectors


def cosine(a, b):
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0
