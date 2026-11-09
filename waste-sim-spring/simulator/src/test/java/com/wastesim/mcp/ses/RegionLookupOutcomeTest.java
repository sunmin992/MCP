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
import java.util.function.Function;
import static org.junit.jupiter.api.Assertions.*;

/**
 * 지역 조회 결과에 따른 처리(사용자 결정).
 * <ul>
 *   <li>지역명을 확인하지 못함 → 요청 이름을 '미확정'으로 남기고, 실제 지역과 연결되지 않은 가상 원룸촌 초안. 사용자가 허용해야 만든다.</li>
 *   <li>지역은 확인됐지만 자료가 부족함 → 그 지역을 유지하고 부족한 값을 가정으로 채운 초안(가정임을 표시).</li>
 *   <li>지역을 말하지 않음(가상 동네) → 그대로.</li>
 * </ul>
 */
class RegionLookupOutcomeTest {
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
    /** 지도 검색 결과가 없다. */
    private static final Function<URI, String> NOWHERE = uri -> "[]";
    /** 행정동은 찾았지만 주거 건물이 1동뿐이다. */
    private static final Function<URI, String> SPARSE = uri -> uri.getHost().startsWith("nominatim")
            ? """
              [{"osm_type":"relation","osm_id":990001,"lat":"36.1","lon":"129.3","category":"boundary","type":"administrative",
                "name":"희소동","display_name":"희소동, 북구, 포항시, 경상북도, 대한민국","address":{"borough":"북구","city":"포항시"}}]"""
            : uri.getHost().startsWith("overpass")
            ? """
              {"elements":[{"type":"way","id":1,"tags":{"building":"house"},"geometry":[{"lat":36.1,"lon":129.3},
                {"lat":36.1,"lon":129.3002},{"lat":36.1002,"lon":129.3002},{"lat":36.1002,"lon":129.3}]}]}"""
            : "{}";

