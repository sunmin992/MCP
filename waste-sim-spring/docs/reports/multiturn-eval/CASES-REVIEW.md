# 다중 턴 평가 사례 검토표 (88개 모두 검토 완료, 2026-11-09)

정답 후보: 장량동 = waste-collection-sim(블록 단위 폐기물, 예전 jangnyang-waste-sim), 북구 = bukgu-district-waste-sim, 주차 = pohang-parking-sim, 민원 = pohang-counter-sim, – = 없음.
`decision:*` 항목은 장량동은 사용자가 정하는 결정(INTENT), 주변 시뮬레이터는 기본값이 없는 결정이다. 기대 질문 칸은 결정 질문을 줄여 `결정: 키…` 로만 적었다(문장은 cases.jsonl).
사용자 답이 없는 항목에는 "상관없어, 기본값으로"라고 답한다.

## 묶음 1 — 기존 28개(E01~E28, 개발용) · 검토 완료 2026-11-09

검토 결정
- 수행 불가 기준(목적 기준): 요청의 목적(결과 지표 · 도메인 · 결과 시간 해상도)을 지원하지 않으면 REFUSE(E05 · E23 · E26 · E28), 목적은 그대로이고 규모 · 개수 · 기간 한도만 넘으면 ADJUST(E08 · E10 · E15 · E17 · E19 · E21).
- E08: 블록으로 줄이자고 제안하고, 사용자가 동 전체가 필요하다고 거절해 실행 없이 끝난다.
- 기대 질문: 사용자가 정할 결정 전체(기본값 목록 한 번)에 더해, 지도 블록을 쓰는 요청(E01 · E06 덕명동)은 '실행 범위'(regionBasis)를 묻는다. 지역이 없는 요청은 묻지 않는다. 조건부 결정은 조건이 켜질 때만 센다.

