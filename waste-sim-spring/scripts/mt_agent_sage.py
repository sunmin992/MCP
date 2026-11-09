"""SAGE 기준선 에이전트(B). Suri 외, Structured Uncertainty guided Clarification for LLM Agents
(Findings of ACL 2026) 의 §4.1–4.2 · §5.2 · Algorithm 1 을 기준으로 한다(강화학습 제외).
구현 기준은 docs/superpowers/specs/2026-11-06-SAGE-원문-대조.md 이다.

후보 c = {id, serverId, domain, args{인수: 값 | '<UNK>'}}. 항목 a = (serverId, 인수).
믿음   π_c = m_c × Π_{θ∈args} p(θ)   p: 지정 1(현재 도메인 밖이면 0), 유한 미정 1/|D(t)|, 연속·무한 미정 ε
       m_c = (1/K) / (같은 도구 후보 수)  K = 살아 있는(빈 도메인 없는) 후보의 도구 수. Σ_c m_c = 1.
       완성 공간 위의 분포로 읽는다: 후보 c 의 완성 하나의 확률이 π_c 이다. 후보 하나여도 미정 인수가 있으면 π<1.
응답   질문 q 의 응답 r = A(q) 각 항목의 값. 후보 c 가 낼 수 있는 응답 집합 R_c 는 항목별 곱집합:
       다른 도구 → {NA}, 지정 → {v}, 미정 · args 에 없음 → 현재 도메인 전체. 응답 질량 Σ_r P(r) = 1(OTHER 없음, 도메인 전체 분할).
EVPI   E_r[max_c π_c(t|q,r)] = Σ_r max_{c: r∈R_c} w_c,  EVPI = 그 값 − max_c π_c   (w_c: 응답 하나와 겹치는 완성의 확률)
비용   Cost = λ Σ_{a∈A(q)} n(a).  Score = EVPI − Cost.  중단: max Score < α·max π (등호는 질문).
게이트 설정 필수(기본값 없음): tau_exec(§5.2: max π ≥ τ_exec 면 호출) · algorithm1(U = max_c(1−π_c) ≤ τ 면 호출.
       원문에 U(c) 정의가 없어 uncertainty='one_minus_pi' 를 명시해야 하며 보고용 실행에는 쓰지 않는다).
연속 EVPI 설정 필수: perfect_resolution(§5.2 Step 3 완전 해소: 대상 <UNK> 항목마다 유한은 |D_a|, 연속은 1/ε 를 곱한 뒤
       응답별 정규화 기대 최대값) · no_partition(비교용 자체 대안: 연속 항목은 응답이 나뉘지 않음).
"""
import itertools
import json
import math

import mt_cases
import mt_llm
import mt_tools

JANG = 'waste-collection-sim'
UNK = '<UNK>'
CONT = 'CONT'  # 연속 · 상한 없는 도메인
NA = ('NA',)  # 질문 항목의 도구가 아닌 후보의 응답
CELL = ('CONT_CELL',)  # no_partition 에서 연속 항목의 단일 응답 칸
TEMP = 0.5
PAPER = 'Suri et al., Structured Uncertainty guided Clarification for LLM Agents, Findings of ACL 2026, pp. 40811–40838'
DEFAULTS = dict(alpha=0.1, epsilon=1e-4, max_candidates=5, max_actions=20)  # α · ε 는 §7, 나머지 둘은 자체 설정
DEFAULTS['lambda'] = 0.5  # §7
GATES, MODES = ('tau_exec', 'algorithm1'), ('perfect_resolution', 'no_partition')
OPS = ['eq', 'ne', 'in', 'min', 'max']
# 사용자 결정 2026-11-06. 보고용 실행(Task 8 드라이버)이 넘긴다.
# τ_exec=1.0 은 조기 호출을 사실상 끄고 α 중단 규칙이 결정하게 한다(자체 설정). λ·α·ε 는 §7.
# 후보 상한 5 · 행동 한도 20 은 자체 설정. 후보 질량은 완성 공간 기준(결정 5: 후보 하나를 1로 정규화하지 않음).
REPORT_CONFIG = {'gate': dict(kind='tau_exec', threshold=1.0), 'continuous_mode': 'perfect_resolution',
                 'epsilon': 1e-4, 'lambda': 0.5, 'alpha': 0.1, 'max_candidates': 5, 'max_actions': 20,
                 'candidate_mass': 'completion_space'}
