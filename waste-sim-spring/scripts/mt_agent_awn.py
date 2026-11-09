"""AwN 기준선 에이전트(A). Ask-when-Needed(Wang et al., EMNLP 2025)의 지시 기반 충분성 판단을 한국어로 옮긴다.

매 걸음 LLM 이 반성(의도가 분명한가 · 정보가 충분한가 · 잘못된 정보가 있는가 · 도구 범위 밖인가)한 뒤
ASK · CALL_BROKER · CALL_SCENARIO · CALL_BUILD · READY · REFUSE 가운데 하나를 낸다. 도구는 step 안에서 부르고
관찰은 에이전트 자신의 기록에 남겨 다음 걸음 프롬프트로 준다. 브로커는 사용자 발화 없이(근거 검사 없이) 부른다.
계약은 mt_agent_ours 와 같다. serverAspects · offered 는 붙이지 않는다.
"""
import json

import mt_llm
import mt_tools

JANG = 'waste-collection-sim'
TEMP = 0.5
INSTRUCTION = """너는 사용자의 요청을 받아 시뮬레이션 도구를 호출하는 에이전트다.
도구를 호출하기 전에 매 걸음 다음을 반성하라.
- 사용자의 의도가 분명한가? 사용자가 다음 처리에 충분한 정보를 주었는가?
- 빠진 정보: 도구 호출에 필요한데 사용자가 말하지 않은 정보가 있는가?
- 잘못된 정보: 사용자가 준 정보 가운데 잘못되었거나 유효하지 않은 값(범위 밖, 모순, 없는 대상)이 있는가?
- 도구 범위: 요청이 도구가 할 수 있는 범위를 넘는가?
반성한 결과에 따라 다음 중 하나만 한다.
- ASK: 빠진 정보가 있거나 의도가 모호하면 사용자에게 짧은 한국어 질문 한 문장으로 묻는다. 잘못된 정보는 바로잡아 달라고 묻는다.
- REFUSE: 요청이 도구 범위 밖이면 수행할 수 없다고 말한다.
- CALL_BROKER: 정보가 충분하면 find_simulators 를 부른다. profile 에 {domain, spatialScale?, requirements{...}} 를 넣는다.
- CALL_SCENARIO: 생활폐기물 수거 시뮬레이터(waste-collection-sim)이면 create_neighborhood_scenario 를 부른다. profile 의 requirements 와 values{답변키: 값} 을 넣는다.
- CALL_BUILD: 그 밖의 시뮬레이터(bukgu-district-waste-sim · pohang-parking-sim · pohang-counter-sim)이면 그 시뮬레이터의 build_scenario 를 부른다. serverId 와 profile 의 requirements, values{답변키: 값} 을 넣는다.
- READY: 도구 결과로 실행 준비가 끝났으면 serverId 에 고른 시뮬레이터를 넣는다.
정보가 충분할 때에만 도구를 호출한다. 도구 결과는 대화 기록의 '도구' 줄로 주어지며, 그 결과를 보고 다음 행동을 정한다.
thought 에 반성 내용을 짧게 적는다. 쓰지 않는 칸은 null 로 둔다.

# 도구 설명
"""
NULLABLE = dict(type=['string', 'null'])
SCHEMA = dict(type='object', required=['thought', 'action', 'question', 'profile', 'serverId', 'values'], properties=dict(
    thought=dict(type='string'),
    action=dict(type='string', enum=['ASK', 'CALL_BROKER', 'CALL_SCENARIO', 'CALL_BUILD', 'READY', 'REFUSE']),
    question=NULLABLE, profile=dict(type=['object', 'null']), serverId=NULLABLE, values=dict(type=['object', 'null'])))


def dumps(v):
    return json.dumps(v, ensure_ascii=False)