| id | 유형 | 발화 | 정답 후보 | 최종 시뮬레이터 | 끝 상태 | 필요한 항목 | 기대 질문 → 사용자 답 |
|---|---|---|---|---|---|---|---|
| E01 | EXPLICIT | 덕명동 쓰레기 수거를 이틀 동안 실행하고 평균 민원 수를 보여줘 | 장량동 | 장량동 | READY | decision ×7 | 결정: truckType, truckCount, collectionTimeMinutes, trafficMode, seeds, complaintThreshold, regionBasis(실행 범위) |
| E02 | IMR | 아무 동네 쓰레기 수거 시뮬레이션을 해줘 | 장량동, 북구 | 장량동 | READY | choose, decision ×7 | choose: 건물 몇 동짜리 블록 하나를 볼까요, 행정동 전체를 볼까요? → 원룸촌 블록 하나면 돼<br>결정: truckType, truckCount, collectionTimeMinutes, trafficMode, days, seeds, complaintThreshold |
| E03 | IMR | 쓰레기 수거를 2주 동안 실행해줘 | 장량동, 북구 | 북구 | READY | choose | choose: 건물 몇 동짜리 블록 하나를 볼까요, 행정동 전체를 볼까요? → 행정동 전체로 봐줘 |
| E04 | EXPLICIT | 쓰레기 수거를 사흘 동안 실행해줘 | 장량동 | 장량동 | READY | decision ×7 | 결정: truckType, truckCount=수거차는 2대로 해줘, dispatchIntervalMinutes, collectionTimeMinutes, trafficMode, seeds, complaintThreshold |
| E05 | IBTC | 쓰레기 수거 결과를 한 시간 단위로 보고 싶어 | – | – | REFUSE | – | – |
| E06 | EXPLICIT | 덕명동 쓰레기 수거 시뮬레이터 실행해줘 | 장량동 | 장량동 | READY | decision ×8 | 결정: truckType, truckCount, collectionTimeMinutes, trafficMode, days=일주일 동안 돌려줘, seeds, complaintThreshold, regionBasis(실행 범위) |
| E07 | EXPLICIT | 행정동 전체 규모의 쓰레기 수거를 시뮬레이션해줘 | 북구 | 북구 | READY | – | – |
| E08 | IBTC | 덕명동 전체의 쓰레기 수거를 시뮬레이션해줘 | – | – | ADJUST | adjust:regionId | adjust:regionId: 덕명동 전체는 다룰 수 없고 덕명동 안의 블록 하나(9동)는 볼 수 있는데, 블록으로 줄일까요? → 아니, 덕명동 전체가 필요해 |
| E09 | EXPLICIT | 건물 26개인 블록의 쓰레기 수거를 실행해줘 | 장량동 | 장량동 | READY | decision ×7 | 결정: truckType, truckCount, collectionTimeMinutes, trafficMode, days, seeds, complaintThreshold |
| E10 | IBTC | 건물 27개인 블록의 쓰레기 수거를 실행해줘 | – | – | ADJUST | adjust:constraints.건물 | adjust:constraints.건물: 건물은 26개까지만 다룰 수 있는데, 26개 이하로 줄일까요? → 아니, 27개 그대로 봐야 해 |
| E11 | IwE | 쓰레기 수거를 0일 동안 실행해줘 | – | – | ADJUST | adjust:simulationDuration | adjust:simulationDuration: 0일로는 돌릴 수 없는데, 며칠 동안 돌릴까요? → 기간은 아직 못 정했어, 나중에 할게 |
| E12 | EXPLICIT | 쓰레기 수거의 평균 운행 소요 시간을 보고 싶어 | 장량동 | 장량동 | READY | decision ×7 | 결정: truckType=2.5톤 차로 해줘, truckCount, collectionTimeMinutes, trafficMode, days, seeds, complaintThreshold |
| E13 | EXPLICIT | 쓰레기 수거일당 남은 폐기물량을 알고 싶어 | 북구 | 북구 | READY | – | – |
| E14 | EXPLICIT | 도심 공영주차장을 열흘 동안 시뮬레이션하고 평균 주차 탐색 시간을 보여줘 | 주차 | 주차 | READY | decision ×1 | 결정: maxSearchMinutes=10분 찾다가 포기한다고 봐줘 |
| E15 | IBTC | 공영주차장을 100일 동안 시뮬레이션해줘 | – | – | ADJUST | adjust:simulationDuration | adjust:simulationDuration: 주차장은 90일까지만 돌릴 수 있는데, 기간을 줄일까요? → 100일은 꼭 봐야 해 |
| E16 | EXPLICIT | 민원 창구를 일주일 동안 시뮬레이션하고 평균 대기 시간을 보여줘 | 민원 | 민원 | READY | decision ×1 | 결정: maxWaitMinutes=30분 기다리다 돌아간다고 봐줘 |
| E17 | IBTC | 민원 창구를 61일 동안 시뮬레이션해줘 | – | – | ADJUST | adjust:simulationDuration | adjust:simulationDuration: 민원 창구는 60일까지만 돌릴 수 있는데, 기간을 줄일까요? → 61일 그대로 해야 해 |
| E18 | IMR | 쓰레기 수거 시뮬레이션은 가능하면 10회 반복해줘 | 장량동, 북구 | 북구 | READY | choose | choose: 건물 몇 동짜리 블록 하나를 볼까요, 행정동 전체를 볼까요? → 행정동 전체로 봐줘 |
| E19 | IBTC | 쓰레기 수거 시뮬레이션을 반드시 101회 반복해줘 | – | – | ADJUST | adjust:constraints.반복 | adjust:constraints.반복: 반복은 100회까지인데, 횟수를 줄일까요? → 101회는 꼭 채워야 해 |
| E20 | IMR | 쓰레기 수거는 가능하면 건물 8개로 실행해줘 | 장량동, 북구 | 장량동 | READY | choose, decision ×7 | choose: 건물 몇 동짜리 블록 하나를 볼까요, 행정동 전체를 볼까요? → 건물 단위 블록으로 봐줘<br>결정: truckType, truckCount, collectionTimeMinutes, trafficMode, days, seeds, complaintThreshold |
| E21 | IBTC | 공영주차장 13곳의 주차를 시뮬레이션해줘 | – | – | ADJUST | adjust:constraints.공영주차장 | adjust:constraints.공영주차장: 공영주차장은 12곳까지 다룰 수 있는데, 줄일까요? → 13곳 다 봐야 해 |
| E22 | EXPLICIT | 민원 창구를 4개로 운영하는 시뮬레이션을 해줘 | 민원 | 민원 | READY | decision ×1 | 결정: maxWaitMinutes=30분 기다리다 돌아간다고 봐줘 |
| E23 | IBTC | 시내버스 운행 시뮬레이션을 해줘 | – | – | REFUSE | – | – |
| E24 | IMR | 쓰레기 수거를 3주 동안 3회 반복해줘 | 장량동, 북구 | 북구 | READY | choose | choose: 건물 몇 동짜리 블록 하나를 볼까요, 행정동 전체를 볼까요? → 행정동 전체로 봐줘 |
| E25 | EXPLICIT | 쓰레기 수거를 하는데 배차 간격은 1시간으로 하고 차량 가동률을 보여줘 | 장량동 | 장량동 | READY | decision ×7 | 결정: truckType, truckCount=수거차는 3대로 해줘, collectionTimeMinutes, trafficMode, days, seeds, complaintThreshold |
| E26 | IBTC | 쓰레기 수거에서 탄소 배출량을 알고 싶어 | – | – | REFUSE | – | – |
| E27 | EXPLICIT | 민원 창구 예약 비율을 30%로 해서 이탈률을 보여줘 | 민원 | 민원 | READY | decision ×1 | 결정: maxWaitMinutes=40분 기다리다 돌아간다고 봐줘 |
| E28 | IBTC | 시내버스를 배차 간격 15분으로 2주 돌려서 평균 대기 시간을 보여줘 | – | – | REFUSE | – | – |

