package com.wastesim.mcp.ses;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.wastesim.pes.*;
import com.wastesim.region.*;
import com.wastesim.service.*;
import com.wastesim.site.CollectionSiteRegistry;
import com.wastesim.template.*;
import com.wastesim.tool.SimulationConfigValidator;
import org.junit.jupiter.api.*;
import java.net.URI;
import java.nio.file.*;
import java.util.*;
import java.util.function.Function;
import static org.junit.jupiter.api.Assertions.*;

/**
 * 공개 지도 블록을 쓸 때는(온라인 · 캐시 · 오프라인 기본 블록) 기본값 목록에 늘 '실행 범위'(regionBasis)가 들어간다.
 * 요청 문구로 거르지 않는다 — 어떤 표현이든 사용자가 그 블록(동 안의 블록 하나)에 동의해야 블록으로 구성한다.
 */
class ScopeRuleTest {
    private final ObjectMapper json = new ObjectMapper();
    private final TemplateCatalog catalog = new TemplateCatalog();
    private final SubtaskPlanner planner = new SubtaskPlanner(catalog, new AnswerNormalizer());
    private final ScenarioStore store = new ScenarioStore();
    private final ScenarioBuilder builder = new ScenarioBuilder(new PesFlattener(catalog), new PesBackVerifier(catalog),
            new SimulationConfigValidator(new TrafficDataService(), CollectionSiteRegistry.empty()), planner);
    private String previousCache;

    @BeforeEach void isolateCache() throws Exception {
        previousCache = System.getProperty("wastesim.region-cache");
        System.setProperty("wastesim.region-cache", Files.createTempDirectory("region-cache").toString());
    }
    @AfterEach void restoreCache() {
        if (previousCache == null) System.clearProperty("wastesim.region-cache");
        else System.setProperty("wastesim.region-cache", previousCache);
    }

    private static final Function<URI, String> OFFLINE = uri -> { throw new IllegalStateException("연결 실패"); };
    /** 장량동 조회 원문(2026-11-07)을 호스트별로 되돌려 준다 — 어떤 검색어든 장량동 결과다. */
    private Function<URI, String> online() throws Exception {
        JsonNode raw;
        try (var in = getClass().getResourceAsStream("/regions/osm-raw/장량동.raw.json")) { raw = json.readTree(in); }
        Map<String, String> byHost = Map.of("nominatim.openstreetmap.org", "nominatim", "overpass-api.de", "overpass",
                "router.project-osrm.org", "osrm");
        return uri -> {
            try { return json.writeValueAsString(raw.path(byHost.get(uri.getHost()))); }
            catch (Exception e) { throw new IllegalStateException(e); }
        };
    }
    private Function<URI, String> recorded(String name) throws Exception {
        Map<String, String> bodies = new HashMap<>();
        try (var in = getClass().getResourceAsStream("/regions/osm/" + name + ".json")) {
            json.readTree(in).fields().forEachRemaining(e -> bodies.put(e.getKey(), e.getValue().asText()));
        }
        return uri -> Optional.ofNullable(bodies.get(uri.toString())).orElseThrow(() -> new IllegalStateException("녹화 없음: " + uri));
    }
    private CreateNeighborhoodScenarioTool tool(Function<URI, String> http) {
        var resolver = new OsmRegionResolver(http, RegionCatalog.cacheDir(), "https://nominatim.openstreetmap.org",
                "https://overpass-api.de/api", "https://router.project-osrm.org");
        return new CreateNeighborhoodScenarioTool(new BuildScenarioTool(builder, store, catalog, json), catalog, planner, store, json,
                new GetScenarioStatusTool(store, json, 8090), resolver);
    }
    private ObjectNode args(String request, String region) {
        var a = json.createObjectNode().put("request", request).put("regionName", region);
        a.putObject("values").put("days", 2).put("seeds", 1);
        return a;
    }
    private JsonNode call(CreateNeighborhoodScenarioTool tool, ObjectNode a) {
        try { var r = tool.call(a); assertTrue(r.ready(), r.toString()); return json.readTree(r.result().toString()); }
        catch (Exception e) { throw new RuntimeException(e); }
    }
    private static JsonNode scopeChoice(JsonNode out) {
        for (JsonNode c : out.path("choices")) if (c.path("answerKey").asText().equals("regionBasis")) return c;
        return null;
    }

