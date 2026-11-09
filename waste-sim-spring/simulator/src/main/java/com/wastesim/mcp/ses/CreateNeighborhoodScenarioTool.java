package com.wastesim.mcp.ses;

import com.fasterxml.jackson.databind.*;
import com.wastesim.contract.*;
import com.wastesim.mcp.*;
import com.wastesim.template.*;
import com.wastesim.tool.ToolResult;
import org.springframework.stereotype.Component;
import java.util.*;

/** Assemble a single assumed block run from provider defaults, then require existing human approval. */
@Component
public class CreateNeighborhoodScenarioTool implements McpToolProvider {
    private final BuildScenarioTool build;
    private final TemplateCatalog catalog;
    private final SubtaskPlanner planner;
    private final ScenarioStore store;
    private final GetScenarioStatusTool status;
    private final ObjectMapper json;
    private final com.wastesim.region.OsmRegionResolver resolver;
    public CreateNeighborhoodScenarioTool(BuildScenarioTool build, TemplateCatalog catalog,
            SubtaskPlanner planner, ScenarioStore store, ObjectMapper json, GetScenarioStatusTool status) {
        this(build, catalog, planner, store, json, status, null);
    }
    @org.springframework.beans.factory.annotation.Autowired
    public CreateNeighborhoodScenarioTool(BuildScenarioTool build, TemplateCatalog catalog,
            SubtaskPlanner planner, ScenarioStore store, ObjectMapper json, GetScenarioStatusTool status,
            @org.springframework.beans.factory.annotation.Autowired(required = false) com.wastesim.region.OsmRegionResolver resolver) {
        this.build = build; this.catalog = catalog; this.planner = planner; this.store = store; this.json = json;
        this.status = status; this.resolver = resolver;
    }
    @Override public String toolName() { return "create_neighborhood_scenario"; }
    @Override public String description() {
        return "덕명동 등 임의 지역의 생활폐기물 수거 블록 시나리오를 구성한다. "
                + "요청의 지역명을 regionName에 그대로 전달한다. 아무 동네이면 생략할 수 있다. "
                + "공개 지도(OpenStreetMap)에서 그 지역을 찾아 실제 주거 블록(최대 26개 건물)의 건물 수·추정 세대 수·도로 이동시간으로 구성하고, "
                + "지도 자료를 못 구하면 공통 기본값의 가상 블록으로 구성한다. 같은 이름의 지역이 여러 곳이면 state=NEEDS_REGION과 "
                + "regionCandidates를 돌려주니 사용자에게 어느 곳인지 묻고 고른 regionName으로 다시 호출한다. 동 전체나 실측 민원을 예측하지 않는다. "
                + "요청한 값만 values 또는 requirements로 넘긴다. 사용자가 정할 결정을 말하지 않았으면 state=NEEDS_CHOICE와 "
                + "choices(기본값 목록)를 돌려주니 사용자에게 보이고 답을 받아 다시 호출한다. 지역 자료 · 모델 가정은 서버가 채운다. "
                + "브로커 selection을 그대로 전달한다. UNCONFIRMED 상태로 만들며 confirmUrl을 사용자에게 보여 주고 "
                + "확인 후 get_scenario_status → run_scenario_by_token으로 실행한다. 이 도구는 승인하거나 실행하지 않는다. "
                + "추가 구성 정보가 필요하면 missingInputs의 질문을 전달한다. 비교 실험은 기존 plan_subtasks/build_scenario를 사용한다.";
    }
    @Override public String inputSchemaJson() {
        return RequirementContract.toolSchema("""
            {"type":"object","properties":{
              "request":{"type":"string","minLength":1},
              "regionName":{"type":"string","minLength":1,"maxLength":120,"description":"사용자가 요청한 지역명. 미제시 시 가상 동네"},
              "values":{"type":"object","description":"사용자가 지정한 템플릿 answerKey 값만 전달"},
              "origins":{"type":"object"},"requirements":{"type":"object"},"selection":{"type":"object"},
              "requestId":{"type":"string"},"observations":{"type":"array","items":{"type":"string"}},
              "userUtterances":{"type":"array","items":{"type":"string"}},"evidence":{"type":"object"}},
             "required":["request"]}
            """);
    }
    @Override public ToolResult call(JsonNode args) {
        store.revise(args.path("requestId").asText(null), com.wastesim.readiness.RevisionInput.of(args));
        try {
            if (args.path("request").asText().isBlank()) throw new IllegalArgumentException("사용자 요청 원문이 필요합니다");
            var card = new com.wastesim.capability.CapabilityCardLoader().rawJson();
            var requirements = SelectionContract.requirements(args, card);
            // 사용자 표현(결과 · 수치 조건)을 이 시뮬레이터의 이름으로 대응시킨다. 원래 요구는 build_scenario 에 그대로 넘긴다.
            var spoken = RequirementTerms.resolve(requirements, card).requirements();
            String regionName = args.path("regionName").asText(requirements.path("regionId").asText(com.wastesim.region.RegionCatalog.ASSUMED_NEIGHBORHOOD));
            var catalogRegions = new com.wastesim.region.RegionCatalog();
            String fallbackReason = null;
            boolean registered = catalogRegions.registered(regionName);
            if (resolver != null && !registered && !regionName.equals(com.wastesim.region.RegionCatalog.ASSUMED_NEIGHBORHOOD)) {
                var resolved = resolver.resolve(regionName);
                switch (resolved.status()) {
                    case RESOLVED -> { }
                    case AMBIGUOUS -> {
                        var out = json.createObjectNode().put("valid", false).put("state", "NEEDS_REGION")
                                .put("message", resolved.reason());
                        out.set("regionCandidates", json.valueToTree(resolved.candidates()));
                        return ToolResult.ok(json.writeValueAsString(out));
                    }
                    default -> fallbackReason = resolved.reason();
                }
            }
            var region = catalogRegions.region(regionName);
            // 지도 조회와 캐시가 모두 없을 때, 기본 제공 블록이 있는 장소(예: 장량동)이고 요청 범위를 그 블록이 충족하면
            // 그 블록을 쓴다. 범위가 다르면 대신 쓰지 않고 가정 기반으로 실행할지 묻는다.
            String regionQuestion = null;
            if (!registered && !region.path("basis").asText().equals("PUBLIC_MAP_DATA")) {
                String place = placeWithBuiltInBlock(regionName);
                if (place != null) {
                    String beyond = scopeBeyondBlock(place, regionName, args.path("request").asText());
                    if (beyond == null) region = com.wastesim.region.RegionCatalog.builtInBlockFor(place).orElseThrow();
                    else regionQuestion = place + "의 요청 범위(" + beyond + ")에 맞는 지도 자료가 없습니다"
                            + (fallbackReason == null ? "" : "(" + fallbackReason + ")")
                            + ". 기본 제공 블록은 " + place + " 안의 블록 하나라 대신 쓰지 않습니다. 가정 기반 가상 블록으로 실행할지 사용자에게 물으십시오.";
                }
            }
            String appliedRegion = region.path("id").asText();
            boolean mapped = region.path("basis").asText().equals("PUBLIC_MAP_DATA");
            if (requirements.has("regionId") && !regionName.equals(requirements.get("regionId").asText()))
                throw new IllegalArgumentException("선택 당시 지역과 regionName이 다릅니다. 다시 매칭하십시오");
            Map<String,Object> values = new LinkedHashMap<>();
            Map<String,String> origins = new LinkedHashMap<>();
            if (args.has("values") && !args.get("values").isObject()) throw new IllegalArgumentException("values는 객체여야 합니다");
            args.path("values").fields().forEachRemaining(e -> {
                if (catalog.byAnswerKey(e.getKey()).isEmpty()) throw new IllegalArgumentException("알 수 없는 입력: " + e.getKey());
                values.put(e.getKey(), JsonValues.plain(e.getValue()));
                origins.put(e.getKey(), args.path("origins").path(e.getKey()).asText("USER"));
            });
            spoken.path("constraints").fields().forEachRemaining(e -> {
                var template = catalog.all().stream().filter(t -> t.configField().equals(e.getKey())).findFirst()
                        .orElseThrow(() -> new IllegalArgumentException("모델이 지원하지 않는 필수 조건: " + e.getKey()));
                putRequirement(values, origins, template.answerKey(), JsonValues.plain(e.getValue()));
            });
            if (requirements.has("simulationDuration")) {
                double days = RequirementContract.seconds(requirements.get("simulationDuration")) / 86400;
                if (days != Math.rint(days) || days < 1 || days > 365)
                    throw new IllegalArgumentException("현재 모델의 기간은 1~365일 정수입니다");
                putRequirement(values, origins, "days", (int) days);
            }
            Set<String> regionKeys = new HashSet<>();
            for (int pass = 0; pass <= catalog.all().size(); pass++) {
                boolean changed = false;
                for (var instance : planner.plan(values).instances()) {
                    if (instance.status() != SubtaskStatus.UNFILLED || values.containsKey(instance.answerKey())) continue;
                    String field = catalog.byAnswerKey(instance.answerKey()).orElseThrow().configField();
                    boolean fromRegion = region.path("defaults").has(field);
                    Object value = fromRegion ? JsonValues.plain(region.path("defaults").get(field))
                            : planner.defaultFor(instance.answerKey(), values);
                    // 가상 블록의 공통 값은 확인받을 기본값이고, 실제 지역 자료만 지역 출처로 넘긴다.
                    if (fromRegion && !region.path("synthetic").asBoolean()) regionKeys.add(instance.answerKey());
                    if (value == null) continue;
                    values.put(instance.answerKey(), value);
                    origins.put(instance.answerKey(), "MODEL_DEFAULT");
                    changed = true;
                }
                if (!changed) break;
            }
            var plan = planner.plan(values);
            if (!plan.complete()) {
                var out = json.createObjectNode().put("valid", false).put("state", "NEEDS_INPUT");
                out.set("missingInputs", json.valueToTree(plan.instances().stream().filter(i ->
                        i.status() == SubtaskStatus.UNFILLED || i.status() == SubtaskStatus.DEFERRED).toList()));
                out.set("region", region);
                return ToolResult.ok(json.writeValueAsString(out));
            }
            // 사용자가 정할 결정(INTENT)을 기본값으로 채운 것은 사용자가 그 목록을 보고 "그대로 해줘" 처럼 동의해야 쓴다.
            // 시스템이 처리하는 결정(DATA · ASSUMPTION)과 달리 조용히 채우지 않는다 — 마지막 승인 화면만으로는 사용자가
            // 자기가 정해야 했던 값인지 알기 어렵다.
            List<String> said = new ArrayList<>();
            args.path("userUtterances").forEach(u -> said.add(u.asText()));
            var choices = json.createArrayNode();
            if (regionQuestion != null) {
                String quote = args.path("evidence").path(REGION_BASIS).asText("").trim();
                if (quote.isEmpty() || !said.isEmpty() && !com.wastesim.evidence.EvidenceGuard.found(quote, said))
                    choices.addObject().put("answerKey", REGION_BASIS).put("label", "지역 자료")
                            .put("question", regionQuestion).put("defaultValue", "ASSUMED_BLOCK");
            }
            for (var e : values.entrySet()) {
                var t = catalog.byAnswerKey(e.getKey()).orElseThrow();
                if (!"MODEL_DEFAULT".equals(origins.get(e.getKey())) || !"INTENT".equals(t.decisionRole())) continue;
                String quote = args.path("evidence").path(e.getKey()).asText("").trim();
                if (!quote.isEmpty() && (said.isEmpty() || com.wastesim.evidence.EvidenceGuard.found(quote, said))) continue;
                choices.addObject().put("answerKey", t.answerKey()).put("label", t.label()).put("question", t.question())
                        .set("defaultValue", json.valueToTree(e.getValue()));
            }
            if (!choices.isEmpty()) {
                var out = json.createObjectNode().put("valid", false).put("state", "NEEDS_CHOICE")
                        .put("message", (choices.get(0).path("answerKey").asText().equals(REGION_BASIS) ? regionQuestion + " " : "") + "사용자가 정해야 하는 결정입니다. choices 의 기본값 목록을 사용자에게 보이고 그대로 쓸지 물으십시오. "
                                + "그대로 쓰라고 하면 그 답 구절을 evidence[answerKey] 에, 다른 값을 말하면 그 값을 values 에 넣어 다시 호출하십시오.");
                out.set("choices", choices);
                out.set("region", region);
                return ToolResult.ok(json.writeValueAsString(out));
            }
            var input = json.createObjectNode();
            for (String key : List.of("request", "requestId", "selection", "userUtterances", "evidence"))
                if (args.has(key)) input.set(key, args.get(key));
            input.put("regionId", appliedRegion);
            input.put("requestedRegion", regionName);
            input.put("scenarioMode", mapped ? "PUBLIC_DATA_BLOCK" : "ASSUMED_BLOCK");
            input.set("requirements", requirements);
            input.put("variableAnswerKey", "days");
            input.putArray("variableValues").add(((Number) plan.answeredValues().get("days")).intValue());
            values.remove("days");
            // 지역 자료에서 온 값은 build_scenario 가 같은 지역 묶음에서 REGION_DATA 출처로 다시 채운다.
            regionKeys.forEach(k -> { values.remove(k); origins.remove(k); });
            input.set("values", json.valueToTree(values)); input.set("origins", json.valueToTree(origins));
            var observations = new LinkedHashSet<String>();
            args.path("observations").forEach(m -> observations.add(m.asText()));
            spoken.path("requiredOutputs").forEach(m -> observations.add(m.asText()));
            if (observations.isEmpty()) observations.add("meanComplaints");
            input.set("observations", json.valueToTree(observations));
            var purpose = input.putObject("purpose").put("mode", "RUN");
            purpose.set("observations", input.get("observations"));
            var result = build.call(input);
            if (!result.ready()) return result;
            var out = (com.fasterxml.jackson.databind.node.ObjectNode) json.readTree(result.result().toString());
            out.put("scenarioMode", mapped ? "PUBLIC_DATA_BLOCK" : "ASSUMED_BLOCK");
            if (mapped) {
                // 건물별 상세는 캐시 묶음과 확인 화면에 남기고, LLM 에게 가는 응답에서는 동 수만 남긴다.
                for (JsonNode r : List.of(out.path("region"), out.path("validation").path("region")))
                    if (r.path("block").isObject()) {
                        var block = (com.fasterxml.jackson.databind.node.ObjectNode) r.get("block");
                        block.put("buildingCount", block.path("buildings").size());
                        block.remove("buildings");
                    }
                out.put("dataGrade", region.path("dataGrade").asText());
                out.put("dataNotice", com.wastesim.region.RegionCatalog.defaultBlockNotice(region)
                        + "공개 지도에서 찾은 실제 주거 블록으로 구성했습니다. 건물 수·도로 이동은 지도 자료, 세대 수는 추정, 정차시간·배출 시간대는 가정값입니다."
                        + (com.wastesim.region.RegionCatalog.isJangnyang(region) ? BuildScenarioTool.JANGNYANG_DATA_NOTICE : ""));
                out.set("provenance", region.path("provenance"));
                out.set("osm", region.path("osm"));
            } else {
                out.put("dataNotice", "공통 모델 기본값과 지정한 입력으로 구성한 가상 블록입니다. 실제 지역의 지리·인구·도로·교통을 재현한 결과가 아닙니다.");

            }
            if (fallbackReason != null) out.put("fallbackReason", fallbackReason);
            if (out.path("valid").asBoolean()) {
                var detail = status.call(json.createObjectNode().put("scenarioId", out.path("scenarioId").asText()));
                if (detail.ready()) {
                    var state = json.readTree(detail.result().toString());
                    out.set("confirmUrl", state.get("confirmUrl"));
                    out.set("nextStep", state.get("nextStep"));
                }
            }
            return ToolResult.ok(json.writeValueAsString(out));
        } catch (IllegalArgumentException e) { return ToolFailure.of("neighborhood", e.getMessage()); }
        catch (Exception e) { return ToolFailure.of("neighborhood", "동네 시나리오 생성 실패: " + e.getMessage()); }
    }
    static final String REGION_BASIS = "regionBasis";
    /** 기본 제공 블록이 있는 장소 이름이 지역명의 낱말로 들어 있으면 그 이름. */
    static String placeWithBuiltInBlock(String regionName) {
        var words = List.of(regionName.trim().split("\s+"));
        return com.wastesim.region.RegionCatalog.builtInPlaces().stream().filter(words::contains).findFirst().orElse(null);
    }
    /** 지역명의 시 · 도 · 구 낱말. 이것 말고 다른 낱말이 지역명에 있으면 장소를 더 좁힌 요청이다. */
    private static final Set<String> ADMIN_WORDS = Set.of("대한민국", "경상북도", "경북", "포항시", "포항", "북구");
    /** 요청 원문에 이 말이 있으면 블록 하나가 아닌 범위(전체 · 특정 장소)를 요청한 것으로 본다. */
    static final List<String> SCOPE_WORDS = List.of("전체", "전역", "전부", "모든", "아파트", "원룸", "단지", "주택", "빌라",
            "골목", "상가", "시장", "학교", "대학", "병원", "공원", "행정동");
    /**
     * 기본 제공 블록이 요청 범위를 충족하지 못하는 이유. 충족하면 null.
     * 규칙: 지역명에 장소 이름과 시 · 도 · 구 말고 다른 낱말이 있거나, 요청 원문에 범위 · 장소 표현(SCOPE_WORDS)이 있으면 충족하지 않는다.
     */
    static String scopeBeyondBlock(String place, String regionName, String request) {
        for (String w : regionName.trim().split("\s+"))
            if (!w.equals(place) && !ADMIN_WORDS.contains(w)) return "지역명의 장소 표현 '" + w + "'";
        for (String w : SCOPE_WORDS) if (request.contains(w)) return "요청의 범위 표현 '" + w + "'";
        return null;
    }
    private static void putRequirement(Map<String,Object> values, Map<String,String> origins, String key, Object value) {
        if (values.containsKey(key)) {
            Object old = values.get(key);
            boolean equal = old instanceof Number a && value instanceof Number b
                    ? Double.compare(a.doubleValue(), b.doubleValue()) == 0 : Objects.equals(old, value);
            if (!equal) throw new IllegalArgumentException("요구 조건과 입력값 불일치: " + key);
        } else {
            values.put(key, value); origins.put(key, "DERIVED");
        }
    }
}