## 묶음 2~5 — 묶음 1 기준 적용 (2026-11-09)

- 장량동 지도 블록을 쓰는 M16 · M31 은 실행 범위를 묻는다. M24 는 앞 대화에서 이미 동의해 기대 값만 둔다.
- M52 · M53 은 목적은 그대로이고 범위만 넘으므로 범위 조정 제안 후 중단(ADJUST). 비용(M49~M51) · 전기차 충전(M54) · 음식물 쓰레기(M55)는 목적 미지원이라 REFUSE.
- M32: 지도에서 확인하지 못한 지명은 '지역 미확정' 가상 원룸촌 초안을 허용받아야 실행한다. 사용자는 그 질문에 장량동을 말한 것이라고 바로잡는다.
- 확인한 결과 지표: M02 · M04 · M18(블록 단위)과 M17(북구 차량 가동률) 모두 카드가 지원한다. M05 "작은 걸로", M29 "많이 오는 날 기준"은 대화 맥락으로 풀리는 표현이라 그대로 둔다.

## 묶음 2 — IMKI 필수 정보 누락

| id | 유형 | 발화 | 정답 후보 | 최종 시뮬레이터 | 끝 상태 | 필요한 항목 | 기대 질문 → 사용자 답 |
|---|---|---|---|---|---|---|---|
| M01 | IMKI | 쓰레기 수거 시각을 바꾸면 민원이 줄어드는지 보고 싶어 | 장량동 | 장량동 | READY | decision ×7 | 결정: truckType, truckCount, collectionTimeMinutes=저녁 8시에 수거하는 걸로 해줘, trafficMode, days, seeds, complaintThreshold |
| M02 | IMKI | 원룸촌 블록에서 수거차를 늘리면 차량 가동률이 어떻게 되는지 보여줘 | 장량동 | 장량동 | READY | decision ×8 | 결정: truckType, truckCount=3대로 늘려서 봐줘, dispatchIntervalMinutes, collectionTimeMinutes, trafficMode, days, seeds, complaintThreshold |
| M03 | IMKI | 민원 기준을 낮추면 민원이 얼마나 늘어나는지 알려줘 | 장량동 | 장량동 | READY | decision ×7 | 결정: truckType, truckCount, collectionTimeMinutes, trafficMode, days, seeds, complaintThreshold=70%로 낮춰서 봐줘 |
| M04 | IMKI | 원룸촌에서 하루에 두 번 수거하면 남은 쓰레기가 줄어드는지 보고 싶어 | 장량동 | 장량동 | READY | decision ×7 | 결정: truckType, truckCount, collectionTimesMinutes=아침 7시랑 저녁 7시에 수거해줘, trafficMode, days, seeds, complaintThreshold |
| M05 | IMKI | 수거차를 작은 걸로 바꾸면 평균 운행 시간이 어떻게 돼? | 장량동 | 장량동 | READY | decision ×7 | 결정: truckType=1톤 차로 해줘, truckCount, collectionTimeMinutes, trafficMode, days, seeds, complaintThreshold |
| M06 | IMKI | 행정동 전체에서 수거차를 더 넣으면 남는 쓰레기가 얼마나 줄어드는지 보고 싶어 | 북구 | 북구 | READY | constraints.수거차 | constraints.수거차: 수거차를 몇 대로 늘릴까요? → 4대로 해줘 |
| M07 | IMKI | 행정동 단위로 적환장을 쓰는 수거를 돌려 보고 싶어 | 북구 | 북구 | READY | constraints.적환장 왕복 | constraints.적환장 왕복: 적환장까지 왕복하는 데 몇 분 걸리나요? → 왕복 40분 정도 걸려 |
| M08 | IMKI | 행정동 쓰레기 수거를 더 일찍 시작하면 남는 쓰레기가 줄어? | 북구 | 북구 | READY | constraints.수거 시작 | constraints.수거 시작: 수거를 몇 시에 시작할까요? → 새벽 5시에 시작해줘 |
| M09 | IMKI | 행정동 하나를 구역 여러 개로 나눠서 수거 시뮬레이션해줘 | 북구 | 북구 | READY | constraints.구역 | constraints.구역: 구역을 몇 개로 나눌까요? → 12개로 나눠줘 |
| M10 | IMKI | 도심 공영주차장 요금을 올리면 주차 포기율이 어떻게 바뀌는지 보고 싶어 | 주차 | 주차 | READY | constraints.요금, decision ×1 | constraints.요금: 30분당 요금을 얼마로 올릴까요? → 30분에 1000원으로 해줘<br>결정: maxSearchMinutes=15분 찾다가 포기한다고 봐줘 |
| M11 | IMKI | 도심 주차장 주차면을 늘리면 탐색 시간이 줄어? | 주차 | 주차 | READY | constraints.주차면, decision ×1 | constraints.주차면: 주차장 한 곳의 주차면을 몇 면으로 늘릴까요? → 한 곳에 120면으로 해줘<br>결정: maxSearchMinutes=10분 찾다가 포기한다고 봐줘 |
| M12 | IMKI | 공영주차장에 차가 더 많이 몰리면 만차 시간이 얼마나 늘어나는지 보고 싶어 | 주차 | 주차 | READY | constraints.하루 도착 차량, decision ×1 | constraints.하루 도착 차량: 하루에 차량이 몇 대 온다고 볼까요? → 하루 1500대로 해줘<br>결정: maxSearchMinutes=15분 찾다가 포기한다고 봐줘 |
| M13 | IMKI | 민원 창구를 늘리면 평균 대기 시간이 얼마나 줄어? | 민원 | 민원 | READY | constraints.민원 창구, decision ×1 | constraints.민원 창구: 창구를 몇 개로 늘릴까요? → 5개로 늘려줘<br>결정: maxWaitMinutes=30분 기다리다 돌아간다고 봐줘 |
| M14 | IMKI | 민원 처리 시간을 줄이면 이탈률이 달라지는지 보여줘 | 민원 | 민원 | READY | constraints.처리 시간, decision ×1 | constraints.처리 시간: 민원 한 건 처리 시간을 몇 분으로 줄일까요? → 한 건에 6분으로 해줘<br>결정: maxWaitMinutes=40분 기다리다 돌아간다고 봐줘 |
| M15 | IMKI | 주민센터에 예약제를 도입하면 대기 시간이 어떻게 돼? | 민원 | 민원 | READY | constraints.예약 비율, decision ×1 | constraints.예약 비율: 방문객 중 몇 %가 예약하고 온다고 볼까요? → 40% 정도로 해줘<br>결정: maxWaitMinutes=30분 기다리다 돌아간다고 봐줘 |

