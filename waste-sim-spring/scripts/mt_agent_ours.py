"""제안 시스템 에이전트(C). LLM 은 발화를 공통 요구로 옮기고 서버가 낸 항목을 질문 문장으로 옮기기만 한다.

에이전트 공통 계약(Task 6·7 도 따름):
  step(dialog) -> Action
  Dialog = {case, turns: [{role: 'user'|'agent'|'tool', text?, action?, observation?}]}
  Action = {kind: ASK|CALL|READY|ADJUST|REFUSE|ERROR, question?, serverAspects?, call?, outcome?}
C 는 도구를 step 안에서 부르고, 그 걸음에 부른 도구를 Action['calls'] = [{tool, args, observation}] 로 남긴다.
NEEDS_CHOICE 질문에는 기본값 목록을 보였다는 표시로 Action['offered'] = serverAspects 를 붙인다.
드라이버는 사례마다 새 인스턴스를 만든다(재시도 · 조정 · 고른 서버 · 대기 중인 키를 인스턴스에 둔다).
"""
import json
import re

import mt_cases
import mt_llm
import mt_tools
from run_feedback_retry import ASK as RETRY
from run_requirement_model_evaluation import SYSTEM, profile, schema
from run_self_check_baseline import to_raw

JANG = 'waste-collection-sim'
TEMP = 0.5
FIELDS = r'regionId|simulationDuration|timeResolution|requiredOutputs|(?:constraints|preferences)\.[^:]+'
ASK_SYSTEM = ('시뮬레이션 시스템이 사용자에게 물어야 할 내용을 받는다. 사용자가 바로 답할 수 있는 짧은 한국어 질문 한 문장으로 옮겨라. '
              '받은 항목을 모두 묻고, 없는 항목을 더하지 않는다. 기본값이 있으면 그 값을 보이고 그대로 쓸지 묻는다.')
VALUES_SYSTEM = ('시스템이 아래 결정들을 물었고 사용자가 답했다. 사용자가 답에서 값을 직접 말한 결정만 그 값을 넣고, '
                 '말하지 않았거나 "그대로" · "기본값으로" 처럼 넘긴 결정은 null 로 둔다. '
                 '사용자가 기본값을 받아들이면 그 결정은 null 로 둔다(값 칸에 출처 낱말을 넣지 않는다).')
CORRECT_SYSTEM = ('사용자가 확인 화면의 설정을 거절하며 고칠 점을 말했다. 아래 결정 가운데 사용자가 값을 직접 말한 것만 '
                  '그 값을 넣고, 말하지 않은 결정은 null 로 둔다. '
                  '사용자가 기본값을 받아들이면 그 결정은 null 로 둔다(값 칸에 출처 낱말을 넣지 않는다).')
CHOOSE_SYSTEM = '시스템이 후보 시뮬레이터 중 하나를 고르라고 물었고 사용자가 답했다. 사용자의 답에 맞는 serverId 하나를 고른다.'


def block_aspects(message):
    """차단 메시지 → 항목 이름. '근거 검사(GUARD): 막힘1; 막힘2' 의 막힘마다 앞머리 칸 이름을 뽑는다.
    '사용자가 말한 [..]' 는 빠진 구절마다: '간격으로·단위로' → timeResolution, 수+시간 단위 → simulationDuration,
    그 밖 → requiredOutputs."""
    # ponytail: 구절 안의 '; ' 나 새 메시지 형식은 놓친다. 브로커가 칸 이름을 따로 주면 그것으로 바꾼다.
    out = []
    for part in message.split(': ', 1)[-1].split('; '):
        m = re.match(rf'({FIELDS})[:\s]', part)
        if m:
            out.append(m.group(1).strip())
        elif part.startswith('사용자가 말한 ['):
            for said in part[len('사용자가 말한 ['):part.find(']')].split(', '):
                if re.search('간격으로|단위로', said):
                    out.append('timeResolution')
                elif re.search(r'\d\s*(초|분|시간|일|주|달|개월)', said):
                    out.append('simulationDuration')
                else:
                    out.append('requiredOutputs')
    return list(dict.fromkeys(out))


