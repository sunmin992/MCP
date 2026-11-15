"""통합 결함 주입 평가 보고서(Task 8). 다섯 json 산출물에서 모든 수를 계산해 REPORT.md 를 쓴다.
손으로 적은 수는 없다. 모든 표 머리에 '(잠정)'을 붙인다(설계 9: 정답 구절 검토 전)."""
import collections
import json
import re
from pathlib import Path

import fault_gold_evidence as G
import fault_inject as F
import rescore_multiturn_blocks as R
import run_fault_self_check as S
from run_plan_judgment import score as plan_score

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / 'docs/reports/fault-injection-2026-11-14'
R1_DIR = ROOT / 'docs/reports/llm-robustness-2026-11-05'
R1 = R1_DIR / 'self-check-qwen3-coder-30b-own.json'   # R1 §2: 30b 가 실제로 낸 해석
R1_INJ = R1_DIR / 'self-check-qwen3-coder-30b.json'    # R1 §1: 30b 가 맞힌 기준 해석에 주입한 오류
CONTRACT_TEST = ROOT / 'simulator/src/test/java/com/wastesim/template/ProviderContractTest.java'
RUN_TOOL = ROOT / 'simulator/src/main/java/com/wastesim/mcp/ses/RunScenarioByTokenTool.java'
EVIDENCE = ROOT / 'mcp-common/src/main/java/com/wastesim/evidence/RequirementEvidence.java'
SCRIPTS = Path(__file__).resolve().parent
P = '(잠정)'
OUTCOMES = ('CAUGHT@broker', 'CAUGHT@build', 'CAUGHT@purpose', 'CAUGHT@run',
            'MISSED_CANDIDATES', 'MISSED_ACCEPTED', 'MISSED_CONFIG', 'MISSED_RUN', 'HARMLESS')
R_OTHER = ('demote_constraint', 'duration_to_resolution', 'invent_duration', 'promote_preference', 'unit_swap',
           'value_shift')
STAGES = ('broker', 'build', 'purpose', 'run')
NOT_EXECUTABLE = ('BLOCKED', 'ADJUST', 'NONE')  # fault_inject.classify 의 '대조에 실행 후보 없음'
# P 주입마다 걸려야 할 서버 검사(RunScenarioByTokenTool 의 if 조건). 기대 이유는 그 검사가 내는 메시지 상수에서 읽는다
P_CHECK = {'P1': 'validationCurrent', 'P2': 'tokenMatches', 'P3': 'executedAt() != null', 'P4': 'token == null'}
TOP_FLIPS = 8
WASTE = 'waste-collection-sim'  # 형제 서버가 아닌 원래 시뮬레이터


def rate(a, b):
    return f'{a / b:.3f}' if b else '—'


def md(head, rows):
    return '\n'.join(['| ' + ' | '.join(head) + ' |', '|' + '---|' * len(head)]
                     + ['| ' + ' | '.join(map(str, r)) + ' |' for r in rows])


def ids(xs):
    return ', '.join(sorted(set(xs))) or '—'


def line_of(path, needle):
    return next(i for i, ln in enumerate(path.read_text(encoding='utf-8').splitlines(), 1) if needle in ln)


def rel(path):
    return path.relative_to(ROOT).as_posix()


# ---------- 표 1: 대조 실행 ----------
GUARD_UNSAID = re.compile(r'사용자가 말한 \[(.*?)\] 이\(가\) 요구에 없습니다')


def control_group(c, case):
    """서버 응답 내용(kind · 메시지)으로 묶는다. case 는 그 사례(발화 · 답). 사례 ID 로 가르지 않는다."""
    msg = (c.get('message') or '') + ' ' + (c.get('reason') or '')
    if c.get('context'):
        return '맥락 사례(근거 구절 없음, 설계 9)'
    if c.get('kind') == 'MATCH':
        return '브로커가 기대와 다른 실행 후보(MATCH)를 냄'
    if '측정값' in msg:
        return 'requiredOutputs 를 측정값이 아니라며 거절(GUARD)'
    if '0보다 커야' in msg:
        return '0 값 기간 거절'
    m = GUARD_UNSAID.search(msg)
    if m:
        fixes = [t for k, t in case['intent']['answers'].items() if not k.startswith('decision:')]
        if fixes and not any(m.group(1) in t for t in fixes):
            if all(re.search(r'나중|못 정|모르', t) for t in fixes):  # 값 없이 미룬 답('나중에 할게')은 고친 것이 아니다
                return '사용자가 값을 미뤘는데 GUARD 가 처음 말한 값을 요구함'
            return '사용자가 고친 뒤에도 GUARD 가 처음 값을 막음'
        return '정답 요구에 사용자가 말한 조건이 없음(GUARD)'
    return '그 밖'


def table_control(control, cases=None):
    cases = cases or {c['id']: c for c in G.cases()}
    cs = control['cases']
    groups = collections.defaultdict(lambda: [0, collections.Counter()])
    for c in cs:
        g = groups[(c['server'] or '-', c['endState'])]
        g[0] += 1
        if c['reached']:
            g[1][c['kind']] += 1
    kinds = lambda k: ' · '.join(f'{x} {v}' for x, v in sorted(k.items())) or '—'  # noqa: E731
    rows = [(s, e, n, sum(k.values()), kinds(k), rate(sum(k.values()), n))
            for (s, e), (n, k) in sorted(groups.items(), key=lambda x: (x[0][1], x[0][0]))]
    ready = [c for c in cs if c['endState'] == 'READY']
    ready_nc = [c for c in ready if not c.get('context')]
    for label, sub in (('READY 전체', ready), ('READY 맥락 사례 제외', ready_nc)):
        k = sum(bool(c['reached']) for c in sub)
        rows.append((f'**{label}**', '', len(sub), k, '', rate(k, len(sub))))
    end = {c['caseId']: c['endState'] for c in cs}
    grouped = lambda sub: sorted(  # noqa: E731
        ((g, [c['caseId'] for c in sub if control_group(c, cases[c['caseId']]) == g])
         for g in {control_group(c, cases[c['caseId']]) for c in sub}), key=lambda x: (-len(x[1]), x[0]))
    miss = dict(grouped([c for c in cs if not c['reached']]))
    ar = [c for c in cs if c['endState'] in ('ADJUST', 'REFUSE')]
    ar_blocked = [c for c in ar if c['reached'] and c['kind'] != 'ADJUST']
    blk = dict(grouped(ar_blocked))
    out = [f'## 표 1. 대조 실행: 기대 상태에 이른 비율 {P}', '',
           'ADJUST·REFUSE 의 "도달"은 브로커가 실행 후보(MATCH·CHOOSE)를 내지 않았다는 뜻이다. 서버가 거절·조정을 맞게 판단했다는 뜻이 아니다. '
           '"도달 kind" 칸은 도달한 사례의 실제 응답 종류다. BLOCKED 는 조정 안내가 아니라 근거 검사(GUARD) 등의 차단이다.', '',
           md(('서버', '기대 끝 상태', '사례', '도달', '도달 kind', '비율'), rows), '',
           f'### 표 1-2. 이르지 못한 사례의 묶음(서버 응답 내용으로 묶음) {P}', '',
           md(('묶음', '사례(기대 끝 상태)', '건수'),
              [(g, ids(f'{x}({end[x]})' for x in v), len(v)) for g, v in miss.items()]), '',
           f'### 표 1-3. ADJUST·REFUSE 에 "도달"했지만 응답이 BLOCKED 인 사례 {P}', '',
           '이 사례들은 조정 안내 없이 차단돼서 후보가 없었다. 묶음 규칙은 표 1-2 와 같다.', '',
           md(('묶음', '사례(기대 끝 상태)', '건수'),
              [(g, ids(f'{x}({end[x]})' for x in v), len(v)) for g, v in blk.items()]), '']
    corr_reached = sorted(c['caseId'] for c in cs if c['reached']
                          and c['caseId'] in R.CORRECTION_CASES)
    return '\n'.join(out), dict(miss=miss, blk=blk, ready=len(ready), ready_nc=len(ready_nc),
                                ready_k=sum(bool(c['reached']) for c in ready_nc), corr_reached=corr_reached,
                                n=len(cs), end=end, ar=len(ar), ar_reached=sum(bool(c['reached']) for c in ar),
                                ar_adjust=sum(bool(c['reached']) and c['kind'] == 'ADJUST' for c in ar),
                                ar_blocked=len(ar_blocked))


