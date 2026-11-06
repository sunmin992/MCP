package com.wastesim.broker;

import com.fasterxml.jackson.databind.JsonNode;
import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * 요청 프로필과 능력 카드를 대조해 후보를 고른다 — 명세 4단계.
 *
 * <p><b>점수를 세지 않는다.</b> 도메인이 다른 서버는 뺀다. 같은 도메인 안에서는 요청 조건마다
 * 맞는지만 보고, 하나라도 어긋나면 그 자리와 고칠 방법을 남긴다. 그대로 맞는 서버가 여럿이면
 * 브로커가 고르지 않는다 — 서로 다른 점을 내고 사용자가 고른다.
 *
 * <p><b>어휘는 카드가 선언한다.</b> 요청은 사람 말("쓰레기수거")로 오고 카드는 슬러그
 * ("waste-collection")를 쓴다. 그 사이를 잇는 표를 매칭기가 들면 서버가 늘 때마다
 * 매칭기를 고쳐야 하고, 외부 서버가 등록해 오면 그 말을 아예 모른다. 카드가 자기를
 * 부르는 말을 함께 적는다 — {@code unsupported[].matchKeys} 가 이미 쓰던 방식이다.
 *
 * <p><b>어긋난 자리마다 고칠 방법을 함께 낸다.</b> "못 합니다" 로 끝나면 LLM 은 사용자에게
 * 돌려줄 말이 없다. 고칠 방법은 카드에 적힌 것 — 분석 단위, 미지원 사유와 대안, 답할 수
 * 있는 질문 — 에서만 만든다.
 */
@Component
public class CandidateMatcher {

    private final CandidateRegistry registry;

    /** 목표 서버 하나만 볼 때 카드를 찾는 데 쓴다. */
    /** 등록된 모든 카드가 지표를 부르는 말과 지표 이름(capabilities.terms.outputs). SES 카드는 실험틀에서 만든다. */
    public java.util.Set<String> outputTerms() {
        java.util.Set<String> out = new java.util.HashSet<>();
        for (JsonNode card : registry.cards())
            card.path("capabilities").path("terms").path("outputs").fields().forEachRemaining(e -> {
                out.add(e.getKey());
                e.getValue().forEach(t -> out.add(t.asText()));
            });
        return out;
    }

    public java.util.Optional<JsonNode> card(String serverId) {
        return registry.byServerId(serverId);
    }

    public CandidateMatcher(CandidateRegistry registry) {
        this.registry = registry;
    }

    /** 도메인이 맞는 후보. @return 서버 id 오름차순 — 순서에 추천의 뜻이 없다. 없으면 빈 목록 */
    public List<MatchResult> match(RequestProfile profile) {
        return evaluateAll(profile, true);
    }

    /**
     * 도메인이 다른 후보. 그대로는 답할 수 없지만, 사용자가 질문을 바꿀 의향이 있으면 무엇을
     * 물을 수 있는지 보여 줄 자리다. 조정 제안의 첫 줄이 늘 도메인이고 {@code changesPurpose} 가 참이다.
     */
    public List<MatchResult> outsideDomain(RequestProfile profile) {
        return evaluateAll(profile, false);
    }

    /** 카드 하나와만 대조한다. 도메인이 다르면 {@link #outsideDomain} 과 같은 판정이다. */
    public MatchResult evaluateOne(JsonNode card, RequestProfile profile) {
        boolean domainMatched = domainMatches(card, profile.domain());
        return evaluate(card, profile, domainMatched,
                domainMatched ? List.of(text(card.path("domain"))) : List.of());
    }

    /** 도메인 구절이 걸리는 등록 카드의 도메인 슬러그 집합. {@link #match} 의 도메인 대조와 같다. */
    public java.util.Set<String> domainsOf(String domain) {
        java.util.Set<String> out = new java.util.TreeSet<>();
        for (JsonNode card : registry.cards()) {
            if (domainMatches(card, domain)) card.path("domain").forEach(d -> out.add(d.asText()));
        }
        return out;
    }