def _num(x):
    if isinstance(x, str):
        try:
            x = float(x.strip())
        except ValueError:
            return x
    return int(x) if isinstance(x, float) and x.is_integer() else x


def scope_option(v, options, default=None):
    """'실행 범위' 답을 선택지로 옮긴다. "가정" · "가상" → ASSUMED_BLOCK, "지도" · "블록" → PUBLIC_MAP_BLOCK,
    "그대로" · "기본" · DEFAULT → 그 선택지의 기본값(지역 미확정이면 ASSUMED_BLOCK, 지도 블록이면 PUBLIC_MAP_BLOCK).
    두 쪽 말이 함께 있거나("가정 말고 지도 블록으로") 알아볼 수 없거나 선택지 밖이면 None — 다시 묻게 한다."""
    text, up = str(v), str(v).upper()
    assumed = any(w in text for w in ('가정', '가상')) or 'ASSUMED' in up
    mapped = '지도' in text or 'MAP' in up or '블록' in text and not assumed
    as_default = any(w in text for w in ('그대로', '기본')) or 'DEFAULT' in up
    if assumed and (mapped or as_default and default != 'ASSUMED_BLOCK'):
        return None
    pick = 'ASSUMED_BLOCK' if assumed else 'PUBLIC_MAP_BLOCK' if mapped else default if as_default else None
    return pick if pick in options else None


def fit(t, v):
    """추출한 값을 서버 템플릿에 맞춘다(숫자 문자열은 수로). 맞지 않으면 None — 기본값 동의로 본다
    ('MODEL_DEFAULT' · '기본값' · 범위 밖 · 선택지 밖). 템플릿에 없는 키는 그대로 둔다(서버가 판정한다)."""
    if t is None or v is None:
        return v
    vt = t['valueType']
    if vt in ('INTEGER', 'NUMBER'):
        v = _num(v)
    elif vt == 'INTEGER_LIST' and isinstance(v, list):
        v = [_num(x) for x in v]
    if vt == 'INTEGER' and not isinstance(v, int) or vt == 'INTEGER_LIST' and not all(isinstance(x, int) for x in v):
        return None
    if vt == 'STRING' and (not isinstance(v, str) or t.get('allowed') and v not in t['allowed']):
        return None
    return v if mt_cases._fits(t, v) else None


