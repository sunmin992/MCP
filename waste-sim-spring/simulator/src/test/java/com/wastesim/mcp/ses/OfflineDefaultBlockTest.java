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
 * 그 블록을 쓸지는 기본값 목록의 '실행 범위' 동의로 정한다(ScopeRuleTest).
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
        for (String word : new String[]{"기본 제공 블록", "기준일 2026-11-07", "중심 (", "26동", "장량동 전체가 아니라"})
            assertTrue(notice.contains(word), word + " — " + notice);
        assertFalse(notice.contains("가상"), notice);
        assertTrue(out.path("fallbackReason").asText().contains("조회 실패"), out.toPrettyString());
        assertTrue(store.entry(out.path("scenarioId").asText()).orElseThrow().scenario().runs().get(0).isTrafficEnabled());
    }
}
