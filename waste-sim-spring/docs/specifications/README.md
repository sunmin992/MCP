# 명세 인덱스

2026-11-06 기준. 현재 시스템은 브로커와 시뮬레이터 제공자를 분리하며, 장량동 제공자의 결정·템플릿·카드 일부는 SES에서 파생한다.

## 현재 동작 설명

| 문서 | 범위 |
|---|---|
| [역할과 경계](roles-and-boundaries.md) | 사용자·LLM·브로커·제공자의 책임, 사용자 선택과 실행 승인 |
| [시나리오 준비 상태](scenario-readiness.md) | Task와 Sub-task 완료, 검증, 근거 검사 |
| [요구 표현과 능력 대응](common-requirements-terms.md) | 사용자 어휘, 제공자 용어, 조건 비교 |
| [지역 시나리오 구성](../guides/NEIGHBORHOOD_SCENARIOS.md) | 공개 지도 수집, NEEDS_CHOICE, 구성·승인·실행 |

실행되는 계약은 `RequirementContract`, `RequirementTerms`, `RequirementEvidence`와 제공자 SES·Task 명세에 구현되어 있다. 문서와 코드가 어긋나면 동작을 확인하고 해당 문서를 갱신한다. 문서의 존재만으로 구현 완료나 실험 성공을 판정하지 않는다.

## 과거 기준선

- [요구·능력 계약 P0 조사](request-capability-contract.md)는 2026-11-03 보완 이전의 조사와 변경 정책이다. 지역·기간·해상도 필드가 없다는 설명은 당시 상태다.
- [통합 명세 v1.15 / 문서 2.3](waste-sim-spring_SRS_SDD_TDD_v1.15.md)는 2026-09-03 상태와 요구사항 이력이다. 이후 브로커 분리, SES 파생, 공개 지도 구성, NEEDS_CHOICE를 모두 반영한 최신 통합 명세가 아니다.

## 버전 체계 — 문서 버전과 애플리케이션 버전은 다르다

애플리케이션 버전은 `pom.xml`, 명세 표시는 `application.properties`의 `info.spec.*`에 있다. 실행 정보에 과거 명세 번호가 표시돼도 현재 코드와 그 문서 전체의 정합성을 인증하는 것은 아니다. 이번 정리는 문서 변경이며 애플리케이션 설정을 변경하지 않았다.

## 개정 원칙

현재 동작의 설명은 위 문서에 갱신하고, 과거 실험·요구사항 기록은 당시 날짜를 명시해 보존한다. Word 원본을 Markdown으로 옮겨야 할 때는 [변환 스크립트](../../scripts/docx_to_markdown.py)를 사용할 수 있다. 변환 후에는 경로·표·코드와의 정합성을 별도로 확인한다.
