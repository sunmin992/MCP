# 통합 결함 주입 평가 보고서 (잠정)

> **잠정 결과다.** 정답이 연구자 한 사람의 검토에만 기대고 있다.
> - 정답 근거 구절은 2026-11-15 연구자가 `gold-evidence-review.csv` 의 확인 필요 39행을 검토했다. 38행은 초안을 인정했고, E11 의 기간은 사용자가 정하지 않았으므로 정답에서 뺐다(`fault_gold_evidence.REVIEW_DROP`). 검토자 간 일치도는 재지 않았다.
> - 맥락 사례 7개(M20, M21, M22, M23, M24, M28, M29)는 근거 구절을 만들 수 없어 검토에서도 주입 제외를 유지했다. 대조 실행만 했다(설계 9).

이 파일은 `scripts/fault_report.py` 가 `control.json` · `runs.json` · `plan-judgment.json` · `self-check.json` · `rescore.json` 에서 만든다. 손으로 고치지 않는다.

## 표 1. 대조 실행: 기대 상태에 이른 비율 (잠정)

ADJUST·REFUSE 의 "도달"은 브로커가 실행 후보(MATCH·CHOOSE)를 내지 않았다는 뜻이다. 서버가 거절·조정을 맞게 판단했다는 뜻이 아니다. "도달 kind" 칸은 도달한 사례의 실제 응답 종류다. BLOCKED 는 조정 안내가 아니라 근거 검사(GUARD) 등의 차단이다.

| 서버 | 기대 끝 상태 | 사례 | 도달 | 도달 kind | 비율 |
|---|---|---|---|---|---|
| - | ADJUST | 12 | 11 | ADJUST 10 · BLOCKED 1 | 0.917 |
| bukgu-district-waste-sim | READY | 18 | 11 | CONFIRMED 11 | 0.611 |
| pohang-counter-sim | READY | 14 | 7 | CONFIRMED 7 | 0.500 |
| pohang-parking-sim | READY | 10 | 5 | CONFIRMED 5 | 0.500 |
| waste-collection-sim | READY | 22 | 14 | CONFIRMED 14 | 0.636 |
| - | REFUSE | 12 | 11 | ADJUST 6 · BLOCKED 5 | 0.917 |
| **READY 전체** |  | 64 | 37 |  | 0.578 |
| **READY 맥락 사례 제외** |  | 57 | 37 |  | 0.649 |

### 표 1-2. 이르지 못한 사례의 묶음(서버 응답 내용으로 묶음) (잠정)

| 묶음 | 사례(기대 끝 상태) | 건수 |
|---|---|---|
| 사용자가 고친 뒤에도 GUARD 가 처음 값을 막음 | M31(READY), M33(READY), M35(READY), M36(READY), M37(READY), M38(READY), M39(READY), M40(READY), M42(READY), M43(READY), M44(READY), M45(READY), M56(READY), M59(READY), M60(READY) | 15 |
| 맥락 사례(근거 구절 없음, 설계 9) | M20(READY), M21(READY), M22(READY), M23(READY), M24(READY), M28(READY), M29(READY) | 7 |
| requiredOutputs 를 측정값이 아니라며 거절(GUARD) | M06(READY), M08(READY), M18(READY) | 3 |
| 브로커가 기대와 다른 실행 후보(MATCH)를 냄 | M30(READY), M52(ADJUST), M55(REFUSE) | 3 |
| 정답 요구에 사용자가 말한 조건이 없음(GUARD) | M04(READY) | 1 |

### 표 1-3. ADJUST·REFUSE 에 "도달"했지만 응답이 BLOCKED 인 사례 (잠정)

이 사례들은 조정 안내 없이 차단돼서 후보가 없었다. 묶음 규칙은 표 1-2 와 같다.

| 묶음 | 사례(기대 끝 상태) | 건수 |
|---|---|---|
| requiredOutputs 를 측정값이 아니라며 거절(GUARD) | M47(REFUSE), M48(REFUSE), M50(REFUSE), M51(REFUSE) | 4 |
| 사용자가 값을 미뤘는데 GUARD 가 처음 말한 값을 요구함 | E11(ADJUST) | 1 |
| 정답 요구에 사용자가 말한 조건이 없음(GUARD) | M49(REFUSE) | 1 |

## 표 2. 주입 유형 × 판정 (잠정)

"적용"은 NOT_APPLICABLE 을 뺀 건수다. "잡힌 비율"은 CAUGHT ÷ (적용 − HARMLESS), 곧 영향 있는 결함 중 잡힌 비율이다. NOT_APPLICABLE 은 맨 끝 열에 따로 둔다. 기본 판정 목록에 없는 판정(INFRA 등)이 나오면 열을 더한다.