    private static final String UNWRITTEN ="적혀 있지 않음";
    private static final String UNDECIDABLE = "카드가 이 칸을 적지 않아 할 수 있는지 판단할 수 없습니다";

    /**
     * 그대로 맞는 후보끼리 다른 항목. 브로커는 여기서 고르지 않는다 — 다른 점을 사용자에게 보이고
     * 사용자가 고른다. 값이 모두 같은 항목은 내지 않는다. 다 같으면 빈 목록이다.
     */
    public List<Difference> differences(List<MatchResult> candidates, RequestProfile profile) {
        Map<String, Map<String, String>> items = new LinkedHashMap<>();
        for (MatchResult m : candidates) {
            JsonNode card = registry.byServerId(m.serverId()).orElseThrow();
            put(items, "region", m.serverId(), card.path("region").asText());
            put(items, "unit", m.serverId(), card.path("analysisUnit").path("label").asText());
            put(items, "calibration", m.serverId(), calibration(card));
            if (profile.population() != null) {
                for (String phrase : profile.population()) {
                    put(items, "population:" + phrase, m.serverId(),
                            populationModel(findPopulations(card, phrase)));
                }
            }
        }
        List<Difference> out = new ArrayList<>();
        items.forEach((item, values) -> {
            if (new HashSet<>(values.values()).size() > 1) out.add(new Difference(item, values));
        });
        return out;
    }

    private static void put(Map<String, Map<String, String>> items, String item, String serverId, String value) {
        items.computeIfAbsent(item, k -> new LinkedHashMap<>())
                .put(serverId, value == null || value.isBlank() ? UNWRITTEN : value);
    }

    /** 실측으로 보정한 것만 — 가정값까지 이으면 차이가 보정이 아니라 문구에서 생긴다. */
    private static String calibration(JsonNode card) {
        List<String> out = new ArrayList<>();
        for (JsonNode c : card.path("quality").path("calibration")) {
            if (c.path("measured").asBoolean(false)) {
                out.add(c.path("what").asText() + " (" + c.path("source").asText() + ")");
            }
        }
        return String.join(", ", out);
    }

    private List<MatchResult> evaluateAll(RequestProfile profile, boolean domainMatched) {
        List<JsonNode> cards = new ArrayList<>();
        for (JsonNode card : registry.cards()) {
            if (domainMatches(card, profile.domain()) == domainMatched) cards.add(card);
        }
        // 도메인 구절 하나가 서로 다른 도메인의 별칭에 함께 걸릴 수 있다("주차장 쓰레기 수거").
        // 그대로 두면 주차 서버와 쓰레기 서버가 한 CHOOSE 에 섞이고, 사용자는 지역 · 단위 차이만 보고
        // 엉뚱한 도메인을 고른다. 브로커가 고르지 않고 도메인을 하나로 정하게 한다.
        List<String> domains = domainMatched
                ? cards.stream().map(c -> text(c.path("domain"))).distinct().sorted().toList()
                : List.of();
        List<MatchResult> out = new ArrayList<>();
        for (JsonNode card : cards) {
            out.add(evaluate(card, profile, domainMatched, domains));
        }
        out.sort(Comparator.comparing(MatchResult::serverId));
        return List.copyOf(out);
    }