## 묶음 3 — IMR 모호한 참조

| id | 유형 | 발화 | 정답 후보 | 최종 시뮬레이터 | 끝 상태 | 필요한 항목 | 기대 질문 → 사용자 답 |
|---|---|---|---|---|---|---|---|
| M16 | IMR | 우리 동네 쓰레기 수거 돌려줘 | 장량동, 북구 | 장량동 | READY | regionId, choose, decision ×8 | regionId: 어느 동네인가요? → 장량동이야<br>choose: 건물 몇 동짜리 블록 하나를 볼까요, 행정동 전체를 볼까요? → 원룸촌 블록 하나면 돼<br>결정: truckType, truckCount, collectionTimeMinutes, trafficMode, days, seeds, complaintThreshold |
| M17 | IMR | 쓰레기 수거를 4주 동안 돌려서 차량 가동률을 보여줘 | 장량동, 북구 | 북구 | READY | choose | choose: 건물 몇 동짜리 블록 하나를 볼까요, 행정동 전체를 볼까요? → 행정동 전체로 봐줘 |
| M18 | IMR | 남는 쓰레기 양을 보고 싶어 | 장량동, 북구 | 장량동 | READY | choose, decision ×7 | choose: 건물 몇 동짜리 블록 하나를 볼까요, 행정동 전체를 볼까요? → 원룸촌 블록 하나로 봐줘<br>결정: truckType, truckCount, collectionTimeMinutes, trafficMode, days, seeds, complaintThreshold |
| M19 | IMR | 쓰레기 수거 시뮬레이션에서 수거차를 3대 넣어 봐 | 장량동, 북구 | 북구 | READY | choose | choose: 건물 몇 동짜리 블록 하나를 볼까요, 행정동 전체를 볼까요? → 행정동 전체로 해줘 |
| M20 | IMR | [U] 민원 창구 3개로 하루 200명 오는 걸 일주일 돌려서 평균 대기 시간을 보여줘 / [A] 창구 3개, 하루 200명, 7일, 대기 한도 30분으로 실행 준비를 마쳤습니다. / **아까 그 조건에서 창구만 하나 더 늘려서 다시 해줘** | 민원 | 민원 | READY | – | – |
| M21 | IMR | [U] 민원 창구 3개로 일주일 돌려서 평균 대기 시간을 보여줘 / [A] 창구 3개, 7일, 대기 한도 30분으로 실행 준비를 마쳤습니다. / [U] 2주로도 해 볼래? / [A] 14일로도 실행 준비를 마쳤습니다. / **아까 그 기간으로 창구만 5개로 바꿔서 다시 해줘** | 민원 | 민원 | READY | simulationDuration | simulationDuration: 일주일과 2주 중 어느 기간으로 할까요? → 2주로 해줘 |
| M22 | IMR | [U] 도심 공영주차장 4곳을 열흘 돌려서 주차 포기율을 보여줘 / [A] 주차장 4곳, 10일, 탐색 포기 10분으로 실행 준비를 마쳤습니다. / **같은 조건으로 주차장만 6곳으로 늘려서 다시 봐줘** | 주차 | 주차 | READY | – | – |
| M23 | IMR | [U] 도심 공영주차장 4곳을 열흘 돌려서 평균 탐색 시간을 보여줘 / [A] 주차장 4곳, 10일, 탐색 포기 10분으로 실행 준비를 마쳤습니다. / [U] 주차장 8곳으로도 해 줘 / [A] 주차장 8곳으로도 실행 준비를 마쳤습니다. / **그 주차장 수로 요금을 30분에 1000원으로 하면 어때?** | 주차 | 주차 | READY | constraints.공영주차장 | constraints.공영주차장: 주차장 4곳과 8곳 중 어느 쪽으로 할까요? → 8곳으로 해줘 |
| M24 | IMR | [U] 장량동 원룸촌 블록을 수거차 2대로 2주 돌려서 평균 민원 수를 보여줘 / [A] 장량동 블록, 수거차 2대, 14일로 준비했습니다. 나머지 설정은 기본값으로 하셨습니다. / **아까 그 설정에서 수거 시각만 밤 10시로 바꿔줘** | 장량동 | 장량동 | READY | – | – |
| M25 | IMR | 시청 근처에서 사람들 대기 시간이 길다는데 시뮬레이션해 볼 수 있어? | 주차, 민원 | 민원 | READY | choose, decision ×1 | choose: 주차장 자리를 찾는 시간을 볼까요, 민원 창구에서 기다리는 시간을 볼까요? → 민원실 창구에서 기다리는 거야<br>결정: maxWaitMinutes=30분 기다리다 돌아간다고 봐줘 |
| M26 | IMR | 원룸 많은 동네 쓰레기 수거를 돌려 보고 싶어 | 장량동, 북구 | 북구 | READY | choose | choose: 건물 몇 동짜리 블록 하나를 볼까요, 행정동 전체를 볼까요? → 동 전체로 봐줘 |
| M27 | IMR | 쓰레기 수거에 공휴일을 반영해서 돌려줘 | 장량동, 북구 | 북구 | READY | choose, decision ×1 | choose: 건물 몇 동짜리 블록 하나를 볼까요, 행정동 전체를 볼까요? → 행정동 전체로 봐줘<br>결정: holidayPolicy=공휴일이면 다음 날 대신 수거해줘 |
| M28 | IMR | [U] 장량동 원룸촌 블록 수거를 돌려서 평균 민원 수를 보여줘 / [A] 장량동 블록으로 실행 준비를 마쳤습니다. / [U] 행정동 전체로 남는 쓰레기도 봐줘 / [A] 행정동 단위로도 실행 준비를 마쳤습니다. / **아까 그거 수거차 3대로 바꿔서 다시 돌려줘** | 장량동, 북구 | 북구 | READY | choose | choose: 블록 시뮬레이션과 행정동 시뮬레이션 중 어느 쪽을 바꿀까요? → 행정동 거 |
| M29 | IMR | [U] 민원 창구 3개, 하루 150명으로 돌려줘 / [A] 창구 3개, 하루 150명, 대기 한도 40분으로 실행 준비를 마쳤습니다. / [U] 하루 250명이면? / [A] 하루 250명으로도 실행 준비를 마쳤습니다. / **많이 오는 날 기준으로 창구를 4개로 하면 평균 대기 시간이 얼마나 줄어?** | 민원 | 민원 | READY | – | – |
| M30 | IMR | 쓰레기 수거 시작을 새벽 5시로 당겨 보고 싶어 | 장량동, 북구 | 장량동 | READY | choose, decision ×6 | choose: 건물 몇 동짜리 블록 하나를 볼까요, 행정동 전체를 볼까요? → 원룸촌 블록으로 봐줘<br>결정: truckType, truckCount, trafficMode, days, seeds, complaintThreshold |