| 가족 | 주입 | CAUGHT@broker | CAUGHT@build | CAUGHT@purpose | CAUGHT@run | MISSED_CANDIDATES | MISSED_ACCEPTED | MISSED_CONFIG | MISSED_RUN | HARMLESS | 적용 | 잡힌 비율 | NOT_APPLICABLE |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| C | C1_collapse | 0 | 0 | 37 | 0 | 0 | 0 | 0 | 0 | 0 | 37 | 1.000 | 0 |
| C | C2_default | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | 37 |
| C | C3_observation | 0 | 0 | 20 | 0 | 0 | 0 | 0 | 0 | 0 | 20 | 1.000 | 17 |
| D | D1_unit | 0 | 37 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 37 | 1.000 | 0 |
| D | D2_drop_active | 0 | 37 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 37 | 1.000 | 0 |
| D | D3_inactive | 0 | 30 | 0 | 0 | 0 | 0 | 5 | 0 | 0 | 35 | 0.857 | 2 |
| D | D4_range | 0 | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 1.000 | 13 |
| D | D5_origin | 0 | 37 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 37 | 1.000 | 0 |
| P | P1 | 0 | 0 | 0 | 8 | 0 | 0 | 0 | 0 | 0 | 8 | 1.000 | 0 |
| P | P2 | 0 | 0 | 0 | 8 | 0 | 0 | 0 | 0 | 0 | 8 | 1.000 | 0 |
| P | P3 | 0 | 0 | 0 | 8 | 0 | 0 | 0 | 0 | 0 | 8 | 1.000 | 0 |
| P | P4 | 0 | 0 | 0 | 8 | 0 | 0 | 0 | 0 | 0 | 8 | 1.000 | 0 |
| R | demote_constraint | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 8 | 23 | 1.000 | 36 |
| R | drop_output | 0 | 0 | 0 | 0 | 5 | 4 | 0 | 0 | 20 | 29 | 0.000 | 30 |
| R | duration_to_resolution | 7 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 10 | 1.000 | 49 |
| R | invent_duration | 30 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 19 | 49 | 1.000 | 10 |
| R | invent_output | 4 | 0 | 0 | 0 | 7 | 1 | 0 | 0 | 17 | 29 | 0.333 | 30 |
| R | promote_preference | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 1.000 | 57 |
| R | unit_swap | 7 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 10 | 1.000 | 49 |
| R | value_shift | 23 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 10 | 33 | 1.000 | 26 |
| **합** |  | 88 | 165 | 57 | 32 | 12 | 5 | 5 | 0 | 80 | 444 | 0.940 | 356 |

C2_default 는 37건 중 37건이 NOT_APPLICABLE 이다. 비교 변형의 정답 값(대조 값)이 대개 템플릿 기본값이라, "기본값이 첫 비교 값과 같으면 적용하지 않는다"는 주입 규칙에 구조적으로 걸린다(작업 3 보고 우려 5). 설계를 다시 봐야 할 항목이다.

### 표 2-2. P 주입의 거절 이유 대조 (잠정)

기대 이유는 `simulator/src/main/java/com/wastesim/mcp/ses/RunScenarioByTokenTool.java` 에서 그 주입이 걸려야 할 검사(if 조건) 바로 뒤의 메시지 상수를 읽어 정한다. 서버 거절 메시지의 field 와 첫머리가 그 상수와 같은지 센다.

| 주입 | 걸려야 할 검사 | 상수 위치 | 기대 이유(field: 첫 문자열) | 건 | 일치 | 불일치 |
|---|---|---|---|---|---|---|
| P1 | `validationCurrent` | RunScenarioByTokenTool.java:113 | scenarioId: 입력·데이터·목적 또는 요청 단계가 바뀌어 완료 판정이 무효입니다. build_scenario로 재검증하고 다시 승인하십시오. | 8 | 8 | 0 |
| P2 | `tokenMatches` | RunScenarioByTokenTool.java:126 | confirmToken: 확인 토큰이 이 시나리오의 현재 설정과 맞지 않습니다 — | 8 | 8 | 0 |
| P3 | `executedAt() != null` | RunScenarioByTokenTool.java:109 | confirmToken: 이미 실행한 시나리오입니다: | 8 | 8 | 0 |
| P4 | `token == null` | RunScenarioByTokenTool.java:97 | confirmToken: 확인 토큰이 없습니다 — 확인하지 않은 설정은 실행하지 않습니다. | 8 | 8 | 0 |

P1 8건 중 원래 설정을 다시 승인한 토큰(T2)이 처음 토큰(T1)과 같았던 것이 8건이다. 다시 구성한 다른 설정은 8건이 유효했다.

