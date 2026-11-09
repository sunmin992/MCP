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
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;

/**
 * 요청한 지역은 시나리오 · 확인 화면 · 실행 결과까지 그대로 남고, 지역을 말하지 않거나 지도 자료를 못 구해도
 * 장량동으로 바뀌지 않는다. 장량동은 이름으로 고를 때만 쓰인다.
 */
class RegionPreservationTest {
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

    private CreateNeighborhoodScenarioTool create(OsmRegionResolver resolver) {
        return new CreateNeighborhoodScenarioTool(new BuildScenarioTool(builder, store, catalog, json), catalog, planner, store, json,
                new GetScenarioStatusTool(store, json, 8090), resolver);
    }
    private OsmRegionResolver offline() {
        return new OsmRegionResolver(uri -> { throw new IllegalStateException("연결 실패"); },
                Path.of(System.getProperty("wastesim.region-cache")), "https://nominatim.openstreetmap.org",
                "https://overpass-api.de/api", "https://router.project-osrm.org");
    }
    private JsonNode read(com.wastesim.tool.ToolResult r) throws Exception {
        assertTrue(r.ready(), r.toString());
        return json.readTree(r.result().toString());
    }
    private JsonNode createScenario(CreateNeighborhoodScenarioTool tool, String region) {
        var a = json.createObjectNode().put("request", "생활쓰레기 수거 시뮬레이터 실행해줘");
        if (region != null) a.put("regionName", region);
        a.putObject("values").put("days", 2).put("seeds", 1);
        return NeighborhoodScenarioTest.consentingToDefaults(a, args -> {
            try { return read(tool.call(args)); } catch (Exception e) { throw new RuntimeException(e); }
        });
    }
    private static void notJangnyang(JsonNode region) {
        assertNotEquals("jangnyang", region.path("id").asText(), region.toString());
        assertFalse(region.path("label").asText().contains("장량동"), region.toString());
        assertTrue(region.path("synthetic").asBoolean(), region.toString());
    }

    /** 시나리오 · 확인 화면 · 실행 결과의 지역이 모두 요청한 이름이다. */
    private void keptToTheEnd(JsonNode created, String expected) throws Exception {
        assertTrue(created.path("valid").asBoolean(), created.toPrettyString());
        assertEquals(expected, created.path("region").path("id").asText());
        notJangnyang(created.path("region"));
        assertEquals("ASSUMED_BLOCK", created.path("scenarioMode").asText());
        assertTrue(created.path("dataNotice").asText().contains("가상"), created.path("dataNotice").asText());
        String id = created.path("scenarioId").asText();
        for (var run : store.entry(id).orElseThrow().scenario().runs()) {
            assertEquals(expected, run.getRegionId());
            assertFalse(run.isTrafficEnabled(), "장량동 교통을 빌리지 않는다");
        }
        var screen = read(new GetScenarioStatusTool(store, json, 8090).call(json.createObjectNode().put("scenarioId", id)));
        assertEquals(expected, screen.path("region").path("id").asText(), "확인 화면");
        notJangnyang(screen.path("region"));
        var runArgs = json.createObjectNode().put("scenarioId", id);
        // 이 테스트의 메모리 저장소 안에서만 승인한다.
        var confirmed = read(new ConfirmScenarioTool(builder, store, json).call(runArgs));
        runArgs.put("confirmToken", confirmed.path("confirmToken").asText());
        var executed = read(new RunScenarioByTokenTool(builder, store,
                new SimulationService(new com.wastesim.simulation.SimulationEngine(new TrafficDataService())), json).call(runArgs));
        assertEquals("EXECUTED", executed.path("state").asText(), executed.toPrettyString());
        assertEquals(expected, executed.path("region").path("id").asText(), "실행 결과");
        notJangnyang(executed.path("region"));
        assertEquals("ASSUMED_BLOCK", executed.path("scenarioMode").asText());
    }

    @Test void 임의_이름은_끝까지_그_이름이다() throws Exception {
        keptToTheEnd(createScenario(create(null), "처음 보는 동네"), "처음 보는 동네");
    }

    @Test void 공개_지도를_못_구하면_그_이름의_가상_블록이다() throws Exception {
        var out = createScenario(create(offline()), "어딘가동");
        assertTrue(out.path("fallbackReason").asText().contains("조회 실패"), out.toPrettyString());
        keptToTheEnd(out, "어딘가동");
    }

    @Test void 지역을_말하지_않으면_가상_동네다() throws Exception {
        keptToTheEnd(createScenario(create(offline()), null), "가상 동네");
    }

