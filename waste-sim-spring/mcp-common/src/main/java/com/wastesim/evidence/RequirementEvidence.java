package com.wastesim.evidence;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.JsonNodeFactory;
import java.util.*;

/**
 * 브로커가 받는 요구(공통 계약)의 근거 검사. 요구는 모든 시뮬레이터가 같은 계약을 쓰므로 이 검사도 시뮬레이터에 묶이지 않는다.
 *
 * <p>요구의 항목은 LLM 이 사용자 발화에서 옮긴 것이다. 발화 목록이 오면 항목마다 근거 구절(evidence)이 실제 발화에 있어야 하고,
 * 값이 구절로 설명되어야 한다.
 * <ul>
 *   <li>regionId: 구절에 지역명이 들어 있어야 한다.</li>
 *   <li>simulationDuration · timeResolution: 구절의 숫자가 값과 같고 구절에 그 단위의 말(일·주·시간·분·초)이 있어야 한다.
 *       "이틀" 같은 한국어 수 표현은 숫자로 바꿔 본다. "며칠" 처럼 수가 없는 구절은 값을 설명하지 못하므로 막는다.
 *       결과 간격의 구절에는 "단위로" 같은 간격의 말이 있어야 하고, 실행 기간의 구절에는 없어야 한다.</li>
 *   <li>constraints · preferences: 단위를 모르므로 알려진 단위 바꿈 가운데 하나로라도 값이 설명되면 통과다. 수가 없는 구절은 막는다.
 *       선호(preferences)의 구절에는 "가능하면 · 좋겠어" 같은 선호 표현이 있어야 하고, 필수(constraints)의 구절에는 없어야 한다.</li>
 *   <li>requiredOutputs: 구절이 발화에 있는지만 본다. 어떤 지표로 옮겼는지가 맞는지는 판단하지 못한다.</li>
 * </ul>
 * 근거 구절의 키는 항목 이름이다(constraints · preferences 는 "constraints.필드" 또는 "필드").
 */
public final class RequirementEvidence {
    private RequirementEvidence() {}

    private static final Map<String, List<String>> TIME_WORDS = Map.of(
            "second", List.of("초", "second"), "minute", List.of("분", "minute"), "hour", List.of("시간", "hour"),
            "day", List.of("일", "날", "day"), "week", List.of("주", "week"));

    /** 선호 조건의 표지. 추출 규칙 "가능하면/좋겠어는 preferences, 그 밖은 constraints" 와 같은 기준이다. */
    /** 결과 간격(timeResolution)의 표지. 공백을 뺀 구절과 대조한다. */
    private static final List<String> RESOLUTION_WORDS = List.of("단위", "간격으로보", "마다보", "별로보");

    private static final List<String> PREFERENCE_WORDS = List.of("가능하면", "가능한한", "가급적", "되도록", "웬만하면", "좋겠", "이왕이면", "선호");

    public static EvidenceGuard.Result check(JsonNode requirements, List<String> utterances) {
        return check(requirements, utterances, List.of());
    }