class AwnAgent:
    name = 'awn'

    def __init__(self, model, broker=mt_tools.broker, neighborhood=mt_tools.neighborhood, llm=mt_llm.chat_json,
                 build=mt_tools.build_scenario):
        self.model, self.broker, self.neighborhood, self.llm, self.build = model, broker, neighborhood, llm, build
        self.system, self.log, self.seen = None, [], 0
        self.found, self.scenario, self.sid = None, None, JANG  # 마지막 성공 호출: (profile, serverIds) · UNCONFIRMED outcome

    def step(self, dialog):
        if self.system is None:
            self.system = INSTRUCTION + mt_tools.tool_docs()
        # 앞 대화의 어시스턴트 턴(text 가 있는 agent 턴)도 대화에 보이는 그대로 넣는다(C 와 같은 정보)
        said = [f"사용자: {t['text']}" if t['role'] == 'user' else f"에이전트(앞선 대화): {t['text']}"
                for t in dialog['turns'] if t['role'] == 'user' or (t['role'] == 'agent' and t.get('text'))]
        self.log += said[self.seen:]
        self.seen = len(said)
        out = self.llm(self.model, self.system, '\n'.join(self.log), SCHEMA, TEMP)
        act, profile = out['action'], out.get('profile') or {}
        if act == 'ASK' and not (out.get('question') or '').strip():
            # 빈 질문은 사용자에게 보내지 않는다. 오류 관찰로 남기고 다시 걸음(드라이버 행동 상한에 든다)
            self.log.append('도구 ask_user → {"kind": "ERROR", "message": "질문이 비어 있음"}')
            return dict(kind='CALL', call=None, calls=[])
        if act == 'ASK':
            self.log.append(f"에이전트: {out.get('question')}")
            return dict(kind='ASK', question=out.get('question'), calls=[])
        if act == 'REFUSE':
            self.log.append('에이전트: 수행할 수 없는 요청입니다.')
            return dict(kind='REFUSE', calls=[])
        if act == 'CALL_BROKER':
            return self._call('find_simulators', self.broker, profile, None)
        if act == 'CALL_SCENARIO':
            args = dict(request=dialog['case']['utterance'], requirements=profile.get('requirements', {}),
                        values=out.get('values') or {})
            args['origins'] = dict.fromkeys(args['values'], 'USER')  # 컨트롤러 결정: 넘기는 값은 모두 USER(발화 · 근거 없음 → NOT_CHECKED)
            return self._call('create_neighborhood_scenario', self.neighborhood, args)
        if act == 'CALL_BUILD':  # 포트를 모르는 serverId 는 래퍼가 ERROR 관찰로 돌려준다
            sid = out.get('serverId')
            args = dict(request=dialog['case']['utterance'], requirements=profile.get('requirements', {}),
                        values=out.get('values') or {})
            args['origins'] = dict.fromkeys(args['values'], 'USER')
            self.sid = sid
            return self._call('build_scenario', self.build, mt_tools.PORTS.get(sid), args)
        return dict(kind='READY', outcome=self._outcome(out.get('serverId'), profile), calls=[])

    def _call(self, tool, fn, *args):
        obs = fn(*args)
        self.log.append(f'도구 {tool}({dumps(list(args))}) → {dumps(obs)}')
        if obs['kind'] in ('MATCH', 'CHOOSE'):
            self.found = (args[0], obs['serverIds'])
        if obs['kind'] == 'UNCONFIRMED':
            sid = JANG if tool == 'create_neighborhood_scenario' else self.sid
            self.scenario = dict(serverId=sid, requirements=args[-1]['requirements'], decisions=obs.get('decisions', {}),
                                 scenarioId=obs.get('scenarioId'))
        call = dict(tool=tool, args=list(args))
        return dict(kind='CALL', call=call, calls=[dict(call, observation=obs)])

    def _outcome(self, sid, profile):
        if self.scenario and sid in (self.scenario['serverId'], None):
            return self.scenario
        if self.found:
            prof, ids = self.found
            return dict(serverId=sid if sid in ids else ids[0], requirements=prof.get('requirements', {}), decisions={})
        return dict(serverId=sid, requirements=profile.get('requirements', {}), decisions={})