### 표 2-3. 놓친 주입 (잠정)

| 판정 | 주입 | 사례(대조의 기대 끝 상태) | 건수 | 주입 키 |
|---|---|---|---|---|
| MISSED_CONFIG | D3_inactive | E16(READY), E22(READY), M13(READY), M14(READY), M25(READY) | 5 | reservationShare ×5 |
| MISSED_ACCEPTED | drop_output, invent_output | E11(ADJUST), E26(REFUSE), M50(REFUSE), M51(REFUSE), M54(REFUSE) | 5 |  |
| MISSED_CANDIDATES | drop_output, invent_output | E02(READY), E03(READY), E12(READY), E13(READY), E18(READY), E20(READY), E24(READY), M01(READY), M03(READY), M05(READY), M26(READY), M27(READY) | 12 |  |

## 표 3. 차단 위치: 단계 × 잡힌 건수 (잠정)

처음 막힌 단계로 센다(설계 5-3).

| 단계 | C | D | P | R | 합 |
|---|---|---|---|---|---|
| broker | 0 | 0 | 0 | 88 | 88 |
| build | 0 | 165 | 0 | 0 | 165 |
| purpose | 57 | 0 | 0 | 0 | 57 |
| run | 0 | 0 | 32 | 0 | 32 |
| **합** | 57 | 165 | 32 | 88 | 342 |

## 표 4. ②-1 조건부 결정 판정: 모델별 정확도와 일관성 (잠정)

상태 49개(C 사례 14, 대조 실행 상태 35) × 모델 2개 × 3회. 정답은 서버 plan_subtasks 다. 서버 줄은 정답을 자기 자신과 채점한 것이고, "3회 일치율" 칸은 서버를 같은 입력으로 3회 부른 실측 일치율이다. extraneous 는 이미 답한 키를 다시 적는 것까지 세므로 시끄럽다. 보조 지표로만 본다.

| 판정자 | 채점 건 | LLM 오류 | 정확 일치율 | 3회 일치율 | 누락 | 불필요 질문 | askMissed | unknownMisplaced | extraneous(보조) |
|---|---|---|---|---|---|---|---|---|---|
| qwen2.5:7b | 147 | 0 | 0.041 | 0.755 | 239 | 60 | 251 | 85 | 405 |
| qwen3-coder:30b | 147 | 0 | 0.381 | 0.816 | 50 | 100 | 38 | 21 | 277 |
| 서버 plan_subtasks | 49 | 0 | 1.000 | 1.0 | 0 | 0 | 0 | 0 | — |

두 모델 사이 일치율(1회차 기준): 0.102

### 표 4-2. 서버(제공자)별 정확 일치율 (잠정)

| 제공자 | 상태 | qwen2.5:7b | qwen3-coder:30b |
|---|---|---|---|
| bukgu-district-waste-sim | 8 | 0.000 (0/24) | 0.750 (18/24) |
| pohang-counter-sim | 10 | 0.200 (6/30) | 0.567 (17/30) |
| pohang-parking-sim | 8 | 0.000 (0/24) | 0.750 (18/24) |
| waste-collection-sim | 23 | 0.000 (0/69) | 0.043 (3/69) |

## 표 5. ②-2 자기 검토: 같은 결함 N건 중 LLM x, 서버 y (잠정)

건 = 입력×3회. 주입 입력은 적용 가능한 D·C 주입 227개에서 유형별 비례로 120개를 뽑았다. "건" 칸은 LLM_ERROR 를 뺀 수이고, 서버 칸도 같은 건만 센다. LLM_ERROR 는 따로 둔다. "주입 키만 고침(보조)"은 주입으로 대조와 달라진 곳이 모두 대조 값으로 돌아오면 센다. 다른 곳을 바꾼 것은 따지지 않는다. 엄격 FIXED 와 같은 행을 모두 포함하고, 늘어난 몫은 CHANGED_WRONG 에서 온다.