    /**
     * @param stated 요구 밖에서 사용자 말을 옮긴 칸(규모 · 거주민 · 환경 조건 · 목적 등). 여기 든 수도 요구에 쓰인 것으로 본다
     */
    public static EvidenceGuard.Result check(JsonNode requirements, List<String> utterances, List<String> stated) {
        List<String> blocks = new ArrayList<>();
        List<String> unverified = new ArrayList<>();
        if (requirements != null && !requirements.isObject()) return new EvidenceGuard.Result(blocks, unverified);
        if (requirements == null) requirements = JsonNodeFactory.instance.objectNode();
        JsonNode evidence = requirements.path("evidence");
        omitted(requirements, utterances, stated, blocks);
        if (requirements.has("regionId")) {
            String region = requirements.get("regionId").asText();
            quote(evidence, "regionId", utterances, blocks).ifPresent(q -> {
                if (!EvidenceGuard.squash(q).contains(EvidenceGuard.squash(region)))
                    blocks.add("regionId: 근거 구절 '" + q + "' 에 지역명 '" + region + "' 이(가) 없습니다 — 사용자가 말한 지역명 그대로 넣으십시오");
            });
        }
        for (String key : List.of("simulationDuration", "timeResolution")) {
            if (!requirements.has(key)) continue;
            JsonNode v = requirements.get(key);
            quote(evidence, key, utterances, blocks).ifPresent(q -> {
                List<Double> nums = EvidenceGuard.numbers(q);
                if (nums.isEmpty()) { blocks.add(noNumber(key, q)); return; }
                List<String> words = TIME_WORDS.getOrDefault(v.path("unit").asText(), List.of());
                boolean number = nums.stream().anyMatch(n -> n == v.path("value").asDouble());
                boolean word = words.stream().anyMatch(q::contains);
                if (!number || !word)
                    blocks.add(key + ": 사용자 발화 '" + q + "' 와 " + v.path("value").asText() + " " + v.path("unit").asText()
                            + " 이(가) 맞지 않습니다 — 사용자가 말한 수와 단위 그대로 넣으십시오");
                else slot(key, q, blocks);
            });
        }
        for (String group : List.of("constraints", "preferences")) {
            // 사용자 표현 형식 [{name, value, unit}] — 근거 키는 "constraints.이름" 또는 "이름"
            for (JsonNode c : requirements.path(group).isArray() ? requirements.get(group) : JsonNodeFactory.instance.arrayNode()) {
                String name = c.path("name").asText(), key = group + "." + name;
                Optional<String> q = evidence.has(key) ? quote(evidence, key, utterances, blocks)
                        : quote(evidence, name, utterances, blocks, key);
                q.ifPresent(text -> {
                    if (EvidenceGuard.numbers(text).isEmpty()) { blocks.add(noNumber(key, text)); return; }
                    strength(group, key, text, blocks);
                    double value = c.path("value").asDouble();
                    if (EvidenceGuard.numbers(text).stream().noneMatch(n -> n == value))
                        blocks.add(key + ": 사용자 발화 '" + text + "' 와 값 " + c.path("value").asText() + " 이(가) 다릅니다 — 사용자가 말한 수 그대로 넣으십시오");
                    else if (c.hasNonNull("unit") && !text.contains(c.get("unit").asText()))
                        blocks.add(key + ": 사용자 발화 '" + text + "' 에 단위 '" + c.get("unit").asText() + "' 이(가) 없습니다 — 사용자가 말한 단위 그대로 넣으십시오");
                });
            }
            requirements.path(group).fields().forEachRemaining(e -> {
                String key = group + "." + e.getKey();
                Optional<String> q = evidence.has(key) ? quote(evidence, key, utterances, blocks)
                        : quote(evidence, e.getKey(), utterances, blocks, key);
                q.ifPresent(text -> {
                    if (EvidenceGuard.numbers(text).isEmpty()) { blocks.add(noNumber(key, text)); return; }
                    strength(group, key, text, blocks);
                    double value = e.getValue().asDouble();
                    boolean explained = EvidenceGuard.numbers(text).stream().anyMatch(n -> Arrays.asList(null, "minute", "day", "ratio", "kg", "won")
                            .stream().anyMatch(u -> UnitEvidence.explains(n, value, text, u)));
                    if (!explained)
                        blocks.add(key + ": 사용자 발화 '" + text + "' 와 값 " + e.getValue().asText() + " 이(가) 다릅니다 — 사용자가 말한 값으로 고치거나 다시 물으십시오");
                });
            });
        }
        if (requirements.path("requiredOutputs").isArray() && !requirements.path("requiredOutputs").isEmpty()) {
            quote(evidence, "requiredOutputs", utterances, blocks).ifPresent(q -> unverified.add("requiredOutputs"));
        }
        return new EvidenceGuard.Result(blocks, unverified);
    }

    private static final java.util.regex.Pattern NUMBER = java.util.regex.Pattern.compile("\\d+(?:,\\d{3})*(?:\\.\\d+)?");

    /**
     * 사용자가 말한 수가 요구 어디에도 쓰이지 않았으면 막는다 — 지금 요구에 든 항목의 근거 구절이나 요구 밖 칸(stated)에 그 수가 있어야 한다.
     * 막힌 요구를 고치라는 메시지를 받은 LLM 이 사용자가 말한 조건을 지워 통과할 수 있다. Ollama 30b 는 "0일 동안" 이 거절되자
     * 기간을 지우고 후보 둘을 얻었다(2026-11-06). 결과 지표처럼 수가 없는 조건의 누락은 여기서 잡지 못한다.
     */
    private static void omitted(JsonNode requirements, List<String> utterances, List<String> stated, List<String> blocks) {
        Set<Double> used = new HashSet<>();
        JsonNode evidence = requirements.path("evidence");
        evidence.fields().forEachRemaining(e -> {
            String key = e.getKey(), field = key.replaceFirst("^(constraints|preferences)\\.", "");
            boolean present = requirements.has(key) || named(requirements, field);
            if (present) used.addAll(EvidenceGuard.numbers(KoreanNumbers.normalize(e.getValue().asText(""))));
        });
        for (String s : stated) if (s != null) used.addAll(EvidenceGuard.numbers(KoreanNumbers.normalize(s)));
        Set<String> missing = new LinkedHashSet<>();
        for (String raw : utterances) {
            String u = KoreanNumbers.normalize(raw);
            var m = NUMBER.matcher(u);
            while (m.find()) {
                if (used.contains(Double.parseDouble(m.group().replace(",", "")))) continue;
                // 수가 든 낱말과 그 다음 낱말("0일 동안")을 보인다
                int from = u.lastIndexOf(' ', m.start()) + 1, end = u.indexOf(' ', m.end());
                int to = end < 0 ? -1 : u.indexOf(' ', end + 1);
                missing.add(u.substring(from, to < 0 ? u.length() : to));
            }
        }
        if (!missing.isEmpty())
            blocks.add("사용자가 말한 " + missing + " 이(가) 요구에 없습니다 — 사용자가 말한 조건을 빼지 마십시오. "
                    + "시뮬레이터가 받지 못하는 값이면 그대로 넣어 조정 안내를 받고, 지우려면 사용자에게 먼저 물으십시오");
    }

