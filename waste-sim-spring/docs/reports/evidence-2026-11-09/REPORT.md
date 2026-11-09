# 증거 기록 — 지역 처리 · SES 선택 · 복수 후보 판정 (2026-11-09, BASE 798636db)

## 이 기록이 답하는 질문

1. **"덕명동을 장량동으로 처리한다"** → 같은 요청 문장에서 지역만 바꿔 보면, 덕명동은 끝까지 덕명동 공개 지도 블록(9동)으로 남고, 장량동 교통 자료를 쓰겠다는 요청은 거절된다(묶음 1).
2. **"구성이 고정됐는데 SES 가 왜 필요한가"** → SES 대안을 바꾸면 생기는 서브태스크, 엔진에 넘어가는 설정, 같은 seed 로 돌린 결과가 함께 바뀐다. 숫자 하나만 바뀌는 대안과 엔진 계산 방식이 바뀌는 대안을 나눠 적었다(묶음 2).
3. **"후보가 하나인데 무슨 탐색인가"** → 등록된 실제 서버 4개(가상 카드 2개 포함 시 6개)에 요청을 보내면 MATCH · CHOOSE · ADJUST_REQUEST · NONE 이 모두 나오고, 같은 폐기물 도메인 안에서도 규모와 실행 기간에 따라 다른 서버가 골라진다(묶음 3).

- 재현: `cd waste-sim-spring/scripts && python evidence_records.py [1] [2] [3]` (8089~8093 서버가 떠 있어야 한다). 출력은 `records.json`이다. 묶음마다 `result`(정리한 응답 핵심)와 `calls`(호출 원문 인수 · state · verdict · 도구 오류 문장)를 담는다.
- 서버 없이 도는 검사: `python test_evidence_records.py`
- 승인과 실행은 이 컴퓨터의 8090 에서만 했다(기간 2일, 반복 2회). 사용자 답은 run_error_injection 과 같은 방식으로 흉내 냈다. 서버가 묻는 결정마다 "나머지는 기본값으로 해줘"라고 동의한다.

---

## 묶음 1. 지역 비교

공통 요청: `{지역}에서 이틀 동안 쓰레기 수거 시각별 평균 민원 수를 보고 싶어. 반복은 2번`
(`create_neighborhood_scenario`, requirements = 기간 2일 · 평균 민원 수 · regionId)

### 1-1. 요청 지역과 최종 적용 지역

| 사례 | 요청 지역 | 최종 적용 지역 (appliedRegion) | 블록 종류 | 건물 수 | 위치 · 범위 | OSM 검색 |
|---|---|---|---|---|---|---|
| 장량동 | 장량동 | 장량동 | 공개 지도 블록 (PUBLIC_MAP_BLOCK) | 26 | 중심 (36.078003, 129.384632), 위도 36.07567~36.078827 · 경도 129.383553~129.385978 | 장량동, 북구, 포항시 (relation, 행정 경계) |
| 덕명동 | 덕명동 | 덕명동 | 공개 지도 블록 (PUBLIC_MAP_BLOCK) | 9 | 중심 (36.346855, 127.300173), 위도 36.3457~36.348173 · 경도 127.299524~127.300897 | 덕명동, 학하동, 유성구, 대전광역시 (node, 반경 700m) |
| 장량동 + 사용자가 가정 기반 선택 | 장량동 | 장량동 (가정 기반) | 가정 기반 블록 (ASSUMED_BLOCK) | 4 (기본값) | 없음 (지오코딩하지 않음) | 없음 |
| 지역 미지정 | (없음) | 가상 동네 | 가정 기반 블록 | 4 (기본값) | 없음 | 없음 |

- 덕명동 사례에서 엔진에 저장된 설정은 `regionId=덕명동 · numBuildings=9 · residentsPerBuilding=111 · capacity=133 · routeTravelMinutes=13`이다. 장량동 사례는 `26 · 33 · 40 · 12`다. 덕명동이 장량동 값으로 바뀌는 곳은 없다.
- 공개 지도 블록 두 사례의 dataNotice 와 '실행 범위' 질문에는 모두 "○○동 전체가 아니라 ○○동 안의 블록 하나입니다"라는 안내가 들어 있다.
- 덕명동은 OSM 에서 대전 유성구 덕명동으로 찾아졌다(행정 경계가 아니라 지점 + 반경 700m 검색). 같은 이름의 후보가 하나뿐이어서 NEEDS_REGION(어느 덕명동인지 묻기)은 나오지 않았다.

