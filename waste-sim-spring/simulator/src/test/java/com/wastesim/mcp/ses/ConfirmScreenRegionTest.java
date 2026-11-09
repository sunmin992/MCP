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
import java.net.URI;
import java.nio.file.*;
import java.util.*;
import java.util.function.Function;
import static org.junit.jupiter.api.Assertions.*;

/**
 * 확인 화면(validation.region)이 요청 지역 · 적용 지역 · 지도/가정 기반 여부 · 교통 사용 가능 여부와 사유를 보이고,
 * 그 표시가 실제로 구성된 블록과 교통 판정에 맞는다.
 */
class ConfirmScreenRegionTest {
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
    /** 장량동 조회 원문(2026-11-07, simulator/data/regions 에서 복사)을 호스트별로 되돌려 준다. */
    private Function<URI, String> jangnyangOnline() throws Exception {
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
    private JsonNode screen(CreateNeighborhoodScenarioTool tool, String region) throws Exception {
        var a = json.createObjectNode().put("request", "쓰레기 수거 시뮬레이터 실행해줘").put("regionName", region);
        a.putObject("values").put("days", 2).put("seeds", 1);
        var out = NeighborhoodScenarioTest.consentingToDefaults(a, x -> {
            try { var r = tool.call(x); assertTrue(r.ready(), r.toString()); return json.readTree(r.result().toString()); }
            catch (Exception e) { throw new RuntimeException(e); }
        });
        assertTrue(out.path("valid").asBoolean(), out.toPrettyString());
        var status = json.readTree(new GetScenarioStatusTool(store, json, 8090)
                .call(json.createObjectNode().put("scenarioId", out.path("scenarioId").asText())).result().toString());
        var shown = status.path("region");
        // 표시가 실제 결과와 맞는가: 적용 지역 = 실행 설정의 지역, 지도 기반 = 시나리오 모드, 교통 가능 = 교통 검사 결과.
        var run = store.entry(out.path("scenarioId").asText()).orElseThrow().scenario().runs().get(0);
        assertEquals(run.getRegionId(), shown.path("appliedRegion").asText(), shown.toString());
        assertEquals(!out.path("scenarioMode").asText().equals("ASSUMED_BLOCK"), shown.path("mapBased").asBoolean(), shown.toString());
        assertFalse(run.isTrafficEnabled(), "교통을 말하지 않은 실행은 교통을 켜지 않는다");
        // 교통 가능 표시는 같은 요청에 교통을 켜 실제로 구성해 본 결과와 같아야 한다.
        var withTraffic = a.deepCopy();
        ((ObjectNode) withTraffic.get("values")).put("trafficMode", "APPLY").put("trafficProfileId", "jangryang-weekday");
        var tried = json.readTree(tool.call(withTraffic).result().toString());
        assertEquals(shown.path("trafficAvailable").asBoolean(), tried.path("valid").asBoolean(), tried.toPrettyString());
        if (tried.path("valid").asBoolean())
            assertTrue(store.entry(tried.path("scenarioId").asText()).orElseThrow().scenario().runs().get(0).isTrafficEnabled());
        else
            assertTrue(tried.toString().contains("교통 자료가 없어"), tried.toPrettyString());
        assertFalse(shown.path("trafficReason").asText().isBlank(), shown.toString());
        if (shown.path("mapBased").asBoolean())
            assertEquals(run.getNumBuildings(), RegionCatalog.extent(new RegionCatalog().region(run.getRegionId())).path("buildingCount").asInt());
        return shown;
    }

    @Test void 장량동_온라인() throws Exception {
        var r = screen(tool(jangnyangOnline()), "장량동");
        assertEquals("장량동", r.path("requestedRegion").asText());
        assertEquals("장량동", r.path("appliedRegion").asText());
        assertEquals("공개 지도 블록", r.path("regionKind").asText());
        assertTrue(r.path("trafficAvailable").asBoolean());
        assertTrue(r.path("trafficReason").asText().contains("경계 안"), r.toString());
    }

    @Test void 장량동_캐시() throws Exception {
        RegionPreservationTest.cacheBundle("장량동");
        var r = screen(tool(OFFLINE), "장량동");
        assertEquals("장량동", r.path("appliedRegion").asText());
        assertTrue(r.path("mapBased").asBoolean());
        assertTrue(r.path("trafficAvailable").asBoolean());
    }

    @Test void 덕명동() throws Exception {
        var r = screen(tool(recorded("덕명동")), "덕명동");
        assertEquals("덕명동", r.path("requestedRegion").asText());
        assertTrue(r.path("mapBased").asBoolean());
        assertFalse(r.path("trafficAvailable").asBoolean());
        assertTrue(r.path("trafficReason").asText().contains("경계 밖"), r.toString());
    }

    @Test void 가정_기반_없는_동() throws Exception {
        var r = screen(tool(OFFLINE), "없는가나다동");
        assertEquals("없는가나다동", r.path("requestedRegion").asText());
        assertEquals("없는가나다동", r.path("appliedRegion").asText());
        assertEquals("가정 기반 블록", r.path("regionKind").asText());
        assertFalse(r.path("mapBased").asBoolean());
        assertFalse(r.path("trafficAvailable").asBoolean());
    }

    @Test void 오프라인_기본_블록() throws Exception {
        var r = screen(tool(OFFLINE), "장량동");
        assertEquals("장량동", r.path("requestedRegion").asText());
        assertEquals("장량동 기본 블록", r.path("appliedRegion").asText());
        assertTrue(r.path("mapBased").asBoolean());
        assertTrue(r.path("defaultBlock").isObject());
        assertTrue(r.path("trafficAvailable").asBoolean());
    }
}