SOURCES = dict(gate_tau_exec='논문 §5.2 게이트, τ_exec 값은 사용자 결정(원문 수치 미확정)',
               gate_algorithm1='Algorithm 1 게이트, U 정의·τ 는 자체 설정(원문 U(c) 미정의, 보고용 아님)',
               mode_perfect_resolution='논문 §5.2 Step 3 완전 해소(연속 |D|=1/ε)',
               mode_no_partition='자체 대안(원문 아님)',
               alpha='논문 §7', epsilon='논문 §7', **{'lambda': '논문 §7'},
               max_candidates='자체 설정(생성 상한, 완성 공간 절단 아님)', max_actions='자체 설정',
               candidate_mass='자체 정규화 기준: 완성 공간 질량, m_c=(1/K)/같은 도구 후보 수')


class ConfigError(Exception):
    pass


def check_config(gate, config):
    if not isinstance(gate, dict) or gate.get('kind') not in GATES or \
            not isinstance(gate.get('threshold'), (int, float)) or isinstance(gate.get('threshold'), bool):
        raise ConfigError(f'조기 호출 게이트 설정이 없거나 잘못됨: {gate!r} (kind {GATES}, threshold 필수)')
    if gate['kind'] == 'algorithm1' and gate.get('uncertainty') != 'one_minus_pi':
        raise ConfigError('algorithm1 게이트는 U 정의(uncertainty=one_minus_pi)가 필요함')
    if (config or {}).get('continuous_mode') not in MODES:
        raise ConfigError(f'연속 공간 EVPI 근사(continuous_mode {MODES})가 설정되지 않음')
    if config.get('candidate_mass', 'completion_space') != 'completion_space':
        raise ConfigError('candidate_mass 는 completion_space 만 구현됨')
    return dict(DEFAULTS, **config)


def _sorted(xs):
    try:
        return tuple(sorted(xs))
    except TypeError:
        return tuple(sorted(xs, key=repr))


def norm(v):
    """구조값(dict · list)도 집합 원소가 되게 해시 가능한 정규형으로 바꾼다."""
    if isinstance(v, dict):
        return ('__dict__', _sorted((k, norm(x)) for k, x in v.items()))
    if isinstance(v, list):
        return _sorted(norm(x) for x in v)
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def _num(v):
    """숫자 문자열 → 숫자. 아니면(유한하지 않은 값 포함) None."""
    if isinstance(v, bool):
        return None
    try:
        f = float(v) if isinstance(v, (int, float)) else float(str(v).strip())
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(f):
        return None
    return norm(v) if isinstance(v, (int, float)) else norm(f)


def coerce(d, v):
    """유한 도메인 밖의 숫자 문자열을 도메인의 숫자로 맞춘다."""
    v = norm(v)
    if d is CONT or v in d or not isinstance(v, str):
        return v
    n = _num(v)
    return n if n is not None and n in d else v


def aspects_of(question):
    """LLM 이 낸 항목 중 [도구, 인수] 두 칸짜리만 쓴다."""
    return [tuple(a) for a in question.get('aspects') or []
            if isinstance(a, (list, tuple)) and len(a) == 2 and all(isinstance(x, str) for x in a)]


def domain_model(templates):
    """템플릿 → (serverId, 인수) 의 도메인. 정답 · 사용자 의도는 읽지 않는다."""
    by = {(sid, t['answerKey']): t for sid, items in templates.items() for t in items}

    def dom(sid, param):
        t = by.get((sid, param))
        if t is None:
            return CONT  # 공통 요구 칸(regionId 등)은 자유값
        vt, allowed, lo, hi = t['valueType'], t.get('allowed'), t.get('min'), t.get('max')
        if vt in ('ENUM', 'STRING') and allowed:
            return frozenset(allowed)
        if vt == 'ENUM_LIST' and allowed:
            items = sorted(allowed)
            return frozenset(c for r in range(1, len(items) + 1) for c in itertools.combinations(items, r))
        if vt == 'INTEGER' and lo is not None and hi is not None:
            return frozenset(range(int(lo), int(hi) + 1, int(t.get('step') or 1)))
        return CONT  # 실수 · 상한 없는 정수 · 목록 정수
    return dom


