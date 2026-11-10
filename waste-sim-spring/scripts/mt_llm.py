"""Ollama 호출 래퍼. 표준 라이브러리만 쓴다."""
import json
import math
import urllib.error
import urllib.request

OLLAMA = 'http://127.0.0.1:11434'  # localhost 는 Windows 에서 IPv6 를 먼저 시도해 호출마다 약 2초 늦어진다


class LlmError(Exception):
    """모델 응답 문제(스키마 · JSON · 4xx). 사례만 ERROR 로 끝낸다."""


class LlmUnavailable(Exception):
    """Ollama 에 닿지 못함(연결 거부 · 시간 초과 · 5xx). ServerDown 처럼 평가를 멈춘다. LlmError 가 아니다."""


def _alive():
    try:
        with urllib.request.urlopen(OLLAMA + '/api/tags', timeout=10):
            return True
    except Exception:
        return False


def _post(path, body, timeout=300):
    req = urllib.request.Request(OLLAMA + path, data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code >= 500:
            raise LlmUnavailable(f'Ollama {path} HTTP {e.code}: {e}') from e
        raise LlmError(f'{path} 호출 실패: {e}') from e
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:  # socket.timeout 은 TimeoutError
        timed_out = isinstance(e, TimeoutError) or isinstance(getattr(e, 'reason', None), TimeoutError)
        if timed_out and _alive():  # 서버는 살아 있는데 이 생성만 끝나지 않음 — 사례만 끝낸다(infraSuspect 로 표시됨)
            raise LlmError(f'{path} 응답 시간 초과({timeout}초): {e}') from e
        raise LlmUnavailable(f'Ollama {path} 연결 실패: {e}') from e
    except Exception as e:
        raise LlmError(f'{path} 호출 실패: {e}') from e


KINDS = {'object': dict, 'array': list, 'string': str, 'boolean': bool, 'null': type(None)}


def _is(value, t):
    if t in ('number', 'integer'):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, KINDS[t]) if t in KINDS else True


def _check(value, schema, path='$'):
    """스키마 위반 검사. type(합집합 가능) · required · enum · properties · items 만 본다."""
    types = schema.get('type')
    types = [types] if isinstance(types, str) else (types or [None])
    if not any(_is(value, t) for t in types):
        raise LlmError(f'스키마 위반 {path}: {types} 아님')
    if 'enum' in schema and value not in schema['enum']:
        raise LlmError(f'스키마 위반 {path}: {value!r} 는 허용값이 아님')
    if isinstance(value, dict) and ('object' in types or None in types):
        for k in schema.get('required', []):
            if k not in value:
                raise LlmError(f'스키마 위반 {path}: {k} 없음')
        for k, sub in schema.get('properties', {}).items():
            if k in value:
                _check(value[k], sub, f'{path}.{k}')
    if isinstance(value, list) and 'items' in schema and ('array' in types or None in types):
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
    try:
        _check(value, schema)
    except LlmError:
        raise
    except Exception as e:  # 검사 중 예상 밖 오류도 LlmError 로
        raise LlmError(f'스키마 검사 실패: {e!r}') from e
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