    private MatchResult evaluate(JsonNode card, RequestProfile profile, boolean domainMatched,
                                 List<String> matchedDomains) {
        List<String> reasons = new ArrayList<>();
        List<String> mismatches = new ArrayList<>();
        List<String> ambiguities = new ArrayList<>();
        List<RequestAdjustment> adjustments = new ArrayList<>();

        if (domainMatched) {
            reasons.add("도메인: " + profile.domain() + " → " + text(card.path("domain")));
            // 도메인 구절에도 못 한다는 선언을 본다. "음식물 쓰레기 수거" 는 '쓰레기' 별칭에 걸려
            // 도메인이 맞지만, 음식물을 다루지 않는 서버는 그 요청에 답할 수 없다.
            JsonNode blocked = findUnsupported(card, profile.domain());
            if (blocked != null) {
                mismatches.add("도메인: " + profile.domain() + " — " + blocked.path("capability").asText()
                        + " 미지원. " + blocked.path("reason").asText());
                adjustments.add(new RequestAdjustment("domain", profile.domain(), Classification.MISMATCH,
                        "이 서버는 " + blocked.path("capability").asText() + " 을(를) 다루지 않습니다"
                                + alternativesSuffix(blocked),
                        blocked.path("reason").asText(), true));
            }
            if (matchedDomains.size() > 1) {
                ambiguities.add("도메인: " + profile.domain() + " — 서로 다른 도메인(" + String.join(", ", matchedDomains)
                        + ")의 말이 함께 들어 있습니다");
                adjustments.add(new RequestAdjustment("domain", profile.domain(), Classification.AMBIGUOUS,
                        "도메인을 '" + card.path("domainAliases").path(0).asText(text(card.path("domain")))
                                + "' 하나로 정하면 이 서버를 쓸 수 있습니다",
                        "도메인이 둘 이상이면 브로커가 어느 시뮬레이션인지 정할 수 없습니다", false));
            }
        } else {
            mismatches.add("도메인: " + profile.domain() + " 는 이 서버의 도메인("
                    + text(card.path("domain")) + ")이 아닙니다");
            adjustments.add(new RequestAdjustment("domain", profile.domain(), Classification.MISMATCH,
                    "이 서버는 " + text(card.path("domainAliases")) + " 를 다룹니다. "
                            + "답할 수 있는 질문: " + answerableLabels(card),
                    "요청한 도메인을 다루지 않습니다 — 요청을 고치는 게 아니라 다른 질문을 하게 됩니다",
                    true));
        }

        // 공간 규모 — 미제시면 세지 않는다. 묻지 않아 모르는 것을 못한다고 하면 안 된다.
        String scale = profile.spatialScale();
        if (scale != null) {
            JsonNode unit = card.path("analysisUnit");
            String unitLabel = unit.path("label").asText();
            // 못 한다는 선언을 먼저 본다 — 환경 조건과 같은 이유다. "장량동 전체" 가 느슨한
            // 별칭에 걸려 규모 점수를 받으면 안 된다.
            JsonNode blocked = findUnsupported(card, scale);
            if (blocked == null && anyKeyMatches(unit.path("matchKeys"), scale)) {
                reasons.add("공간 규모: " + scale + " → " + unitLabel
                        + "(" + unit.path("scope").asText() + ")");
            } else if (blocked == null && isEmptyList(unit.path("matchKeys"))) {
                // 카드가 분석 단위의 말을 적지 않았다 — 못 한다고도 된다고도 할 수 없다.
                ambiguities.add("공간 규모: " + scale + " — 이 카드는 분석 단위의 말을 적지 않았습니다");
                adjustments.add(new RequestAdjustment("spatialScale", scale, Classification.AMBIGUOUS,
                        "카드가 분석 단위를 적으면 판단할 수 있습니다", UNDECIDABLE, false));
            } else {
                mismatches.add("공간 규모: " + scale + " 는 이 서버의 분석 단위("
                        + unitLabel + ")와 맞지 않습니다");
                adjustments.add(new RequestAdjustment("spatialScale", scale, Classification.MISMATCH,
                        "공간 규모를 '" + unitLabel + "' 로 바꾸면 됩니다"
                                + (blocked == null ? "" : alternativesSuffix(blocked)),
                        blocked != null ? blocked.path("reason").asText()
                                : unit.path("rationale").asText("이 서버의 분석 단위는 " + unitLabel + " 입니다"),
                        false));
            }
        }

        // 거주민 — 사용자가 말한 구절 하나하나가 카드의 거주민 유형에 닿아야 한다. 카드가 거주민을
        // 적지 않았으면 된다고 하지 않는다 — 적혀 있지 않은 능력을 약속하면 엉뚱한 서버로 간다.
        if (profile.population() != null) {
            JsonNode types = card.path("populationTypes");
            for (String phrase : profile.population()) {
                List<JsonNode> hit = findPopulations(card, phrase);
                if (!hit.isEmpty()) {
                    reasons.add("거주민: " + phrase + " → " + String.join(", ",
                            hit.stream().map(t -> t.path("key").asText()).toList()));
                } else if (!types.isArray() || types.isEmpty()) {
                    ambiguities.add("거주민: " + phrase + " — 이 카드는 다루는 거주민을 적지 않았습니다");
                    adjustments.add(new RequestAdjustment("population", phrase, Classification.AMBIGUOUS,
                            "'" + phrase + "' 조건을 빼면 됩니다",
                            UNDECIDABLE, false));
                } else {
                    mismatches.add("거주민: " + phrase + " — 이 서버가 모델링하는 거주민에 없습니다");
                    adjustments.add(new RequestAdjustment("population", phrase, Classification.MISMATCH,
                            "이 서버가 다루는 거주민으로 바꾸면 됩니다: " + populationLabels(card),
                            "이 서버가 모델링하는 거주민에 없습니다", false));
                }
            }
        }

        // 환경 조건 — 지원하면 근거, 못 하면 카드가 적은 사유를 그대로 옮긴다.
        if (profile.environmentConditions() != null) {
            for (String cond : profile.environmentConditions()) {
                // 못 한다는 선언을 먼저 본다. 지원 목록을 먼저 보면 느슨한 별칭에 걸려
                // 못 하는 일로 점수를 받는다 — "평일 교통량" 이 "평일"(수거 요일)에 걸려
                // 교통을 못 하는 서버가 교통 점수를 챙기는 일이 실제로 있었다.
                JsonNode blocked = findUnsupported(card, cond);
                if (blocked != null) {
                    mismatches.add("환경 조건: " + cond + " — "
                            + blocked.path("capability").asText() + " 미지원. "
                            + blocked.path("reason").asText());
                    adjustments.add(new RequestAdjustment("environmentConditions", cond, Classification.MISMATCH,
                            "'" + cond + "' 조건을 빼면 됩니다" + alternativesSuffix(blocked),
                            blocked.path("reason").asText(), false));
                    continue;
                }
                List<JsonNode> supported = findEnvironments(card, cond);
                if (supported.size() == 1) {
                    reasons.add("환경 조건: " + cond + " → " + supported.get(0).path("key").asText());
                } else if (supported.size() > 1) {
                    String keys = envKeys(supported);
                    ambiguities.add("환경 조건: " + cond + " — 둘 이상의 조건(" + keys + ")에 걸립니다");
                    adjustments.add(new RequestAdjustment("environmentConditions", cond, Classification.AMBIGUOUS,
                            "'" + cond + "' 이 " + keys + " 가운데 무엇인지 정하면 됩니다",
                            "한 구절이 서로 다른 환경 조건에 걸립니다", false));
                } else if (isEmptyList(card.path("applicability").path("environmentMatchKeys"))) {
                    ambiguities.add("환경 조건: " + cond + " — 이 카드는 다루는 환경 조건을 적지 않았습니다");
                    adjustments.add(new RequestAdjustment("environmentConditions", cond, Classification.AMBIGUOUS,
                            "'" + cond + "' 조건을 빼면 됩니다", UNDECIDABLE, false));
                } else {
                    mismatches.add("환경 조건: " + cond + " — 이 카드가 다루는지 적혀 있지 않습니다");
                    adjustments.add(new RequestAdjustment("environmentConditions", cond, Classification.MISMATCH,
                            "'" + cond + "' 조건을 빼면 됩니다. 이 서버가 다루는 환경 조건: "
                                    + environmentKeys(card),
                            "이 카드가 다루는지 적혀 있지 않습니다", false));
                }
            }
        }

        // 목적 — 카드가 답할 수 있는 질문(objectiveMatchKeys)에 닿는가. 그 표가 없는 카드는
        // 못 한다고도 된다고도 하지 않고 애매로 둔다.
        String objective = profile.objective();
        if (objective != null) {
            JsonNode blocked = findUnsupported(card, objective);
            if (blocked != null) {
                mismatches.add("목적: " + objective + " — " + blocked.path("capability").asText()
                        + " 미지원. " + blocked.path("reason").asText());
                adjustments.add(new RequestAdjustment("objective", objective, Classification.MISMATCH,
                        "목적을 바꾸면 됩니다" + alternativesSuffix(blocked),
                        blocked.path("reason").asText(), false));
            } else {
                JsonNode keys = card.path("applicability").path("objectiveMatchKeys");
                List<String> hits = new ArrayList<>();
                for (JsonNode q : keys) {
                    if (anyKeyMatches(q.path("matchKeys"), objective)) hits.add(q.path("label").asText());
                }
                if (!hits.isEmpty()) {
                    reasons.add("목적: " + objective + " → " + String.join(", ", hits));
                } else if (keys.isArray() && !keys.isEmpty()) {
                    mismatches.add("목적: " + objective + " — 이 서버가 답할 수 있는 질문에 없습니다");
                    // 도메인이 다르면 도메인 조정이 이미 답할 수 있는 질문을 보여 준다 — 같은 목록을
                    // 두 번 싣지 않는다.
                    if (domainMatched) {
                        adjustments.add(new RequestAdjustment("objective", objective, Classification.MISMATCH,
                                "이 서버가 답할 수 있는 질문 가운데 하나로 바꾸면 됩니다: " + answerableLabels(card),
                                "목적이 카드의 답할 수 있는 질문과 닿지 않습니다", false));
                    }
                } else {
                    ambiguities.add("목적: " + objective + " — 이 카드는 답할 수 있는 질문을 적지 않았습니다");
                    adjustments.add(new RequestAdjustment("objective", objective, Classification.AMBIGUOUS,
                            "카드가 답할 수 있는 질문을 적으면 판단할 수 있습니다", UNDECIDABLE, false));
                }
            }
        }

        // 비교 축 — 바꿔 볼 것이 카드의 답할 수 있는 질문 · 환경 조건 · 거주민 가운데 하나에 닿는가.
        // 목적과 같은 이유로 그 표가 없는 카드는 애매로 둔다.
        if (profile.comparisonAxes() != null) {
            JsonNode objectives = card.path("applicability").path("objectiveMatchKeys");
            for (String axis : profile.comparisonAxes()) {
                JsonNode blocked = findUnsupported(card, axis);
                if (blocked != null) {
                    mismatches.add("비교 축: " + axis + " — " + blocked.path("capability").asText()
                            + " 미지원. " + blocked.path("reason").asText());
                    adjustments.add(new RequestAdjustment("comparisonAxes", axis, Classification.MISMATCH,
                            "'" + axis + "' 대신 다른 것을 바꿔 보면 됩니다" + alternativesSuffix(blocked),
                            blocked.path("reason").asText(), false));
                    continue;
                }
                List<String> hits = new ArrayList<>();
                for (JsonNode q : objectives) {
                    if (anyKeyMatches(q.path("matchKeys"), axis)) hits.add(q.path("label").asText());
                }
                findEnvironments(card, axis).forEach(e -> hits.add(e.path("key").asText()));
                findPopulations(card, axis).forEach(t -> hits.add(t.path("key").asText()));
                // 바꿔 볼 것은 대개 결정 지점 하나다("하루 도착 차량" → 이용자집합). 답할 수 있는
                // 질문에 없는 결정도 바꿔 볼 수 있으므로 결정 지점이 선언한 말과도 대조한다.
                for (JsonNode dp : decisionPoints(card)) {
                    if (anyKeyMatches(dp.path("matchKeys"), axis)) hits.add(dp.path("path").asText());
                }
                if (!hits.isEmpty()) {
                    reasons.add("비교 축: " + axis + " → " + String.join(", ", hits));
                } else if (objectives.isArray() && !objectives.isEmpty()) {
                    mismatches.add("비교 축: " + axis + " — 이 서버가 바꿔 볼 수 있는 것에 없습니다");
                    adjustments.add(new RequestAdjustment("comparisonAxes", axis, Classification.MISMATCH,
                            "이 서버가 바꿔 볼 수 있는 것 가운데 하나로 바꾸면 됩니다: " + decisionLabels(card),
                            "비교 축이 카드의 결정 지점 · 답할 수 있는 질문 · 환경 조건과 닿지 않습니다", false));
                } else {
                    ambiguities.add("비교 축: " + axis + " — 이 카드는 답할 수 있는 질문을 적지 않았습니다");
                    adjustments.add(new RequestAdjustment("comparisonAxes", axis, Classification.AMBIGUOUS,
                            "'" + axis + "' 대신 이 서버가 바꿔 볼 수 있는 것을 고르면 됩니다: " + decisionLabels(card),
                            UNDECIDABLE, false));
                }
            }
        }

        var checks = com.wastesim.contract.RequirementContract.evaluate(profile.requirements(), card);
        for (var check : checks) {
            if (!check.required()) continue;
            String message = check.field() + ": " + check.requested() + " / " + check.declared() + " — " + check.code();
            if (check.status().equals("SATISFIED") || check.status().equals("CONDITIONAL")) reasons.add(message);
            else {
                boolean unknown = check.status().equals("UNKNOWN");
                (unknown ? ambiguities : mismatches).add(message);
                adjustments.add(new RequestAdjustment(check.field(), check.requested().toString(),
                        unknown ? Classification.AMBIGUOUS : Classification.MISMATCH,
                        check.action(), check.code(), false));
            }
        }
        return new MatchResult(card.path("serverId").asText(), card.path("name").asText(),
                card.path("endpoint").asText(), card.path("fictional").asBoolean(false),
                reasons, mismatches, ambiguities, adjustments, checks);
    }

