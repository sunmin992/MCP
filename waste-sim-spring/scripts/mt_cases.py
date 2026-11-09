"""다중 턴 질문 평가 사례 형식과 검증. 표준 라이브러리만 쓴다."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_SES = {
    "waste-collection-sim": ROOT / "simulator/src/main/resources/ses/waste-collection-templates.json",
    "bukgu-district-waste-sim": ROOT.parent / "district-waste-sim/src/main/resources/ses/district-templates.json",
    "pohang-parking-sim": ROOT.parent / "parking-sim/src/main/resources/ses/parking-templates.json",
    "pohang-counter-sim": ROOT.parent / "counter-sim/src/main/resources/ses/counter-templates.json",
}
CARDS = {
    "waste-collection-sim": ROOT / "simulator/src/main/resources/mcp/waste-collection-capability-card.json",
    "bukgu-district-waste-sim": ROOT.parent / "district-waste-sim/src/main/resources/mcp/district-capability-card.json",
    "pohang-parking-sim": ROOT.parent / "parking-sim/src/main/resources/mcp/parking-capability-card.json",
    "pohang-counter-sim": ROOT.parent / "counter-sim/src/main/resources/mcp/counter-capability-card.json",
}
AWN = {"EXPLICIT", "IMKI", "IMR", "IwE", "IBTC"}
SAGE = {"Explicit", "Ambiguous", "Infeasible"}
END = {"READY", "ADJUST", "REFUSE"}
COMMON = ["regionId", "simulationDuration", "timeResolution", "requiredOutputs"]
REQUIRED = ["id", "awnType", "sageType", "utterance", "intent", "expected", "expectedCandidates",
            "neededAspects", "expectedQuestions", "endState", "reviewed"]


def templates() -> dict:
    out = {}
    for sid, path in _SES.items():
        d = json.loads(path.read_text(encoding="utf-8"))
        out[sid] = d["templates"] if isinstance(d, dict) else d
    return out


# 템플릿에는 없지만 서버가 기본값 목록으로 묻는 결정: 지도 블록을 쓸 때의 '실행 범위'
EXTRA_DECISIONS = {"waste-collection-sim": [dict(answerKey="regionBasis", valueType="ENUM", defaultValue="PUBLIC_MAP_BLOCK",
                                                 allowed=["PUBLIC_MAP_BLOCK", "ASSUMED_BLOCK"])]}


def case_decisions(tpls: dict, sid: str) -> list:
    return tpls.get(sid, []) + EXTRA_DECISIONS.get(sid, [])


def card(server_id: str) -> dict:
    return json.loads(CARDS[server_id].read_text(encoding="utf-8"))


PRIOR_AGENT = "앞서 정한 내용:"


def said(case: dict) -> str:
    # 대화에 이미 있는 것 전부: 앞 대화의 사용자 턴 · 어시스턴트가 확인한 내용(차례대로) + 이번 발화
    prior = [t["text"] if t["role"] == "user" else f"{PRIOR_AGENT} {t['text']}" for t in case.get("priorTurns", [])]
    return " ".join(prior + [case["utterance"]])


def aspect_vocabulary(case: dict) -> list:
    reqs = case.get("expected", {}).get("requirements", {})
    vocab = list(COMMON)
    vocab += [f"{k}.{r['name']}" for k in ("constraints", "preferences") for r in reqs.get(k, [])]
    vocab += ["choose"] + [f"adjust:{a}" for a in vocab[:]]
    tpls = templates()
    for sid in case.get("expectedCandidates", []):
        vocab += [f"decision:{t['answerKey']}" for t in case_decisions(tpls, sid)]
    return vocab + ["none"]


def _fits(t: dict, v) -> bool:
    vt = t["valueType"]
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and \
        (t.get("min") is None or x >= t["min"]) and (t.get("max") is None or x <= t["max"])
    if vt == "ENUM":
        return v in t["allowed"]
    if vt == "ENUM_LIST":
        return isinstance(v, list) and all(x in t["allowed"] for x in v)
    if vt in ("INTEGER", "NUMBER"):
        return num(v)
    if vt == "INTEGER_LIST":
        return isinstance(v, list) and all(num(x) for x in v)
    return True


def _check(c: dict, allow_draft: bool, tpls: dict):
    for k in REQUIRED:
        if k not in c:
            raise ValueError(f"{c.get('id')}: 칸 없음 {k}")
    cid = c["id"]
    if c["awnType"] not in AWN or c["sageType"] not in SAGE:
        raise ValueError(f"{cid}: awnType/sageType 값이 닫힌 목록 밖")
    if c["endState"] not in END:
        raise ValueError(f"{cid}: endState 는 READY·ADJUST·REFUSE 만")
    if not c["reviewed"] and not allow_draft:
        raise ValueError(f"{cid}: 사용자 검토 전 사례(reviewed: false)")
    for s in c["expectedCandidates"]:
        if s not in tpls:
            raise ValueError(f"{cid}: 알 수 없는 시뮬레이터 {s}")
    server = c.get("expectedServer")
    if c["endState"] == "READY" and server not in c["expectedCandidates"]:
        raise ValueError(f"{cid}: READY 사례의 expectedServer 가 없거나 후보 밖 {server!r}")
    if c["endState"] != "READY" and "expectedServer" in c:
        raise ValueError(f"{cid}: expectedServer 는 READY 사례에만 둠")
    vocab = aspect_vocabulary(c)
    answers = c["intent"].get("answers") if isinstance(c["intent"], dict) else None
    if not isinstance(answers, dict):
        raise ValueError(f"{cid}: intent.answers 가 없음(비어 있어도 둠)")
    for k in answers:
        if k not in vocab:
            raise ValueError(f"{cid}: intent.answers 키가 닫힌 목록 밖 {k}")
    for a in c["neededAspects"]:
        if a == "none":
            raise ValueError(f"{cid}: none 은 판정 라벨이라 neededAspects 에 못 둠")
        if a not in vocab:
            raise ValueError(f"{cid}: neededAspects 항목이 닫힌 목록 밖 {a}")
        if a not in c["expectedQuestions"]:
            raise ValueError(f"{cid}: expectedQuestions 에 없음 {a}")
    by_key = {t["answerKey"]: t for s in c["expectedCandidates"] for t in case_decisions(tpls, s)}
    for k, v in c.get("expectedDecisions", {}).items():
        if k not in by_key:
            raise ValueError(f"{cid}: 후보 시뮬레이터에 없는 결정 {k}")
        if not _fits(by_key[k], v):
            raise ValueError(f"{cid}: 결정 {k}={v!r} 이 템플릿 선택지/범위 밖")


RENAMED = {"jangnyang-waste-sim": "waste-collection-sim"}  # 사례 파일(docs/reports)은 고치지 않고 읽을 때 바꾼다


def load_cases(path: Path, allow_draft: bool) -> list:
    tpls = templates()
    cases = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    for c in cases:
        if isinstance(c.get("expectedCandidates"), list):
            c["expectedCandidates"] = [RENAMED.get(s, s) for s in c["expectedCandidates"]]
        if "expectedServer" in c:
            c["expectedServer"] = RENAMED.get(c["expectedServer"], c["expectedServer"])
        _check(c, allow_draft, tpls)
    return cases