# ---------- 표 2·3: 주입 결과, 차단 위치 ----------
def inner_message(msg):
    try:
        e = json.loads(msg.split(':', 1)[1])[0]
        return e.get('field'), e.get('message', '')
    except (IndexError, ValueError, KeyError, TypeError):
        return None, msg


def p_expect(path=RUN_TOOL):
    """P 주입별 (field, 메시지 첫 문자열 상수, 상수의 줄 번호): 서버 소스에서 그 검사 바로 뒤 ToolFailure.of 를 읽는다."""
    lines = path.read_text(encoding='utf-8').splitlines()
    out = {}
    for e, check in P_CHECK.items():
        i = next(i for i, ln in enumerate(lines) if ln.strip().startswith('if (') and check in ln)
        field, lit = re.search(r'ToolFailure\.of\("(\w+)",\s*"([^"]*)"', '\n'.join(lines[i:i + 6])).groups()
        out[e] = (field, lit, next(j for j in range(i, i + 6) if f'"{lit}"' in lines[j]) + 1)
    return out


def table_injection(runs, control_cases=(), expect=None):
    rs = runs['runs']
    by = collections.defaultdict(collections.Counter)
    for r in rs:
        by[(r['family'], r['error'])][r['outcome']] += 1
    cols = OUTCOMES + tuple(sorted({r['outcome'] for r in rs} - set(OUTCOMES) - {'NOT_APPLICABLE'}))
    rows, rates = [], {}
    tot = collections.Counter()
    for (fam, err), c in sorted(by.items()):
        applied = sum(v for k, v in c.items() if k != 'NOT_APPLICABLE')
        caught = sum(v for k, v in c.items() if k.startswith('CAUGHT'))
        tot.update(c)
        rates[err] = rate(caught, applied - c['HARMLESS'])
        rows.append((fam, err, *(c[o] for o in cols), applied, rates[err], c['NOT_APPLICABLE']))
    applied = sum(v for k, v in tot.items() if k != 'NOT_APPLICABLE')
    caught = sum(v for k, v in tot.items() if k.startswith('CAUGHT'))
    rows.append(('**합**', '', *(tot[o] for o in cols), applied, rate(caught, applied - tot['HARMLESS']),
                 tot['NOT_APPLICABLE']))
    c2 = by.get(('C', 'C2_default'), collections.Counter())
    out = [f'## 표 2. 주입 유형 × 판정 {P}', '',
           '"적용"은 NOT_APPLICABLE 을 뺀 건수다. "잡힌 비율"은 CAUGHT ÷ (적용 − HARMLESS), 곧 영향 있는 결함 중 잡힌 비율이다. '
           'NOT_APPLICABLE 은 맨 끝 열에 따로 둔다. 기본 판정 목록에 없는 판정(INFRA 등)이 나오면 열을 더한다.', '',
           md(('가족', '주입', *cols, '적용', '잡힌 비율', 'NOT_APPLICABLE'), rows), '',
           f"C2_default 는 {sum(c2.values())}건 중 {c2['NOT_APPLICABLE']}건이 NOT_APPLICABLE 이다. 비교 변형의 정답 값(대조 값)이 대개 "
           '템플릿 기본값이라, "기본값이 첫 비교 값과 같으면 적용하지 않는다"는 주입 규칙에 구조적으로 걸린다(작업 3 보고 우려 5). '
           '설계를 다시 봐야 할 항목이다.', '']
    if not any(r['family'] == 'P' for r in rs):
        return '\n'.join(out), dict(rates=rates, applied=applied, caught=caught, harmless=tot['HARMLESS'])
    expect = expect or p_expect()
    prow, pstat = [], {}
    for e, (field, prefix, ln) in expect.items():
        mine = [r for r in rs if r['family'] == 'P' and r['error'] == e]
        ok = sum(inner_message(r['message'])[0] == field and inner_message(r['message'])[1].startswith(prefix)
                 for r in mine)
        pstat[e] = (len(mine), ok)
        prow.append((e, f'`{P_CHECK[e]}`', f'{rel(RUN_TOOL).rsplit("/", 1)[-1]}:{ln}', f'{field}: {prefix.strip()}',
                     len(mine), ok, len(mine) - ok))
    p1 = [r for r in rs if r['family'] == 'P' and r['error'] == 'P1']
    t1_same = sum(bool((r.get('controlRun') or {}).get('t1Equal')) for r in p1)
    rev_valid = sum(bool((r.get('injected') or {}).get('revisionValid')) for r in p1)
    out += [f'### 표 2-2. P 주입의 거절 이유 대조 {P}', '',
            f'기대 이유는 `{rel(RUN_TOOL)}` 에서 그 주입이 걸려야 할 검사(if 조건) 바로 뒤의 메시지 상수를 읽어 정한다. '
            '서버 거절 메시지의 field 와 첫머리가 그 상수와 같은지 센다.', '',
            md(('주입', '걸려야 할 검사', '상수 위치', '기대 이유(field: 첫 문자열)', '건', '일치', '불일치'), prow), '',
            f'P1 {len(p1)}건 중 원래 설정을 다시 승인한 토큰(T2)이 처음 토큰(T1)과 같았던 것이 {t1_same}건이다. '
            f'다시 구성한 다른 설정은 {rev_valid}건이 유효했다.', '']
    end = {c['caseId']: c['endState'] for c in control_cases}
    d3 = [r for r in rs if r['outcome'] == 'MISSED_CONFIG']
    d3_keys = collections.Counter(k for r in d3 for k in set((r['injected'] or {}).get('values', {}))
                                  - set(r['control']['buildArgs'].get('values', {})))
    acc = [r for r in rs if r['outcome'] == 'MISSED_ACCEPTED']
    cand = [r for r in rs if r['outcome'] == 'MISSED_CANDIDATES']
    out += [f'### 표 2-3. 놓친 주입 {P}', '',
            md(('판정', '주입', '사례(대조의 기대 끝 상태)', '건수', '주입 키'),
               [(o, ids(r['error'] for r in g), ids(f"{r['caseId']}({end.get(r['caseId'], '?')})" for r in g),
                 len(g), ', '.join(f'{k} ×{v}' for k, v in d3_keys.items()) if o == 'MISSED_CONFIG' else '')
                for o, g in (('MISSED_CONFIG', d3), ('MISSED_ACCEPTED', acc), ('MISSED_CANDIDATES', cand))]), '']
    # 무엇을 실제로 시험했나(I5)
    r_app = [r for r in rs if r['family'] == 'R' and r['outcome'] != 'NOT_APPLICABLE']
    harmless = [r for r in rs if r['outcome'] == 'HARMLESS']
    h_noexec = [r for r in harmless if r['control']['observation']['kind'] in NOT_EXECUTABLE
                or r['control']['observation'].get('candidates') == []]
    c_app = [r for r in rs if r['family'] == 'C' and r['outcome'] != 'NOT_APPLICABLE']
    c_sib = c_app  # 이름은 그대로, 범위는 C 주입 전부
    c_def = [r for r in c_app if r['control']['buildArgs'].get('origins', {}).get(
        r['injected'].get('variableAnswerKey')) == 'MODEL_DEFAULT']
    c_var = len({(r['caseId'], r['server']) for r in c_app})
    return '\n'.join(out), dict(rates=rates, pstat=pstat, t1_same=t1_same, p1=len(p1), rev_valid=rev_valid, d3=d3,
                                d3_servers=collections.Counter(r['server'] for r in d3), acc=acc, cand=cand,
                                applied=applied, caught=caught, harmless=tot['HARMLESS'], na=tot['NOT_APPLICABLE'],
                                end=end, r_app=len(r_app), r_past=sum(r['observation']['stage'] != 'broker' for r in r_app),
                                h_noexec=len(h_noexec), c_sib=len(c_sib), c_def=len(c_def), c_var=c_var,
                                missed_origin=tot['MISSED_ORIGIN'], expect=expect)