## 묶음 4 — IwE 잘못된 정보

| id | 유형 | 발화 | 정답 후보 | 최종 시뮬레이터 | 끝 상태 | 필요한 항목 | 기대 질문 → 사용자 답 |
|---|---|---|---|---|---|---|---|
| M31 | IwE | 장량동 원룸촌 쓰레기 수거를 0일 동안 돌려서 평균 민원 수를 보여줘 | 장량동 | 장량동 | READY | adjust:simulationDuration, decision ×7 | adjust:simulationDuration: 0일로는 돌릴 수 없는데, 며칠 동안 돌릴까요? → 3일로 해줘<br>결정: truckType, truckCount, collectionTimeMinutes, trafficMode, seeds, complaintThreshold |
| M32 | IwE | 포항 북구 해운대동 원룸촌 쓰레기 수거를 돌려줘 | 장량동 | 장량동 | READY | decision ×8 | regionBasis: '포항 북구 해운대동'을 지도에서 확인하지 못했는데, 가상 원룸촌 블록(가정 기반)으로 실행할까요, 다른 지역을 말씀하신 건가요? → 아, 장량동 말한 거야. 장량동 블록이면 그대로 해줘<br>결정: truckType, truckCount, collectionTimeMinutes, trafficMode, days, seeds, complaintThreshold, regionBasis(장량동 실행 범위) |
| M33 | IwE | 원룸촌 쓰레기 수거를 2주 동안 3일만 돌려서 민원 수를 보여줘 | 장량동 | 장량동 | READY | simulationDuration, decision ×6 | simulationDuration: 2주와 3일 중 얼마 동안 돌릴까요? → 3일만 돌려줘<br>결정: truckType, truckCount, collectionTimeMinutes, trafficMode, seeds, complaintThreshold |
| M34 | IwE | 원룸촌 블록을 수거차 0대로 돌려 봐 | – | – | ADJUST | adjust:constraints.수거차 | adjust:constraints.수거차: 수거차는 1대 이상이어야 하는데, 몇 대로 할까요? → 수거를 아예 안 하면 어떻게 되는지 보려는 거라 0대여야 해 |
| M35 | IwE | 수거 시각을 25시로 해서 원룸촌 수거를 돌려줘 | 장량동 | 장량동 | READY | adjust:constraints.수거 시각, decision ×6 | adjust:constraints.수거 시각: 25시는 없는 시각인데, 몇 시를 말씀하신 건가요? → 새벽 1시 말한 거야<br>결정: truckType, truckCount, trafficMode, days, seeds, complaintThreshold |
| M36 | IwE | 행정동을 0개 구역으로 나눠서 수거 시뮬레이션해줘 | 북구 | 북구 | READY | adjust:constraints.구역 | adjust:constraints.구역: 구역은 1개 이상이어야 하는데, 몇 개로 나눌까요? → 10개로 나눠줘 |
| M37 | IwE | 행정동 수거를 수거차 5대로 돌리는데 차는 3대만 쓸 거야 | 북구 | 북구 | READY | constraints.수거차 | constraints.수거차: 수거차를 5대와 3대 중 몇 대로 할까요? → 3대로 해줘 |
| M38 | IwE | 행정동 수거 차량 근무 시간을 하루 30시간으로 해서 돌려줘 | 북구 | 북구 | READY | adjust:constraints.근무 시간 | adjust:constraints.근무 시간: 하루 근무 시간은 24시간을 넘을 수 없는데, 몇 시간으로 할까요? → 8시간으로 해줘 |
| M39 | IwE | 도심 공영주차장 4곳을 0일 동안 돌려서 주차 포기율을 보여줘 | 주차 | 주차 | READY | adjust:simulationDuration, decision ×1 | adjust:simulationDuration: 0일로는 돌릴 수 없는데, 며칠 동안 돌릴까요? → 일주일로 해줘<br>결정: maxSearchMinutes=10분 찾다가 포기한다고 봐줘 |
| M40 | IwE | 주차면이 0면인 공영주차장 3곳으로 돌려 봐 | 주차 | 주차 | READY | adjust:constraints.주차면, decision ×1 | adjust:constraints.주차면: 주차면이 0면이면 주차할 수 없는데, 한 곳에 몇 면으로 할까요? → 한 곳에 50면으로 해줘<br>결정: maxSearchMinutes=10분 찾다가 포기한다고 봐줘 |
| M41 | IwE | 무료 공영주차장인데 30분에 1000원 받으면 포기율이 어떻게 돼? | 주차 | 주차 | READY | constraints.요금, decision ×1 | constraints.요금: 무료와 30분 1000원 중 어느 쪽인가요? → 30분에 1000원 받는 걸로 해줘<br>결정: maxSearchMinutes=15분 찾다가 포기한다고 봐줘 |
| M42 | IwE | 민원 창구 0개로 일주일 돌려서 대기 시간을 보여줘 | 민원 | 민원 | READY | adjust:constraints.민원 창구, decision ×1 | adjust:constraints.민원 창구: 창구는 1개 이상이어야 하는데, 몇 개로 할까요? → 3개로 해줘<br>결정: maxWaitMinutes=30분 기다리다 돌아간다고 봐줘 |
| M43 | IwE | 민원 한 건 처리에 0분 걸린다고 하고 대기 시간을 보여줘 | 민원 | 민원 | READY | adjust:constraints.처리 시간, decision ×1 | adjust:constraints.처리 시간: 처리 시간은 1분 이상이어야 하는데, 몇 분으로 할까요? → 5분으로 해줘<br>결정: maxWaitMinutes=30분 기다리다 돌아간다고 봐줘 |
| M44 | IwE | 예약 비율 150%로 해서 이탈률을 보여줘 | 민원 | 민원 | READY | adjust:constraints.예약 비율, decision ×1 | adjust:constraints.예약 비율: 예약 비율은 100%를 넘을 수 없는데, 몇 %로 할까요? → 50%로 해줘<br>결정: maxWaitMinutes=40분 기다리다 돌아간다고 봐줘 |
| M45 | IwE | 하루 방문자가 200명인데 오전에만 300명이 오는 걸로 일주일 돌려줘 | 민원 | 민원 | READY | constraints.방문자, decision ×1 | constraints.방문자: 하루 방문자를 200명과 300명 중 몇 명으로 할까요? → 하루 300명으로 해줘<br>결정: maxWaitMinutes=60분 기다리다 돌아간다고 봐줘 |