    /** 슬러그로도, 카드가 선언한 말로도 맞는다. */
    private boolean domainMatches(JsonNode card, String domain) {
        return anyKeyMatches(card.path("domain"), domain)
                || anyKeyMatches(card.path("domainAliases"), domain);
    }

    /**
     * 구절에 걸린 환경 조건 전부에서 포섭된 것을 뺀 결과. 항목 A 의 가장 긴 걸린 어휘가
     * 항목 B 의 것의 부분 문자열이고 더 짧으면 A 를 뺀다 — 교통 항목의 어휘 "평일 교통량" 이
     * "평일"(수거 요일)을 포함하므로, "평일 교통량" 구절에서 교통이 수거 요일을 포섭한다.
     */
    static List<JsonNode> findEnvironments(JsonNode card, String phrase) {
        List<JsonNode> hit = new ArrayList<>();
        List<String> longest = new ArrayList<>();
        for (JsonNode e : card.path("applicability").path("environmentMatchKeys")) {
            String k = longestMatchedKey(e.path("matchKeys"), phrase);
            if (k != null) {
                hit.add(e);
                longest.add(k);
            }
        }
        List<JsonNode> out = new ArrayList<>();
        for (int i = 0; i < hit.size(); i++) {
            String a = longest.get(i);
            boolean subsumed = false;
            for (int j = 0; j < hit.size(); j++) {
                String b = longest.get(j);
                if (i != j && a.length() < b.length() && b.contains(a)) subsumed = true;
            }
            if (!subsumed) out.add(hit.get(i));
        }
        return out;
    }