    @Test void build_scenario_에_지역이_없으면_장량동이_아니라_가상_동네다() throws Exception {
        var a = (ObjectNode) json.readTree("""
          {"request":"수거 시각 비교",
           "values":{"truckType":"SMALL_1TON","truckCount":1,"numBuildings":4,"residentsPerBuilding":25,"days":2,"seeds":1,"trafficMode":"IGNORE",
             "travelTimeMode":"LEGACY_CONSTANT","occupationMix":["Student"],"routeAvailableCapacityKg":150,
             "binCapacityKg":30,"complaintThreshold":0.8,"dischargeTimeMode":"PAPER_BASELINE"},
           "variableAnswerKey":"collectionTimeMinutes","variableValues":[360,1080],"observations":["meanComplaints"]}
          """);
        var out = read(new BuildScenarioTool(builder, store, catalog, json).call(a));
        assertTrue(out.path("valid").asBoolean(), out.toPrettyString());
        assertEquals(RegionCatalog.ASSUMED_NEIGHBORHOOD, out.path("region").path("id").asText());
        notJangnyang(out.path("region"));
        assertEquals("ASSUMED_BLOCK", out.path("scenarioMode").asText());
        assertTrue(out.path("dataNotice").asText().contains("가상"), out.path("dataNotice").asText());
        for (var run : store.entry(out.path("scenarioId").asText()).orElseThrow().scenario().runs())
            assertEquals(RegionCatalog.ASSUMED_NEIGHBORHOOD, run.getRegionId());

        // 지역을 말하지 않았으면 장량동 교통도 쓸 수 없다.
        ((ObjectNode) a.get("values")).put("trafficMode", "APPLY").put("trafficProfileId", "jangryang-weekday");
        assertFalse(read(new BuildScenarioTool(builder, store, catalog, json).call(a)).path("valid").asBoolean());
        // 장량동을 이름으로 고르면 장량동 교통을 쓸 수 있다.
        a.put("regionId", "장량동");
        var jangnyang = read(new BuildScenarioTool(builder, store, catalog, json).call(a));
        assertTrue(jangnyang.path("valid").asBoolean(), jangnyang.toPrettyString());
        assertEquals("jangnyang", jangnyang.path("region").path("id").asText());
    }

    @Test void 두_인자_build_의_기본_지역은_가상_동네다() {
        Map<String, Object> v = new LinkedHashMap<>();
        v.put("truckType", "SMALL_1TON"); v.put("truckCount", 1); v.put("numBuildings", 4); v.put("residentsPerBuilding", 25);
        v.put("days", 2); v.put("seeds", 1); v.put("trafficMode", "IGNORE"); v.put("travelTimeMode", "LEGACY_CONSTANT");
        v.put("occupationMix", List.of("Student")); v.put("routeAvailableCapacityKg", 150); v.put("binCapacityKg", 30.0);
        v.put("complaintThreshold", 0.8); v.put("dischargeTimeMode", "PAPER_BASELINE");
        Map<String, String> o = new LinkedHashMap<>();
        v.keySet().forEach(k -> o.put(k, "USER"));
        var s = builder.build(new Pes(catalog.sesId(), catalog.sesVersion(), v, o),
                new ExperimentFrame("collectionTimeMinutes", List.of(720), List.of("meanComplaints")));
        assertTrue(s.valid(), s.blocks().toString());
        assertEquals(RegionCatalog.ASSUMED_NEIGHBORHOOD, s.runs().get(0).getRegionId());
    }

    @Test void 직접_실행_설정의_기본_지역은_가상_동네이고_장량동_교통은_장량동에서만() {
        var validator = new SimulationConfigValidator(new TrafficDataService(), CollectionSiteRegistry.empty());
        var cfg = new SimulationConfig();
        assertEquals(RegionCatalog.ASSUMED_NEIGHBORHOOD, cfg.getRegionId());
        assertTrue(new RegionCatalog().check(cfg).isEmpty(), new RegionCatalog().check(cfg).toString());
        cfg.setTrafficEnabled(true);
        cfg.setTrafficProfileId("jangryang-weekday");
        assertTrue(validator.validate(cfg).errors().stream().anyMatch(e -> e.field().equals("regionId")),
                "지역을 말하지 않은 실행에 장량동 교통을 조용히 적용하지 않는다");
        cfg.setRegionId("jangnyang");
        assertTrue(validator.validate(cfg).errors().stream().noneMatch(e -> e.field().equals("regionId")),
                validator.validate(cfg).errors().toString());
    }

    @Test void 직접_실행_도구는_지역을_인자로_받는다() throws Exception {
        var validator = new SimulationConfigValidator(new TrafficDataService(), CollectionSiteRegistry.empty());
        var args = json.readTree("{\"trafficEnabled\":true,\"trafficProfileId\":\"jangryang-weekday\"}");
        var none = com.wastesim.tool.ConfigArgs.fromJson(args);
        assertEquals(RegionCatalog.ASSUMED_NEIGHBORHOOD, none.getRegionId());
        assertFalse(validator.validate(none).ready(), "지역을 말하지 않은 직접 실행은 장량동 교통을 쓰지 않는다");
        var named = com.wastesim.tool.ConfigArgs.fromJson(((ObjectNode) args).put("regionId", "장량동"));
        assertEquals("장량동", named.getRegionId());
        assertTrue(validator.validate(named).errors().stream().noneMatch(e -> e.field().equals("regionId")),
                validator.validate(named).errors().toString());
    }

    @Test void 장량동은_이름으로_고르는_등록_지역이다() throws Exception {
        var regions = new RegionCatalog();
        assertEquals("jangnyang", regions.region("장량동").path("id").asText());
        assertEquals("jangnyang", regions.region("jangnyang").path("id").asText());
        assertTrue(regions.registered("장량동"));
        // 등록 지역이면 공개 지도를 찾지 않는다 — 해석기가 불리면 '연결 실패'로 가상 블록이 된다.
        var a = json.createObjectNode().put("request", "장량동 시뮬레이터 실행해줘").put("regionName", "장량동");
        a.putObject("values").put("days", 2).put("seeds", 1);
        var tool = create(offline());
        var out = NeighborhoodScenarioTest.consentingToDefaults(a, args -> {
            try { return read(tool.call(args)); } catch (Exception e) { throw new RuntimeException(e); }
        });
        assertTrue(out.path("valid").asBoolean(), out.toPrettyString());
        assertEquals("jangnyang", out.path("region").path("id").asText());
        assertFalse(out.has("fallbackReason"), out.toPrettyString());
    }
}