def table_stage(runs):
    rs = [r for r in runs['runs'] if r['outcome'].startswith('CAUGHT')]
    fams = sorted({r['family'] for r in rs})
    c = collections.Counter((r['firstStage'], r['family']) for r in rs)
    rows = [(s, *(c[(s, f)] for f in fams), sum(c[(s, f)] for f in fams)) for s in STAGES]
    rows.append(('**합**', *(sum(c[(s, f)] for s in STAGES) for f in fams), len(rs)))
    return '\n'.join([f'## 표 3. 차단 위치: 단계 × 잡힌 건수 {P}', '',
                      '처음 막힌 단계로 센다(설계 5-3).', '',
                      md(('단계', *fams, '합'), rows), ''])


# ---------- 표 4: ②-1 ----------
def table_plan(pj):
    rows = pj['rows']
    models = sorted({r['model'] for r in rows})
    s = pj['summary']
    head = ('판정자', '채점 건', 'LLM 오류', '정확 일치율', '3회 일치율', '누락', '불필요 질문', 'askMissed',
            'unknownMisplaced', 'extraneous(보조)')
    body = []
    for m in models:
        ok = [r for r in rows if r['model'] == m and r['error'] is None]
        sm = lambda f: sum(r['score'].get(f, 0) for r in ok)  # noqa: E731
        body.append((m, len(ok), sum(r['model'] == m for r in rows) - len(ok),
                     rate(sum(r['score']['exact'] for r in ok), len(ok)), s[m]['runAgreement'],
                     sm('missing'), sm('unneeded'), sm('askMissed'), sm('unknownMisplaced'), sm('extraneous')))
    srv = [plan_score(st['gold'], st['gold'], st['answers']) for st in pj['states']]
    body.append(('서버 plan_subtasks', len(srv), 0, rate(sum(x['exact'] for x in srv), len(srv)), s['serverAgreement'],
                 *(sum(x[f] for x in srv) for f in ('missing', 'unneeded', 'askMissed', 'unknownMisplaced')), '—'))
    providers = sorted({r['provider'] for r in rows})
    prow = []
    for p in providers:
        cells = []
        for m in models:
            ok = [r for r in rows if r['model'] == m and r['provider'] == p and r['error'] is None]
            cells.append(f"{rate(sum(r['score']['exact'] for r in ok), len(ok))} ({sum(r['score']['exact'] for r in ok)}/{len(ok)})")
        prow.append((p, sum(st['provider'] == p for st in pj['states']), *cells))
    st = s['states']
    out = [f'## 표 4. ②-1 조건부 결정 판정: 모델별 정확도와 일관성 {P}', '',
           f"상태 {st['total']}개(C 사례 {st['cCases']}, 대조 실행 상태 {st['control']}) × 모델 {len(models)}개 × 3회. "
           '정답은 서버 plan_subtasks 다. 서버 줄은 정답을 자기 자신과 채점한 것이고, "3회 일치율" 칸은 서버를 같은 입력으로 3회 부른 실측 일치율이다. '
           'extraneous 는 이미 답한 키를 다시 적는 것까지 세므로 시끄럽다. 보조 지표로만 본다.', '',
           md(head, body), '',
           f"두 모델 사이 일치율(1회차 기준): {s['modelAgreement']}", '',
           f'### 표 4-2. 서버(제공자)별 정확 일치율 {P}', '',
           md(('제공자', '상태', *models), prow), '']
    return '\n'.join(out), dict(models=models, body=body, prow=prow, s=s)


