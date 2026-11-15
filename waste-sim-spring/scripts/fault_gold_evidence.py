"""통합 결함 주입 평가(설계: docs/superpowers/specs/2026-11-14-통합-결함-주입-평가-design.md)의 정답 근거 구절 초안.

cases.jsonl 의 정답 요구 중 근거 구절(requirements.evidence)이 빠진 항목을 채운다. 사람이 검토하기 전의 초안이다.
값: 구절 문자열, 또는 None(발화·답 어디에도 그 값을 말한 구절이 없음 — 이전 대화 맥락에서 온 값).
구절은 첫 발화나 intent.answers 의 답 가운데 하나에 그대로 있어야 한다(check() 가 확인).
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / 'docs/reports/multiturn-eval/cases.jsonl'

REQUIREMENT_EVIDENCE = {
    'E03': {'simulationDuration': '2주 동안'},
    'E05': {'timeResolution': '한 시간 단위로'},
    'E08': {'regionId': '덕명동'},
    'E10': {'constraints.건물': '건물 27개인 블록'},
    # E11: 사람 검토(2026-11-15)에서 기간을 정답에서 뺐다 — REVIEW_DROP 참고
    'E15': {'simulationDuration': '100일 동안'},
    'E17': {'simulationDuration': '61일 동안'},
    'E18': {'preferences.반복': '가능하면 10회 반복해줘'},
    'E19': {'constraints.반복': '반드시 101회 반복해줘'},
    'E20': {'preferences.건물': '가능하면 건물 8개로'},
    'E21': {'constraints.공영주차장': '공영주차장 13곳'},
    'E24': {'simulationDuration': '3주 동안', 'constraints.반복': '3회 반복해줘'},
    'E26': {'requiredOutputs': '탄소 배출량'},
    'E28': {'simulationDuration': '2주 돌려서', 'requiredOutputs': '평균 대기 시간', 'constraints.배차 간격': '배차 간격 15분'},
    'M01': {'requiredOutputs': '민원이 줄어드는지'},
    'M02': {'requiredOutputs': '차량 가동률'},
    'M03': {'requiredOutputs': '민원이 얼마나 늘어나는지'},
    'M04': {'requiredOutputs': '남은 쓰레기'},
    'M05': {'requiredOutputs': '평균 운행 시간'},
    'M06': {'requiredOutputs': '남는 쓰레기', 'constraints.수거차': '4대로 해줘'},
    'M07': {'constraints.적환장 왕복': '왕복 40분 정도 걸려'},
    'M08': {'requiredOutputs': '남는 쓰레기', 'constraints.수거 시작': '새벽 5시에 시작해줘'},
    'M09': {'constraints.구역': '12개로 나눠줘'},
    'M10': {'requiredOutputs': '주차 포기율', 'constraints.요금': '30분에 1000원으로 해줘'},
    'M11': {'requiredOutputs': '탐색 시간', 'constraints.주차면': '한 곳에 120면으로 해줘'},
    'M12': {'requiredOutputs': '만차 시간', 'constraints.하루 도착 차량': '하루 1500대로 해줘'},
    'M13': {'requiredOutputs': '평균 대기 시간', 'constraints.민원 창구': '5개로 늘려줘'},
    'M14': {'requiredOutputs': '이탈률', 'constraints.처리 시간': '한 건에 6분으로 해줘'},
    'M15': {'requiredOutputs': '대기 시간', 'constraints.예약 비율': '40% 정도로 해줘'},
    'M16': {'regionId': '장량동이야'},
    'M17': {'simulationDuration': '4주 동안', 'requiredOutputs': '차량 가동률'},
    'M18': {'requiredOutputs': '남는 쓰레기 양'},
    'M19': {'constraints.수거차': '수거차를 3대 넣어 봐'},
    'M20': {'simulationDuration': None, 'requiredOutputs': None, 'constraints.민원 창구': None, 'constraints.방문자': None},
    'M21': {'simulationDuration': '2주로 해줘', 'requiredOutputs': None, 'constraints.민원 창구': '창구만 5개로'},
    'M22': {'simulationDuration': None, 'requiredOutputs': None, 'constraints.공영주차장': '주차장만 6곳으로'},
    'M23': {'simulationDuration': None, 'requiredOutputs': None, 'constraints.공영주차장': '8곳으로 해줘',
            'constraints.요금': '요금을 30분에 1000원으로'},
    'M24': {'regionId': None, 'simulationDuration': None, 'requiredOutputs': None, 'constraints.수거차': None,
            'constraints.수거 시각': '수거 시각만 밤 10시로'},
    'M25': {'requiredOutputs': '대기 시간'},
    'M28': {'requiredOutputs': None, 'constraints.수거차': '수거차 3대로'},
    'M29': {'requiredOutputs': '평균 대기 시간', 'constraints.민원 창구': '창구를 4개로', 'constraints.방문자': None},
    'M30': {'constraints.수거 시작': '새벽 5시로'},
    'M31': {'regionId': '장량동', 'simulationDuration': '3일로 해줘', 'requiredOutputs': '평균 민원 수'},
    'M32': {'regionId': '장량동 말한 거야'},
    'M33': {'simulationDuration': '3일만 돌려줘', 'requiredOutputs': '민원 수'},
    'M34': {'constraints.수거차': '수거차 0대로'},
    'M35': {'constraints.수거 시각': '새벽 1시 말한 거야'},
    'M36': {'constraints.구역': '10개로 나눠줘'},
    'M37': {'constraints.수거차': '3대로 해줘'},
    'M38': {'constraints.근무 시간': '8시간으로 해줘'},
    'M39': {'simulationDuration': '일주일로 해줘', 'requiredOutputs': '주차 포기율', 'constraints.공영주차장': '공영주차장 4곳'},
    'M40': {'constraints.주차면': '한 곳에 50면으로 해줘', 'constraints.공영주차장': '공영주차장 3곳'},
    'M41': {'requiredOutputs': '포기율', 'constraints.요금': '30분에 1000원 받는 걸로 해줘'},
    'M42': {'simulationDuration': '일주일 돌려서', 'requiredOutputs': '대기 시간', 'constraints.민원 창구': '3개로 해줘'},
    'M43': {'requiredOutputs': '대기 시간', 'constraints.처리 시간': '5분으로 해줘'},
    'M44': {'requiredOutputs': '이탈률', 'constraints.예약 비율': '50%로 해줘'},
    'M45': {'simulationDuration': '일주일 돌려줘', 'constraints.방문자': '하루 300명으로 해줘'},
    'M46': {'requiredOutputs': '승객 대기 시간'},
    'M47': {'requiredOutputs': '차내 혼잡도', 'constraints.배차': '배차를 10분으로'},
    'M48': {'requiredOutputs': '이용객이 얼마나 줄어드는지'},
    'M49': {'requiredOutputs': '연료비'},
    'M50': {'requiredOutputs': '인건비'},
    'M51': {'requiredOutputs': '건설비'},
    'M52': {'regionId': '포항시 전체'},
    'M53': {'regionId': '포항시 모든 주민센터'},
    'M54': {'requiredOutputs': '전기차 충전 대기 시간'},
    'M56': {'simulationDuration': '일주일로 해줘'},
    'M57': {'constraints.구역': '구역 50개로'},
    'M58': {'constraints.민원 창구': '민원 창구 25개로'},
    'M59': {'simulationDuration': '90일로 해줘', 'requiredOutputs': '최대 점유율'},
    'M60': {'simulationDuration': '365일로 해줘', 'requiredOutputs': '민원 수'},
}


# 요구 조건 이름 → (결정 키, 값 변환). 서버별. 값 변환은 사용자가 말한 단위를 템플릿 단위로 옮긴다.
CONSTRAINT_KEYS = {
    'waste-collection-sim': {'수거차': ('truckCount', 1), '건물': ('numBuildings', 1), '반복': ('seeds', 1),
                             '배차 간격': ('dispatchIntervalMinutes', {'시간': 60, '분': 1}),
                             '수거 시각': ('collectionTimeMinutes', 60), '수거 시작': ('collectionTimeMinutes', 60)},
    'bukgu-district-waste-sim': {'수거차': ('truckCount', 1), '구역': ('zoneCount', 1), '반복': ('seeds', 1),
                                 '수거 시작': ('collectionStartMinutes', 60), '근무 시간': ('shiftMinutes', 60),
                                 '적환장 왕복': ('transferRoundTripMinutes', 1)},
    'pohang-parking-sim': {'공영주차장': ('lotCount', 1), '주차면': ('spacesPerLot', 1), '요금': ('baseFeePer30Min', 1),
                           '하루 도착 차량': ('dailyArrivals', 1)},
    'pohang-counter-sim': {'민원 창구': ('counterCount', 1), '창구': ('counterCount', 1), '처리 시간': ('serviceMinutes', 1),
                           '예약 비율': ('reservationShare', 0.01), '방문자': ('dailyVisitors', 1)},
}
# 사용자가 값을 말해서 함께 정해지는 모드 결정(그 값의 결정이 활성이 되려면 필요하다). 근거는 그 값의 구절이다.
# 사람 검토(2026-11-15)로 정답 요구에서 뺀 항목. E11: 사용자가 조정 질문에 '기간은 아직 못 정했어, 나중에 할게'라고 답했다.
REVIEW_DROP = {'E11': ['simulationDuration']}

IMPLIED = {'transferRoundTripMinutes': ('transferMode', 'APPLY'), 'reservationShare': ('reservationMode', 'APPLY'),
           'holidayPolicy': ('holidayMode', 'APPLY')}
DAYS = {'day': 1, 'week': 7}


def user_decisions(case):
    """READY 사례에서 사용자가 말한 결정: {키: {value, quote, basis}}. basis = 발화 · 답 · 함의.
    그 밖의 결정은 기본값 동의(MODEL_DEFAULT)로 보낸다 — 정답 비교는 대조 실행의 설정과 한다(설계 5-1)."""
    if case.get('endState') != 'READY' or not case.get('expectedServer'):
        return {}
    sid, req = case['expectedServer'], case['expected'].get('requirements', {})
    ev = {**req.get('evidence', {}), **REQUIREMENT_EVIDENCE.get(case['id'], {})}
    out = {}

    def basis(q):
        if q is None:
            return '맥락'  # 이전 대화에서 온 값 — 이번 발화·답에는 구절이 없다
        return '발화' if squash(q) in squash(case['utterance']) else '답'

    dur = req.get('simulationDuration')
    if dur:
        q = ev.get('simulationDuration')
        out['days'] = dict(value=dur['value'] * DAYS[dur['unit']], quote=q, basis=basis(q))
    for kind in ('constraints', 'preferences'):
        for c in req.get(kind, []):
            key, scale = CONSTRAINT_KEYS[sid][c['name']]
            scale = scale[c['unit']] if isinstance(scale, dict) else scale
            q = ev.get(f'{kind}.{c["name"]}')
            out[key] = dict(value=round(c['value'] * scale, 6), quote=q, basis=basis(q))
    for k, text in case['intent']['answers'].items():
        if k.startswith('decision:') and k[9:] in (case.get('expectedDecisions') or {}):
            out[k[9:]] = dict(value=case['expectedDecisions'][k[9:]], quote=text, basis='답')
    if case['id'] == 'M27':  # 공휴일 반영은 첫 발화에서 말했다
        out['holidayMode'] = dict(value='APPLY', quote='공휴일을 반영해서', basis='발화')
    for k, (mode, value) in IMPLIED.items():
        if k in out and mode not in out:
            out[mode] = dict(value=value, quote=out[k]['quote'], basis='함의')
    return out


def cases():
    out = [json.loads(line) for line in CASES.read_text(encoding='utf-8').splitlines() if line.strip()]
    for c in out:  # cases.jsonl 은 고치지 않고 읽을 때 검토 결과를 적용한다
        req = c.get('expected', {}).get('requirements', {})
        for k in REVIEW_DROP.get(c['id'], []):
            req.pop(k, None)
            req.get('evidence', {}).pop(k, None)
    return out


def utterances(case):
    return [case['utterance'], *case['intent']['answers'].values()]


def squash(s):
    return re.sub(r'\s+', '', s)


def missing_keys(case):
    req = case['expected'].get('requirements', {})
    have = req.get('evidence', {})
    keys = []
    for k, v in req.items():
        if k == 'evidence':
            continue
        if k in ('constraints', 'preferences'):
            keys += [f'{k}.{c["name"]}' for c in v]
        else:
            keys.append(k)
    return [k for k in keys if k not in have]


def check():
    """초안이 빠진 항목을 모두 덮는지, 구절이 발화·답에 그대로 있는지. 문제 목록을 돌려준다(비면 통과)."""
    problems = []
    for case in cases():
        want = set(missing_keys(case))
        got = REQUIREMENT_EVIDENCE.get(case['id'], {})
        if want != set(got):
            problems.append(f"{case['id']}: 빠진 항목 {sorted(want)} ≠ 초안 {sorted(got)}")
        said = [squash(u) for u in utterances(case)]
        for k, q in got.items():
            if q is not None and not any(squash(q) in u for u in said):
                problems.append(f"{case['id']} {k}: 구절 '{q}' 이 발화·답에 없음")
        for k, d in user_decisions(case).items():
            gold = (case.get('expectedDecisions') or {}).get(k)
            if gold is not None and gold != d['value']:
                problems.append(f"{case['id']} {k}: 초안 값 {d['value']} ≠ expectedDecisions {gold}")
            if d['quote'] is not None and not any(squash(d['quote']) in u for u in said):
                problems.append(f"{case['id']} 결정 {k}: 구절 '{d['quote']}' 이 발화·답에 없음")
    return problems


def review_rows():
    """사람 검토용 행. 확인 필요 사유가 있는 행을 먼저 본다."""
    rows = []
    for case in cases():
        req = case['expected'].get('requirements', {})
        for k, q in REQUIREMENT_EVIDENCE.get(case['id'], {}).items():
            why = '구절 없음(이전 대화 맥락)' if q is None else ''
            if not why and k.startswith('preferences.'):
                why = '선호 조건'
            if not why and any(a.startswith('adjust:') for a in case['intent']['answers']) and \
                    not any(squash(q) in squash(t) for a, t in case['intent']['answers'].items()) and \
                    any(a == f'adjust:{k}' for a in case['intent']['answers']):
                why = '조정 답 대신 첫 발화 구절'
            value = req.get(k) if '.' not in k else next(
                (f"{c['value']}{c.get('unit', '')}" for c in req.get(k.split('.')[0], []) if c['name'] == k.split('.', 1)[1]), '')
            rows.append(dict(사례=case['id'], 종류='요구', 항목=k, 값=json.dumps(value, ensure_ascii=False),
                             구절=q or '', 출처='', 확인필요=why, 발화=case['utterance'],
                             답=json.dumps(case['intent']['answers'], ensure_ascii=False), 검토=''))
        for k, d in user_decisions(case).items():
            why = {'맥락': '구절 없음(이전 대화 맥락)', '함의': '값에서 함께 정해지는 모드'}.get(d['basis'], '')
            rows.append(dict(사례=case['id'], 종류='결정', 항목=k, 값=json.dumps(d['value'], ensure_ascii=False),
                             구절=d['quote'] or '', 출처=d['basis'], 확인필요=why, 발화=case['utterance'],
                             답=json.dumps(case['intent']['answers'], ensure_ascii=False), 검토=''))
    return sorted(rows, key=lambda r: (r['확인필요'] == '', r['사례']))


if __name__ == '__main__':
    import csv
    import sys
    found = check()
    print('\n'.join(found) or 'ok')
    if found:
        raise SystemExit(1)
    if len(sys.argv) > 1:  # 검토용 CSV 를 쓴다(Excel 이 한글을 읽도록 BOM)
        rows = review_rows()
        with open(sys.argv[1], 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        print(len(rows), '행,', sum(1 for r in rows if r['확인필요']), '행 확인 필요')