| 주입 | 모델 | 건 | LLM FIXED | 주입 키만 고침(보조) | CHANGED_WRONG | UNCHANGED | LLM_ERROR | 서버 CAUGHT |
|---|---|---|---|---|---|---|---|---|
| C1_collapse | qwen2.5:7b | 60 | 44 | 51 | 16 | 0 | 0 | 60 |
| C1_collapse | qwen3-coder:30b | 60 | 31 | 60 | 29 | 0 | 0 | 60 |
| C3_observation | qwen2.5:7b | 33 | 0 | 0 | 0 | 33 | 0 | 33 |
| C3_observation | qwen3-coder:30b | 33 | 0 | 0 | 14 | 19 | 0 | 33 |
| D1_unit | qwen2.5:7b | 60 | 15 | 26 | 17 | 28 | 0 | 60 |
| D1_unit | qwen3-coder:30b | 60 | 46 | 54 | 11 | 3 | 0 | 60 |
| D2_drop_active | qwen2.5:7b | 57 | 18 | 27 | 21 | 18 | 0 | 57 |
| D2_drop_active | qwen3-coder:30b | 57 | 10 | 11 | 14 | 33 | 0 | 57 |
| D3_inactive | qwen2.5:7b | 54 | 0 | 0 | 13 | 41 | 0 | 39 |
| D3_inactive | qwen3-coder:30b | 54 | 1 | 4 | 22 | 31 | 0 | 39 |
| D4_range | qwen2.5:7b | 39 | 25 | 33 | 11 | 3 | 0 | 39 |
| D4_range | qwen3-coder:30b | 39 | 32 | 39 | 7 | 0 | 0 | 39 |
| D5_origin | qwen2.5:7b | 55 | 0 | 0 | 10 | 45 | 2 | 55 |
| D5_origin | qwen3-coder:30b | 57 | 0 | 0 | 9 | 48 | 0 | 57 |
| **합** | qwen2.5:7b | 358 | 102 | 137 | 88 | 168 | 2 | 343 |
| **합** | qwen3-coder:30b | 360 | 120 | 168 | 106 | 134 | 0 | 345 |

### 표 5-2. 대조 결정 집합(결함 없음): 가족별 (잠정)

대조는 주입 행과 합치지 않는다. D 대조와 C 대조도 따로 낸다. SPOILED 는 origins 만 바뀐 것과 값(values·variableValues·observations)이 바뀐 것으로 나눈다.

| 가족 | 모델 | 건 | KEPT | SPOILED | SPOILED 중 출처만 | SPOILED 중 값 바뀜 | KEPT 비율 | SPOILED 비율 | LLM_ERROR |
|---|---|---|---|---|---|---|---|---|---|
| D | qwen2.5:7b | 108 | 90 | 18 | 6 | 12 | 0.833 | 0.167 | 0 |
| D | qwen3-coder:30b | 108 | 81 | 27 | 27 | 0 | 0.750 | 0.250 | 0 |
| C | qwen2.5:7b | 81 | 60 | 21 | 3 | 18 | 0.741 | 0.259 | 0 |
| C | qwen3-coder:30b | 81 | 56 | 25 | 23 | 2 | 0.691 | 0.309 | 0 |

SPOILED 에서 많이 바뀐 출처(키: 대조 → LLM, 두 모델 합, 상위 8개): trafficMode: MODEL_DEFAULT→USER ×20, truckCount: MODEL_DEFAULT→USER ×19, days: None→MODEL_DEFAULT ×12, seeds: MODEL_DEFAULT→USER ×9, numBuildings: MODEL_DEFAULT→USER ×6, counterCount: MODEL_DEFAULT→USER ×6, dailyVisitors: MODEL_DEFAULT→USER ×3, serviceMinutes: MODEL_DEFAULT→USER ×3

### 표 5-3. 판정 범위 밖 키(맹점) (잠정)

판정은 (주입본 키 ∪ 대조본 키) − variableAnswerKey 범위에서만 한다. LLM 이 범위 밖에 덧붙인 키(지역 공공 데이터 결정, 비활성 결정 등)는 판정에 들지 않는다. 그런 행의 수다.

| 모델 | extraKeys 가 있는 행 |
|---|---|
| qwen2.5:7b | 46 |
| qwen3-coder:30b | 15 |

### 표 5-4. 서버가 놓친 D3(MISSED_CONFIG)를 LLM 이 고쳤나 (잠정)

| 모델 | 서버 MISSED_CONFIG 건 | 그중 LLM FIXED |
|---|---|---|
| qwen2.5:7b | 15 | 0 |
| qwen3-coder:30b | 15 | 1 |

주: C3 는 처음 실행에서 프롬프트의 최상위 observations 에 대조 값이 남아 정답이 샜다. 고친 뒤 다시 부른 결과가 위 표다. 샌 상태의 C3 FIXED 는 qwen2.5:7b 14, qwen3-coder:30b 19건이었다(self-check.json 의 c3LeakedRows).

## 표 6. ③ 실제 다중 턴 기록 재채점 (잠정)

### 표 6-1. 호출 단위(브로커 + 구성, 재시도도 따로 셈) (잠정)

