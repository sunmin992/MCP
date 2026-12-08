# 문서 인덱스

2026-11-06 정리. 현행 운영·계약 설명과 과거 실험·설계 기록을 구분한다. 과거 통합 명세 v1.15를 현재 코드보다 우선하는 기준으로 사용하지 않는다.

## 현재 시스템

- [명세 인덱스](specifications/README.md)
- [역할 분리와 MCP 서버 분리](specifications/roles-and-boundaries.md): 사용자 선택, 브로커 판정, 제공자 구성·실행
- [시나리오 준비 상태](specifications/scenario-readiness.md): Task 완료, 근거 검사, 최종 승인
- [사용자 표현과 제공자 대응](specifications/common-requirements-terms.md): 요구·능력 어휘 매핑
- [지역명으로 시나리오 구성](guides/NEIGHBORHOOD_SCENARIOS.md): 공개 지도·대체 블록, NEEDS_INPUT / NEEDS_CHOICE, 승인·실행
- [근거 검사](guides/EVIDENCE_GUARD.md)
- [환경 설정](guides/ENV_SETUP.md)
- [MCP 모델 연결](guides/MCP_MODEL_INTEGRATION.md)
- [교통 CSV 연결](guides/CONNECT_TRAFFIC_CSV.md)
- [장량동 데이터와 시스템 데이터 출처 목록](reference/장량동-데이터-출처-목록.md): 지역 실측 · 행정 자료 · 모델 가정 구분

## 연구 결과와 남은 검증

각 보고서는 명시된 날짜·코드·입력으로 얻은 결과다. 오래된 수치를 현재 구현의 재측정 결과로 사용하지 않는다.

- [오류 주입·자기 검토·서버 피드백](reports/llm-robustness-2026-11-05/REPORT.md)
- [공개 지도 지역 구성 실험](reports/region-resolution-2026-11-03/REPORT.md)
- [SES 변경 비용과 일관성](reports/ses-change-cost-2026-11-03/REPORT.md)
- [결정 역할 분류와 당시 방식 비교](reports/decision-roles-2026-11-04/REPORT.md)
- [구현 보완과 통합 검증](reports/implementation-2026-11-03/REPORT.md)
- [요구 추출 평가 준비·고정 구성 비교](reports/model-evaluation-2026-11-03/REPORT.md)
- [다중 턴 평가 설계](superpowers/specs/2026-11-06-다중턴-질문-평가-design.md): 계획이며 완료 결과가 아님
- [다중 턴 평가 구현 계획](superpowers/plans/2026-11-06-다중턴-질문-평가.md)

## 과거 설계와 재현 기록

- [교수님 지적 해결 설계](resolution-design-2026-11-03.md)
- [구현 보완 계획](implementation-plan-2026-11-03.md)
- [P0 당시 요구·능력 계약](specifications/request-capability-contract.md)
- [과거 통합 명세 v1.15](specifications/waste-sim-spring_SRS_SDD_TDD_v1.15.md): 2026-09-03 상태
- [초기 설계 결정](reference/DESIGN_DECISIONS.md)
- [초기 결함 조사](reference/DEBUGGING_ISSUES.md): 현행 미해결 목록이 아님
- [템플릿 처리 기록](guides/SUBTASK_TEMPLATE_FLOW.md): SES 원본화 이전 설명 포함

`reports/`의 원자료·로그와 `superpowers/`의 설계·계획은 실험 재현 및 변경 이유 확인을 위해 보존한다. 완료된 계획은 현재 기능 명세로 읽지 않는다.

## 문서 관리

- 동작을 변경하면 관련 운영 가이드와 역할·준비 상태 명세를 함께 갱신한다.
- 과거 실험의 수치는 덮어쓰지 않는다. 재측정은 입력·코드 버전과 분모를 함께 기록한다.
- 입력 준비, 후보 선택, 구성 검증, 사용자 승인, 실제 실행의 성공을 구분한다.
- 현재 구현과 무관한 삭제 도메인·폐기된 진입점 안내는 제거한다. 삭제 목록은 [정리 기록](document-cleanup-2026-11-06.md)에 있다.