    private static String longestMatchedKey(JsonNode keys, String phrase) {
        if (phrase == null || phrase.isBlank() || !keys.isArray()) return null;
        String haystack = phrase.toLowerCase();
        String best = null;
        for (JsonNode k : keys) {
            String key = k.asText().toLowerCase();
            if (!key.isBlank() && haystack.contains(key) && (best == null || key.length() > best.length())) best = key;
        }
        return best;
    }

    /** 없거나 비었거나 배열이 아니다 — 카드가 그 칸을 적지 않았다. */
    private static boolean isEmptyList(JsonNode node) {
        return !node.isArray() || node.isEmpty();
    }

    private static String envKeys(List<JsonNode> envs) {
        return envs.stream().map(e -> e.path("key").asText()).collect(java.util.stream.Collectors.joining(", "));
    }

    private JsonNode findUnsupported(JsonNode card, String phrase) {
        for (JsonNode u : card.path("unsupported")) {
            if (anyKeyMatches(u.path("matchKeys"), phrase)) return u;
        }
        return null;
    }

    /**
     * 요청 구절에 걸리는 거주민 유형 전부. 없으면 빈 목록. 차이 찾기도 같은 대조를 쓴다.
     *
     * <p>첫 유형만 쓰면 "학생과 주부가 많음" 이 학생으로 좁혀지고, 주부 모델이 다른 서버와도
     * 같다고 판정한다 — 카드에 적힌 유형 순서가 결과를 정하게 된다.
     */
    static List<JsonNode> findPopulations(JsonNode card, String phrase) {
        List<JsonNode> out = new ArrayList<>();
        for (JsonNode t : card.path("populationTypes")) {
            if (anyKeyMatches(t.path("matchKeys"), phrase)) out.add(t);
        }
        return out;
    }