def current(belief, rm, a):
    return belief['restrict'].get(a, rm(*a))


def _p(belief, rm, sid, param, v, eps):
    d = current(belief, rm, (sid, param))
    if v == UNK:
        return eps if d is CONT else (1 / len(d) if d else 0)
    return 1 if d is CONT or coerce(d, v) in d else 0


def beliefs(belief, rm, config):
    eps = config.get('epsilon', DEFAULTS['epsilon'])
    raw = {c['id']: math.prod(_p(belief, rm, c['serverId'], k, v, eps) for k, v in c['args'].items())
           for c in belief['candidates']}
    live = [c for c in belief['candidates'] if raw[c['id']] > 0]
    tools = {c['serverId'] for c in live}
    mass = {c['id']: 1 / len(tools) / sum(x['serverId'] == c['serverId'] for x in live) for c in live}
    pi = {c['id']: mass.get(c['id'], 0) * raw[c['id']] for c in belief['candidates']}
    return dict(pi=pi, mass=mass, piMax=max(pi.values(), default=0))


def _coord(belief, rm, c, a, mode, eps):
    """후보 c 가 항목 a 에 낼 응답 집합 S, 응답 하나의 확률 f, 완성 확률에 곱할 몫 w."""
    if c['serverId'] != a[0]:
        return frozenset({NA}), 1, 1
    d, v = current(belief, rm, a), c['args'].get(a[1], None)
    inside = a[1] in c['args']
    if d is CONT:
        if mode == 'no_partition':
            return frozenset({CELL}), 1, 1
        if inside and v != UNK:
            return frozenset({norm(v)}), 1, 1
        return CONT, eps, 1 if inside else eps
    if inside and v != UNK:
        return (frozenset({coerce(d, v)}) & d), 1, 1
    f = 1 / len(d) if d else 0
    return d, f, 1 if inside else f


def _inter(x, y):
    if x is CONT:
        return y if y is CONT else y - {NA}
    if y is CONT:
        return x - {NA}
    return x & y


def _size(box, eps):
    return math.prod(1 / eps if s is CONT else len(s) for s in box)


def score_question(belief, question, history, rm, config):
    cfg = dict(DEFAULTS, **config)
    eps, mode = cfg['epsilon'], cfg.get('continuous_mode')
    aspects = aspects_of(question)
    b = beliefs(belief, rm, cfg)
    boxes, total = [], 0
    for c in belief['candidates']:
        if c['id'] not in b['mass']:
            continue
        coords = [_coord(belief, rm, c, a, mode, eps) for a in aspects]
        box = [s for s, _, _ in coords]
        total += b['mass'][c['id']] * math.prod(f * (1 / eps if s is CONT else len(s)) for s, f, _ in coords)
        boxes.append((b['pi'][c['id']] * math.prod(w for _, _, w in coords), box))
    boxes.sort(key=lambda x: -x[0])
    expect = 0
    for i, (w, box) in enumerate(boxes):  # 응답마다 가장 큰 w 하나만 센다(포함–배제, 후보 ≤ 5)
        alone = 0
        for k in range(i + 1):
            for prev in itertools.combinations(boxes[:i], k):
                inter = box
                for _, other in prev:
                    inter = [_inter(x, y) for x, y in zip(inter, other)]
                alone += (-1) ** k * _size(inter, eps)
        expect += w * alone
    evpi = max(0.0, expect - b['piMax'])
    cost = cfg['lambda'] * sum(history.get(a, 0) for a in aspects)
    return dict(evpi=evpi, cost=cost, score=evpi - cost, piMax=b['piMax'], threshold=cfg['alpha'] * b['piMax'],
                responseMass=total)


def should_stop(best, pi_max, alpha):
    th = alpha * pi_max
    return best < th and not math.isclose(best, th, rel_tol=1e-9, abs_tol=1e-12)


