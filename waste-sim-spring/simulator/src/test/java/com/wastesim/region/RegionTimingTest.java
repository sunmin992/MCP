package com.wastesim.region;

import com.fasterxml.jackson.databind.*;
import com.wastesim.model.SimulationConfig;
import com.wastesim.service.TrafficDataService;
import com.wastesim.site.CollectionSiteRegistry;
import com.wastesim.tool.SimulationConfigValidator;
import org.junit.jupiter.api.*;
import java.nio.file.*;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;

/**
 * 기본 테스트 실행에서는 빠진다. 돌리려면: mvn -pl mcp-common,simulator test -Dtest=RegionTimingTest -Dregion.timing=true
 *
 * <p>지역 조회 · 지도 조회(캐시) · 검증 단계를 나눠 잰다. 시간은 표준 출력으로만 알리고(기계마다 달라 단언하지 않는다),
 * 판정 결과가 반복해도 같은지를 단언한다.
 */
@org.junit.jupiter.api.condition.EnabledIfSystemProperty(named = "region.timing", matches = "true")
class RegionTimingTest {
    private final ObjectMapper json = new ObjectMapper();
    private String previousCache;
    private Path cache;

    @BeforeEach void isolateCache() throws Exception {
        previousCache = System.getProperty("wastesim.region-cache");
        cache = Files.createTempDirectory("region-cache");
        System.setProperty("wastesim.region-cache", cache.toString());
        for (String name : List.of("장량동", "덕명동"))
            try (var in = getClass().getResourceAsStream("/regions/cache/" + name + ".json")) {
                RegionCatalog.store(cache, json.readTree(in), json.createObjectNode());
            }
    }
    @AfterEach void restoreCache() {
        if (previousCache == null) System.clearProperty("wastesim.region-cache");
        else System.setProperty("wastesim.region-cache", previousCache);
    }
    private static double perCallMicros(int n, Runnable r) {
        for (int i = 0; i < 5; i++) r.run();
        long t = System.nanoTime();
        for (int i = 0; i < n; i++) r.run();
        return (System.nanoTime() - t) / 1000.0 / n;
    }
    private SimulationConfig cfg(String region) {
        var c = new SimulationConfig();
        c.setRegionId(region);
        RegionCatalog.applyOverrides(new RegionCatalog().region(region), c);
        c.setTrafficEnabled(true);
        c.setTrafficProfileId("jangryang-weekday");
        return c;
    }

    @Test void 단계별_시간과_같은_판정() {
        var resolver = new OsmRegionResolver(uri -> { throw new IllegalStateException("네트워크 없음"); }, cache,
                "https://nominatim.openstreetmap.org", "https://overpass-api.de/api", "https://router.project-osrm.org");
        var validator = new SimulationConfigValidator(new TrafficDataService(), CollectionSiteRegistry.empty());
        var jang = cfg("장량동");
        var deok = cfg("덕명동");
        Map<String, Double> t = new LinkedHashMap<>();
        t.put("지역 조회 new RegionCatalog().region(장량동)", perCallMicros(200, () -> new RegionCatalog().region("장량동")));
        t.put("지도 조회 resolver.resolve(장량동) 캐시", perCallMicros(200, () -> resolver.resolve("장량동")));
        t.put("장량동 판정 jangnyangStatus", perCallMicros(2000, () -> RegionCatalog.jangnyangStatus(new RegionCatalog().region("장량동"))));
        t.put("지역 검사 RegionCatalog.check(장량동)", perCallMicros(200, () -> new RegionCatalog().check(jang)));
        t.put("설정 검증 validator.validate(장량동)", perCallMicros(100, () -> validator.validate(jang)));
        t.put("지연 digest getRegionDataDigest()", perCallMicros(200, () -> cfg("장량동").getRegionDataDigest()));
        var catalog = new com.wastesim.template.TemplateCatalog();
        var planner = new com.wastesim.template.SubtaskPlanner(catalog, new com.wastesim.template.AnswerNormalizer());
        var store = new com.wastesim.mcp.ses.ScenarioStore();
        var builder = new com.wastesim.pes.ScenarioBuilder(new com.wastesim.pes.PesFlattener(catalog),
                new com.wastesim.pes.PesBackVerifier(catalog), validator, planner);
        var create = new com.wastesim.mcp.ses.CreateNeighborhoodScenarioTool(new com.wastesim.mcp.ses.BuildScenarioTool(builder, store, catalog, json),
                catalog, planner, store, json, new com.wastesim.mcp.ses.GetScenarioStatusTool(store, json, 8090), resolver);
        var args = json.createObjectNode().put("request", "장량동 쓰레기 수거 시뮬레이터 실행해줘").put("regionName", "장량동");
        args.putObject("values").put("days", 2).put("seeds", 1).put("truckType", "SMALL_1TON").put("truckCount", 1)
                .put("trafficMode", "APPLY").put("trafficProfileId", "jangryang-weekday");
        try {
            var first = json.readTree(create.call(args).result().toString());
            var evidence = args.putObject("evidence");
            first.path("choices").forEach(c -> evidence.put(c.path("answerKey").asText(), "그대로 해줘"));
            var out = json.readTree(create.call(args).result().toString());
            assertTrue(out.path("valid").asBoolean(), out.toPrettyString());
        } catch (java.io.IOException e) { throw new IllegalStateException(e); }
        t.put("시나리오 구성 create_neighborhood_scenario(장량동, 캐시) 전체", perCallMicros(20, () -> create.call(args)));
        t.put("검증 자원 식별값 manifest().resourceFingerprint", perCallMicros(20, () -> builder.manifest().resourceFingerprint(com.wastesim.pes.ScenarioBuilder.class)));
        t.put("검증 명세 읽기 manifest()", perCallMicros(50, builder::manifest));
        t.forEach((k, v) -> System.out.printf("TIMING | %s | %.1f µs%n", k, v));

        for (int i = 0; i < 3; i++) {
            assertTrue(new RegionCatalog().check(jang).isEmpty(), new RegionCatalog().check(jang).toString());
            assertTrue(new RegionCatalog().check(deok).stream().anyMatch(e -> e.contains("경계 밖")));
            assertTrue(validator.validate(jang).errors().stream().noneMatch(e -> e.field().equals("regionId")));
            assertFalse(validator.validate(deok).ready());
        }
    }
}
