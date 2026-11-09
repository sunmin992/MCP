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
 * 요청이 지도 블록 하나보다 넓은 범위("장량동 전체")나 다른 장소("장량동 원룸촌")를 가리키면, 온라인 · 캐시 · 오프라인
 * 어느 경우에도 그 블록으로 조용히 대체하지 않고 묻는다. 범위 표현은 장소 이름에 붙은 것만 본다.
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
    private static boolean asksRegion(JsonNode out) {
        return out.path("state").asText().equals("NEEDS_CHOICE") && out.path("choices").toString().contains("regionBasis");
    }
    /** 묻고(시나리오 없음), 질문에 지도 블록의 위치가 있고, 동의하면 가정 기반이며, 지도 블록을 고르면 지도 블록이다. */
    private void asks(Function<URI, String> http, String request, String region, String why) {
        var tool = tool(http);
        var first = call(tool, args(request, region));
        assertTrue(asksRegion(first), first.toPrettyString());
        assertFalse(first.has("scenarioId"));
        assertTrue(first.path("message").asText().contains(why), first.path("message").asText());
        var choice = first.path("choices").get(0);
        assertEquals("[\"PUBLIC_MAP_BLOCK\",\"ASSUMED_BLOCK\"]", choice.path("options").toString(), choice.toString());
        assertTrue(choice.path("question").asText().contains("중심 ("), choice.path("question").asText());

        var assumed = NeighborhoodScenarioTest.consentingToDefaults(args(request, region), x -> call(tool, x));
        assertTrue(assumed.path("valid").asBoolean(), assumed.toPrettyString());
        assertEquals("ASSUMED_BLOCK", assumed.path("scenarioMode").asText());
        assertEquals(region, assumed.path("region").path("requestedRegion").asText());
        assertTrue(assumed.path("region").path("synthetic").asBoolean());

        var a = args(request, region);
        ((ObjectNode) a.get("values")).put("regionBasis", "PUBLIC_MAP_BLOCK");
        var block = NeighborhoodScenarioTest.consentingToDefaults(a, x -> call(tool, x));
        assertTrue(block.path("valid").asBoolean(), block.toPrettyString());
        assertEquals("PUBLIC_DATA_BLOCK", block.path("scenarioMode").asText());
        assertTrue(block.path("dataNotice").asText().contains("전체가 아니"), block.path("dataNotice").asText());
    }

    @Test void 온라인에서도_장량동_전체와_원룸촌은_묻는다() throws Exception {
        asks(online(), "장량동 전체 쓰레기 수거 시뮬레이션 해줘", "장량동", "전체");
        asks(online(), "장량동 원룸촌 쓰레기 수거 시뮬레이션 해줘", "장량동", "원룸촌");
        asks(online(), "쓰레기 수거 시뮬레이션 해줘", "장량동 원룸촌", "원룸촌");
    }

    @Test void 캐시에서도_장량동_전체와_원룸촌은_묻는다() throws Exception {
        RegionPreservationTest.cacheBundle("장량동");
        asks(OFFLINE, "장량동 전체 쓰레기 수거 시뮬레이션 해줘", "장량동", "전체");
        asks(OFFLINE, "장량동 원룸촌 쓰레기 수거 시뮬레이션 해줘", "장량동", "원룸촌");
    }

    @Test void 오프라인_기본_블록도_고를_수_있다() {
        asks(OFFLINE, "장량동 전체 쓰레기 수거 시뮬레이션 해줘", "장량동", "전체");
    }

    @Test void 장소에_붙지_않은_범위_낱말은_묻지_않는다() {
        for (String request : List.of("모든 수거장 7일로 장량동 시뮬레이션 해줘", "장량동에서 트럭 전부 1톤으로 해줘",
                "장량동 쓰레기 수거에서 전체 수거량 보여줘", "학교 과제로 장량동 쓰레기 수거를 돌려줘")) {
            var out = call(tool(OFFLINE), args(request, "장량동"));
            assertFalse(asksRegion(out), request + " — " + out.toPrettyString());
        }
    }

    @Test void 띄어쓰기_없는_이름과_특수_공백도_장소로_본다() {
        for (String region : List.of("장량동원룸촌", "장량동 원룸촌", "장량동　원룸촌", "장량동\t원룸촌"))
            assertTrue(asksRegion(call(tool(OFFLINE), args("쓰레기 수거 시뮬레이션 해줘", region))), region);
        // 특수 공백으로 시 · 구를 붙여도 범위가 넓어진 것은 아니다.
        var out = call(tool(OFFLINE), args("쓰레기 수거 시뮬레이션 해줘", "포항시　북구 장량동"));
        assertFalse(asksRegion(out), out.toPrettyString());
    }

    @Test void 기본_블록_이름을_직접_말해도_같은_검사를_거친다() {
        var out = call(tool(OFFLINE), args("장량동 전체 쓰레기 수거 시뮬레이션 해줘", "장량동 기본 블록"));
        assertTrue(asksRegion(out), out.toPrettyString());
    }

    @Test void 온라인_장량동_안내도_위치_범위와_블록_하나임을_밝힌다() throws Exception {
        var tool = tool(online());
        var out = NeighborhoodScenarioTest.consentingToDefaults(args("장량동 쓰레기 수거 시뮬레이션 해줘", "장량동"), x -> call(tool, x));
        assertTrue(out.path("valid").asBoolean(), out.toPrettyString());
        assertFalse(out.path("region").has("defaultBlock"));
        String notice = out.path("dataNotice").asText();
        for (String word : new String[]{"중심 (", "범위 위도", "26동", "장량동 전체가 아니"})
            assertTrue(notice.contains(word), word + " — " + notice);
    }
}