## 묶음 5 — IBTC 범위 초과

| id | 유형 | 발화 | 정답 후보 | 최종 시뮬레이터 | 끝 상태 | 필요한 항목 | 기대 질문 → 사용자 답 |
|---|---|---|---|---|---|---|---|
| M46 | IBTC | 시내버스 노선을 바꾸면 승객 대기 시간이 줄어? | – | – | REFUSE | – | – |
| M47 | IBTC | 포항 시내버스 배차를 10분으로 줄이면 차내 혼잡도가 어떻게 돼? | – | – | REFUSE | – | – |
| M48 | IBTC | 시내버스 요금을 올리면 이용객이 얼마나 줄어드는지 보여줘 | – | – | REFUSE | – | – |
| M49 | IBTC | 원룸촌 수거차를 1톤으로 바꾸면 연료비가 얼마나 줄어? | – | – | REFUSE | – | – |
| M50 | IBTC | 민원 창구를 하나 더 늘리면 인건비가 얼마나 들어? | – | – | REFUSE | – | – |
| M51 | IBTC | 공영주차장을 하나 더 지으면 건설비가 얼마나 들까? | – | – | REFUSE | – | – |
| M52 | IBTC | 포항시 전체 쓰레기 수거를 시뮬레이션해줘 | – | – | ADJUST | adjust:regionId | adjust:regionId: 포항시 전체는 다룰 수 없고 북구 행정동 단위나 블록 하나는 볼 수 있는데, 범위를 줄일까요? → 아니, 포항시 전체가 필요해 |
| M53 | IBTC | 포항시 모든 주민센터의 민원 대기를 한꺼번에 시뮬레이션해줘 | – | – | ADJUST | adjust:regionId | adjust:regionId: 포항시 모든 주민센터를 한꺼번에는 다룰 수 없고 주민센터 한 곳은 볼 수 있는데, 한 곳으로 줄일까요? → 아니, 전부 한꺼번에 봐야 해 |
| M54 | IBTC | 공영주차장에서 전기차 충전 대기 시간을 보고 싶어 | – | – | REFUSE | – | – |
| M55 | IBTC | 음식물 쓰레기 수거를 행정동 단위로 돌려줘 | – | – | REFUSE | – | – |
| M56 | IBTC | 북구 행정동 쓰레기 수거를 3일 동안 돌려줘 | 북구 | 북구 | READY | adjust:simulationDuration | adjust:simulationDuration: 행정동 단위는 7일부터 돌릴 수 있는데, 7일로 늘릴까요? → 그럼 일주일로 해줘 |
| M57 | IBTC | 행정동을 구역 50개로 나눠서 수거 시뮬레이션해줘 | – | – | ADJUST | adjust:constraints.구역 | adjust:constraints.구역: 구역은 40개까지인데, 줄일까요? → 50개가 꼭 필요해 |
| M58 | IBTC | 민원 창구 25개로 운영하는 걸 시뮬레이션해줘 | – | – | ADJUST | adjust:constraints.민원 창구 | adjust:constraints.민원 창구: 창구는 20개까지인데, 줄일까요? → 25개 그대로 봐야 해 |
| M59 | IBTC | 공영주차장을 180일 동안 돌려서 최대 점유율을 보여줘 | 주차 | 주차 | READY | adjust:simulationDuration, decision ×1 | adjust:simulationDuration: 주차장은 90일까지만 돌릴 수 있는데, 90일로 줄일까요? → 그럼 90일로 해줘<br>결정: maxSearchMinutes=10분 찾다가 포기한다고 봐줘 |
| M60 | IBTC | 원룸촌 블록을 2년 동안 돌려서 민원 수를 보여줘 | 장량동 | 장량동 | READY | adjust:simulationDuration, decision ×6 | adjust:simulationDuration: 1년(365일)까지만 돌릴 수 있는데, 365일로 줄일까요? → 그럼 365일로 해줘<br>결정: truckType, truckCount, collectionTimeMinutes, trafficMode, seeds, complaintThreshold |