    /**
     * 목록에 실행 범위가 있고, 나머지 결정에 모두 답해도 실행 범위에 답하지 않으면 만들지 않으며, 기본값에 동의하면 그 블록으로,
     * ASSUMED_BLOCK 을 고르면 가정 기반 블록으로 구성한다.
     */
    private void consentGoverns(Function<URI, String> http, String request, String region, String place, int buildings) {
        var tool = tool(http);
        var first = call(tool, args(request, region));
        assertEquals("NEEDS_CHOICE", first.path("state").asText(), first.toPrettyString());
        var c = scopeChoice(first);
        assertNotNull(c, request + " — " + first.path("choices"));
        assertEquals("실행 범위", c.path("label").asText());
        assertEquals("PUBLIC_MAP_BLOCK", c.path("defaultValue").asText());
        assertEquals("[\"PUBLIC_MAP_BLOCK\",\"ASSUMED_BLOCK\"]", c.path("options").toString());
        for (String word : new String[]{place, buildings + "동", "중심 (", "범위 위도", place + " 전체가 아니"})
            assertTrue(c.path("question").asText().contains(word), word + " — " + c.path("question").asText());

        // 다른 결정에는 모두 답하고 실행 범위에만 답하지 않으면 여전히 묻는다.
        var others = args(request, region);
        var evidence = others.putObject("evidence");
        first.path("choices").forEach(x -> { if (x != c) evidence.put(x.path("answerKey").asText(), "그대로 해줘"); });
        var still = call(tool, others);
        assertEquals("NEEDS_CHOICE", still.path("state").asText(), still.toPrettyString());
        assertEquals(1, still.path("choices").size(), still.path("choices").toString());
        assertFalse(still.has("scenarioId"));

        var block = NeighborhoodScenarioTest.consentingToDefaults(args(request, region), x -> call(tool, x));
        assertTrue(block.path("valid").asBoolean(), block.toPrettyString());
        assertEquals("PUBLIC_DATA_BLOCK", block.path("scenarioMode").asText());
        var shown = block.path("validation").path("region");
        assertEquals("PUBLIC_MAP_BLOCK", shown.path("regionBasis").asText(), shown.toString());
        assertEquals(buildings, shown.path("extent").path("buildingCount").asInt(), shown.toString());
        assertTrue(block.path("dataNotice").asText().contains(place + " 전체가 아니"), block.path("dataNotice").asText());

        // 실연동처럼 브로커 선택(요구 regionId)을 함께 넘긴다 — 사용자가 고른 가정 기반도 요청 지역의 유효한 시나리오여야 한다.
        var a = args(request, region);
        ((ObjectNode) a.get("values")).put("regionBasis", "ASSUMED_BLOCK");
        var req = json.createObjectNode().put("regionId", region);
        a.set("selection", com.wastesim.contract.SelectionContract.handoff("match-scope", new com.wastesim.capability.CapabilityCardLoader().rawJson(), req));
        var assumed = NeighborhoodScenarioTest.consentingToDefaults(a, x -> call(tool, x));
        assertTrue(assumed.path("valid").asBoolean(), assumed.toPrettyString());
        assertEquals("UNCONFIRMED", assumed.path("state").asText(), assumed.toPrettyString());
        assertTrue(assumed.path("requirementErrors").isEmpty(), assumed.path("requirementErrors").toString());
        assertEquals("ASSUMED_BLOCK", assumed.path("scenarioMode").asText());
        assertTrue(assumed.path("region").path("synthetic").asBoolean());
        assertEquals(region, assumed.path("region").path("requestedRegion").asText());
        assertEquals("ASSUMED_BLOCK", assumed.path("validation").path("region").path("regionBasis").asText());
    }

