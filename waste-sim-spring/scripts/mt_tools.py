"""평가용 서버 도구 래퍼. 읽기 · 구성 도구만 부른다."""
import json
import urllib.error
import urllib.request

import demo_requirement_flow
import mt_cases

BROKER, JANGNYANG = 8089, 8090
tool = demo_requirement_flow.tool  # 테스트가 바꿔 끼운다

REQUIREMENTS_DOC = """find_simulators 의 requirements (공통 요구 스키마, 모든 필드 선택):
- regionId: 문자열
- simulationDuration / timeResolution: {value: 0 초과 숫자, unit: second|minute|hour|day|week}
- requiredOutputs: 사용자가 보고 싶다고 말한 결과를 사용자 말 그대로 적은 문자열 목록
- constraints / preferences: [{name, value, unit?}] 사용자가 말한 수치 조건 (constraints 는 반드시, preferences 는 가능하면)
- evidence: {필드명: 그 값을 말한 사용자 원문}
find_simulators 최상위: domain, spatialScale, environmentConditions, objective, comparisonAxes, population"""


class ServerDown(Exception):
    pass


def _alive(port):
    """살아 있나. health 가 404 면 루트를 본다. 어떤 HTTP 응답이든 살아 있는 것이다."""
    for path in ('/actuator/health', '/'):
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{port}{path}', timeout=5).close()
            return True
        except urllib.error.HTTPError as e:
            if e.code != 404:
                return True
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
            return False
    return True  # 두 경로 모두 404 = 응답은 했다


def _call(port, name, args):
    """살아 있는 서버의 5xx 는 {'_http5xx': 메시지} 로 돌려준다(호출한 쪽이 ERROR 관찰로 바꾼다)."""
    try:
        return tool(port, name, args)
    except urllib.error.HTTPError as e:
        if e.code >= 500:
            if not _alive(port):
                raise ServerDown(f'포트 {port} 서버 오류 HTTP {e.code}, 응답 없음') from e
            try:
                body = e.read().decode('utf-8', 'replace')[:200]
            except Exception:
                body = ''
            return {'_http5xx': f'HTTP {e.code}: {body}'}
        raise
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        raise ServerDown(f'포트 {port} 연결 실패: {e}') from e


def _error_text(reply):
    try:
        return reply['response']['result']['content'][0]['text']
    except (KeyError, IndexError, TypeError):
        return json.dumps(reply, ensure_ascii=False)


def tool_docs():
    out = ['## 브로커 list_candidates']
    for c in _call(BROKER, 'list_candidates', {}).get('candidates', []):
        out.append(f"- {c['serverId']}: {c.get('name', '')}" + (' [가상]' if c.get('fictional') else ''))
    out += ['', REQUIREMENTS_DOC]
    for sid, items in mt_cases.templates().items():
        out.append(f'\n## {sid} 결정 목록')
        for t in items:
            rng = '선택지 ' + '/'.join(map(str, t['allowed'])) if t.get('allowed') else f"{t.get('min')}~{t.get('max')}"
            unit = f" {t['unit']}" if t.get('unit') else ''
            out.append(f"- {t['answerKey']} ({t['label']}): {rng}{unit}, 기본값 {t.get('defaultValue')}")
    return '\n'.join(out)


KINDS = dict(MATCH='MATCH', CHOOSE='CHOOSE', ADJUST_REQUEST='ADJUST', NONE='NONE')


def broker(profile, utterances):
    """kind: MATCH|CHOOSE|ADJUST|NONE|BLOCKED|ERROR (ERROR = 살아 있는 서버의 HTTP 5xx)."""
    args = dict(profile)
    if utterances is not None:
        args['userUtterances'] = utterances
    r = _call(BROKER, 'find_simulators', args)
    if '_http5xx' in r:
        return dict(kind='ERROR', message=r['_http5xx'])
    if r.get('toolError'):
        return dict(kind='BLOCKED', message=_error_text(r), serverIds=[], adjustments=[])
    matches = r.get('matches') or []
    out = dict(kind=KINDS.get(r.get('verdict'), 'NONE'), serverIds=[m['serverId'] for m in matches],
               adjustments=[dict(a, serverId=m['serverId']) for m in (r.get('suggestions') or matches)
                            for a in m.get('requestAdjustments') or []])  # 서버별 · 브로커 순서 유지
    if r.get('interpretationCheck'):
        out['interpretationCheck'] = r['interpretationCheck']
    if r.get('selection'):
        out['selection'] = r['selection']
    return out


def neighborhood(args):
    r = _call(JANGNYANG, 'create_neighborhood_scenario', args)
    if '_http5xx' in r:
        return dict(kind='ERROR', message=r['_http5xx'])
    if r.get('toolError'):
        return dict(kind='ERROR', message=_error_text(r))
    state = r.get('state')
    if state == 'NEEDS_CHOICE':
        return dict(kind='NEEDS_CHOICE', choices=r.get('choices', []))
    if state in ('NEEDS_INPUT', 'NEEDS_REGION'):
        return dict(kind='NEEDS_INPUT', missing=r.get('missingInputs') or ['regionId'], message=r.get('message'))
    if state == 'UNCONFIRMED':
        decisions = {}
        for group in (r.get('decisionRoles') or {}).values():
            decisions.update(group)
        return dict(kind='UNCONFIRMED', decisions=decisions, message=r.get('message'))
    return dict(kind='ERROR', message=r.get('message') or f'알 수 없는 state: {state}')