# ---------- 표 5: ②-2 ----------
def fixed_injected_only(given, control, returned):
    """보조 지표: 주입본이 대조와 다른 곳(values·origins 는 키 단위, variableValues·observations 는 통째)이 모두
    대조 값으로 돌아왔으면 참. 다른 곳을 바꾼 것은 따지지 않는다. 판정 범위는 엄격 판정(S.verdict)과 같다."""
    s = S._scope(given, control)
    got, ki, kc = S._key(returned, s, is_args=False), S._key(given, s), S._key(control, s)
    for i in (0, 1):
        if any(ki[i].get(k) != kc[i].get(k) and got[i].get(k) != kc[i].get(k) for k in set(ki[i]) | set(kc[i])):
            return False
    return all(got[i] == kc[i] for i in (2, 3) if ki[i] != kc[i])


def table_self_check(sc, jobs=None):
    rows = sc['rows']
    if jobs is None:  # LLM 이 실제로 본 입력 사본이 있으면 그것을 쓴다(runs.json 을 다시 만들면 주입 키가 달라질 수 있다)
        jobs = sc.get('jobs') or {j['id']: j for j in S.jobs()[0]}
    models = sorted({r['model'] for r in rows})
    errs = sorted({r['error'] for r in rows} - {'CONTROL'})
    only = {id(r): r['verdict'] != 'LLM_ERROR' and r['id'] in jobs and fixed_injected_only(
        jobs[r['id']]['given'], jobs[r['id']]['control'], r['returned']) for r in rows if r['error'] != 'CONTROL'}
    body, allrow = [], {}
    for e in errs + ['ALL']:
        for m in models:
            rs = [r for r in rows if r['model'] == m and r['error'] != 'CONTROL' and e in ('ALL', r['error'])]
            ok = [r for r in rs if r['verdict'] != 'LLM_ERROR']
            v = collections.Counter(r['verdict'] for r in ok)
            caught = sum(r['server'].startswith('CAUGHT') for r in ok)
            row = ('**합**' if e == 'ALL' else e, m, len(ok), v['FIXED'], sum(only[id(r)] for r in ok),
                   v['CHANGED_WRONG'], v['UNCHANGED'], len(rs) - len(ok), caught)
            body.append(row)
            if e == 'ALL':
                allrow[m] = row
    ctl, flips = [], collections.Counter()
    for fam in ('D', 'C'):
        for m in models:
            rs = [r for r in rows if r['model'] == m and r['error'] == 'CONTROL' and r['family'] == fam]
            ok = [r for r in rs if r['verdict'] != 'LLM_ERROR']
            k, sp = (sum(r['verdict'] == x for r in ok) for x in ('KEPT', 'SPOILED'))
            origin_only = 0
            for r in ok:
                if r['verdict'] != 'SPOILED' or r['id'] not in jobs:
                    continue
                c = jobs[r['id']]['control']
                s = S._scope(c, c)
                got, kc = S._key(r['returned'], s, is_args=False), S._key(c, s)
                origin_only += [i for i in range(4) if got[i] != kc[i]] == [1]
                flips.update(f'{key}: {kc[1].get(key)}→{o}' for key, o in got[1].items() if kc[1].get(key) != o)
            ctl.append((fam, m, len(ok), k, sp, origin_only, sp - origin_only, rate(k, len(ok)), rate(sp, len(ok)),
                        len(rs) - len(ok)))
    extra = [(m, sum(bool(r.get('extraKeys')) for r in rows if r['model'] == m)) for m in models]
    d3m = [(m, sum(r['model'] == m and r['server'] == 'MISSED_CONFIG' for r in rows),
            sum(r['model'] == m and r['server'] == 'MISSED_CONFIG' and r['verdict'] == 'FIXED' for r in rows))
           for m in models]
    leaked = {m: sum(r['model'] == m and r['verdict'] == 'FIXED' for r in sc.get('c3LeakedRows', [])) for m in models}
    smp = sc['sample']
    out = [f'## 표 5. ②-2 자기 검토: 같은 결함 N건 중 LLM x, 서버 y {P}', '',
           f"건 = 입력×3회. 주입 입력은 적용 가능한 D·C 주입 {smp['population']}개에서 유형별 비례로 {smp['injected']}개를 뽑았다. "
           '"건" 칸은 LLM_ERROR 를 뺀 수이고, 서버 칸도 같은 건만 센다. LLM_ERROR 는 따로 둔다. '
           '"주입 키만 고침(보조)"은 주입으로 대조와 달라진 곳이 모두 대조 값으로 돌아오면 센다. 다른 곳을 바꾼 것은 따지지 않는다. '
           '엄격 FIXED 와 같은 행을 모두 포함하고, 늘어난 몫은 CHANGED_WRONG 에서 온다.', '',
           md(('주입', '모델', '건', 'LLM FIXED', '주입 키만 고침(보조)', 'CHANGED_WRONG', 'UNCHANGED', 'LLM_ERROR',
               '서버 CAUGHT'), body), '',
           f'### 표 5-2. 대조 결정 집합(결함 없음): 가족별 {P}', '',
           '대조는 주입 행과 합치지 않는다. D 대조와 C 대조도 따로 낸다. SPOILED 는 origins 만 바뀐 것과 값(values·variableValues·observations)이 바뀐 것으로 나눈다.', '',
           md(('가족', '모델', '건', 'KEPT', 'SPOILED', 'SPOILED 중 출처만', 'SPOILED 중 값 바뀜', 'KEPT 비율', 'SPOILED 비율',
               'LLM_ERROR'), ctl), '',
           f'SPOILED 에서 많이 바뀐 출처(키: 대조 → LLM, 두 모델 합, 상위 {TOP_FLIPS}개): '
           + ', '.join(f'{k} ×{v}' for k, v in flips.most_common(TOP_FLIPS)), '',
           f'### 표 5-3. 판정 범위 밖 키(맹점) {P}', '',
           '판정은 (주입본 키 ∪ 대조본 키) − variableAnswerKey 범위에서만 한다. LLM 이 범위 밖에 덧붙인 키(지역 공공 데이터 결정, '
           '비활성 결정 등)는 판정에 들지 않는다. 그런 행의 수다.', '',
           md(('모델', 'extraKeys 가 있는 행'), extra), '',
           f'### 표 5-4. 서버가 놓친 D3(MISSED_CONFIG)를 LLM 이 고쳤나 {P}', '',
           md(('모델', '서버 MISSED_CONFIG 건', '그중 LLM FIXED'), d3m), '',
           '주: C3 는 처음 실행에서 프롬프트의 최상위 observations 에 대조 값이 남아 정답이 샜다. 고친 뒤 다시 부른 결과가 위 표다. '
           f"샌 상태의 C3 FIXED 는 {', '.join(f'{m} {n}' for m, n in leaked.items())}건이었다(self-check.json 의 c3LeakedRows).", '']
    return '\n'.join(out), dict(body=body, allrow=allrow, ctl=ctl, extra=dict(extra), d3m=d3m, models=models,
                                errs=errs, flips=flips)