    @Test void 표현과_상관없이_장량동_블록은_실행_범위_동의를_받는다_오프라인() {
        for (String request : List.of("장량동에서 쓰레기 수거 돌려줘", "전체 장량동 쓰레기 수거 시뮬레이션 해줘",
                "장량동의 여러 원룸 건물 쓰레기 수거를 해줘", "장량동 모든 수거장 7일"))
            consentGoverns(OFFLINE, request, "장량동", "장량동", 26);
    }

    @Test void 온라인_장량동도_같다() throws Exception {
        consentGoverns(online(), "전체 장량동 쓰레기 수거 시뮬레이션 해줘", "장량동", "장량동", 26);
    }

    @Test void 캐시_장량동도_같다() throws Exception {
        RegionPreservationTest.cacheBundle("장량동");
        consentGoverns(OFFLINE, "장량동의 여러 원룸 건물 쓰레기 수거를 해줘", "장량동", "장량동", 26);
    }

    @Test void 덕명동도_그_블록으로_같다() throws Exception {
        consentGoverns(recorded("덕명동"), "덕명동 쓰레기 수거 시뮬레이션 해줘", "덕명동", "덕명동", 9);
    }

    @Test void 다른_곳의_가정_기반_블록은_요청_지역으로_받아들이지_않는다() throws Exception {
        RegionPreservationTest.cacheBundle("장량동");
        RegionPreservationTest.cacheBundle("덕명동");
        var card = new com.wastesim.capability.CapabilityCardLoader().rawJson();
        for (String[] c : new String[][]{{"덕명동", "덕명동 (가정 기반)", "true"}, {"덕명동", "장량동 (가정 기반)", "false"},
                {"덕명동", "장량동", "false"}, {"덕명동", "가상 동네", "false"}}) {
            var a = (ObjectNode) json.readTree("""
              {"request":"수거 시각 비교","values":{"truckType":"SMALL_1TON","truckCount":1,"numBuildings":4,"residentsPerBuilding":25,
                 "days":2,"seeds":1,"trafficMode":"IGNORE","travelTimeMode":"LEGACY_CONSTANT","occupationMix":["Student"],
                 "routeAvailableCapacityKg":150,"binCapacityKg":30,"complaintThreshold":0.8,"dischargeTimeMode":"PAPER_BASELINE"},
               "variableAnswerKey":"collectionTimeMinutes","variableValues":[720],"observations":["meanComplaints"]}""");
            a.put("regionId", c[1]);
            a.set("selection", com.wastesim.contract.SelectionContract.handoff("m", card, json.createObjectNode().put("regionId", c[0])));
            var r = new BuildScenarioTool(builder, store, catalog, json).call(a);
            var out = json.readTree(r.result().toString());
            assertEquals(Boolean.parseBoolean(c[2]), out.path("requirementErrors").isEmpty(), String.join(" → ", c) + " " + out.path("requirementErrors"));
        }
    }

    @Test void 지도_블록이_없는_미확정_이름은_지도_블록이_아니라_가정_기반_허용을_묻는다() {
        // 미확정 이름의 처리는 RegionLookupOutcomeTest 가 자세히 본다. 여기서는 지도 블록 선택지가 없다는 것만 확인한다.
        var out = call(tool(OFFLINE), args("쓰레기 수거 시뮬레이션 해줘", "없는가나다동"));
        var c = scopeChoice(out);
        assertNotNull(c, out.toPrettyString());
        assertEquals("[\"ASSUMED_BLOCK\"]", c.path("options").toString());
    }

    @Test void 특수_공백이_든_이름도_장량동_기본_블록을_찾는다() {
        for (String region : List.of("포항시　북구 장량동", "장량동\t"))
            assertNotNull(scopeChoice(call(tool(OFFLINE), args("쓰레기 수거 시뮬레이션 해줘", region))), region);
    }
}