def gate_value(belief, rm, gate, config):
    b = beliefs(belief, rm, config)
    if gate['kind'] == 'tau_exec':
        return b['piMax'], b['piMax'] >= gate['threshold']
    u = max((1 - p for cid, p in b['pi'].items() if cid in b['mass']), default=1)
    return u, u <= gate['threshold']


def select_action(belief, questions, history, rm, gate, config, actions=0):
    cfg = check_config(gate, config)
    if actions >= cfg['max_actions']:
        return dict(kind='LIMIT', reason='max_actions')
    b = beliefs(belief, rm, cfg)
    value, passed = gate_value(belief, rm, gate, cfg)
    out = dict(piMax=b['piMax'], gateValue=value, threshold=cfg['alpha'] * b['piMax'], scores=[])
    if passed:
        return dict(out, kind='CALL', reason='gate')
    out['scores'] = [dict(q, **score_question(belief, q, history, rm, cfg)) for q in questions]
    if not out['scores']:
        return dict(out, kind='CALL', reason='no_questions')
    best = max(out['scores'], key=lambda s: s['score'])
    if should_stop(best['score'], b['piMax'], cfg['alpha']):
        return dict(out, kind='CALL', reason='stop')
    return dict(out, kind='ASK', reason='score', question=best)


def _apply(d, base, op, value):
    """제약 하나를 적용한 도메인. 기준(템플릿) 도메인 밖 값 · 숫자가 아닌 범위처럼 해석 오류로 보이면 None(버림)."""
    if op in ('eq', 'in'):
        vals = [value] if op == 'eq' else (value if isinstance(value, list) else [value])
        vals = frozenset(coerce(base, v) for v in vals)
        if base is not CONT:
            vals &= base
        if not vals:
            return None
        return vals if d is CONT else d & vals
    if d is CONT:
        return d  # ponytail: 연속 칸의 부정 · 범위 답은 도메인을 줄이지 않는다(ε 유지). 구간 표현이 필요하면 바꾼다.
    if op == 'ne':
        return d - {coerce(d, value)}
    bound = _num(value)
    if bound is None:
        return None
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
    if op == 'min':
        return frozenset(x for x in d if not num(x) or x >= bound)
    return frozenset(x for x in d if not num(x) or x <= bound)


def update_domains(belief, question, response, history, rm, dropped=None):
    """답의 제약(질문 밖 항목은 의존 제약)으로 도메인을 교집합한다. 이력은 질문한 항목만 증가. 빈 도메인 목록을 돌려준다.
    해석 오류로 보이는 제약(기준 도메인 밖 값 · 숫자 아닌 범위)은 도메인을 비우지 않고 버려 dropped 에 남긴다.
    기준 도메인 안이지만 이미 좁혀진 도메인과 겹치지 않는 값 · min > max 는 진짜 모순으로 빈 도메인이 된다."""
    bad = []
    for r in response:
        if r.get('op') not in OPS or not isinstance(r.get('tool'), str) or not isinstance(r.get('param'), str):
            continue
        a = (r['tool'], r['param'])
        d = _apply(current(belief, rm, a), rm(*a), r['op'], r.get('value'))
        if d is None:
            if dropped is not None:
                dropped.append(r)
            continue
        belief['restrict'][a] = d
        if d is not CONT and not d and a not in bad:
            bad.append(a)
    for a in aspects_of(question):
        history[a] = history.get(a, 0) + 1
    return bad