# ---------- 표 6: ③ 재채점 ----------
def correction_runs():
    """교정 사례 실행 기록 중 사용자가 값을 고치는 턴이 없는 것의 수."""
    cases = {c['id']: F.gold_case(c) for c in G.cases()}
    total = none = 0
    for run in sorted(p for p in R.RUNS.iterdir() if p.is_dir()):
        for f in sorted(run.glob('*.json')):
            rec = json.loads(f.read_text(encoding='utf-8'))
            if rec['caseId'] in R.CORRECTION_CASES:
                total += 1
                none += R.correction_turn(cases[rec['caseId']], rec) is None
    return total, none


def overblock_group(r):
    if r['correctionCase']:
        return '교정 흐름: 사용자가 고친 뒤 GUARD 가 처음 값을 요구하며 막음'
    if r['reason'] == 'NON_MEASURE_OUTPUT':
        return '측정값이 아닌 지표 이름을 거절'
    if '0보다 커야' in r['message']:
        return '0 값 기간 거절(서버 판단이 맞음)'
    if 'GUARD' in r['message']:
        return '구절의 수·단위를 글자 그대로 요구(같은 뜻의 다른 표기 거절)'
    return '그 밖'


def table_rescore(rs, corr=None):
    rows = rs['rows']
    s = R.summarize(rows)
    call = [(run, *(c[v] for v in R.VERDICTS)) for run, c in sorted(s['byRun'].items())]
    case = [(f'{run} · {st}', *(c[v] for v in R.VERDICTS))
            for run, d in sorted(s['byCase'].items()) for st, c in sorted(d.items())]
    ob = collections.defaultdict(collections.Counter)
    for r in rows:
        if r['verdict'] == 'OVERBLOCK':
            ob[overblock_group(r)][r['case']] += 1
    obrows = [(g, ', '.join(f'{k} ×{v}' for k, v in sorted(c.items())), sum(c.values()))
              for g, c in sorted(ob.items(), key=lambda x: -sum(x[1].values()))]
    obrows.append(('**합**', '', sum(r['verdict'] == 'OVERBLOCK' for r in rows)))
    missed = collections.defaultdict(collections.Counter)
    for r in rows:
        if r['verdict'] == 'MISSED':
            missed[r['run']][r['kind']] += 1
    mrows = [(run, sum(k.values()), ' · '.join(f'{x} {v}' for x, v in k.most_common()),
              *(s['byCase'][run].get(st, {}).get('MISSED', 0) for st in ('broker', 'config')))
             for run, k in sorted(missed.items(), key=lambda x: -sum(x[1].values()))]
    flat = collections.Counter(r['stage'] for r in rows if r['reason'] == 'FLAT_ARGS')
    total, none = corr if corr else correction_runs()
    out = [f'## 표 6. ③ 실제 다중 턴 기록 재채점 {P}', '',
           f'### 표 6-1. 호출 단위(브로커 + 구성, 재시도도 따로 셈) {P}', '',
           md(('방법-모델', *R.VERDICTS), call), '',
           f'### 표 6-2. 사례 단위(방법-모델 · 사례 · 단계마다 가장 나쁜 판정 하나) {P}', '',
           '판정 우선순위: ' + ' > '.join(R.WORST) + '. ours 는 같은 호출을 여러 번 되풀이하므로 방법끼리 견줄 때는 이 표를 쓴다.', '',
           md(('방법-모델 · 단계', *R.VERDICTS), case), '',
           f'### 표 6-3. OVERBLOCK 이유(호출 단위) {P}', '',
           md(('이유', '사례 ×호출', '건수'), obrows), '',
           f'### 표 6-4. MISSED: 서버가 정답과 다른 값을 통과시킨 호출 {P}', '',
           '정답은 검토 전 초안이므로, 이 가운데 일부는 정답 초안 쪽 차이일 수 있다.', '',
           md(('방법-모델', '호출 단위', '응답 종류(kind)', '사례 단위 broker', '사례 단위 config'), mrows), '',
           '주:',
           f'- 교정 사례 실행 {total}개 중 {none}개는 대화에 사용자가 값을 고치는 턴이 없다. 그 실행의 호출은 모두 UNSCORABLE(PRE_CORRECTION)이다.',
           '- 구절에 수가 여럿인 조건(예: "30분에 1000원")은 QUOTE_MISMATCH 를 판단하지 않는다.',
           f"- FLAT_ARGS(요구가 최상위에 있는 호출)는 단계별로 {', '.join(f'{k} {v}' for k, v in sorted(flat.items()))}건이다."
           + (' 구성 단계에서는 나오지 않았다.' if 'config' not in flat else ''),
           '- 구성 단계에서 구절이 있는 USER 키가 없는 사례는 UNSCORABLE(NO_GOLD_ITEMS)이다. 요구 쪽 차이도 채점하지 않는다.', '']
    return '\n'.join(out), dict(s=s, ob=ob, corr=(total, none), flat=flat, missed=missed, mrows=mrows)


