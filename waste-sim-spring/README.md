# Waste Sim Spring

생활폐기물 수거 정책을 실험하는 Spring Boot 기반 DEVS 시뮬레이션 및 MCP 서버다.
장량동 원룸촌 모델을 기반으로 하며, 다른 지역은 공개 지도에서 최대 26동의 주거 블록을 찾아 구성한다.
자료를 확보하지 못하면 사유와 함께 가상 블록을 제안한다. 자연어 해석은 MCP 클라이언트 LLM이, 구성과 검증은 서버가 담당한다.
미제시 INTENT 기본값은 `NEEDS_CHOICE`로 사용자에게 사용 여부를 묻고, 답을 반영해 구성한 뒤 확인 화면에서 별도로 실행 승인을 받는다.
[지역 시나리오 구성 가이드](docs/guides/NEIGHBORHOOD_SCENARIOS.md)를 참고한다.

## 문서

연구의 검증 범위는 **자연어 요청 → 요구·선택과 일치하는 실행 조건 → 실행 및 요청 지표 제공**이다.
평가의 성공은 이 절차의 성공을 뜻하며, 사용자의 이해·현실 모델의 타당성·의사결정 개선·사용자 목적 달성을 입증하지 않는다.
AwN·SAGE와의 비교도 각 보고서의 사례·모델·검사 범위에서 해석한다. 결과 해석의 제공 자체는 사용자 유용성 검증이 아니다.
[평가 주장 범위와 결과 해석](docs/reports/multiturn-eval/INTERPRETATION-SCOPE.md)을 참고한다.

- [문서 인덱스](docs/README.md)
- [현재 명세와 과거 기준선](docs/specifications/README.md)
- [역할 분리와 사용자 선택](docs/specifications/roles-and-boundaries.md)
- [시나리오 준비 상태·근거 검사](docs/specifications/scenario-readiness.md)

과거 통합 명세 v1.15는 2026-09-03 기록이며 현재 동작 전체를 설명하지 않는다. 연구 결과는 각 보고서의 실행 시점과 검사 범위를 함께 읽는다.

## 실행

요구 환경은 Java 21이다. Maven은 래퍼가 받아 오므로 따로 설치하지 않아도 된다.

이 프로젝트에서 실행하는 MCP 서버는 브로커와 블록 폐기물 제공자 두 프로세스다. 별도 프로젝트의 구 단위 폐기물·주차·민원 창구 제공자도 브로커에 등록한다.

| 모듈 | 서버 | 주소 | 하는 일 |
|---|---|---|---|
| `broker` | 브로커 MCP 서버 | `http://localhost:8089/mcp` | 등록된 시뮬레이터의 능력 카드로 후보를 찾고 매칭한다(3·4단계). `verdict` 가 `MATCH` 면 추천 서버와 연결 정보(`endpoint`)를, `ADJUST_REQUEST` 면 요청을 어떻게 고치면 어느 서버를 쓸 수 있는지(`requestAdjustments`)를 낸다. `MATCH` 뒤에는 그 대화에서 브로커를 다시 부르지 말라고 안내하고(`nextStep`), 같은 MCP 세션에서 다시 조회하면 알리고 로그에 남긴다 |
| `simulator` | 장량동 시뮬레이터 MCP 서버 | `http://localhost:8090/mcp` | 템플릿 · 서브태스크 · 시나리오 · 실행(5~14단계). 확인 화면 `http://localhost:8090/` |
| `mcp-common` | — | — | 도구 계약(`McpToolProvider` · `ToolResult`)과 네 시뮬레이터가 공유하는 Task 완료 판정·단위별 숫자 근거 규칙 |
| `template-generator` | — | — | 서버가 아니다. 시뮬레이터 소스를 읽어 서브태스크 템플릿 초안을 만들고, 손으로 쓴 템플릿과 칸별로 대조한다([기록](docs/reports/template-generator-2026-10-05/REPORT.md)) |

시뮬레이터는 뜰 때 한 번 자기 능력 카드를 브로커의 `POST /api/simulators` 로
등록한다(0단계). 등록은 MCP 도구가 아니다 — LLM 이 카드를 지어 등록하지 못하게 문을 나눴다.
브로커는 등록을 `broker/data/registry.json` 에 남겨 다시 떠도 기억하고, 시뮬레이터는 꺼질 때
`DELETE /api/simulators/{serverId}` 로 등록을 해제한다. 브로커가 아직 안 떠 있으면 시뮬레이터는
등록에 성공할 때까지만 30초마다 다시 시도한다.

루트에서 둘을 각각 띄운다(창 두 개). jar 를 만들지 않고 최신 소스로 바로 뜬다.

```powershell
.\mvnw.cmd -q -pl broker -am spring-boot:run
```

```powershell
.\mvnw.cmd -q -pl simulator -am spring-boot:run
```

