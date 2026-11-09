"""평가용 서버 도구 래퍼. 에이전트는 읽기 · 구성 도구만 부른다.
승인 · 실행 래퍼(scenario_status · confirm · run)는 드라이버의 READY 뒤 단계만 부른다."""
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request

import demo_requirement_flow
import mt_cases

BROKER, JANGNYANG = 8089, 8090
PORTS = {'waste-collection-sim': 8090, 'bukgu-district-waste-sim': 8091, 'pohang-parking-sim': 8092,
         'pohang-counter-sim': 8093}
RUN_TIMEOUT = 1800  # 반복 30회 실행은 몇 분 걸릴 수 있다
tool = demo_requirement_flow.tool  # 테스트가 바꿔 끼운다

REQUIREMENTS_DOC = """find_simulators 의 requirements (공통 요구 스키마, 모든 필드 선택. 사용자가 말하지 않은 값은 넣지 않는다):
- regionId: 문자열. 지역명은 사용자 말 그대로('아무 동네' 처럼 지역을 정하지 않았으면 넣지 않는다)
- simulationDuration: 전체 실행 기간 / timeResolution: 결과를 보는 시간 간격. 서로 바꾸지 않는다.
  둘 다 {value: 0 초과 숫자, unit: second|minute|hour|day|week}, 사용자가 말한 단위를 그대로 쓴다
- requiredOutputs: 사용자가 보고 싶다고 말한 결과를 사용자 말 그대로 적은 문자열 목록(예: "평균 민원 수")
- constraints / preferences: [{name, value, unit}] 사용자가 말한 수치 조건. name 은 항목을 가리키는 사용자 말(숫자 · 단위 제외),
  value 는 수, unit 은 숫자 뒤에 쓴 단위말(없으면 null). "가능하면" · "좋겠어" 로 말한 것은 preferences, 그 밖은 constraints
- evidence: {필드명: 그 값을 말한 사용자 원문}
find_simulators 최상위: domain, spatialScale, environmentConditions, objective, comparisonAxes, population
- domain 코드: 쓰레기 · 폐기물 수거 = waste-collection, 공영주차 = public-parking, 민원 창구 = civil-service-counter, 시내버스 = public-bus
- spatialScale 어휘: 블록 · 원룸촌 = '한 블록', 동 전체 · 행정동 전체 = '행정동', 도심 = '도심', 민원실 한 곳 = '민원실'
  (사용자가 규모를 말했을 때만. 지역 · 도메인 이름만으로 짐작하지 않는다)"""
BUILD_DOC = """build_scenario (waste-collection-sim 이 아닌 시뮬레이터: bukgu-district-waste-sim · pohang-parking-sim · pohang-counter-sim)
- 인수: serverId, requirements(find_simulators 와 같은 공통 요구), values{답변키: 값}
- 아래 결정 목록의 답변키로 승인 전 시나리오를 만든다. 기간은 values.days(없으면 requirements.simulationDuration, 그것도 없으면 기본값)로 한 번 돈다.
- 카드가 선언하지 않은 요구 칸(예: 형제 시뮬레이터의 timeResolution)은 거절된다
- 결과: UNCONFIRMED(만들어짐, scenarioId) · NEEDS_INPUT(값이 빠진 결정의 답변키 목록) · ERROR(오류 메시지)"""


class ServerDown(Exception):
    pass


def _alive(port):
    """살아 있나. health 가 404 면 루트를 본다. 어떤 HTTP 응답이든 살아 있는 것이다."""
    for path in ('/actuator/health', '/'):
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{port}{path}', timeout=5).close()
            return True
        except urllib.error.HTTPError as e:
            e.close()
            if e.code != 404:
                return True
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
            return False
    return True  # 두 경로 모두 404 = 응답은 했다


def _timed_out(e):
    return isinstance(e, TimeoutError) or isinstance(getattr(e, 'reason', None), TimeoutError)