### 1-2. 값의 출처 (decisionRoles · provenance)

| 값 | 장량동 | 덕명동 | 가정 기반 (장량동 · 미지정) |
|---|---|---|---|
| 건물 수 | 26 · 지도 자료 (OBSERVED, OSM 주거 건물 수) | 9 · 지도 자료 (OBSERVED) | 4 · dataGaps (공통 기본값) |
| 동당 세대 수 | 33 · 추정 (ESTIMATED, 바닥면적×층수÷세대당 면적) | 111 · 추정 (ESTIMATED) | 25 · dataGaps |
| 수거장 용량 | 40kg · 추정 (ESTIMATED, 세대 수×1.2kg 가정) | 133kg · 추정 | 30kg · dataGaps |
| 구간 이동 | 12분 · OBSERVED 도로 이동 0.37분 + 정차 가정 12분 | 13분 · 같은 방식 | 15분 · 모델 기본 상수 |
| 배출 시간대 | 가정 (ASSUMED) | 가정 (ASSUMED) | 가정 |
| 경로 적재 몫 | 5000kg · dataGaps | 5000kg · dataGaps | 5000kg · dataGaps |
| 직업 구성 · 배출 시간 모델 · 이동시간 방식 | assumptions | assumptions | assumptions |
| 차량 크기 · 대수 · 수거 시각 · 교통 · 민원 임계 | intentDefaults (사용자가 "기본값으로"라고 동의함) | 같음 | 같음 |
| 기간 2일 · 반복 2회 | intentGiven (사용자가 말함) | 같음 | 같음 |

provenance 가 붙는 것은 공개 지도 블록뿐이다. 가정 기반 블록은 provenance 가 null 이고, 지역 값이 모두 dataGaps 에 들어간다.

### 1-3. 교통 자료

| 사례 | trafficAvailable | 사유 (trafficReason) | trafficMode=APPLY 요청 결과 |
|---|---|---|---|
| 장량동 | true | 블록 건물 26동이 모두 장량동 행정경계 안에 있다 | UNCONFIRMED. 엔진 설정은 `trafficEnabled=true · trafficProfileId=jangryang-weekday` |
| 덕명동 | false | 장량동 판정: 블록이 장량동 행정경계 밖에 있다 | **INVALID**: "지역 '덕명동'(공개 지도 블록)에는 교통 자료가 없어 교통을 적용할 수 없습니다 … 장량동 교통 자료는 사용자가 장량동을 요청했을 때만 씁니다" |
| 가정 기반 (장량동 · 미지정) | false | 가정 기반 블록이라 지역 교통을 재현하지 않는다 | (요청하지 않음) |

### 1-4. 사용자에게 확인한 것 (NEEDS_CHOICE)

| 사례 | 첫 응답의 choices | 그 뒤 추가로 물은 것 |
|---|---|---|
| 장량동 · 덕명동 | **regionBasis(실행 범위)**, truckType, truckCount, collectionTimeMinutes, trafficMode, complaintThreshold | 없음 |
| 장량동 + 가정 기반 선택 | truckType, truckCount, collectionTimeMinutes, trafficMode, complaintThreshold (실행 범위는 사용자가 이미 답함) | 없음 |
| 지역 미지정 | truckType, truckCount, collectionTimeMinutes, trafficMode, complaintThreshold (실행 범위 질문 없음) | 없음 |
| 장량동 · 덕명동 + 교통 반영 | regionBasis, truckType, truckCount, collectionTimeMinutes, complaintThreshold | GUARD 오류로 **trafficProfileId** (아래 '발견한 문제' 1) |

'실행 범위' 질문 원문(장량동): "장량동 공개 지도 블록 — 중심 (36.078003, 129.384632), 범위 … 26동. 장량동 전체가 아니라 장량동 안의 블록 하나입니다. 이 블록으로 실행할까요? 아니면 가정 기반 가상 블록(ASSUMED_BLOCK)으로 실행할까요?" (선택지 PUBLIC_MAP_BLOCK / ASSUMED_BLOCK, 기본값 PUBLIC_MAP_BLOCK)