# ── 에이전트 ──
CAND_SYSTEM = """너는 사용자의 요청을 시뮬레이션 도구 호출 후보로 바꾼다.
후보는 최대 {cap}개다. 후보마다 serverId(도구), domain(find_simulators 의 domain), args 를 낸다.
args 에는 이 요청에 필요한 인수(공통 요구 칸 regionId · simulationDuration · timeResolution · requiredOutputs 와 그 시뮬레이터의 결정 답변키)를
넣고, 사용자가 말했거나 대화에서 정해진 값은 그 값을, 정해지지 않은 값은 "<UNK>" 로 둔다.
요청이 어떤 도구로도 할 수 없는 일이면 outOfScope 를 true 로 하고 candidates 는 비운다.
도구 실행 결과(관찰)가 실패였다면 그 오류를 고친 후보를 낸다.

# 도구 설명
"""
Q_SYSTEM = """아래 후보 도구 호출들의 불확실한 인수를 줄일 확인 질문 후보를 만든다.
질문마다 짧은 한국어 질문 한 문장(text), 대상 후보 id(targetCandidateId), 그 질문이 묻는 항목 aspects([serverId, 인수] 목록)를 낸다.
도구 실행이 실패했으면 그 오류를 사용자에게 확인하는 질문도 만든다."""
PARSE_SYSTEM = """에이전트가 질문했고 사용자가 답했다. 답을 인수 도메인 제약 목록으로 옮긴다.
제약 = {tool: serverId, param: 인수, op: eq|ne|in|min|max, value}. 부정 답은 ne, 범위는 min/max,
답에서 함께 정해지는 다른 인수의 제약도 넣는다. 답이 정하지 않은 것은 넣지 않는다."""
ANY = {}
CAND_SCHEMA = dict(type='object', required=['outOfScope', 'candidates'], properties=dict(
    outOfScope=dict(type='boolean'),
    candidates=dict(type='array', items=dict(type='object', required=['id', 'serverId', 'domain', 'args'], properties=dict(
        id=dict(type='string'), serverId=dict(type='string'), domain=dict(type=['string', 'null']),
        args=dict(type='object'))))))
Q_SCHEMA = dict(type='object', required=['questions'], properties=dict(questions=dict(type='array', items=dict(
    type='object', required=['id', 'text', 'targetCandidateId', 'aspects'], properties=dict(
        id=dict(type='string'), text=dict(type='string'), targetCandidateId=dict(type='string'),
        aspects=dict(type='array', items=dict(type='array', minItems=2, maxItems=2, items=dict(type='string'))))))))
PARSE_SCHEMA = dict(type='object', required=['constraints'], properties=dict(constraints=dict(type='array', items=dict(
    type='object', required=['tool', 'param', 'op', 'value'], properties=dict(
        tool=dict(type='string'), param=dict(type='string'), op=dict(type="string", enum=OPS), value=ANY)))))


def dumps(v):
    return json.dumps(v, ensure_ascii=False, default=lambda x: sorted(x, key=str) if isinstance(x, frozenset) else str(x))