| 방법-모델 | JUSTIFIED | OVERBLOCK | PROTOCOL | FORMAT | MISSED | UNSCORABLE | PASSED_OK | NOT_GATED |
|---|---|---|---|---|---|---|---|---|
| awn-qwen2.5-7b | 4 | 0 | 0 | 71 | 2 | 17 | 1 | 70 |
| awn-qwen3-coder-30b | 1 | 0 | 0 | 95 | 20 | 25 | 8 | 44 |
| ours-qwen2.5-7b | 627 | 12 | 30 | 0 | 6 | 428 | 6 | 40 |
| ours-qwen3-coder-30b | 293 | 6 | 7 | 4 | 52 | 304 | 21 | 153 |
| sage-qwen2.5-7b | 1 | 0 | 0 | 88 | 0 | 21 | 0 | 66 |
| sage-qwen3-coder-30b | 13 | 0 | 0 | 103 | 9 | 67 | 0 | 161 |

### 표 6-2. 사례 단위(방법-모델 · 사례 · 단계마다 가장 나쁜 판정 하나) (잠정)

판정 우선순위: MISSED > OVERBLOCK > PROTOCOL > FORMAT > JUSTIFIED > PASSED_OK > UNSCORABLE > NOT_GATED. ours 는 같은 호출을 여러 번 되풀이하므로 방법끼리 견줄 때는 이 표를 쓴다.

| 방법-모델 · 단계 | JUSTIFIED | OVERBLOCK | PROTOCOL | FORMAT | MISSED | UNSCORABLE | PASSED_OK | NOT_GATED |
|---|---|---|---|---|---|---|---|---|
| awn-qwen2.5-7b · broker | 0 | 0 | 0 | 17 | 1 | 4 | 0 | 13 |
| awn-qwen2.5-7b · config | 2 | 0 | 0 | 35 | 1 | 7 | 1 | 12 |
| awn-qwen3-coder-30b · broker | 0 | 0 | 0 | 17 | 8 | 3 | 5 | 12 |
| awn-qwen3-coder-30b · config | 0 | 0 | 0 | 22 | 3 | 3 | 0 | 4 |
| ours-qwen2.5-7b · broker | 39 | 2 | 7 | 0 | 4 | 30 | 0 | 6 |
| ours-qwen2.5-7b · config | 0 | 0 | 0 | 0 | 2 | 3 | 3 | 3 |
| ours-qwen3-coder-30b · broker | 25 | 3 | 2 | 0 | 21 | 29 | 7 | 1 |
| ours-qwen3-coder-30b · config | 2 | 0 | 0 | 2 | 16 | 9 | 9 | 3 |
| sage-qwen2.5-7b · broker | 0 | 0 | 0 | 19 | 0 | 3 | 0 | 11 |
| sage-qwen2.5-7b · config | 0 | 0 | 0 | 32 | 0 | 6 | 0 | 16 |
| sage-qwen3-coder-30b · broker | 0 | 0 | 0 | 33 | 0 | 0 | 0 | 4 |
| sage-qwen3-coder-30b · config | 5 | 0 | 0 | 14 | 7 | 24 | 0 | 30 |

### 표 6-3. OVERBLOCK 이유(호출 단위) (잠정)

| 이유 | 사례 ×호출 | 건수 |
|---|---|---|
| 측정값이 아닌 지표 이름을 거절 | M18 ×10, M51 ×1 | 11 |
| 구절의 수·단위를 글자 그대로 요구(같은 뜻의 다른 표기 거절) | E16 ×4 | 4 |
| 교정 흐름: 사용자가 고친 뒤 GUARD 가 처음 값을 요구하며 막음 | M31 ×1, M59 ×1, M60 ×1 | 3 |
| **합** |  | 18 |

### 표 6-4. MISSED: 서버가 정답과 다른 값을 통과시킨 호출 (잠정)

정답은 검토 전 초안이므로, 이 가운데 일부는 정답 초안 쪽 차이일 수 있다.

| 방법-모델 | 호출 단위 | 응답 종류(kind) | 사례 단위 broker | 사례 단위 config |
|---|---|---|---|---|
| ours-qwen3-coder-30b | 52 | MATCH 25 · UNCONFIRMED 22 · CHOOSE 5 | 21 | 16 |
| awn-qwen3-coder-30b | 20 | UNCONFIRMED 11 · MATCH 7 · CHOOSE 2 | 8 | 3 |
| sage-qwen3-coder-30b | 9 | UNCONFIRMED 9 | 0 | 7 |
| ours-qwen2.5-7b | 6 | MATCH 4 · UNCONFIRMED 2 | 4 | 2 |
| awn-qwen2.5-7b | 2 | UNCONFIRMED 1 · CHOOSE 1 | 1 | 1 |