### 1-5. 동의 → 확인 → 실행 (기간 2일, 반복 2회, 12:00 수거, 5톤 1대)

| 사례 | 승인 | 실행 | 평균 민원 (표준편차) | 반복별 민원 | 직업별 민원 | 최대 적재율 | 평균 경로 시간 | 차량 가동률 |
|---|---|---|---|---|---|---|---|---|
| 장량동 (26동) | CONFIRMED | EXECUTED | 13.0 (2.0) | [11, 15] | 학생 0.5 · 전업주부 12.5 | 0.888 | 300분 | 14.48% |
| 덕명동 (9동) | CONFIRMED | EXECUTED | 0.0 (0.0) | [0, 0] | 0 | 0.792 | 104분 | 15.28% |

두 지역의 결과가 다른 것은 블록 구성(건물 수, 세대 수, 추정 용량)이 다르기 때문이다. 실제 민원을 예측한 값이 아니다(응답의 `notForOperationalUse=true`).

---

## 묶음 2. SES 선택 전후 비교

설정: `build_scenario`, regionId=`jangnyang`(등록 지역. supportedTravelModes = LEGACY_CONSTANT · ZONE_PROXY_HYBRID · OSRM_HYBRID).
기준 값: 1톤 1대, 건물 6동 × 25세대, 수거장 25kg, 경로 적재 몫 150kg, 12:00 수거, 기간 2일, 반복 2회, 교통 미반영.
한 쌍에서는 아래 표의 값만 바꿨다. 기준 설정을 두 번 승인 · 실행했을 때 지표가 똑같이 나왔다(같은 seed → 같은 결과). 그래서 아래 차이는 설정 차이에서 나온 것이다.

| 쌍 | 선택값 (전 → 후) | PES 차이 (structureSelection) | 서브태스크 차이 (plan_subtasks) | 엔진 설정 차이 (저장된 runs[0]) | 결과 지표 차이 | 성격 |
|---|---|---|---|---|---|---|
| 이동시간 계산 | LEGACY_CONSTANT → ZONE_PROXY_HYBRID (+ 구역 배정 ROUND_ROBIN) | 경로교통/이동시간 특수화 값 변경, **경로교통/구역배정 selected false → true** | zoneAssignmentRule NOT_GENERATED → FILLED (건물 6 > 4) | travelTimeMode, zoneAssignmentRule null → ROUND_ROBIN, routeTravelMinutes 15 → 0 | 평균 경로 시간 45 → 10분, 평균 민원 18.0 → 17.5, 반복별 [20,16] → [19,16], 가동률 74.13 → 74.01% | **엔진 동작이 바뀐다.** SimulationEngine.hopMinutes 가 구간 상수 대신 구역 간 자유주행시간으로 계산한다 |
| 차량 대수 | 1 → 2 (+ 배차 간격 30분) | 수거차량집합 값 변경, **수거차량집합/배차간격 selected false → true** | dispatchIntervalMinutes NOT_GENERATED → FILLED (건물 ≥ 2 · 차량 ≥ 2) | numTrucks 1 → 2, dispatchIntervalMinutes 0 → 30 | 평균 경로 시간 45 → 18분, 가동률 74.13 → 37.07%. **민원은 같다** (18.0, [20,16]) | 숫자 하나지만 결정 하나(배차 간격)를 새로 만든다. 이 설정에서는 민원에 영향이 없다 |
| 배출 시간 모델 | PAPER_BASELINE → POHANG_ACTUAL | 건물/거주민집합/배출시간 특수화 값 변경 | 없음 | dischargeTimeMode | 평균 민원 18.0 → 17.5, 직업별 (생산직 0 · 학생 17.5 · 주부 0.5) → (5.5 · 7.5 · 4.5), 가동률 74.13 → 44.34%, 남은 쓰레기 44.05 → 64.28kg | **엔진 동작이 바뀐다.** 직업별 배출 시각 대신 20:00~06:00 창 안에서 고르게 배출한다(SimulationEngine.dischargeOffset). 평균 민원은 거의 같지만 누가 민원을 내는지가 바뀐다 |

추가 확인 (plan 과 build 만, 실행하지 않음)

