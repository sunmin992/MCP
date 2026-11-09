package com.wastesim.region;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import com.wastesim.model.SimulationConfig;
import org.junit.jupiter.api.*;
import java.nio.file.Files;
import static org.junit.jupiter.api.Assertions.*;

/** 장량동 자료를 쓸지는 이름이 아니라 블록 건물 좌표가 장량동 행정경계 안에 있는지로 정한다. */
class JangnyangBoundaryTest {
    private final ObjectMapper json = new ObjectMapper();
    private String previousCache;

    @BeforeEach void isolateCache() throws Exception {
        previousCache = System.getProperty("wastesim.region-cache");
        System.setProperty("wastesim.region-cache", Files.createTempDirectory("region-cache").toString());
    }
    @AfterEach void restoreCache() {
        if (previousCache == null) System.clearProperty("wastesim.region-cache");
        else System.setProperty("wastesim.region-cache", previousCache);
    }
    private ObjectNode bundle(String name) throws Exception {
        try (var in = getClass().getResourceAsStream("/regions/cache/" + name + ".json")) { return (ObjectNode) json.readTree(in); }
    }
    private static ArrayNode buildings(ObjectNode region) { return (ArrayNode) region.path("block").path("buildings"); }
    /** 묶음을 캐시에 넣고 그 지역에 장량동 교통을 켠 설정을 검사한다. */
    private java.util.List<String> trafficErrors(ObjectNode region) {
        RegionCatalog.store(RegionCatalog.cacheDir(), region, json.createObjectNode());
        var cfg = new SimulationConfig();
        cfg.setRegionId(region.path("id").asText());
        RegionCatalog.applyOverrides(region, cfg);
        cfg.setTrafficEnabled(true);
        return new RegionCatalog().check(cfg);
    }

    @Test void 경계_안의_실제_26동_블록은_장량동이다() throws Exception {
        var r = bundle("장량동");
        var status = RegionCatalog.jangnyangStatus(r);
        assertTrue(status.inside(), status.reason());
        assertEquals(26, buildings(r).size());
        assertTrue(trafficErrors(r).isEmpty(), trafficErrors(r).toString());
    }

    @Test void 이름이_장량동이어도_좌표가_경계_밖이면_장량동_교통을_쓰지_않는다() throws Exception {
        var r = bundle("덕명동");
        r.put("id", "장량동 원룸촌");
        ((ObjectNode) r.get("osm")).put("displayName", "장량동, 북구, 포항시, 경상북도, 대한민국");
        var status = RegionCatalog.jangnyangStatus(r);
        assertFalse(status.inside());
        assertTrue(status.reason().contains("경계 밖"), status.reason());
        var errors = trafficErrors(r);
        assertTrue(errors.stream().anyMatch(e -> e.contains("교통 자료가 없어") && e.contains("경계 밖")), errors.toString());
    }

    @Test void 경계_밖_블록은_장량동이_아니다() throws Exception {
        var r = bundle("덕명동");
        assertFalse(RegionCatalog.jangnyangStatus(r).inside());
        assertFalse(trafficErrors(r).isEmpty());
    }

    @Test void 경계에_걸친_블록은_장량동이_아니다() throws Exception {
        var r = bundle("장량동");
        r.put("id", "장량동 걸친 블록");
        for (int i = 0; i < 5; i++) ((ObjectNode) buildings(r).get(i)).put("lat", buildings(r).get(i).path("lat").asDouble() + 0.2);
        var status = RegionCatalog.jangnyangStatus(r);
        assertFalse(status.inside());
        assertTrue(status.reason().contains("걸칩니다"), status.reason());
        assertTrue(trafficErrors(r).stream().anyMatch(e -> e.contains("걸칩니다")), trafficErrors(r).toString());
    }

    @Test void 좌표가_없으면_장량동이_아니다() throws Exception {
        var r = bundle("장량동");
        ((ObjectNode) buildings(r).get(3)).remove("lon");
        var status = RegionCatalog.jangnyangStatus(r);
        assertFalse(status.inside());
        assertTrue(status.reason().contains("좌표"), status.reason());
    }

    @Test void 구멍이나_여러_고리가_있는_경계는_쓰지_않는다() throws Exception {
        String sq = "[[0,0],[1,0],[1,1],[0,1],[0,0]]", hole = "[[0.2,0.2],[0.4,0.2],[0.4,0.4],[0.2,0.4],[0.2,0.2]]";
        assertNotNull(RegionCatalog.ring(json.readTree("{\"type\":\"Polygon\",\"coordinates\":[" + sq + "]}")));
        assertNull(RegionCatalog.ring(json.readTree("{\"type\":\"Polygon\",\"coordinates\":[" + sq + "," + hole + "]}")),
                "구멍을 무시하면 구멍 안의 블록을 장량동으로 본다");
        assertNull(RegionCatalog.ring(json.readTree("{\"type\":\"MultiPolygon\",\"coordinates\":[[" + sq + "]]}")));
        assertNull(RegionCatalog.ring(json.readTree("{\"type\":\"Polygon\",\"coordinates\":[[[0,0],[1,0],[0,0]]]}")));
    }

    @Test void 캐시를_다시_써도_임시_파일이_남지_않는다() throws Exception {
        var dir = Files.createTempDirectory("store");
        var r = bundle("장량동");
        RegionCatalog.store(dir, r, json.createObjectNode().put("raw", true));
        RegionCatalog.store(dir, r, json.createObjectNode().put("raw", true));
        try (var files = Files.list(dir)) {
            var names = files.map(f -> f.getFileName().toString()).sorted().toList();
            assertEquals(2, names.size(), names.toString());
            assertTrue(names.stream().allMatch(n -> n.endsWith(".json")), names.toString());
        }
        assertEquals(r.path("id").asText(), RegionCatalog.cached(dir, "장량동").path("id").asText());
    }

    @Test void 경계_자료는_출처와_기준일을_적는다() throws Exception {
        try (var in = getClass().getResourceAsStream(RegionCatalog.JANGNYANG_BOUNDARY)) {
            var b = json.readTree(in);
            assertEquals(7740683, b.path("osm").path("id").asLong());
            assertEquals(8, b.path("osm").path("adminLevel").asInt());
            assertTrue(b.path("source").asText().contains("ODbL"));
            assertFalse(b.path("retrievedAt").asText().isBlank());
        }
    }
}
