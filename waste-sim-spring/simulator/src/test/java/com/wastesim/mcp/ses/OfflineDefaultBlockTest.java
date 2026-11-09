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
import java.nio.file.*;
import static org.junit.jupiter.api.Assertions.*;

/**
 * 네트워크와 캐시가 모두 없을 때 "장량동" 요청은 기본 제공 블록(실제 지도 기반)이 되고 그 사실과 위치 · 범위를 밝힌다.
 * 요청 범위가 그 블록을 넘으면("장량동 전체", "장량동 원룸촌") 대체하지 않고 가정 기반으로 실행할지 묻는다.
 */
class OfflineDefaultBlockTest {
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
    private CreateNeighborhoodScenarioTool offlineTool() {
        var resolver = new OsmRegionResolver(uri -> { throw new IllegalStateException("연결 실패"); },
                RegionCatalog.cacheDir(), "https://nominatim.openstreetmap.org", "https://overpass-api.de/api", "https://router.project-osrm.org");
        return new CreateNeighborhoodScenarioTool(new BuildScenarioTool(builder, store, catalog, json), catalog, planner, store, json,
                new GetScenarioStatusTool(store, json, 8090), resolver);
    }
    private ObjectNode args(String request, String region) {
        var a = json.createObjectNode().put("request", request).put("regionName", region);
        a.putObject("values").put("days", 2).put("seeds", 1);
        return a;
    }
    private JsonNode call(CreateNeighborhoodScenarioTool tool, ObjectNode a) {
        try {
            var r = tool.call(a); assertTrue(r.ready(), r.toString());
            return json.readTree(r.result().toString());
        } catch (Exception e) { throw new RuntimeException(e); }
    }

    @Test void 오프라인_장량동_요청은_기본_제공_블록이다() {
        var tool = offlineTool();
        var a = args("장량동 쓰레기 수거 시뮬레이터 실행해줘", "장량동");
        ((ObjectNode) a.get("values")).put("trafficMode", "APPLY").put("trafficProfileId", "jangryang-weekday");
        var out = NeighborhoodScenarioTest.consentingToDefaults(a, x -> call(tool, x));
        assertTrue(out.path("valid").asBoolean(), out.toPrettyString());
        assertEquals("PUBLIC_DATA_BLOCK", out.path("scenarioMode").asText());
        assertEquals("PUBLIC_MAP_DATA", out.path("region").path("basis").asText());
        assertTrue(out.path("region").has("defaultBlock"), out.path("region").toString());
        String notice = out.path("dataNotice").asText();
        for (String word : new String[]{"기본 제공 블록", "기준일 2026-11-07", "중심 (", "26동", "장량동 전체가 아닙니다"})
            assertTrue(notice.contains(word), word + " — " + notice);
        assertFalse(notice.contains("가상"), notice);
        assertTrue(out.path("fallbackReason").asText().contains("조회 실패"), out.toPrettyString());
        assertTrue(store.entry(out.path("scenarioId").asText()).orElseThrow().scenario().runs().get(0).isTrafficEnabled());
    }

    @Test void 장량동_전체는_기본_블록으로_대체하지_않고_가정_기반_실행을_묻는다() {
        assertAsksInsteadOfSubstituting(args("장량동 전체 쓰레기 수거 시뮬레이션 해줘", "장량동"), "전체");
    }

    @Test void 장량동_원룸촌은_기본_블록으로_대체하지_않고_가정_기반_실행을_묻는다() {
        assertAsksInsteadOfSubstituting(args("장량동 원룸촌 쓰레기 수거 시뮬레이션 해줘", "장량동"), "원룸");
        assertAsksInsteadOfSubstituting(args("쓰레기 수거 시뮬레이션 해줘", "장량동 원룸촌"), "원룸촌");
    }

    private void assertAsksInsteadOfSubstituting(ObjectNode a, String why) {
        var tool = offlineTool();
        var first = call(tool, a.deepCopy());
        assertEquals("NEEDS_CHOICE", first.path("state").asText(), first.toPrettyString());
        assertFalse(first.has("scenarioId"), "묻기 전에 시나리오를 만들지 않는다");
        assertTrue(first.path("message").asText().contains("자료가 없"), first.path("message").asText());
        assertTrue(first.path("message").asText().contains(why), first.path("message").asText());
        assertTrue(first.path("choices").toString().contains("regionBasis"), first.path("choices").toString());
        // 사용자가 가정 기반으로 하라고 답하면 요청 이름 그대로의 가정 기반 블록이다(기본 블록이 아니다).
        var out = NeighborhoodScenarioTest.consentingToDefaults(a, x -> call(tool, x));
        assertTrue(out.path("valid").asBoolean(), out.toPrettyString());
        assertEquals("ASSUMED_BLOCK", out.path("scenarioMode").asText());
        assertEquals(a.path("regionName").asText(), out.path("region").path("id").asText());
        assertFalse(out.path("region").has("defaultBlock"));
    }
}