| 경우 | 결과 |
|---|---|
| ZONE_PROXY_HYBRID + 건물 4동 | LEGACY 와 비교해 서브태스크 차이가 없다(zoneAssignmentRule 이 생기지 않음). build valid |
| ZONE_PROXY_HYBRID + 건물 6동, 구역 배정 방식을 답하지 않음 | INVALID. mustAskNoDefault=[zoneAssignmentRule] (기본값이 없어 반드시 사람이 답해야 한다), intraZoneTravelMinutes 는 zoneAssignmentRule 을 기다리며 보류된다. 구역 간 자유주행시간이 없는 구간(Node_D→Node_E 등)도 함께 막힌다 |

정직하게 적어 둔다
- 세 쌍 모두 평균 민원 차이는 0~0.5건으로 작다. 짧은 실행(2일 · 2회)이라 이 차이가 의미 있는지는 이 기록으로 말할 수 없다.
- 크게 바뀐 것은 경로 시간, 가동률, 직업별 분포다. "SES 선택이 결과를 바꾼다"는 근거는 평균 민원이 아니라 이 지표들과 엔진 설정 차이에 있다.
- dischargeTimeMode 는 브리프에 "장량동에서만 허용"이라고 되어 있지만, 이 기록은 등록 지역 jangnyang 에서만 시험했다. 다른 지역에서 거절되는지는 확인하지 않았다.

---

## 묶음 3. 복수 후보 판정 (브로커 find_simulators)

등록 후보(list_candidates): bukgu-district-waste-sim(행정동), waste-collection-sim(블록), pohang-parking-sim, pohang-counter-sim, 그리고 가상 카드 2개(district-waste-sim, water-leak-sim — `fictional=true`, 응답 서버 없음). 가상 카드는 조건이 UNKNOWN 으로 나오며 추천되지 않는다.

구조화 요구는 손으로 작성해 스크립트(`BROKER_CASES`)에 고정했다.

| 사례 | 요청 | 구조화 요구 | verdict | recommended / 후보 | 후보별 조건 판정 (field: status) | 사유 |
|---|---|---|---|---|---|---|
| 단일 적합 | 원룸촌 한 블록에서 이틀 동안 수거 시각별 평균 민원 수 | waste-collection, 한 블록, 2일, [평균 민원 수] | MATCH | waste-collection-sim | waste: 기간 SATISFIED, 평균 민원 수(→meanComplaints) SATISFIED · bukgu: 평균 민원 수 UNSATISFIED(TERM_UNSUPPORTED), 기간 UNSATISFIED | bukgu 는 규모 · 지표 · 기간(최소 7일)이 모두 맞지 않는다 |
| 규모: 구 전체 | 북구 행정동 전체의 구역별 수거를 2주 | waste-collection, 행정동, 14일 | MATCH | bukgu-district-waste-sim | 두 서버 모두 기간 SATISFIED. waste 는 spatialScale MISMATCH | 같은 도메인, 규모로 갈림 |
| 규모: 블록 | 원룸촌 한 블록의 수거를 2주 | waste-collection, 한 블록, 14일 | MATCH | waste-collection-sim | 두 서버 모두 기간 SATISFIED. bukgu 는 spatialScale MISMATCH | 같은 도메인, 규모로 갈림 |
| 실행 기간으로 갈림 | 쓰레기 수거를 이틀 동안 | waste-collection, 2일 | MATCH | waste-collection-sim | waste: 기간 SATISFIED · bukgu: 기간 UNSATISFIED(CAPABILITY_MISMATCH, 7~365일) | 규모를 말하지 않아도 기간 축이 후보를 가른다 |
| 복수 적합 | 쓰레기 수거를 2주 동안 | waste-collection, 14일 | **CHOOSE** | 후보: bukgu-district-waste-sim, waste-collection-sim | 두 서버 모두 기간 SATISFIED | differences: 지역(포항 북구 행정동 / 요청 지역 공개 지도 블록), 단위(행정동 구역 집계 / 원룸촌 한 블록), 보정 자료(배출정보 표준데이터 / TMAP · 장량동 교통량 · 북구 일정)를 사용자에게 보이고 고르게 한다 |
| 조정 | 수거 방식별 탄소 배출량 | waste-collection, [탄소 배출량] | ADJUST_REQUEST | 제안: bukgu, waste | 세 폐기물 카드 모두 requiredOutputs.탄소 배출량 UNKNOWN(TERM_UNMATCHED), 조정 분류 AMBIGUOUS | 카드에 없는 지표라서 그대로 받는 서버가 없다 |
| 다른 도메인 | 교차로 교통 신호 주기 최적화 | traffic-signal, 목적 '교통 신호 최적화' | ADJUST_REQUEST | 제안: 실제 서버 4개 모두 | 조건 없음. 모든 제안에 domain MISMATCH, **changesPurpose=true** | "도메인 'traffic-signal' 을 다루는 서버가 등록돼 있지 않습니다". 고치면 다른 질문이 된다는 표시 |
| 없음 | 위 요청을 matchId 로 고쳐 다시 조회 | 같음 | 2~6바퀴 ADJUST_REQUEST → **7바퀴 NONE** | — | — | noneReason=REVISION_LIMIT ("고친 조회 5번 안에 맞는 시뮬레이터에 닿지 못했습니다") |
| 조건부 | 덕명동에서 이틀 동안 쓰레기 수거 | waste-collection, regionId 덕명동, 2일 | MATCH | waste-collection-sim | waste: **regionId CONDITIONAL(CONFIGURATION_CHECK_REQUIRED)**, 기간 SATISFIED · bukgu: regionId UNKNOWN, 기간 UNSATISFIED | 지역 자료는 구성 단계(묶음 1)에서 확정된다. 조건부는 판정 값(verdict)이 아니라 조건 판정의 상태이고, 적합으로 계산된다 |
| 시간 해상도 | 결과를 1시간 간격으로 | waste-collection, timeResolution 1시간 | ADJUST_REQUEST | 제안: bukgu, waste | 모든 카드에서 timeResolution UNKNOWN(CAPABILITY_UNDECLARED) | 어느 카드도 결과 시간 해상도를 선언하지 않았다 |
| 기간 + 해상도 | 2주 동안 1일 간격으로 | 14일 + timeResolution 1일 | ADJUST_REQUEST | 제안: bukgu, waste | 두 서버 모두 기간 SATISFIED, timeResolution UNKNOWN | 위와 같다 |