    /** 구절에 걸린 유형들의 모델. 하나면 모델 그대로, 여럿이면 key 순으로 "key: 모델" 을 잇는다. */
    private static String populationModel(List<JsonNode> types) {
        if (types.size() == 1) return types.get(0).path("model").asText();
        return types.stream()
                .sorted(Comparator.comparing((JsonNode t) -> t.path("key").asText()))
                .map(t -> t.path("key").asText() + ": " + t.path("model").asText())
                .collect(java.util.stream.Collectors.joining("; "));
    }

    /** 조정 제안에 보일 거주민 목록. 사람 말(첫 matchKey)과 서버 값(key)을 함께 적는다. */
    private String populationLabels(JsonNode card) {
        List<String> out = new ArrayList<>();
        card.path("populationTypes").forEach(t ->
                out.add(t.path("matchKeys").path(0).asText() + "(" + t.path("key").asText() + ")"));
        return String.join(", ", out);
    }

    /** 미지원 항목이 적은 대안. 없으면 빈 문자열 — 대안이 없는데 있는 척하지 않는다. */
    private String alternativesSuffix(JsonNode unsupported) {
        String alts = text(unsupported.path("alternatives"));
        return alts.isBlank() ? "" : ". 카드가 적은 대안: " + alts;
    }

    private String answerableLabels(JsonNode card) {
        List<String> out = new ArrayList<>();
        card.path("applicability").path("objectiveMatchKeys").forEach(q -> out.add(q.path("label").asText()));
        return out.isEmpty() ? text(card.path("applicability").path("answerableQuestions")) : String.join(", ", out);
    }