터미널에서 직접 띄울 때 로그의 한글이 깨지면 먼저 `chcp 65001` 을 실행한다 — 서버 로그는 UTF-8 인데
Windows 터미널은 기본 코드 페이지 949 로 열린다.

VS Code 에서 이 폴더를 열었으면 `Ctrl+Shift+B` 로 둘을 함께 띄운다(`.vscode/tasks.json`). 이 작업은
터미널을 UTF-8 로 바꾼 뒤 서버를 띄우므로 따로 할 것이 없다.

두 서버 터미널에는 도구 호출마다 명세 그림의 단계와 결과가 한 줄씩 찍힌다(로거 `mcp.calls`).
LLM 쪽 화면에는 모델이 보낸 것과 받은 것만 보이므로, 서버가 무엇을 받아 어떻게 판정했는지는
여기서 본다. 줄 앞의 `[8자리]` 는 호출 하나의 요청 id 다.

```
[브로커]     [3 조회] domain=쓰레기수거 · scale=한 동네 · env=[교통량] · objective=…하루에 몇 번…
[브로커]     [4 매칭] MATCH → jangnyang-waste-sim (http://localhost:8090/mcp) · 근거 4
[시뮬레이터] [5 템플릿] get_templates → 16개
[시뮬레이터] [9·10 시나리오] build_scenario → scn-… · 5벌 · UNCONFIRMED · 미승인 8
[시뮬레이터] [12 확인] scn-… → 사람이 확인 화면에서 승인 · 토큰 발급
```
MCP 클라이언트(Claude Code 등)는 `.mcp.json` 으로 두 서버를 따로 잡는다. 상세 설정은
[환경 설정 가이드](docs/guides/ENV_SETUP.md)를 참고한다.

## 시뮬레이터 구성

"시뮬레이터를 만들어 줘"류 요청은 한 문장으로 답할 수 없으므로, 서버가 질문의 규칙을 소유하고
LLM 이 그 규칙대로 물어 구성을 모은다. 장량동의 규칙 원본은
[`ses/jangnyang-ses.json`](simulator/src/main/resources/ses/jangnyang-ses.json)이며 템플릿은 SES에서 파생된다.
무엇을 묻는지, 언제 묻는지(생성 조건), 답이 실행 설정의 어느 필드로 가는지를 적는다. 조회 경로에
LLM 호출이 없다. 해석은 LLM 이, 완료 판정 · 값 검증 · 실행 허용은 서버가 한다.

템플릿 초안은 코드에서 뽑을 수 있다. `template-generator` 가 설정 클래스 · 검증기 · enum 을 읽어
값 종류 · 선택지 · 기본값 · 범위 · 단위를 근거와 함께 채운다(초기값이 null 이면 설정 클래스의 대체값을 따라간다).
장량동 템플릿과 대조하면 손으로 쓴 값이 있는 칸의 87%(47/54)가 일치한다. 엔진 코드에서 생성 조건도 뽑는다 — 필드를 읽는 자리를 감싸는 조건을 모아,
16개 중 12개가 손으로 쓴 조건과 같고 나머지 4개는 더 넓다(필요한 질문을 빠뜨리는 경우는 0). 어느 필드를
물을지와 생성 조건을 좁히는 일은 제공자가 정한다.

```powershell
.\mvnw.cmd -q -pl template-generator -am install -DskipTests
.\mvnw.cmd -q -pl template-generator exec:java
```

## 검증

전체 테스트는 래퍼로 돌린다 — 개발 머신과 CI가 같은 Maven(3.9.14)을 쓰게 하려는 것이다.
래퍼를 사용하면 개발 환경마다 Maven 버전이 달라지는 것을 줄일 수 있다.

```powershell
.\mvnw.cmd -B test
```

macOS·Linux에서는 `./mvnw -B test`를 쓴다. 2026-11-03 지역 일반화 보고서의 당시 루트 기준선은 **902건 중 899건 통과, 3건 스킵**이다
(브로커 156 · 시뮬레이터 701 · 템플릿 생성기 45). Python 참조 엔진(`adev-master/waste_sim`)이 없는 머신에서는
3건(`PythonWasteSimAdapterTest`)이 조건부 중단된다. 독립 제공자를 포함한 결과와 보완 범위는
[지역 일반화 구현 결과](docs/reports/neighborhood-generalization-2026-11-03/REPORT.md)를 참고한다.

브랜치를 크게 옮긴 직후에는 `clean`을 붙인다. `target/test-classes`에 남은 옛 테스트
클래스가 삭제된 클래스를 참조해 JUnit 탐색 자체가 깨지고, 실패 지점이 테스트가 아니라
`TestEngine ... failed to discover tests`로 나와 원인을 찾기 어렵다.

```powershell
.\mvnw.cmd -B clean test
```