def _call(port, name, args, **kw):
    """살아 있는 서버의 5xx · 4xx · JSON-RPC 오류 응답은 {'_http5xx': 메시지} 로 돌려준다(호출한 쪽이 ERROR 관찰로 바꾼다)."""
    try:
        return tool(port, name, args, **kw)
    except (KeyError, IndexError, ValueError) as e:  # JSON-RPC error 응답: result 가 없다(demo_requirement_flow.tool)
        return {'_http5xx': f'포트 {port} {name}: JSON-RPC 오류 응답(결과 없음): {e!r}'}
    except urllib.error.HTTPError as e:
        if e.code >= 500:
            try:
                body = e.read().decode('utf-8', 'replace')[:200]
            except Exception:
                body = ''
            e.close()
            if not _alive(port):
                raise ServerDown(f'포트 {port} 서버 오류 HTTP {e.code}, 응답 없음') from e
            return {'_http5xx': f'HTTP {e.code}: {body}'}
        try:
            body = e.read().decode('utf-8', 'replace')[:200]
        except Exception:
            body = ''
        e.close()
        return {'_http5xx': f'포트 {port} {name}: HTTP {e.code}: {body}'}  # 4xx: 대개 잘못된 인수
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        if _timed_out(e) and _alive(port):  # 살아 있는 서버가 이 호출에만 늦었다: 5xx 처럼 ERROR 관찰
            return {'_http5xx': f'응답 시간 초과: {e}'}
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
    out += ['', REQUIREMENTS_DOC, '', BUILD_DOC]
    for sid, items in mt_cases.templates().items():
        out.append(f'\n## {sid} 결정 목록')
        for t in items:
            if t.get('allowed'):
                rng = '선택지 ' + '/'.join(map(str, t['allowed']))
            elif t.get('min') is None and t.get('max') is None:
                rng = t['valueType']  # 범위가 없는 값: 'None~None' 대신 값 형식
            else:
                rng = f"{t.get('min') if t.get('min') is not None else ''}~{t.get('max') if t.get('max') is not None else ''}"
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
    # matches 는 도메인이 닿은 후보 전부(서버 id 순)라 요청을 그대로 받는 서버가 아닐 수 있다.
    # 브로커가 고른 서버: MATCH 는 recommended 하나, CHOOSE 는 candidates. 그 밖에는 matches 그대로.
    if r.get('verdict') == 'MATCH' and r.get('recommended'):
        ids = [r['recommended']['serverId']]
    elif r.get('verdict') == 'CHOOSE' and r.get('candidates'):
        ids = [c['serverId'] for c in r['candidates']]
    else:
        ids = [m['serverId'] for m in matches]
    out = dict(kind=KINDS.get(r.get('verdict'), 'NONE'), serverIds=ids,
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
    if state in ('UNCONFIRMED', 'CONFIRMED', 'EXECUTED'):  # 같은 설정 = 같은 scenarioId. 앞선 실행분도 다시 확인하면 돈다
        # state 는 넘기지 않는다: 앞선 방식이 같은 설정을 승인 · 실행했는지가 새어 나간다(드라이버는 상태를 직접 읽는다)
        return dict(kind='UNCONFIRMED', decisions=decisions(r), message=r.get('message'), scenarioId=r.get('scenarioId'))
    return dict(kind='ERROR', message=r.get('message') or f'알 수 없는 state: {state}')


def decisions(view):
    """응답 · 확인 화면에서 결정 값: decisionRoles 묶음 전부 + 지역 칸의 '실행 범위'(regionBasis, 지도 블록에만 있음)."""
    out = {}
    for group in (view.get('decisionRoles') or {}).values():
        out.update(group)
    for region in (view.get('region'), (view.get('validation') or {}).get('region')):
        if isinstance(region, dict) and region.get('regionBasis'):
            out['regionBasis'] = region['regionBasis']
    return out


SIBLINGS = {p: s for s, p in PORTS.items() if p != JANGNYANG}
DAYS = dict(day=1, week=7)
MISSING = re.compile(r'물어야 할 결정 (\w+) — (.*)')


def _days(sid, args):
    """실험 변수 days 의 값 하나: values.days → requirements.simulationDuration(일 · 주) → 템플릿 기본값."""
    values = args.get('values') or {}
    if values.get('days') is not None:
        return values['days']
    dur = (args.get('requirements') or {}).get('simulationDuration') or {}
    if isinstance(dur, dict) and isinstance(dur.get('value'), (int, float)) and dur.get('unit') in DAYS:
        return math.ceil(dur['value'] * DAYS[dur['unit']])
    return next(t.get('defaultValue') for t in mt_cases.templates()[sid] if t['answerKey'] == 'days')


def build_scenario(port, args):
    """형제 시뮬레이터(8091~8093)의 build_scenario. 기간(days)을 값 하나짜리 실험 변수로 넣는다(waste-collection-sim 과 같은 단일 실행).
    관찰 kind: NEEDS_INPUT(missing=[{answerKey, question}]) · UNCONFIRMED(scenarioId, decisions) · ERROR(message)."""
    sid = SIBLINGS.get(port)
    if sid is None:
        return dict(kind='ERROR', message=f'형제 시뮬레이터 포트가 아님: {port}')
    call = dict(args)
    values = dict(call.get('values') or {})
    days = _days(sid, call)
    values.pop('days', None)
    call.update(values=values, variableAnswerKey='days', variableValues=[days])
    # 서버는 observations 에 없는 requiredOutputs 를 '관측 설정 누락' 으로 막는다. 카드가 선언한 결과를 모두 관측한다
    call.setdefault('observations', mt_cases.card(sid)['capabilities']['outputs'])
    r = _call(port, 'build_scenario', call)
    if '_http5xx' in r:
        return dict(kind='ERROR', message=r['_http5xx'])
    if r.get('toolError'):
        return dict(kind='ERROR', message=_error_text(r))
    state = r.get('state')
    if r.get('valid') and state in ('UNCONFIRMED', 'CONFIRMED', 'EXECUTED'):
        return dict(kind='UNCONFIRMED', decisions=dict(values, days=days), scenarioId=r.get('scenarioId'))  # state 는 숨김
    missing = {}
    for b in r.get('blocks') or []:  # 실행 설정마다 같은 결정이 되풀이된다
        m = MISSING.search(b)
        if m:
            missing.setdefault(m.group(1), dict(answerKey=m.group(1), question=m.group(2)))
    if missing:
        return dict(kind='NEEDS_INPUT', missing=list(missing.values()))
    errors = list(r.get('blocks') or []) + list((r.get('requirementReport') or {}).get('errors') or [])
    return dict(kind='ERROR', message='; '.join(errors) or f'시나리오가 검증되지 않음: state={state}')


# ── READY 뒤 단계(드라이버 전용): 이 컴퓨터의 시뮬레이터 서버만 ──
def _local(port):
    if port not in PORTS.values():
        raise ValueError(f'시뮬레이터 포트가 아님: {port}')


def _detail(port, scenarioId):
    """확인 화면이 읽는 시나리오 상세(GET /api/scenarios/{id}). 읽지 못하면 {'_http5xx': 메시지}(죽은 서버는 ServerDown)."""
    url = f'http://127.0.0.1:{port}/api/scenarios/{urllib.parse.quote(scenarioId)}'
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        e.close()
        return {'_http5xx': f'포트 {port} 시나리오 상세 HTTP {e.code}'}
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        if _timed_out(e) and _alive(port):
            return {'_http5xx': f'포트 {port} 시나리오 상세 응답 시간 초과: {e}'}
        raise ServerDown(f'포트 {port} 연결 실패: {e}') from e


def scenario_status(port, scenarioId):
    """형제 서버의 상태에는 decisionRoles 가 없어, 확인 화면이 보여 주는 결정 값(values)을 함께 싣는다."""
    _local(port)
    status = _call(port, 'get_scenario_status', dict(scenarioId=scenarioId))
    if port in SIBLINGS and isinstance(status, dict) and '_http5xx' not in status and not status.get('toolError'):
        detail = _detail(port, scenarioId)
        if '_http5xx' in detail:
            status['_http5xx'] = detail['_http5xx']
        elif detail.get('values') is not None:
            # 근거 검사를 통과한 실험 변수(days)는 values 에 없다 — 실행 설정에서 읽는다
            runs = [r.get('days') for r in detail.get('runs') or [] if isinstance(r, dict) and 'days' in r]
            status['values'] = dict({'days': runs} if runs else {}, **detail['values'])
    return status


def confirm(port, scenarioId):
    """확인 화면의 승인 버튼과 같은 요청. 사용자 시뮬레이터가 대조를 마쳤으므로 발화 · 해석 확인도 함께 보낸다.
    성공이면 {scenarioId, confirmToken, ...}, 서버가 거절하면 {errors: [...]}."""
    _local(port)
    url = f'http://127.0.0.1:{port}/api/scenarios/{urllib.parse.quote(scenarioId)}/confirm?spokenAcknowledged=true'
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=b'', method='POST'), timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', 'replace')
        e.close()
        if e.code >= 500 and not _alive(port):
            raise ServerDown(f'포트 {port} 승인 HTTP {e.code}, 응답 없음') from e
        try:
            return json.loads(body)
        except ValueError:
            return {'errors': [f'HTTP {e.code}: {body[:200]}']}
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        if _timed_out(e) and _alive(port):
            return {'errors': [f'포트 {port} 승인 응답 시간 초과: {e}']}
        raise ServerDown(f'포트 {port} 연결 실패: {e}') from e


def run(port, scenarioId, token):
    _local(port)
    return _call(port, 'run_scenario_by_token', dict(scenarioId=scenarioId, confirmToken=token), timeout=RUN_TIMEOUT)