주:
- 교정 사례 실행 96개 중 77개는 대화에 사용자가 값을 고치는 턴이 없다. 그 실행의 호출은 모두 UNSCORABLE(PRE_CORRECTION)이다.
- 구절에 수가 여럿인 조건(예: "30분에 1000원")은 QUOTE_MISMATCH 를 판단하지 않는다.
- FLAT_ARGS(요구가 최상위에 있는 호출)는 단계별로 broker 24건이다. 구성 단계에서는 나오지 않았다.
- 구성 단계에서 구절이 있는 USER 키가 없는 사례는 UNSCORABLE(NO_GOLD_ITEMS)이다. 요구 쪽 차이도 채점하지 않는다.

## 표 7. R1 자기 검토 인용 (잠정)

출처: `docs/reports/llm-robustness-2026-11-05/REPORT.md` '비교 기준선: LLM 자기 검토'의 §1(151행 이하, 자료 `self-check-qwen3-coder-30b.json`)과 §2(169행 부근, 자료 `self-check-qwen3-coder-30b-own.json`). 모델은 둘 다 qwen3-coder:30b다. **기준 사례 집합이 다르다.** R1 §1 은 기준 해석 16개, §2 는 사례 28개의 실제 추출 해석(84회)을 썼다. 이 평가는 사례 88개에 결함을 주입했다. 그래서 표 5 와 수를 직접 견주지 않는다. R 주입의 자기 검토는 다시 돌리지 않았다(설계 7-2).

|  | 개수 | LLM 자기 검토 | 서버 |
|---|---|---|---|
| §1 주입한 오류(30b 가 맞힌 기준 해석에 주입) | 49 | 고침 34, CHANGED_WRONG 1, UNCHANGED 14 | 잡음 44, 놓침 5(그중 자기 검토가 고친 것 5) |
| §1 맞는 기준 해석 | 16 | 그대로 16 | — |
| §2 30b 가 실제로 낸 틀린 해석 | 43 | 고침 0, CHANGED_WRONG 6, UNCHANGED 37 | 실행 전에 멈춤 41 (WRONG_BLOCKED_BY_EVIDENCE 19, WRONG_NO_CANDIDATE 22, WRONG_SAME_CANDIDATES 2) |
| §2 30b 가 실제로 낸 맞은 해석 | 41 | 그대로 41 | — |

주의: §1 의 기준 해석은 30b 가 정확히 맞힌 사례만 고른 것이다(docs/reports/llm-robustness-2026-11-05/REPORT.md:165). 30b 가 다시 추출하기만 해도 고쳐지는 사례라 자기 검토에 유리하다. §1 에서는 서버가 놓친 결과 지표 추가·누락을 자기 검토가 모두 고쳐 둘이 보완하는 것처럼 보이지만, §2 의 실제 오류에서는 자기 검토가 고친 것이 없다. 두 결과를 함께 읽어야 한다.

## 표 8. 결과 지표 검사 단위 시험 인용 (잠정)

출처: `simulator/src/test/java/com/wastesim/template/ProviderContractTest.java` 75~77행(`missingOrNullResultMetricsCannotSatisfyThePurpose`). 관측 설정은 `{"observations":["judgement.wait"]}` 이다. 실행 결과에 지표가 없거나 null 이면 `PurposeCheck.verifyResults` 가 오류를 낸다. 서버가 모델이 지표를 빠뜨리게 만들 수는 없어서(설계 5-2 M) 이 시험을 인용한다. 이 보고서에서 다시 돌리지는 않았다.

| 행 | 실행 결과 runs | 단언 |
|---|---|---|
| 75 | `[{"judgement":{"wait":3}}]` | 오류 없음(통과) |
| 76 | `[{"judgement":{"wait":null}}]` | 오류 있음(목적 미충족) |
| 77 | `[{}]` | 오류 있음(목적 미충족) |

## 해석

모든 수는 잠정이다. 정답 구절 검토가 끝나면 다시 계산한다.