    private CreateNeighborhoodScenarioTool tool(Function<URI, String> http) {
        var resolver = new OsmRegionResolver(http, RegionCatalog.cacheDir(), "https://nominatim.openstreetmap.org",
                "https://overpass-api.de/api", "https://router.project-osrm.org");
        return new CreateNeighborhoodScenarioTool(new BuildScenarioTool(builder, store, catalog, json), catalog, planner, store, json,
                new GetScenarioStatusTool(store, json, 8090), resolver);
    }
    private ObjectNode args(String region) {
        var a = json.createObjectNode().put("request", "쓰레기 수거 시뮬레이션 해줘");
        if (region != null) a.put("regionName", region);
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

    private void unconfirmed(Function<URI, String> http, String name) throws Exception {
        var tool = tool(http);
        var first = call(tool, args(name));
        assertEquals("NEEDS_CHOICE", first.path("state").asText(), first.toPrettyString());
        var c = scopeChoice(first);
        assertNotNull(c, first.path("choices").toString());
        assertEquals("ASSUMED_BLOCK", c.path("defaultValue").asText());
        assertEquals("'" + name + "'을(를) 지도에서 확인하지 못했습니다. 실제 지역과 연결되지 않은 가상 원룸촌 블록(가정 기반)으로 실행할까요? "
                + "다른 지역을 말씀하신 거면 지역 이름을 알려 주세요.", c.path("question").asText());

        // 다른 결정에만 답하면 여전히 묻고 만들지 않는다.
        var others = args(name);
        var evidence = others.putObject("evidence");
        first.path("choices").forEach(x -> { if (x != c) evidence.put(x.path("answerKey").asText(), "그대로 해줘"); });
        var still = call(tool, others);
        assertEquals("NEEDS_CHOICE", still.path("state").asText(), still.toPrettyString());
        assertFalse(still.has("scenarioId"));

        // 허용하면 미확정 표시와 함께 요청 이름 그대로의 가상 원룸촌 초안이다. 브로커 선택의 요구 지역 대조도 통과한다.
        var a = args(name);
        a.set("selection", com.wastesim.contract.SelectionContract.handoff("m", new com.wastesim.capability.CapabilityCardLoader().rawJson(),
                json.createObjectNode().put("regionId", name)));
        var out = NeighborhoodScenarioTest.consentingToDefaults(a, x -> call(tool, x));
        assertTrue(out.path("valid").asBoolean(), out.toPrettyString());
        assertEquals("UNCONFIRMED", out.path("state").asText());
        assertTrue(out.path("requirementErrors").isEmpty(), out.path("requirementErrors").toString());
        assertEquals("ASSUMED_BLOCK", out.path("scenarioMode").asText());
        var shown = json.readTree(new GetScenarioStatusTool(store, json, 8090)
                .call(json.createObjectNode().put("scenarioId", out.path("scenarioId").asText())).result().toString()).path("region");
        assertEquals("UNCONFIRMED", shown.path("regionStatus").asText(), shown.toString());
        assertEquals(name, shown.path("requestedRegion").asText());
        assertEquals("가상 원룸촌 블록 (지역 미확정: " + name + ")", shown.path("label").asText());
        String notice = out.path("dataNotice").asText();
        assertTrue(notice.contains("지역 미확정") && notice.contains("가정"), notice);
    }

    @Test void 지도_검색_결과가_없는_이름은_미확정으로_허용을_받는다() throws Exception {
        unconfirmed(NOWHERE, "가나다라마동");
    }

    @Test void 조회와_캐시가_모두_실패한_이름도_미확정으로_허용을_받는다() throws Exception {
        unconfirmed(OFFLINE, "포항 북구 해운대동");
    }

    @Test void 미확정_이름의_초안은_다른_지역의_요구로_대조되지_않는다() throws Exception {
        var a = (ObjectNode) json.readTree("""
          {"request":"수거 시각 비교","values":{"truckType":"SMALL_1TON","truckCount":1,"numBuildings":4,"residentsPerBuilding":25,
             "days":2,"seeds":1,"trafficMode":"IGNORE","travelTimeMode":"LEGACY_CONSTANT","occupationMix":["Student"],
             "routeAvailableCapacityKg":150,"binCapacityKg":30,"complaintThreshold":0.8,"dischargeTimeMode":"PAPER_BASELINE"},
           "variableAnswerKey":"collectionTimeMinutes","variableValues":[720],"observations":["meanComplaints"]}""");
        a.put("regionId", "가나다라마동");
        a.set("selection", com.wastesim.contract.SelectionContract.handoff("m", new com.wastesim.capability.CapabilityCardLoader().rawJson(),
                json.createObjectNode().put("regionId", "덕명동")));
        var out = json.readTree(new BuildScenarioTool(builder, store, catalog, json).call(a).result().toString());
        assertFalse(out.path("requirementErrors").isEmpty(), out.toPrettyString());
    }

    @Test void 확인된_지역의_자료가_부족하면_그_지역을_유지하고_가정으로_채운다() {
        var tool = tool(SPARSE);
        var first = call(tool, args("희소동"));
        assertNull(scopeChoice(first), "지도 블록도 미확정도 아니다: " + first.path("choices"));
        var out = NeighborhoodScenarioTest.consentingToDefaults(args("희소동"), x -> call(tool, x));
        assertTrue(out.path("valid").asBoolean(), out.toPrettyString());
        assertEquals("ASSUMED_BLOCK", out.path("scenarioMode").asText());
        var shown = out.path("validation").path("region");
        assertEquals("CONFIRMED", shown.path("regionStatus").asText(), shown.toString());
        assertEquals("희소동", shown.path("requestedRegion").asText());
        assertEquals("희소동, 북구, 포항시, 경상북도, 대한민국", shown.path("osm").path("displayName").asText(), shown.toString());
        assertFalse(shown.path("dataGaps").isEmpty(), shown.toString());
        assertFalse(shown.path("label").asText().contains("미확정"), shown.toString());
        String notice = out.path("dataNotice").asText();
        assertTrue(notice.contains("확인한 지역") && notice.contains("가정"), notice);
    }

    /** 행정동은 찾았지만 건물 조회가 이번에 실패한다(일시 오류). */
    private static final Function<URI, String> GEOCODED_THEN_FAIL = uri -> {
        if (uri.getHost().startsWith("nominatim")) return SPARSE.apply(uri);
        throw new IllegalStateException("overpass 연결 실패");
    };

    @Test void 확인된_지역의_건물_조회가_일시_실패해도_그_지역을_유지하고_캐시에_남기지_않는다() throws Exception {
        var tool = tool(GEOCODED_THEN_FAIL);
        var first = call(tool, args("희소동"));
        assertNull(scopeChoice(first), "지역은 확인됐다 — 미확정 질문이 아니다: " + first.path("choices"));
        var out = NeighborhoodScenarioTest.consentingToDefaults(args("희소동"), x -> call(tool, x));
        assertTrue(out.path("valid").asBoolean(), out.toPrettyString());
        var shown = json.readTree(new GetScenarioStatusTool(store, json, 8090)
                .call(json.createObjectNode().put("scenarioId", out.path("scenarioId").asText())).result().toString()).path("region");
        assertEquals("CONFIRMED", shown.path("regionStatus").asText(), shown.toString());
        assertEquals("희소동", shown.path("requestedRegion").asText());
        assertEquals("희소동, 북구, 포항시, 경상북도, 대한민국", shown.path("osm").path("displayName").asText(), shown.toString());
        assertTrue(shown.path("dataGaps").toString().contains("건물 조회"), shown.toString());
        assertTrue(out.path("dataNotice").asText().contains("이번에 지도 자료를 받지 못해"), out.path("dataNotice").asText());
        try (var files = Files.list(RegionCatalog.cacheDir())) {
            assertEquals(0, files.count(), "일시 실패한 결과를 캐시에 고정하지 않는다");
        }
    }

    @Test void 지역을_말하지_않으면_그대로_가상_동네다() {
        var out = call(tool(OFFLINE), args(null));
        assertNull(scopeChoice(out), out.path("choices").toString());
        var built = NeighborhoodScenarioTest.consentingToDefaults(args(null), x -> call(tool(OFFLINE), x));
        assertEquals("NOT_SPECIFIED", built.path("validation").path("region").path("regionStatus").asText());
    }
}