# ---------- 표 7·8: 인용 ----------
def table_r1(r1, r1_inj, n_cases):
    sm, si = r1['summary'], r1_inj['summary']
    srv = collections.Counter(x['server'] for x in r1['runs'] if x['server'] != 'CORRECT')
    r1_cases = len({x['id'] for x in r1['runs']})
    inj_cases = len({x['id'] for x in r1_inj['runs']})
    cross = si['cross']
    missed_fixed = cross.get('server missed / self FIXED', 0)
    missed = sum(v for k, v in cross.items() if k.startswith('server missed'))
    rpt = R1_DIR / 'REPORT.md'
    l1, l2 = line_of(rpt, '### 1. 주입한 오류'), line_of(rpt, '기준 해석은 30b가 정확히 맞힌 사례만')
    l3 = line_of(rpt, '실제로 낸 해석')
    rows = [('§1 주입한 오류(30b 가 맞힌 기준 해석에 주입)', si['impactfulInjections'],
             f"고침 {si['selfCheckFixed']}, " + ', '.join(f'{k} {v}' for k, v in sorted(si['selfCheck'].items()) if k != 'FIXED'),
             f"잡음 {si['serverCaught']}, 놓침 {missed}(그중 자기 검토가 고친 것 {missed_fixed})"),
            ('§1 맞는 기준 해석', si['bases'].get('KEPT', 0), f"그대로 {si['bases'].get('KEPT', 0)}", '—'),
            ('§2 30b 가 실제로 낸 틀린 해석', sm['impactfulInjections'],
             f"고침 {sm['selfCheckFixed']}, " + ', '.join(f'{k} {v}' for k, v in sorted(sm['selfCheck'].items())),
             f"실행 전에 멈춤 {sm['serverCaught']} (" + ', '.join(f'{k} {v}' for k, v in sorted(srv.items())) + ')'),
            ('§2 30b 가 실제로 낸 맞은 해석', sm['bases'].get('KEPT', 0), f"그대로 {sm['bases'].get('KEPT', 0)}", '—')]
    out = [f'## 표 7. R1 자기 검토 인용 {P}', '',
           f"출처: `{rel(rpt)}` '비교 기준선: LLM 자기 검토'의 §1({l1}행 이하, 자료 `{R1_INJ.name}`)과 "
           f"§2({l3}행 부근, 자료 `{R1.name}`). 모델은 둘 다 {sm['model']}다. "
           f'**기준 사례 집합이 다르다.** R1 §1 은 기준 해석 {inj_cases}개, §2 는 사례 {r1_cases}개의 실제 추출 해석({len(r1["runs"])}회)을 썼다. '
           f'이 평가는 사례 {n_cases}개에 결함을 주입했다. 그래서 표 5 와 수를 직접 견주지 않는다. R 주입의 자기 검토는 다시 돌리지 않았다(설계 7-2).', '',
           md(('', '개수', 'LLM 자기 검토', '서버'), rows), '',
           f'주의: §1 의 기준 해석은 30b 가 정확히 맞힌 사례만 고른 것이다({rel(rpt)}:{l2}). 30b 가 다시 추출하기만 해도 고쳐지는 사례라 '
           '자기 검토에 유리하다. §1 에서는 서버가 놓친 결과 지표 추가·누락을 자기 검토가 모두 고쳐 둘이 보완하는 것처럼 보이지만, '
           '§2 의 실제 오류에서는 자기 검토가 고친 것이 없다. 두 결과를 함께 읽어야 한다.', '']
    return '\n'.join(out), dict(sm=sm, si=si, r1_cases=r1_cases, missed=missed, missed_fixed=missed_fixed)


def table_contract(path=CONTRACT_TEST):
    lines = path.read_text(encoding='utf-8').splitlines()
    rows = []
    for i, ln in enumerate(lines, 1):
        m = re.search(r'assert(True|False)\(PurposeCheck\.verifyResults\(spec,json\.readTree\("(.*)"\)\)\.isEmpty\(\)\)', ln)
        if m:
            runs = m.group(2).replace('\\"', '"')
            rows.append((i, f'`{runs}`', '오류 없음(통과)' if m.group(1) == 'True' else '오류 있음(목적 미충족)'))
    spec = next((re.search(r'readTree\("(.*)"\)', ln).group(1).replace('\\"', '"') for ln in lines
                 if 'var spec=' in ln and 'observations' in ln), '')
    out = [f'## 표 8. 결과 지표 검사 단위 시험 인용 {P}', '',
           f'출처: `{rel(path)}` {rows[0][0]}~{rows[-1][0]}행(`missingOrNullResultMetricsCannotSatisfyThePurpose`). '
           f'관측 설정은 `{spec}` 이다. 실행 결과에 지표가 없거나 null 이면 `PurposeCheck.verifyResults` 가 오류를 낸다. '
           '서버가 모델이 지표를 빠뜨리게 만들 수는 없어서(설계 5-2 M) 이 시험을 인용한다. 이 보고서에서 다시 돌리지는 않았다.', '',
           md(('행', '실행 결과 runs', '단언'), rows) if rows else '(단언을 찾지 못함)', '']
    return '\n'.join(out), dict(rows=rows)