시간 축 정리
- **실행 기간(simulationDuration)은 실제로 후보를 가른다.** bukgu 는 7~365일, waste 는 1~365일이라서 이틀 요청에서는 waste 만 남는다.
- **결과 시간 해상도(timeResolution)는 현재 후보 사이에 차이가 없다.** 어느 카드도 선언하지 않았기 때문에 요청하면 모든 후보가 UNKNOWN 이 되고 ADJUST_REQUEST 로 끝난다.

---

## 발견한 문제 (고치지 않았다)

1. **교통 반영을 요청하면 NEEDS_CHOICE 목록에 trafficProfileId 가 빠지고, 다음 호출에서 GUARD 도구 오류로 나온다.** 그래서 질문 한 바퀴가 더 든다. 덕명동에서는 결국 "교통을 적용할 수 없다"로 INVALID 가 될 요청인데도, 그 전에 장량동 교통 프로파일(jangryang-weekday)을 쓸지부터 사용자에게 묻게 된다.
   재현: `create_neighborhood_scenario` regionName=덕명동, values={trafficMode: APPLY, seeds: 2}, evidence={trafficMode: '교통량을 반영해서', seeds: '반복은 2번'} → NEEDS_CHOICE(trafficProfileId 없음) → choices 를 모두 동의하고 다시 호출 → 도구 오류 "근거 검사(GUARD): trafficProfileId: 사용자에게 묻거나 동의받지 않은 기본값입니다" → 동의를 넣고 다시 호출 → INVALID. (`records.json` bundle1.result.deokmyeong_traffic.asked)