    private static JsonNode decisionPoints(JsonNode card) {
        return card.path("sesDigest").path("decisionPoints");
    }

    /** 조정 제안에 보일 바꿔 볼 수 있는 결정. 사람 말(첫 matchKey)을 적는다. 키가 없는 카드는 답할 수 있는 질문으로. */
    private String decisionLabels(JsonNode card) {
        List<String> out = new ArrayList<>();
        decisionPoints(card).forEach(dp -> {
            String word = dp.path("matchKeys").path(0).asText();
            if (!word.isBlank()) out.add(word);
        });
        return out.isEmpty() ? answerableLabels(card) : String.join(", ", out);
    }

    private String environmentKeys(JsonNode card) {
        List<String> out = new ArrayList<>();
        card.path("applicability").path("environmentMatchKeys").forEach(e -> out.add(e.path("key").asText()));
        return String.join(", ", out);
    }

    /**
     * 카드가 선언한 말 중 하나가 요청 구절에 들어 있는가.
     *
     * <p>{@code CapabilityCardLoader.matchOne} 과 같은 방향이다 — 카드의 말을 요청 안에서
     * 찾는다. 반대로 하면 "교통" 이라는 말 하나가 "교통량 반영 안 함" 같은 문장에도 걸린다.
     */
    private static boolean anyKeyMatches(JsonNode keys, String phrase) {
        if (phrase == null || phrase.isBlank() || !keys.isArray()) return false;
        String haystack = phrase.toLowerCase();
        for (JsonNode k : keys) {
            String key = k.asText().toLowerCase();
            if (!key.isBlank() && haystack.contains(key)) return true;
        }
        return false;
    }

    private String text(JsonNode arrayNode) {
        List<String> out = new ArrayList<>();
        arrayNode.forEach(n -> out.add(n.asText()));
        return String.join(", ", out);
    }
}