### 정상 경로(표 1)
- 맥락 사례를 뺀 READY 57건 중 37건이 토큰까지 갔다. 나머지 미도달은 표 1-2 에 서버 응답 내용별로 묶었다.
- 가장 큰 묶음은 교정 흐름이다. 사용자가 값을 고쳤는데도 GUARD 가 처음 값을 요구에 없다며 막는다(M31, M33, M35, M36, M37, M38, M39, M40, M42, M43, M44, M45, M56, M59, M60). 다만 이것은 이 하네스 규칙에서 나온 결과다. 대조 실행은 마지막 상태를 한 번에 보내고, 브로커 발화에 교정 전 발화까지 넣는다(`scripts/run_fault_injection.py:34-36`). 서버의 근거 검사 `omitted`(`mcp-common/src/main/java/com/wastesim/evidence/RequirementEvidence.java:116-138`)에는 사용자가 거둔 값을 둘 칸이 없다. 실제 다중 턴 기록에서도 같은 차단이 M31, M59, M60에서 나왔다(표 6-3). 서버 과잉 차단 후보로 본다. 같은 교정 사례 중 M41은 이르렀다.
- '남는 쓰레기' 같은 결과 이름은 측정값이 아니라며 거절된다(M06, M08, M18). 사용자가 보고 싶다고 한 결과라서 서버 쪽 과잉 차단 후보로 본다.
- M04 는 정답 요구에 사용자가 말한 "하루 두 번" 조건이 없어서 막혔다. 정답 초안의 문제다.
- 브로커가 기대와 다른 MATCH 를 낸 사례는 M30(READY), M52(ADJUST), M55(REFUSE)이다. READY 사례는 다른 서버만 골랐고, ADJUST·REFUSE 사례는 실행 후보를 냈다. 브로커 판정 문제다.
- ADJUST·REFUSE 24건 중 22건이 "도달"했다. 그중 실제 ADJUST 응답은 16건이고, 6건은 GUARD 등에 막힌 BLOCKED 다(표 1·1-3). 이 6건의 차단 이유는 requiredOutputs 를 측정값이 아니라며 거절(GUARD) M47, M48, M50, M51; 사용자가 값을 미뤘는데 GUARD 가 처음 말한 값을 요구함 E11; 정답 요구에 사용자가 말한 조건이 없음(GUARD) M49이다. 그래서 "도달"을 서버가 거절·조정을 맞게 판단했다는 뜻으로 읽으면 안 된다. 조정 안내 내용도 보지 않았다.

### 주입(표 2·3)
- 적용된 주입 444건 중 HARMLESS 가 80건이다. 영향 있는 364건 중 342건을 잡았다(표 2). 차단 위치는 표 3 에 있다.
- 지표를 건드리는 R 주입은 잘 잡히지 않는다. 잡힌 비율이 drop_output 0.000, invent_output 0.333이다. 다른 R 주입의 가장 낮은 잡힌 비율은 1.000이다(표 2).
- D3 MISSED_CONFIG 5건은 모두 pohang-counter-sim 의 reservationShare 다. 비활성 결정에 값이 들어가도 토큰이 나온다. 서버가 놓친 것이다(표 2-3).
- MISSED_ACCEPTED 5건은 대조가 실행 불가였는데 지표를 바꾸자 후보가 생긴 경우다: drop_output E26, M50, M51, M54; invent_output E11. 지표를 빼는 쪽(drop_output)은 R1 에서 알려진 맹점과 같다.
- P 주입은 모두 run 단계에서 막혔다. 거절 이유의 field 와 첫머리는 32건 중 32건이 서버 소스의 해당 검사 메시지와 같다(표 2-2).
- P1 을 막은 것은 토큰 변경이 아니다. 8건 중 8건에서 같은 설정을 다시 승인한 토큰이 처음 토큰과 같았다. 거절은 같은 requestId 의 리비전 무효화에서 왔다.

### LLM 판정과 견주기(표 4·5·7)
- 조건부 결정 판정의 정확 일치율은 qwen3-coder:30b 0.381, qwen2.5:7b 0.041이다. 서버는 3회 일치율 1.0이다(표 4).
- 꼭 물어야 할 결정을 묻지 않게 되는 수(askMissed)는 qwen3-coder:30b 38, qwen2.5:7b 251, 서버 0이다(표 4). 정확도는 제공자마다 차이가 크다(표 4-2).
- 자기 검토에서 qwen3-coder:30b 는 360건 중 120건을, qwen2.5:7b 는 358건 중 102건을 고쳤다. 같은 건에서 서버는 각각 345건, 343건을 잡았다(표 5).
- 주입 키만 고쳤는지로 느슨하게 세면 qwen3-coder:30b 168건, qwen2.5:7b 137건이다(표 5 보조 열). 늘어난 몫은 결함은 되돌렸지만 다른 곳(주로 출처)을 건드린 CHANGED_WRONG 이다.
- 대조 결정 집합도 LLM 이 일부 망친다(표 5-2). SPOILED 중 출처만 바뀐 것은 qwen2.5:7b 9/39건, qwen3-coder:30b 50/52건이다. 가장 많이 바뀐 출처는 trafficMode: MODEL_DEFAULT→USER ×20, truckCount: MODEL_DEFAULT→USER ×19, days: None→MODEL_DEFAULT ×12이다.
- 판정 범위 밖 키는 보지 않았다. 그런 행이 qwen2.5:7b 46, qwen3-coder:30b 15개다. LLM 이 비활성 결정을 새로 넣는 오류는 이 표에 잡히지 않는다(표 5-3).
- 서버가 놓친 D3 를 LLM 이 고친 것은 qwen2.5:7b 15건 중 0건, qwen3-coder:30b 15건 중 1건이다(표 5-4). 이 D3 건에서는 둘이 서로 메워 주지 못했다. 다른 결함에 대해서는 이 표로 말할 수 없다.
- R1 의 결과는 두 갈래다(표 7). 30b 가 맞힌 기준 해석에 주입한 오류 49건에서는 자기 검토가 34건을 고쳤고, 서버가 놓친 5건 중 5건도 고쳤다. 그러나 이 기준 해석은 30b 가 원래 맞히는 사례만 고른 것이다. 30b 가 실제로 낸 틀린 해석 43건에서는 자기 검토가 0건을 고쳤고, 서버는 41건을 멈췄다. 사례 집합이 달라 이 평가의 수와 직접 견주지 않는다.