    private static boolean named(JsonNode requirements, String name) {
        for (String group : List.of("constraints", "preferences")) {
            JsonNode g = requirements.path(group);
            if (g.isObject() && g.has(name)) return true;
            for (JsonNode c : g.isArray() ? g : JsonNodeFactory.instance.arrayNode())
                if (c.path("name").asText().equals(name)) return true;
        }
        return false;
    }

    /**
     * 시간 값이 어느 칸의 것인가. 결과 간격(timeResolution)의 구절에는 "단위로 · 간격으로 보" 같은 결과 간격의 말이 있어야 하고,
     * 실행 기간(simulationDuration)의 구절에는 없어야 한다. Ollama 평가(2026-11-05)에서 "배차 간격 15분으로" 를 결과 간격으로,
     * "이틀 동안" 을 86400초 간격으로 옮긴 해석이 수와 단위만으로는 통과했다.
     */
    private static void slot(String key, String quote, List<String> blocks) {
        String q = EvidenceGuard.squash(quote);
        boolean resolution = RESOLUTION_WORDS.stream().anyMatch(q::contains);
        if (key.equals("timeResolution") && !resolution)
            blocks.add("timeResolution: 근거 구절 '" + quote + "' 에 결과를 볼 간격을 뜻하는 말(단위로 · 간격으로 보고)이 없습니다 — "
                    + "실행 기간이면 simulationDuration, 운영 조건(배차 간격 등)이면 constraints 에 넣으십시오");
        else if (key.equals("simulationDuration") && resolution)
            blocks.add("simulationDuration: 근거 구절 '" + quote + "' 은(는) 결과를 볼 간격입니다 — timeResolution 에 넣으십시오");
    }

    private static String noNumber(String key, String quote) {
        return key + ": 근거 구절 '" + quote + "' 에 수가 없습니다 — 사용자가 수를 말하지 않았으면 요구에서 빼거나 사용자에게 물으십시오";
    }

    /** 선호/필수를 바꿔 넣으면 후보 범위가 달라진다 — 필수를 선호로 내리면 카드 범위를 넘는 요청도 통과한다. */
    private static void strength(String group, String key, String quote, List<String> blocks) {
        String q = EvidenceGuard.squash(quote);
        boolean preference = PREFERENCE_WORDS.stream().anyMatch(q::contains);
        if (group.equals("preferences") && !preference)
            blocks.add(key + ": 근거 구절 '" + quote + "' 에 '가능하면 · 좋겠어' 같은 선호 표현이 없습니다 — 사용자가 선호로 말하지 않았으면 constraints 에 넣고, 말했으면 그 표현까지 구절에 넣으십시오");
        else if (group.equals("constraints") && preference)
            blocks.add(key + ": 근거 구절 '" + quote + "' 은(는) 선호 표현입니다 — preferences 에 넣으십시오");
    }

    private static Optional<String> quote(JsonNode evidence, String key, List<String> utterances, List<String> blocks) {
        return quote(evidence, key, utterances, blocks, key);
    }

    private static Optional<String> quote(JsonNode evidence, String key, List<String> utterances, List<String> blocks, String label) {
        String q = KoreanNumbers.normalize(evidence.path(key).asText("").trim());
        if (q.isEmpty()) {
            blocks.add(label + ": 근거 구절(requirements.evidence." + key + ")이 없습니다 — 사용자가 말한 조건만 요구에 넣고, 말한 구절을 함께 넣으십시오. 말하지 않은 조건은 빼십시오");
            return Optional.empty();
        }
        if (!EvidenceGuard.found(q, utterances)) {
            blocks.add(label + ": 근거 구절 '" + q + "' 이(가) 사용자 발화에 없습니다 — 사용자가 말하지 않은 조건이면 요구에서 빼거나 사용자에게 물으십시오");
            return Optional.empty();
        }
        return Optional.of(q);
    }
}