2. **장량동 공개 지도 블록의 supportedTravelModes 는 [LEGACY_CONSTANT] 뿐인데, ZONE_PROXY_HYBRID + ROUND_ROBIN 을 받아들이고 실행까지 된다.** 엔진 설정은 `travelTimeMode=ZONE_PROXY_HYBRID · routeTravelMinutes=12`로 저장됐고, 결과는 LEGACY 와 비교해 평균 경로 시간 300 → 75분, 평균 민원 13.0 → 5.5 였다. 지도 블록 건물(Node_A~Z)이 장량동 교통 구역에 어떻게 대응되는지는 이 기록으로 확인하지 못했다. dataNotice 의 "장량동 교통 자료(교통 프로파일 · 구역 이동시간)를 쓸 수 있습니다"와 supportedTravelModes 가 서로 어긋난다.
   재현: `create_neighborhood_scenario` regionName=장량동, values={travelTimeMode: ZONE_PROXY_HYBRID, zoneAssignmentRule: ROUND_ROBIN, seeds: 2} + 동의 → UNCONFIRMED → 승인 → 실행. (`bundle1.result.jangnyang_zone_proxy`)
3. (설계 확인, 버그 아님) 다른 도메인 요청은 첫 조회에서 NONE 이 아니라 ADJUST_REQUEST(모든 제안 changesPurpose=true)로 나온다. NONE 은 고친 조회 한도를 넘기거나(REVISION_LIMIT) 부를 수 있는 서버가 없을 때만 나온다(FindSimulatorsTool). 브리프의 "교통 신호 → NONE" 기대와 다르므로 그대로 적는다.
4. (참고) 덕명동은 대전 유성구 덕명동으로 찾아졌다. 검색 방식은 행정 경계가 아니라 지점 + 반경 700m 였다. 사용자가 포항의 다른 곳을 뜻했다면 이 기록만으로는 걸러지지 않는다. 다만 '실행 범위' 질문에 좌표와 범위가 나오고 OSM displayName 도 응답에 실린다.

## 후속 수정 (2ebd71ba, 같은 날 기록을 다시 만듦)

위 '발견한 문제' 1 · 2 는 고쳤다. `records.json` 은 고친 서버로 다시 만든 것이다(묶음 1~3 모두, 실행 결과 수치는 같다). 이 보고서의 1-4 표 마지막 줄과 '발견한 문제' 1 · 2 는 고치기 전의 기록이다.

| 문제 | 고친 뒤 동작 (records.json) |
|---|---|
| 1. 교통 반영 시 trafficProfileId 가 목록에서 빠짐 | 장량동: 첫 NEEDS_CHOICE 목록에 trafficProfileId 가 함께 들어가 한 바퀴로 UNCONFIRMED (`bundle1.result.jangnyang_traffic`). 덕명동: 질문 없이 첫 호출에서 INVALID — "지역 '덕명동'(공개 지도 블록)에는 교통 자료가 없어 교통을 적용할 수 없습니다 …" (`deokmyeong_traffic`, asked 0회) |
| 2. 장량동 지도 블록이 구역 근사를 받아들임 | 지도 블록은 supportedTravelModes [LEGACY_CONSTANT] 만 허용. 구역 근사 요청은 구역 배정을 묻기 전에 INVALID — "지도 블록 건물을 교통 구역에 좌표로 배정하지 않아 구역 근사를 쓸 수 없습니다" (`jangnyang_zone_proxy`). 장량동 블록 안내는 "장량동 교통 프로파일과 포항 배출 시간대를 쓸 수 있습니다(이동 시간은 구간 상수 — 지도 블록은 구역 근사를 쓰지 않습니다)"로 바뀌었다. 등록 지역 jangnyang 의 구역 근사(묶음 2)는 그대로다 |

## 이 기록으로 아직 답하지 못한 것

- 정확도 수치: 블록 세대 수 추정, 수거장 용량 추정, 정차 12분 가정이 실측과 얼마나 맞는지는 비교하지 않았다. 실측 민원과도 대조하지 않았다.
- 결과 차이의 통계적 의미: 모든 실행이 2일 · 2회라서 SES 대안 사이의 평균 민원 차이(0~0.5건)가 유의한지는 알 수 없다.
- 공개 지도 블록에서 구역 근사가 어떤 구역 배정으로 계산되는지(발견한 문제 2)
- POHANG_ACTUAL 이 장량동 밖의 지역에서 거절되는지
- bukgu-district-waste-sim 쪽의 구성 · 실행 기록(이 기록은 브로커 판정까지만 한다)
- 사람이 아닌 LLM 이 자연어를 구조화 요구로 옮길 때의 정확도(묶음 3의 구조화 요구는 손으로 작성했다)