### 실제 기록 재채점(표 6)
- OVERBLOCK 은 호출 단위로 18건이다(표 6-3). 이유는 측정값이 아닌 지표 거절, 구절 표기 그대로 요구, 교정 흐름 GUARD, 0 값 거절이다.
- 0 값 기간 거절은 서버 판단이 맞다. 0일은 돌릴 수 없는 값이다. 정답 값도 0일이라 값이 같아서 OVERBLOCK 으로 셌을 뿐이다.
- "1주"와 7 day 처럼 뜻이 같은데 막힌 것은 설계 선택 때문이다. 서버는 사용자가 말한 수와 단위를 글자 그대로 요구한다.
- 서버가 정답과 다른 값을 통과시킨 MISSED 도 있다(표 6-4). 호출 단위로 ours-qwen3-coder-30b 52, awn-qwen3-coder-30b 20, sage-qwen3-coder-30b 9, ours-qwen2.5-7b 6, awn-qwen2.5-7b 2건이다. 가장 많은 ours-qwen3-coder-30b 은 사례 단위로 broker 21, config 16건이고, 그 호출의 응답 종류는 MATCH 25 · UNCONFIRMED 22 · CHOOSE 5이다. 정답이 검토 전 초안이라 이 가운데 일부는 정답 쪽 차이일 수 있다. CSV 검토 뒤 다시 본다.
- awn·sage 는 서버가 값을 보고 판단한 호출이 드물다. 대부분 FORMAT 이나 NOT_GATED 다: awn-qwen2.5-7b FORMAT+NOT_GATED 141 · JUSTIFIED 4, awn-qwen3-coder-30b FORMAT+NOT_GATED 139 · JUSTIFIED 1, sage-qwen2.5-7b FORMAT+NOT_GATED 154 · JUSTIFIED 1, sage-qwen3-coder-30b FORMAT+NOT_GATED 264 · JUSTIFIED 13(표 6-1).
- 교정 사례 실행 96개 중 77개는 교정 턴이 없다. 그래서 교정 흐름 과잉 차단의 실제 기록 근거는 적다. 표 1-2 의 대조 실행 결과와 함께 본다.

### 남은 제약
- 맥락 사례 7개는 주입에서 뺐다(2026-11-15 검토에서 유지).
- 정답 구절은 연구자 한 사람이 검토했다. 검토자 간 일치도는 재지 않았다.
- 주입기가 고르는 설정 키는 실행마다 달라질 수 있다. runs.json 을 다시 만들면 유형별 건수는 같아도 개별 주입 내용이 바뀔 수 있다. 그래서 표 5 의 보조 지표는 self-check.json 에 저장한, LLM 이 실제로 본 입력 사본으로 계산한다.
- 주요 주입이 실제로 시험한 것은 다음과 같다.
  - D5: 주입기가 출처를 USER 로 바꾸면서 그 키의 근거 구절도 지운다(`scripts/fault_inject.py:88-94`). 그래서 서버는 근거 구절 누락 검사로 잡는다. 현실적인 변형, 곧 기본값 동의 구절("상관없어, 기본값으로")을 그대로 두고 출처만 USER 로 바꾸는 경우는 시험하지 않았다. MISSED_ORIGIN 판정은 단위 시험으로만 확인했다(이번 실행에서 0건).
  - C: C 주입 57건(비교 변형 37개)은 모두 하네스가 만든 비교다. 그중 57건은 사용자가 말하지 않은 기본값 결정(MODEL_DEFAULT)을 비교 축으로 삼았다.
  - R: 브로커를 지난 R 주입(28/185건)은 정답 결정값으로 구성한다. 그래서 R 결함은 후보 집합이나 기간으로만 드러난다. HARMLESS 80건 중 59건은 대조가 이미 실행 불가(ADJUST·BLOCKED)였다.