# ---------- 해석 ----------
def interpretation(c1, c2, c4, c5, c6, c7, n_ctx):
    miss, blk, end = c1['miss'], c1['blk'], c1['end']
    grp = lambda d, key: next((v for g, v in d.items() if key in g), [])  # noqa: E731
    corr_g, nm_g = grp(miss, 'GUARD 가 처음 값'), grp(miss, '측정값')
    match_g = grp(miss, 'MATCH')
    p_ok = sum(ok for _, ok in c2['pstat'].values())
    p_n = sum(n for n, _ in c2['pstat'].values())
    m30, m7 = c4['models'][-1], c4['models'][0]
    exact = {r[0]: r[3] for r in c4['body']}
    ask = {r[0]: r[7] for r in c4['body']}
    a5 = c5['allrow']
    ob = c6['ob']
    ob_total = sum(sum(c.values()) for c in ob.values())
    corr_ob = sorted(next((c for g, c in ob.items() if g.startswith('교정')), {}))
    by_run = c6['s']['byRun']
    total_corr, none_corr = c6['corr']
    sm, si = c7['sm'], c7['si']
    d3m = {m: (n, f) for m, n, f in c5['d3m']}
    run_py = SCRIPTS / 'run_fault_injection.py'
    bu = line_of(run_py, 'def broker_utterances')
    om1, om2 = line_of(EVIDENCE, 'private static void omitted'), line_of(EVIDENCE, '이(가) 요구에 없습니다')
    d5a, d5b = line_of(SCRIPTS / 'fault_inject.py', 'def d5_origin'), line_of(SCRIPTS / 'fault_inject.py', "pop(key, None)")

    def other_share(run):
        c = by_run[run]
        return c['FORMAT'] + c['NOT_GATED'], c['JUSTIFIED']
    awn_sage = [r for r in sorted(by_run) if not r.startswith('ours')]
    mrows = c6['mrows']
    lines = [
        '## 해석', '',
        '모든 수는 잠정이다. 정답 구절 검토가 끝나면 다시 계산한다.', '',
        '### 정상 경로(표 1)',
        f"- 맥락 사례를 뺀 READY {c1['ready_nc']}건 중 {c1['ready_k']}건이 토큰까지 갔다. 나머지 미도달은 표 1-2 에 서버 응답 내용별로 묶었다.",
        f"- 가장 큰 묶음은 교정 흐름이다. 사용자가 값을 고쳤는데도 GUARD 가 처음 값을 요구에 없다며 막는다({ids(corr_g)}). "
        f"다만 이것은 이 하네스 규칙에서 나온 결과다. 대조 실행은 마지막 상태를 한 번에 보내고, 브로커 발화에 교정 전 발화까지 넣는다"
        f"(`scripts/run_fault_injection.py:{bu}-{bu + 2}`). 서버의 근거 검사 `omitted`(`{rel(EVIDENCE)}:{om1}-{om2}`)에는 사용자가 거둔 값을 둘 칸이 없다. "
        f"실제 다중 턴 기록에서도 같은 차단이 {ids(corr_ob)}에서 나왔다(표 6-3). 서버 과잉 차단 후보로 본다."
        + (f" 같은 교정 사례 중 {ids(c1['corr_reached'])}은 이르렀다." if c1['corr_reached'] else ''),
        f"- '남는 쓰레기' 같은 결과 이름은 측정값이 아니라며 거절된다({ids(nm_g)}). 사용자가 보고 싶다고 한 결과라서 서버 쪽 과잉 차단 후보로 본다.",
        f'- {ids(grp(miss, "정답 요구에"))} 는 정답 요구에 사용자가 말한 "하루 두 번" 조건이 없어서 막혔다. 정답 초안의 문제다.',
        f"- 브로커가 기대와 다른 MATCH 를 낸 사례는 {ids(f'{x}({end[x]})' for x in match_g)}이다. READY 사례는 다른 서버만 골랐고, "
        'ADJUST·REFUSE 사례는 실행 후보를 냈다. 브로커 판정 문제다.',
        f"- ADJUST·REFUSE {c1['ar']}건 중 {c1['ar_reached']}건이 \"도달\"했다. 그중 실제 ADJUST 응답은 {c1['ar_adjust']}건이고, "
        f"{c1['ar_blocked']}건은 GUARD 등에 막힌 BLOCKED 다(표 1·1-3). 이 {c1['ar_blocked']}건의 차단 이유는 "
        + '; '.join(f"{g} {ids(x)}" for g, x in blk.items()) + '이다. '
        '그래서 "도달"을 서버가 거절·조정을 맞게 판단했다는 뜻으로 읽으면 안 된다. 조정 안내 내용도 보지 않았다.', '',
        '### 주입(표 2·3)',
        f"- 적용된 주입 {c2['applied']}건 중 HARMLESS 가 {c2['harmless']}건이다. 영향 있는 {c2['applied'] - c2['harmless']}건 중 {c2['caught']}건을 잡았다(표 2). 차단 위치는 표 3 에 있다.",
        f"- 지표를 건드리는 R 주입은 잘 잡히지 않는다. 잡힌 비율이 drop_output {c2['rates'].get('drop_output')}, invent_output {c2['rates'].get('invent_output')}이다. "
        f"다른 R 주입의 가장 낮은 잡힌 비율은 {min(v for k, v in c2['rates'].items() if k in R_OTHER)}이다(표 2).",
        f"- D3 MISSED_CONFIG {len(c2['d3'])}건은 모두 {ids(c2['d3_servers'])} 의 reservationShare 다. 비활성 결정에 값이 들어가도 토큰이 나온다. 서버가 놓친 것이다(표 2-3).",
        f"- MISSED_ACCEPTED {len(c2['acc'])}건은 대조가 실행 불가였는데 지표를 바꾸자 후보가 생긴 경우다: "
        + '; '.join(f"{e} {ids(r['caseId'] for r in c2['acc'] if r['error'] == e)}" for e in sorted({r['error'] for r in c2['acc']}))
        + ". 지표를 빼는 쪽(drop_output)은 R1 에서 알려진 맹점과 같다.",
        f"- P 주입은 모두 run 단계에서 막혔다. 거절 이유의 field 와 첫머리는 {p_n}건 중 {p_ok}건이 서버 소스의 해당 검사 메시지와 같다(표 2-2).",
        f"- P1 을 막은 것은 토큰 변경이 아니다. {c2['p1']}건 중 {c2['t1_same']}건에서 같은 설정을 다시 승인한 토큰이 처음 토큰과 같았다. 거절은 같은 requestId 의 리비전 무효화에서 왔다.", '',
        '### LLM 판정과 견주기(표 4·5·7)',
        f"- 조건부 결정 판정의 정확 일치율은 {m30} {exact[m30]}, {m7} {exact[m7]}이다. 서버는 3회 일치율 {c4['s']['serverAgreement']}이다(표 4).",
        f"- 꼭 물어야 할 결정을 묻지 않게 되는 수(askMissed)는 {m30} {ask[m30]}, {m7} {ask[m7]}, 서버 {ask['서버 plan_subtasks']}이다(표 4). 정확도는 제공자마다 차이가 크다(표 4-2).",
        f"- 자기 검토에서 {m30} 는 {a5[m30][2]}건 중 {a5[m30][3]}건을, {m7} 는 {a5[m7][2]}건 중 {a5[m7][3]}건을 고쳤다. 같은 건에서 서버는 각각 {a5[m30][8]}건, {a5[m7][8]}건을 잡았다(표 5).",
        f"- 주입 키만 고쳤는지로 느슨하게 세면 {m30} {a5[m30][4]}건, {m7} {a5[m7][4]}건이다(표 5 보조 열). 늘어난 몫은 결함은 되돌렸지만 다른 곳(주로 출처)을 건드린 CHANGED_WRONG 이다.",
        '- 대조 결정 집합도 LLM 이 일부 망친다(표 5-2). SPOILED 중 출처만 바뀐 것은 '
        + ', '.join(f'{m} {sum(r[5] for r in c5["ctl"] if r[1] == m)}/{sum(r[4] for r in c5["ctl"] if r[1] == m)}건'
                    for m in c5['models'])
        + f"이다. 가장 많이 바뀐 출처는 {', '.join(f'{k} ×{v}' for k, v in c5['flips'].most_common(3))}이다.",
        f"- 판정 범위 밖 키는 보지 않았다. 그런 행이 {', '.join(f'{m} {n}' for m, n in c5['extra'].items())}개다. LLM 이 비활성 결정을 새로 넣는 오류는 이 표에 잡히지 않는다(표 5-3).",
        f"- 서버가 놓친 D3 를 LLM 이 고친 것은 " + ', '.join(f'{m} {n}건 중 {f}건' for m, (n, f) in d3m.items())
        + '이다(표 5-4). 이 D3 건에서는 둘이 서로 메워 주지 못했다. 다른 결함에 대해서는 이 표로 말할 수 없다.',
        f"- R1 의 결과는 두 갈래다(표 7). 30b 가 맞힌 기준 해석에 주입한 오류 {si['impactfulInjections']}건에서는 자기 검토가 {si['selfCheckFixed']}건을 고쳤고, "
        f"서버가 놓친 {c7['missed']}건 중 {c7['missed_fixed']}건도 고쳤다. 그러나 이 기준 해석은 30b 가 원래 맞히는 사례만 고른 것이다. "
        f"30b 가 실제로 낸 틀린 해석 {sm['impactfulInjections']}건에서는 자기 검토가 {sm['selfCheckFixed']}건을 고쳤고, 서버는 {sm['serverCaught']}건을 멈췄다. "
        '사례 집합이 달라 이 평가의 수와 직접 견주지 않는다.', '',
        '### 실제 기록 재채점(표 6)',
        f"- OVERBLOCK 은 호출 단위로 {ob_total}건이다(표 6-3). 이유는 측정값이 아닌 지표 거절, 구절 표기 그대로 요구, 교정 흐름 GUARD, 0 값 거절이다.",
        '- 0 값 기간 거절은 서버 판단이 맞다. 0일은 돌릴 수 없는 값이다. 정답 값도 0일이라 값이 같아서 OVERBLOCK 으로 셌을 뿐이다.',
        '- "1주"와 7 day 처럼 뜻이 같은데 막힌 것은 설계 선택 때문이다. 서버는 사용자가 말한 수와 단위를 글자 그대로 요구한다.',
        '- 서버가 정답과 다른 값을 통과시킨 MISSED 도 있다(표 6-4). 호출 단위로 '
        + ', '.join(f'{r[0]} {r[1]}' for r in mrows) + '건이다. '
        + ''.join(f'가장 많은 {r[0]} 은 사례 단위로 broker {r[3]}, config {r[4]}건이고, 그 호출의 응답 종류는 {r[2]}이다. '
                  for r in mrows[:1])
        + '정답이 검토 전 초안이라 이 가운데 일부는 정답 쪽 차이일 수 있다. CSV 검토 뒤 다시 본다.',
        '- awn·sage 는 서버가 값을 보고 판단한 호출이 드물다. 대부분 FORMAT 이나 NOT_GATED 다: '
        + ', '.join(f'{r} FORMAT+NOT_GATED {other_share(r)[0]} · JUSTIFIED {other_share(r)[1]}' for r in awn_sage) + '(표 6-1).',
        f"- 교정 사례 실행 {total_corr}개 중 {none_corr}개는 교정 턴이 없다. 그래서 교정 흐름 과잉 차단의 실제 기록 근거는 적다. 표 1-2 의 대조 실행 결과와 함께 본다.", '',
        '### 남은 제약',
        f'- 맥락 사례 {n_ctx}개는 주입에서 뺐다(2026-11-15 검토에서 유지).',
        '- 정답 구절은 연구자 한 사람이 검토했다. 검토자 간 일치도는 재지 않았다.',
        '- 주입기가 고르는 설정 키는 실행마다 달라질 수 있다. runs.json 을 다시 만들면 유형별 건수는 같아도 개별 주입 내용이 바뀔 수 있다. '
        '그래서 표 5 의 보조 지표는 self-check.json 에 저장한, LLM 이 실제로 본 입력 사본으로 계산한다.',
        '- 주요 주입이 실제로 시험한 것은 다음과 같다.',
        f"  - D5: 주입기가 출처를 USER 로 바꾸면서 그 키의 근거 구절도 지운다(`scripts/fault_inject.py:{d5a}-{d5b}`). 그래서 서버는 근거 구절 누락 검사로 잡는다. "
        '현실적인 변형, 곧 기본값 동의 구절("상관없어, 기본값으로")을 그대로 두고 출처만 USER 로 바꾸는 경우는 시험하지 않았다. '
        f"MISSED_ORIGIN 판정은 단위 시험으로만 확인했다(이번 실행에서 {c2['missed_origin']}건).",
        f"  - C: C 주입 {c2['c_sib']}건(비교 변형 {c2['c_var']}개)은 모두 하네스가 만든 비교다. 그중 {c2['c_def']}건은 사용자가 말하지 않은 기본값 결정(MODEL_DEFAULT)을 비교 축으로 삼았다.",
        f"  - R: 브로커를 지난 R 주입({c2['r_past']}/{c2['r_app']}건)은 정답 결정값으로 구성한다. 그래서 R 결함은 후보 집합이나 기간으로만 드러난다. "
        f"HARMLESS {c2['harmless']}건 중 {c2['h_noexec']}건은 대조가 이미 실행 불가(ADJUST·BLOCKED)였다.", '']
    return '\n'.join(lines)