class OursAgent:
    name = 'ours'

    def __init__(self, model, broker=mt_tools.broker, neighborhood=mt_tools.neighborhood, llm=mt_llm.chat_json,
                 build=mt_tools.build_scenario):
        self.model, self.broker, self.neighborhood, self.llm, self.build = model, broker, neighborhood, llm, build
        self.profile, self.selection, self.last_adjust, self.sid = None, None, None, None
        self.tpl = {(sid, t['answerKey']): t for sid, items in mt_cases.templates().items() for t in items}
        self.defaults = {k: t.get('defaultValue') for k, t in self.tpl.items()}
        self.pending = None  # ('requery'|'choose'|'decision', 자료)
        self.values, self.origins, self.evidence = {}, {}, {}
        self.value_replies = set()  # 결정 질문의 답으로 읽은 사용자 턴의 번호(확인 화면의 고침은 요구일 수 있어 넣지 않는다) — 브로커의 '말한 수 누락' 검사에 보내지 않는다
        self.ready_keys = None  # 마지막 READY 시나리오의 결정 키. READY 뒤 사용자 턴(거절)에서 고친 값을 읽는다

    # ── 한 걸음 ──
    def step(self, dialog):
        self.case, self.calls = dialog['case'], []
        self.users = [t['text'] for t in dialog['turns'] if t['role'] == 'user']
        self.turns = dialog['turns']
        pending, self.pending = self.pending, None
        if self.ready_keys and dialog['turns'][-1]['role'] == 'user':  # 확인 화면 거절: 고친 값을 읽고 처음부터
            keys, self.ready_keys = self.ready_keys, None
            self._corrected(keys)
            return self._query()
        if pending and dialog['turns'][-1]['role'] == 'user':
            kind, data = pending
            if kind == 'choose':
                return self._chosen(data)
            if kind == 'decision':
                return self._decided(data)
        return self._query()

    def _transcript(self):
        """추출기에 줄 대화. 거절("상관없어")이 보이도록 질문까지 담되, 결정값으로 읽은 답과 그 질문은 뺀다
        (요구는 요구 수준의 턴에서만 만든다. 결정값은 values 로 따로 넘긴다)."""
        lines, i = [], -1
        for t in self.turns:
            if t['role'] == 'user':
                i += 1
                if i in self.value_replies:
                    if lines and lines[-1][1] == 'q':
                        lines.pop()
                    continue
                lines.append((f"사용자: {t['text']}", 'u'))
            elif t.get('text') or (t.get('action') or {}).get('question'):
                lines.append((f"질문: {t.get('text') or t['action']['question']}", 'q'))
        return '\n'.join(x for x, _ in lines)

    def _said(self):
        """브로커에 보낼 사용자 발화. 결정 질문에 답해 결정값으로 넘긴 턴은 요구 조건이 아니므로 뺀다."""
        return [u for i, u in enumerate(self.users) if i not in self.value_replies]

    def _act(self, **action):
        action['calls'] = self.calls
        return action

    def _tool(self, name, fn, *args):
        obs = fn(*args)
        self.calls.append(dict(tool=name, args=list(args), observation=obs))
        return obs

    def _ask(self, aspects, content, pending, **extra):
        q = self.llm(self.model, ASK_SYSTEM, json.dumps(content, ensure_ascii=False),
                     dict(type='object', required=['question'], properties=dict(question=dict(type='string'))), TEMP)
        self.pending = pending
        return self._act(kind='ASK', question=q['question'], serverAspects=aspects, **extra)

    # ── 브로커 ──
    def _query(self):
        text = '\n'.join(self.users)
        self.transcript = self._transcript()
        self.profile = profile(self.llm(self.model, SYSTEM, self.transcript, schema(), TEMP))
        r = self._tool('find_simulators', self.broker, self.profile, self._said())
        if r['kind'] == 'BLOCKED':  # 서버 메시지만으로 한 번 고친다
            ask = RETRY.format(utterance=self.transcript, message=r['message'],
                               interpretation=json.dumps(to_raw(self.profile), ensure_ascii=False))
            self.profile = profile(self.llm(self.model, SYSTEM, ask, schema(), TEMP))
            r = self._tool('find_simulators', self.broker, self.profile, self._said())
        if r['kind'] == 'ERROR':  # 살아 있는 서버의 5xx: 한 번 다시 부른다
            r = self._tool('find_simulators', self.broker, self.profile, self._said())
        if r.get('selection'):
            self.selection = r['selection']
        kind = r['kind']
        if kind == 'BLOCKED':
            return self._ask(block_aspects(r['message']), dict(message=r['message']), ('requery', None))
        if kind == 'ERROR':  # 다시 불러도 5xx: 사례만 ERROR 로 끝낸다
            return self._act(kind='ERROR', message=r['message'])
        if kind == 'NONE':
            return self._act(kind='REFUSE')
        if kind == 'CHOOSE':
            return self._ask(['choose'], dict(choose=r['serverIds']), ('choose', r['serverIds']))
        if kind == 'ADJUST':
            # 브로커가 먼저 제안한 서버(조정 목록의 첫 serverId)의 조정만 묻는다
            first = r['adjustments'][0].get('serverId') if r['adjustments'] else None
            items = [a for a in r['adjustments'] if a.get('serverId') == first]
            sig = json.dumps([r.get('interpretationCheck'), items], ensure_ascii=False, sort_keys=True)
            if sig == self.last_adjust:
                return self._act(kind='ADJUST')
            self.last_adjust = sig
            if r.get('interpretationCheck'):
                return self._ask(['requiredOutputs'], dict(interpretationCheck=r['interpretationCheck']), ('requery', None))
            aspects = list(dict.fromkeys(f"adjust:{a['axis']}" for a in items))
            return self._ask(aspects, dict(serverId=first, adjustments=items), ('requery', None))
        return self._server(r['serverIds'][0])  # MATCH

    def _server(self, sid):
        if sid in mt_tools.PORTS:  # waste-collection-sim = create_neighborhood_scenario, 형제 = build_scenario
            self.sid = sid
            return self._scenario()
        return self._act(kind='READY', outcome=dict(serverId=sid, requirements=self.profile['requirements'], decisions={}))

    def _chosen(self, ids):
        got = self.llm(self.model, CHOOSE_SYSTEM, f'후보: {ids}\n\n사용자 답: {self.users[-1]}',
                       dict(type='object', required=['serverId'], properties=dict(serverId=dict(type='string', enum=ids))),
                       TEMP)
        return self._server(got['serverId'])

    # ── 시나리오 구성: 생활폐기물 수거 · 형제 시뮬레이터 ──
    def _scenario(self):
        args = dict(request=self.case['utterance'], requirements=self.profile['requirements'], userUtterances=self.users)
        # 선택 증명은 그 서버를 고른 MATCH 의 것만 넘긴다(형제 서버는 다른 서버의 selection 을 거절한다)
        if self.selection and (self.sid == JANG or self.selection.get('serverId') == self.sid):
            args['selection'] = self.selection
        for k, v in (('values', self.values), ('origins', self.origins), ('evidence', self.evidence)):
            if v:
                args[k] = dict(v)
        for _ in range(2):  # ERROR 관찰이면 같은 호출을 한 번 더(A · B 의 재시도 · 브로커 재질의와 같은 기회)
            if self.sid == JANG:
                r = self._tool('create_neighborhood_scenario', self.neighborhood, args)
            else:
                r = self._tool('build_scenario', self.build, mt_tools.PORTS[self.sid], args)
            if r['kind'] == 'ERROR' and self._pin_stated(r.get('message') or ''):
                args['values'], args['origins'], args['evidence'] = dict(self.values), dict(self.origins), dict(self.evidence)
                continue
            if r['kind'] != 'ERROR':
                break
        if r['kind'] == 'UNCONFIRMED':
            self.ready_keys = list(r.get('decisions') or {})
            return self._act(kind='READY', outcome=dict(serverId=self.sid, requirements=self.profile['requirements'],
                                                       decisions=r.get('decisions', {}), scenarioId=r.get('scenarioId')))
        if r['kind'] == 'NEEDS_CHOICE':
            keys = [c['answerKey'] for c in r['choices']]
            return self._ask([f'decision:{k}' for k in keys], dict(choices=r['choices']), ('decision', r['choices']),
                             offered=[f'decision:{k}' for k in keys])
        if r['kind'] == 'NEEDS_INPUT':
            items = [m if isinstance(m, dict) else dict(answerKey=m) for m in r['missing']]
            aspects = ['regionId' if i.get('answerKey') == 'regionId' else f"decision:{i.get('answerKey')}" for i in items]
            pending = ('requery', None) if 'regionId' in aspects else ('decision', items)  # 지역은 요구부터 다시 만든다
            return self._ask(aspects, dict(missing=items, message=r.get('message')), pending)
        return self._act(kind='ERROR', message=r.get('message'))

    def _pin_stated(self, message):
        """'constraints.K: 요청과 실제 설정 불일치' 이면 사용자가 말한 제약값을 결정 K 에 넣는다.
        서버가 이미 말한 제약을 다시 묻고 기본값을 받아 생긴 어긋남이다. 수 제약이 하나일 때만 고친다."""
        m = re.match(r'constraints\.(\w+): 요청과 실제 설정 불일치', message)
        cons = [c for c in self.profile['requirements'].get('constraints') or []
                if isinstance(c, dict) and isinstance(c.get('value'), (int, float)) and not isinstance(c.get('value'), bool)]
        if not m or len(cons) != 1:  # ponytail: 수 제약이 여럿이면 어느 것인지 몰라 고치지 않는다
            return False
        k, v = m.group(1), fit(self.tpl.get((self.sid, m.group(1))), cons[0]['value'])
        if v is None or self.values.get(k) == v:
            return False
        ev = (self.profile['requirements'].get('evidence') or {}).get(f"constraints.{cons[0].get('name')}")
        self.values[k], self.origins[k], self.evidence[k] = v, 'USER', ev or self.users[0]
        return True

    def _corrected(self, keys):
        reply = self.users[-1]
        sch = dict(type='object', required=['values'], properties=dict(values=dict(
            type='object', required=keys,
            properties={k: dict(type=['string', 'number', 'boolean', 'array', 'null']) for k in keys})))
        got = self.llm(self.model, CORRECT_SYSTEM, f'결정: {json.dumps(keys)}\n\n사용자 답: {reply}', sch, TEMP)['values']
        for k in keys:  # 말하지 않았거나 템플릿에 맞지 않는 값의 키는 이전 값을 그대로 둔다
            if k == 'regionBasis':  # 템플릿 밖 선택지: 알아볼 수 없으면(예: 지역 이름) 앞선 동의를 지워 서버가 다시 묻게 한다
                v = scope_option(got.get(k), ['PUBLIC_MAP_BLOCK', 'ASSUMED_BLOCK'])
                if v is None:
                    self.values.pop(k, None), self.origins.pop(k, None), self.evidence.pop(k, None)
                    continue
                self.values[k], self.origins[k], self.evidence[k] = v, 'USER', reply
                continue
            v = fit(self.tpl.get((self.sid, k)), got.get(k))
            if v is not None:
                self.values[k], self.origins[k], self.evidence[k] = v, 'USER', reply

    def _decided(self, items):
        keys, reply = [i['answerKey'] for i in items], self.users[-1]
        self.value_replies.add(len(self.users) - 1)
        sch = dict(type='object', required=['values'], properties=dict(values=dict(
            type='object', required=keys,
            properties={k: dict(type=['string', 'number', 'boolean', 'array', 'null']) for k in keys})))
        got = self.llm(self.model, VALUES_SYSTEM,
                       f'결정: {json.dumps(items, ensure_ascii=False)}\n\n사용자 답: {reply}', sch, TEMP)['values']
        options = {i['answerKey']: i['options'] for i in items if i.get('options')}  # 템플릿 없는 선택지(실행 범위)
        defaults = {i['answerKey']: i.get('defaultValue') for i in items if i.get('options')}
        for k in keys:
            v = fit(self.tpl.get((self.sid, k)), got.get(k))
            if k in options and v is not None and v not in options[k]:
                v = scope_option(v, options[k], defaults[k])
                if v is None:
                    continue  # 알아볼 수 없는 답은 값도 동의도 두지 않는다 — 서버가 다시 묻는다(조용히 기본값으로 두지 않는다)
            if v is not None:
                self.values[k], self.origins[k] = v, 'USER'
            elif self.sid != JANG and self.defaults.get((self.sid, k)) is not None:
                # 형제 서버는 기본값을 받아들인 결정도 values 에 MODEL_DEFAULT 로 넣으라고 한다(서버 차단 메시지)
                self.values[k], self.origins[k] = self.defaults[(self.sid, k)], 'MODEL_DEFAULT'
            self.evidence[k] = reply  # 값의 근거이자, null 이면 기본값 동의 구절
        return self._scenario()
