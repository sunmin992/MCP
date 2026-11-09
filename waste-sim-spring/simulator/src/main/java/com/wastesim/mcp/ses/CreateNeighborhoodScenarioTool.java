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
            String regionName = normalize(args.path("regionName").asText(requirements.path("regionId").asText(com.wastesim.region.RegionCatalog.ASSUMED_NEIGHBORHOOD)));
            String basisChoice = args.path("values").path(REGION_BASIS).asText(null);
            if (basisChoice != null && !REGION_OPTIONS.contains(basisChoice))
                throw new IllegalArgumentException(REGION_BASIS + " 는 " + REGION_OPTIONS + " 가운데 하나입니다");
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
            // 쓸 수 있는 지도 블록: 해석기 · 캐시가 준 블록, 없으면 그 장소의 기본 제공 블록(장량동). 지도 블록은 동 안의 블록
            // 하나라서, 기본값 목록의 '실행 범위'(regionBasis)에 사용자가 동의해야 쓴다. 요청 문구로 거르지 않는다.
            String place = placeOf(regionName);
            JsonNode mapBlock = region.path("basis").asText().equals("PUBLIC_MAP_DATA") ? region
                    : !registered && place != null ? com.wastesim.region.RegionCatalog.builtInBlockFor(place).orElse(null) : null;
            String regionQuestion = null;
            String regionBasis = null;
            List<String> regionOptions = REGION_OPTIONS;
            String regionQuote = args.path("evidence").path(REGION_BASIS).asText("").trim();
            List<String> spokenSoFar = new ArrayList<>();
            args.path("userUtterances").forEach(u -> spokenSoFar.add(u.asText()));
            boolean consented = !regionQuote.isEmpty() && (spokenSoFar.isEmpty() || com.wastesim.evidence.EvidenceGuard.found(regionQuote, spokenSoFar));
            if (mapBlock == null && "UNCONFIRMED".equals(com.wastesim.region.RegionCatalog.regionStatus(region))) {
                // 지역명을 지도에서 확인하지 못했다: 요청 이름을 미확정으로 남긴 가상 원룸촌 초안. 사용자가 허용해야 만든다.
                if ("PUBLIC_MAP_BLOCK".equals(basisChoice))
                    throw new IllegalArgumentException("'" + regionName + "'의 지도 블록이 없습니다. 가정 기반(ASSUMED_BLOCK)으로 실행하거나 다른 지역 이름을 알려 주세요");
                regionOptions = List.of("ASSUMED_BLOCK");
                regionBasis = basisChoice != null || consented ? "ASSUMED_BLOCK" : null;
                if (regionBasis == null)
                    regionQuestion = "'" + regionName + "'을(를) 지도에서 확인하지 못했습니다. 실제 지역과 연결되지 않은 가상 원룸촌 블록(가정 기반)으로 실행할까요? "
                            + "다른 지역을 말씀하신 거면 지역 이름을 알려 주세요.";
            }
            if (mapBlock != null) {
                regionBasis = basisChoice != null ? basisChoice : consented ? "PUBLIC_MAP_BLOCK" : null;
                region = "ASSUMED_BLOCK".equals(regionBasis) ? catalogRegions.assumedBlock(regionName) : mapBlock;
                String where = place != null ? place : mapBlock.path("id").asText();
                if (regionBasis == null)
                    regionQuestion = "실행 범위: " + mapBlock.path("id").asText() + " 공개 지도 블록 — "
                            + com.wastesim.region.RegionCatalog.extentText(mapBlock) + ". " + where + " 전체가 아니라 " + where
                            + " 안의 블록 하나입니다. 이 블록으로 실행할까요? 아니면 가정 기반 가상 블록(ASSUMED_BLOCK)으로 실행할까요?";
            }
            String appliedRegion = region.path("id").asText();
            boolean mapped = region.path("basis").asText().equals("PUBLIC_MAP_DATA");
            if (requirements.has("regionId") && !regionName.equals(normalize(requirements.get("regionId").asText())))
                throw new IllegalArgumentException("선택 당시 지역과 regionName이 다릅니다. 다시 매칭하십시오");
            Map<String,Object> values = new LinkedHashMap<>();
            Map<String,String> origins = new LinkedHashMap<>();
            if (args.has("values") && !args.get("values").isObject()) throw new IllegalArgumentException("values는 객체여야 합니다");
            args.path("values").fields().forEachRemaining(e -> {
                if (e.getKey().equals(REGION_BASIS)) return;
                if (catalog.byAnswerKey(e.getKey()).isEmpty()) throw new IllegalArgumentException("알 수 없는 입력: " + e.getKey());
                values.put(e.getKey(), JsonValues.plain(e.getValue()));
                origins.put(e.getKey(), args.path("origins").path(e.getKey()).asText("USER"));
            });
            // 이 지역 자료로 할 수 없는 설정(지도 블록의 구역 근사, 교통 자료 없는 지역의 교통 · 포항 배출 시간대)은
            // 딸린 결정(구역 배정 · 교통 프로파일)을 묻기 전에 바로 거절한다.
            var refusals = com.wastesim.region.RegionCatalog.regionDataRefusals(region, region.path("id").asText(),
                    String.valueOf(values.getOrDefault("travelTimeMode", "LEGACY_CONSTANT")),
                    "APPLY".equals(values.get("trafficMode")), "POHANG_ACTUAL".equals(values.get("dischargeTimeMode")));
            if (!refusals.isEmpty()) {
                var out = json.createObjectNode().put("valid", false).put("state", "INVALID")
                        .put("message", String.join(" ", refusals));
                out.set("blocks", json.valueToTree(refusals));
                out.set("region", region);
                return ToolResult.ok(json.writeValueAsString(out));
            }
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
                var c = choices.addObject().put("answerKey", REGION_BASIS).put("label", "실행 범위")
                        .put("question", regionQuestion).put("defaultValue", regionOptions.get(0));
                regionOptions.forEach(c.putArray("options")::add);
            }
            for (var e : values.entrySet()) {
                var t = catalog.byAnswerKey(e.getKey()).orElseThrow();
                // 근거 검사(GUARD)가 동의를 요구하는 기본값(사용자 결정 · 조건부 결정, 예: 교통 프로파일)을 모두 같은 목록에서 묻는다.
                if (!"MODEL_DEFAULT".equals(origins.get(e.getKey())) || !EvidenceGuard.needsConsent(t)) continue;
                String quote = args.path("evidence").path(e.getKey()).asText("").trim();
                if (!quote.isEmpty() && (said.isEmpty() || com.wastesim.evidence.EvidenceGuard.found(quote, said))) continue;
                choices.addObject().put("answerKey", t.answerKey()).put("label", t.label()).put("question", t.question())
                        .set("defaultValue", json.valueToTree(e.getValue()));
            }
            if (!choices.isEmpty()) {
                var out = json.createObjectNode().put("valid", false).put("state", "NEEDS_CHOICE")
                        .put("message", "사용자가 정해야 하는 결정입니다. choices 의 기본값 목록을 사용자에게 보이고 그대로 쓸지 물으십시오. "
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
            if (regionBasis != null) input.put(REGION_BASIS, regionBasis);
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
                out.put("dataNotice", com.wastesim.region.RegionCatalog.blockNotice(region)
                        + "공개 지도에서 찾은 실제 주거 블록으로 구성했습니다. 건물 수·도로 이동은 지도 자료, 세대 수는 추정, 정차시간·배출 시간대는 가정값입니다."
                        + (com.wastesim.region.RegionCatalog.isJangnyang(region) ? BuildScenarioTool.JANGNYANG_DATA_NOTICE : ""));
                out.set("provenance", region.path("provenance"));
                out.set("osm", region.path("osm"));
            } else {
                out.put("dataNotice", com.wastesim.region.RegionCatalog.assumedNotice(region));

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
    static final List<String> REGION_OPTIONS = List.of("PUBLIC_MAP_BLOCK", "ASSUMED_BLOCK");
    /** 탭 · NBSP · 전각 공백을 포함한 모든 공백을 한 칸으로. */
    static String normalize(String s) { return s.replaceAll("[\\s\\u00A0\\u2007\\u202F\\u3000]+", " ").strip(); }
    private static final java.util.regex.Pattern PLACE = java.util.regex.Pattern.compile("[가-힣0-9]+?(?:동|읍|면|리)");
    /** 지역명이 가리키는 장소(안내 문구 · 기본 제공 블록 찾기용): 기본 제공 블록이 있는 장소 이름이 들어 있으면 그것, 아니면 처음 나오는 동 · 읍 · 면 · 리 이름. */
    static String placeOf(String regionName) {
        String name = normalize(regionName);
        for (String p : com.wastesim.region.RegionCatalog.builtInPlaces()) if (name.contains(p)) return p;
        var m = PLACE.matcher(name);
        return m.find() ? m.group() : null;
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
