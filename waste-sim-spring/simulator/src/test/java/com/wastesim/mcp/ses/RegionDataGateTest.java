package com.wastesim.mcp.ses;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.wastesim.model.SimulationConfig;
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
 * 지역 자료로 할 수 없는 설정은 묻기 전에 바로 거절하고, 할 수 있는 설정의 결정은 같은 기본값 목록에서 한 번에 묻는다.
 * 공개 지도 블록은 구간 상수 이동(LEGACY_CONSTANT)만 쓴다 — 건물을 교통 구역에 좌표로 배정하지 않기 때문이다.
 */
class RegionDataGateTest {
    private final ObjectMapper json = new ObjectMapper();
    private final TemplateCatalog catalog = new TemplateCatalog();
    private final SubtaskPlanner planner = new SubtaskPlanner(catalog, new AnswerNormalizer());
    private final ScenarioStore store = new ScenarioStore();
    private final ScenarioBuilder builder = new ScenarioBuilder(new PesFlattener(catalog), new PesBackVerifier(catalog),
            new SimulationConfigValidator(new TrafficDataService(), CollectionSiteRegistry.empty()), planner);
    private String previousCache;
    static final String NO_ZONE = "지도 블록 건물을 교통 구역에 좌표로 배정하지 않아 구역 근사를 쓸 수 없습니다";

    @BeforeEach void isolateCache() throws Exception {
        previousCache = System.getProperty("wastesim.region-cache");
        System.setProperty("wastesim.region-cache", Files.createTempDirectory("region-cache").toString());
        RegionPreservationTest.cacheBundle("장량동");
        RegionPreservationTest.cacheBundle("덕명동");
    }
    @AfterEach void restoreCache() {
        if (previousCache == null) System.clearProperty("wastesim.region-cache");
        else System.setProperty("wastesim.region-cache", previousCache);
    }
    private CreateNeighborhoodScenarioTool tool() {
        return new CreateNeighborhoodScenarioTool(new BuildScenarioTool(builder, store, catalog, json), catalog, planner, store, json,
                new GetScenarioStatusTool(store, json, 8090));
    }
    private ObjectNode args(String region) {
        var a = json.createObjectNode().put("request", region + " 쓰레기 수거 시뮬레이션 해줘").put("regionName", region);
        a.putObject("values").put("days", 2).put("seeds", 1);
        return a;
    }
    private JsonNode call(ObjectNode a) {
        try { var r = tool().call(a); assertTrue(r.ready(), r.toString()); return json.readTree(r.result().toString()); }
        catch (Exception e) { throw new RuntimeException(e); }
    }
    private static boolean asks(JsonNode out, String key) {
        return out.toString().contains("\"answerKey\":\"" + key + "\"");
    }

    @Test void 지도_블록은_구역_근사를_묻지_않고_바로_거절한다() {
        for (String rule : new String[]{null, "ROUND_ROBIN"}) {
            var a = args("장량동");
            ((ObjectNode) a.get("values")).put("travelTimeMode", "ZONE_PROXY_HYBRID");
            if (rule != null) ((ObjectNode) a.get("values")).put("zoneAssignmentRule", rule);
            var first = call(a);
            assertFalse(first.path("valid").asBoolean(), first.toPrettyString());
            assertNotEquals("NEEDS_CHOICE", first.path("state").asText(), first.toPrettyString());
            assertFalse(asks(first, "zoneAssignmentRule"), first.toPrettyString());
            assertTrue(first.toString().contains(NO_ZONE), first.toPrettyString());
            // 다른 결정에 모두 동의해도 블록에서 구역 근사로 구성되지 않는다.
            var again = NeighborhoodScenarioTest.consentingToDefaults(a, this::call);
            assertFalse(again.path("valid").asBoolean(), again.toPrettyString());
        }
        var cfg = new SimulationConfig();
        cfg.setRegionId("장량동");
        RegionCatalog.applyOverrides(new RegionCatalog().region("장량동"), cfg);
        cfg.setTravelTimeMode("ZONE_PROXY_HYBRID");
        assertTrue(new RegionCatalog().check(cfg).stream().anyMatch(e -> e.contains(NO_ZONE)), new RegionCatalog().check(cfg).toString());
        // 등록 지역 jangnyang(검증 데이터)은 구역 근사를 그대로 쓴다.
        var registered = new SimulationConfig();
        registered.setRegionId("jangnyang");
        registered.setTravelTimeMode("ZONE_PROXY_HYBRID");
        assertTrue(new RegionCatalog().check(registered).isEmpty(), new RegionCatalog().check(registered).toString());
    }

    @Test void 장량동_블록의_교통은_같은_목록에서_프로파일까지_묻는다() {
        var a = args("장량동");
        ((ObjectNode) a.get("values")).put("trafficMode", "APPLY");
        var first = call(a);
        assertEquals("NEEDS_CHOICE", first.path("state").asText(), first.toPrettyString());
        assertTrue(asks(first, "trafficProfileId"), first.path("choices").toString());
        var out = NeighborhoodScenarioTest.consentingToDefaults(a, this::call); // 목록 한 번으로 끝난다
        assertTrue(out.path("valid").asBoolean(), out.toPrettyString());
        assertTrue(store.entry(out.path("scenarioId").asText()).orElseThrow().scenario().runs().get(0).isTrafficEnabled());
        String notice = out.path("dataNotice").asText();
        assertFalse(notice.contains("구역 이동시간"), notice);
        assertTrue(notice.contains("교통 프로파일") && notice.contains("포항 배출 시간대"), notice);
    }

    @Test void 교통_자료가_없는_지역은_프로파일을_묻기_전에_거절한다() {
        var a = args("덕명동");
        ((ObjectNode) a.get("values")).put("trafficMode", "APPLY");
        var first = call(a);
        assertFalse(first.path("valid").asBoolean(), first.toPrettyString());
        assertNotEquals("NEEDS_CHOICE", first.path("state").asText(), first.toPrettyString());
        assertFalse(asks(first, "trafficProfileId"), first.toPrettyString());
        assertTrue(first.toString().contains("교통 자료가 없어"), first.toPrettyString());
    }
}