class SageAgent:
    name = 'sage'

    def __init__(self, model, config, broker=mt_tools.broker, neighborhood=mt_tools.neighborhood, llm=mt_llm.chat_json,
                 build=mt_tools.build_scenario):
        self.model, self.config, self.broker, self.neighborhood, self.llm = model, config, broker, neighborhood, llm
        self.build = build
        tpls = mt_cases.templates()
        self.tpl = {(sid, t['answerKey']): t for sid, items in tpls.items() for t in items}
        self.rm, self.keys = domain_model(tpls), {sid: {t['answerKey'] for t in items} for sid, items in tpls.items()}
        self.restrict, self.history, self.observations = {}, {}, []
        self.seen, self.actions, self.pending, self.ready, self.docs = 0, 0, None, None, None
        full = {**DEFAULTS, 'candidate_mass': 'completion_space', **config}
        gate, mode = (config.get('gate') or {}).get('kind'), config.get('continuous_mode')
        src = {k: SOURCES[k] for k in ('alpha', 'epsilon', 'lambda', 'max_candidates', 'max_actions', 'candidate_mass')}
        src.update(gate=SOURCES.get(f'gate_{gate}', '미설정'), continuous_mode=SOURCES.get(f'mode_{mode}', '미설정'))
        self.log = dict(config=dict(full, paper=PAPER, temperature=TEMP, sources=src,
                                    candidateSpace='완성 공간 위 분포: 후보 c 의 완성 하나 = π_c, 후보 묶음 질량 m_c=(1/K)/같은 도구 후보 수'),
                        steps=[], dropped=[], end=None)

    def step(self, dialog):
        cfg = check_config(self.config.get('gate'), self.config)
        # 앞 대화의 어시스턴트 턴(text 가 있는 agent 턴)도 대화에 보이는 그대로 관찰로 넣는다(C 와 같은 정보)
        said = [t for t in dialog['turns'] if t['role'] == 'user' or (t['role'] == 'agent' and t.get('text'))]
        for t in said[self.seen:]:
            if t['role'] != 'user':
                self.observations.append(f"에이전트(앞선 대화): {t['text']}")
                continue
            self.ready = None  # READY 뒤 사용자 턴(확인 화면 거절)이면 다시 판단한다
            self.observations.append(f"사용자: {t['text']}")
            if self.pending:
                self._absorb(self.pending, t['text'])
                self.pending = None
        self.seen = len(said)
        if self.ready:
            return self._end(dict(kind='READY', outcome=self.ready, calls=[]))
        if self.actions >= cfg['max_actions']:
            return self._end(dict(kind='LIMIT', message=f"행동 한도 {cfg['max_actions']}회에 닿음", calls=[]))
        if self.docs is None:
            self.docs = mt_tools.tool_docs()
        gen = self.llm(self.model, CAND_SYSTEM.format(cap=cfg['max_candidates']) + self.docs,
                       self._context(), CAND_SCHEMA, TEMP)
        if gen.get('outOfScope'):
            return self._end(dict(kind='REFUSE', message='도구 범위 밖의 요청입니다.', calls=[]))
        cands = gen.get('candidates', [])[:cfg['max_candidates']]
        belief = dict(candidates=cands, restrict=self.restrict)
        b = beliefs(belief, self.rm, cfg)
        record = dict(candidates=[dict(c, pi=b['pi'][c['id']]) for c in cands], piMax=b['piMax'])
        self.log['steps'].append(record)
        if not b['mass']:
            record.update(action='ERROR', reason='살아 있는 후보 없음')
            return self._end(dict(kind='ERROR', message='후보 생성 실패(후보 없음 또는 모두 모순)', calls=[]))
        gate = self.config['gate']
        questions = []
        if not gate_value(belief, self.rm, gate, cfg)[1]:
            text = f'{self._context()}\n\n# 후보\n{dumps(cands)}'
            questions = self.llm(self.model, Q_SYSTEM, text, Q_SCHEMA, TEMP).get('questions', [])
        act = select_action(belief, questions, self.history, self.rm, gate, cfg)
        record.update(action=act['kind'], reason=act['reason'], gateValue=act['gateValue'], threshold=act['threshold'],
                      questions=[{k: s[k] for k in ('id', 'text', 'targetCandidateId', 'aspects', 'evpi', 'cost', 'score',
                                                    'responseMass')} for s in act['scores']])
        self.actions += 1
        if act['kind'] == 'ASK':
            q = act['question']
            self.pending = q
            self.observations.append(f"에이전트 질문: {q['text']} (항목 {dumps(aspects_of(q))})")
            return dict(kind='ASK', question=q['text'], calls=[])
        best = max(cands, key=lambda c: b['pi'][c['id']])
        return self._execute(dialog, best)

    def _context(self):
        lines = list(self.observations)
        for a, d in self.restrict.items():
            shown = '연속' if d is CONT else (sorted(d, key=str) if len(d) <= 10 else f'{len(d)}개 값')
            lines.append(f'정해진 도메인 {a[0]}.{a[1]}: {dumps(shown)}')
        return '\n'.join(lines)

    def _describe(self, a):
        """답 해석 프롬프트에 줄 항목의 허용값 · 범위. 정답은 보지 않는다."""
        t, d = self.tpl.get(a), current(dict(restrict=self.restrict), self.rm, a)
        if t is None:
            head = f'{a[0]}.{a[1]}: 자유값(공통 요구 칸)'
        elif t.get('allowed'):
            head = f"{a[0]}.{a[1]} ({t.get('label', '')}, {t['valueType']}): 허용 코드 {dumps(t['allowed'])} — 값에는 코드를 쓴다"
        else:
            unit = f" {t['unit']}" if t.get('unit') else ''
            head = f"{a[0]}.{a[1]} ({t.get('label', '')}, {t['valueType']}): 범위 {t.get('min')}~{t.get('max')}{unit}"
        if a in self.restrict and d is not CONT:
            left = dumps(sorted(d, key=str)) if len(d) <= 10 else f'{len(d)}개'
            head += f' (지금 남은 값: {left})'
        return head

    def _absorb(self, q, text):
        doms = '\n'.join(f'- {self._describe(a)}' for a in aspects_of(q))
        prompt = f"질문: {q['text']}\n항목:\n{doms}\n사용자 답: {text}"
        cons = self.llm(self.model, PARSE_SYSTEM, prompt, PARSE_SCHEMA, TEMP).get('constraints', [])
        belief, dropped = dict(candidates=[], restrict=self.restrict), []
        for a in update_domains(belief, q, cons, self.history, self.rm, dropped):
            self.observations.append(f'모순: {a[0]}.{a[1]} 의 도메인이 비었다')
        for r in dropped:
            self.observations.append(f'답 해석 버림(허용값 · 범위 밖): {dumps(r)}')
        self.log['dropped'] += dropped

    def _execute(self, dialog, c):
        sid, keys = c['serverId'], self.keys.get(c['serverId'], set())
        if sid == JANG:
            keys = keys | {'regionBasis'}  # 서버의 기본값 목록에 들어오는 '실행 범위' 선택 — 템플릿 키는 아니지만 값이다
        args = dict(c['args'])
        nested = args.pop('values', None)  # 모델이 values 를 인수 안에 중첩해도 최상위로 올린다
        args.update(nested if isinstance(nested, dict) else {})
        args.pop('evidence', None)  # 서버 계약은 evidence 를 요구하지 않는다
        args.pop('origins', None)  # 출처는 에이전트가 정한다(모두 USER)
        args.pop('request', None)  # request 는 사례 원문을 쓴다
        nested = args.pop('requirements', None)  # 모델이 공통 요구를 requirements 로 묶어도 같은 칸으로 푼다
        args = dict(nested if isinstance(nested, dict) else {}, **args)
        reqs = {k: v for k, v in args.items() if k not in keys and v != UNK}
        values = {k: v for k, v in args.items() if k in keys and v != UNK}
        origins = dict.fromkeys(values, 'USER')  # 컨트롤러 결정: 넘기는 값은 모두 USER(발화 · 근거 없음 → NOT_CHECKED)
        if sid == JANG:
            tool, args = 'create_neighborhood_scenario', [dict(request=dialog['case']['utterance'], requirements=reqs,
                                                                values=values, origins=origins)]
            obs = self.neighborhood(*args)
            if obs['kind'] == 'UNCONFIRMED':
                self.ready = dict(serverId=JANG, requirements=reqs, decisions=obs.get('decisions', {}),
                                  scenarioId=obs.get('scenarioId'))
        elif sid in mt_tools.PORTS:  # 형제 시뮬레이터: 후보의 인수를 그대로 build_scenario 로
            tool, args = 'build_scenario', [mt_tools.PORTS[sid], dict(request=dialog['case']['utterance'], requirements=reqs,
                                                                      values=values, origins=origins)]
            obs = self.build(*args)
            if obs['kind'] == 'UNCONFIRMED':
                self.ready = dict(serverId=sid, requirements=reqs, decisions=obs.get('decisions', {}),
                                  scenarioId=obs.get('scenarioId'))
        else:
            tool, args = 'find_simulators', [dict(domain=c.get('domain'), requirements=reqs), None]
            obs = self.broker(*args)
            ids = obs.get('serverIds', [])
            if obs['kind'] == 'MATCH' and ids or obs['kind'] == 'CHOOSE' and sid in ids:
                self.ready = dict(serverId=sid if sid in ids else ids[0], requirements=reqs, decisions={})
        self.observations.append(f'도구 {tool}({dumps(args)}) → {dumps(obs)}' + ('' if self.ready else ' [실패]'))
        call = dict(tool=tool, args=args)
        return dict(kind='CALL', call=call, calls=[dict(call, observation=obs)])

    def _end(self, action):
        self.log['end'] = action['kind']
        return action
