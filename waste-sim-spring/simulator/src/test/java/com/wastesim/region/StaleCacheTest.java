package com.wastesim.region;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.junit.jupiter.api.*;
import java.nio.file.*;
import static org.junit.jupiter.api.Assertions.*;

/** 예전 규칙의 캐시 묶음을 읽어도 예전 지역 · 출처 설명이 나오지 않는다. 원문이 있으면 다시 만들고, 없으면 버린다. */
class StaleCacheTest {
    private final ObjectMapper json = new ObjectMapper();
    private Path cache;
    private String previousCache;

    @BeforeEach void isolateCache() throws Exception {
        previousCache = System.getProperty("wastesim.region-cache");
        cache = Files.createTempDirectory("region-cache");
        System.setProperty("wastesim.region-cache", cache.toString());
    }
    @AfterEach void restoreCache() {
        if (previousCache == null) System.clearProperty("wastesim.region-cache");
        else System.setProperty("wastesim.region-cache", previousCache);
    }
    private JsonNode resource(String path) throws Exception {
        try (var in = getClass().getResourceAsStream(path)) { return json.readTree(in); }
    }
    /** 예전(1.1.0) 장량동 묶음을 캐시에 넣는다. 원문을 함께 넣을지 고른다. */
    private void putOld(boolean withRaw) throws Exception {
        var old = resource("/regions/cache-1.1.0/장량동.json");
        assertEquals("1.1.0", old.path("version").asText());
        assertTrue(old.toString().contains("장량동 기준선"), "예전 문구가 든 묶음이어야 시험이 된다");
        RegionCatalog.store(cache, old, withRaw ? resource("/regions/osm-raw/장량동.raw.json") : json.createObjectNode());
    }
    private static void currentWording(JsonNode r) {
        assertEquals(OsmRegionResolver.BUNDLE_VERSION, r.path("version").asText());
        String text = r.path("provenance").toString() + r.path("label").asText() + r.path("source").asText();
        for (String old : new String[]{"장량동 기준선", "장량동 검증 데이터", "가정값(출처"})
            assertFalse(text.contains(old), old + " — " + text);
        assertTrue(r.path("provenance").path("capacity").path("basis").asText().contains("공통 가정값"), text);
        assertTrue(r.path("provenance").path("routeTravelMinutes").path("basis").asText().contains("공통 가정값"), text);
    }

    @Test void 원문이_있으면_지금_규칙으로_다시_만들어_고쳐_쓴다() throws Exception {
        putOld(true);
        var r = new RegionCatalog().region("장량동");
        assertEquals("PUBLIC_MAP_DATA", r.path("basis").asText());
        currentWording(r);
        assertEquals(26, r.path("defaults").path("numBuildings").asInt());
        assertEquals("2026-11-07T04:42:06.421248600Z", r.path("retrievedAt").asText(), "받은 날짜는 원래 조회 시각이다");
        currentWording(RegionCatalog.cached(cache, "장량동")); // 파일도 고쳐 썼다
    }

    @Test void 원문이_없으면_예전_묶음을_쓰지_않는다() throws Exception {
        putOld(false);
        assertNull(RegionCatalog.cached(cache, "장량동"));
        var r = new RegionCatalog().region("장량동");
        assertTrue(r.path("synthetic").asBoolean(), "출처를 확인할 수 없는 예전 묶음 대신 가정 기반으로 보인다: " + r);
    }

    @Test void 자원의_묶음_사본도_지금_규칙이다() throws Exception {
        currentWording(resource("/regions/cache/장량동.json"));
        currentWording(resource("/regions/cache/덕명동.json"));
        currentWording(resource(RegionCatalog.BUILT_IN_BLOCKS.get(0)));
    }
}