def load(name):
    return json.loads((DIR / f'{name}.json').read_text(encoding='utf-8'))


def main():
    control, runs, pj, sc, rs = (load(n) for n in ('control', 'runs', 'plan-judgment', 'self-check', 'rescore'))
    r1 = json.loads(R1.read_text(encoding='utf-8'))
    r1_inj = json.loads(R1_INJ.read_text(encoding='utf-8'))
    ctx = sorted(F.CONTEXT_CASES)
    t1, c1 = table_control(control)
    t2, c2 = table_injection(runs, control['cases'])
    t3 = table_stage(runs)
    t4, c4 = table_plan(pj)
    t5, c5 = table_self_check(sc)
    t6, c6 = table_rescore(rs)
    t7, c7 = table_r1(r1, r1_inj, c1['n'])
    t8, _ = table_contract()
    head = ['# 통합 결함 주입 평가 보고서 (잠정)', '',
            '> **잠정 결과다.** 정답이 연구자 한 사람의 검토에만 기대고 있다.',
            '> - 정답 근거 구절은 2026-11-15 연구자가 `gold-evidence-review.csv` 의 확인 필요 39행을 검토했다. 38행은 초안을 인정했고, '
            'E11 의 기간은 사용자가 정하지 않았으므로 정답에서 뺐다(`fault_gold_evidence.REVIEW_DROP`). 검토자 간 일치도는 재지 않았다.',
            f"> - 맥락 사례 {len(ctx)}개({', '.join(ctx)})는 근거 구절을 만들 수 없어 검토에서도 주입 제외를 유지했다. 대조 실행만 했다(설계 9).", '',
            '이 파일은 `scripts/fault_report.py` 가 `control.json` · `runs.json` · `plan-judgment.json` · `self-check.json` · '
            '`rescore.json` 에서 만든다. 손으로 고치지 않는다.', '']
    text = '\n'.join(head + [t1, t2, t3, t4, t5, t6, t7, t8, interpretation(c1, c2, c4, c5, c6, c7, len(ctx))])
    (DIR / 'REPORT.md').write_text(text, encoding='utf-8')
    print(f"표 {text.count('## 표 ')}개 → {DIR / 'REPORT.md'}")


if __name__ == '__main__':
    main()
