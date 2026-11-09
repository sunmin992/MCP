package com.wastesim.pes;

import com.wastesim.model.SimulationConfig;
import com.wastesim.template.TemplateCatalog;
import org.junit.jupiter.api.Test;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

/**
 * PES 의 값이 실행 설정에 그대로 실리는가, 그리고 <b>되읽어 같은지 확인하는가</b>.
 *
 * <p>역검증이 없으면 "사용자가 준 값으로 돌렸다"를 증명할 방법이 없다.
 */
class PesFlattenerTest {

    private final TemplateCatalog catalog = new TemplateCatalog();
    private final PesFlattener flattener = new PesFlattener(catalog);
    private final PesBackVerifier verifier = new PesBackVerifier(catalog);

    private Pes pes(Map<String, Object> values) {
        Map<String, String> origins = new LinkedHashMap<>();
        values.keySet().forEach(k -> origins.put(k, "USER"));
        return new Pes("waste-collection-ses", "1.0.0", values, origins);
    }

    @Test
    void 차종과_대수가_설정에_실린다() {
        Map<String, Object> v = new LinkedHashMap<>();
        v.put("truckType", "SMALL_1TON");
        v.put("truckCount", 3);
        SimulationConfig cfg = flattener.flatten(pes(v));
        assertEquals("SMALL_1TON", cfg.getTruckType());
        assertEquals(3, cfg.getNumTrucks());
    }

    @Test
    void 교통반영이_불리언으로_바뀐다() {
        SimulationConfig on = flattener.flatten(pes(Map.of("trafficMode", "APPLY")));
        assertTrue(on.isTrafficEnabled());
        SimulationConfig off = flattener.flatten(pes(Map.of("trafficMode", "IGNORE")));
        assertFalse(off.isTrafficEnabled());
    }

    @Test
    void 구간_상수_모드에는_카드의_기본_이동시간이_들어간다() {
        // 0 이면 엔진이 이동을 계산하지 않아 교통 반영이 결과에 닿지 않는다(2026-10-21 M2).
        for (String traffic : List.of("APPLY", "IGNORE")) {
            SimulationConfig cfg = flattener.flatten(pes(Map.of("trafficMode", traffic, "travelTimeMode", "LEGACY_CONSTANT")));
            assertEquals(com.wastesim.simulation.TravelTimeCalculator.DEFAULT_ROUTE_TRAVEL_MINUTES, cfg.getRouteTravelMinutes(),
                    "교통 반영과 미반영의 이동시간 조건이 같아야 비교가 된다: " + traffic);
        }
        SimulationConfig zone = flattener.flatten(pes(Map.of("travelTimeMode", "ZONE_PROXY_HYBRID")));
        assertEquals(0, zone.getRouteTravelMinutes(), "교통구역 근사는 구역 간 자유주행시간을 쓴다");
    }

    @Test
    void 수거시각과_기간이_실린다() {
        Map<String, Object> v = new LinkedHashMap<>();
        v.put("collectionTimeMinutes", 900);
        v.put("days", 30);
        v.put("seeds", 30);
        SimulationConfig cfg = flattener.flatten(pes(v));
        assertEquals(900, cfg.getCollectionTimeMinutes());
        assertEquals(30, cfg.getDays());
        assertEquals(30, cfg.getSeeds());
    }

    @Test
    void 역검증이_일치를_확인한다() {
        Map<String, Object> v = new LinkedHashMap<>();
        v.put("truckType", "SMALL_1TON");
        v.put("truckCount", 3);
        v.put("collectionTimeMinutes", 900);
        v.put("trafficMode", "APPLY");
        Pes p = pes(v);
        SimulationConfig cfg = flattener.flatten(p);
        assertEquals(List.of(), verifier.verify(p, cfg));
    }

    @Test
    void 실수_필드에_정수로_온_값도_실린다() {
        // JSON 의 150 과 150.0 은 같은 수다. LLM 은 소수점 없이 보내는 일이 흔하고, 그러면
        // Jackson 이 Integer 로 읽는다 — Double 세터에 Integer 를 그대로 넘기면 리플렉션이
        // argument type mismatch 로 거절하고, 그 설정으로는 시나리오를 영영 만들 수 없다.
        Map<String, Object> v = new LinkedHashMap<>();
        v.put("routeAvailableCapacityKg", 150);
        v.put("binCapacityKg", 30.0);
        v.put("complaintThreshold", 0.8);
        Pes p = pes(v);
        SimulationConfig cfg = flattener.flatten(p);
        assertEquals(150.0, cfg.getRouteAvailableCapacityKg());
        assertEquals(List.of(), verifier.verify(p, cfg), "150 과 150.0 은 같은 값이다");
    }

    @Test
    void 수거장_용량과_민원_임계가_실린다() {
        // 예전엔 토큰 없는 직접 실행만 이 두 값을 바꿀 수 있었다(J11). 그 길이 닫혔으니 템플릿이 유일한 길이다.
        Map<String, Object> v = new LinkedHashMap<>();
        v.put("binCapacityKg", 60);
        v.put("complaintThreshold", 0.7);
        Pes p = pes(v);
        SimulationConfig cfg = flattener.flatten(p);
        assertEquals(60.0, cfg.getCapacity());
        assertEquals(0.7, cfg.getThreshold());
        assertEquals(List.of(), verifier.verify(p, cfg));
    }

    @Test
    void 설정이_바뀌면_역검증이_잡는다() {
        Map<String, Object> v = new LinkedHashMap<>();
        v.put("truckCount", 3);
        Pes p = pes(v);
        SimulationConfig cfg = flattener.flatten(p);
        cfg.setNumTrucks(5);   // 평탄화 이후 누가 값을 바꾼 상황
        List<String> blocks = verifier.verify(p, cfg);
        assertEquals(1, blocks.size());
        assertTrue(blocks.get(0).contains("numTrucks"), "어느 필드가 어긋났는지 말해야 한다");
    }

    @Test
    void 템플릿에_없는_키는_평탄화가_거절한다() {
        Pes p = pes(Map.of("없는키", 1));
        IllegalArgumentException e = assertThrows(IllegalArgumentException.class,
                () -> flattener.flatten(p));
        assertTrue(e.getMessage().contains("없는키"),
                "조용히 무시하면 사용자 값이 실행에 반영되지 않은 채로 넘어간다");
    }

    // ── 인계 문서 §4(b) — 빈 식별자가 여기까지 흘러오지 못하게 한다 ─────────────
    //
    // TemplateCatalog 는 JSON 에 sesId/sesVersion 이 없으면 빈 문자열을 돌려줬다.
    // Pes 가 그 값을 식별자로 싣는 첫 자리이므로, 흘러들어온 빈 식별자를 여기서 막는다.
    // 막지 않으면 "어느 SES 로 만든 설정인가"를 되물을 수 없는 PES 가 실행까지 간다.

    @Test
    void 빈_sesId_로는_PES_를_만들_수_없다() {
        Map<String, String> origins = Map.of("days", "USER");
        Map<String, Object> values = Map.of("days", 30);
        IllegalArgumentException e = assertThrows(IllegalArgumentException.class,
                () -> new Pes("", "1.0.0", values, origins));
        assertTrue(e.getMessage().contains("sesId"), "어느 식별자가 비었는지 말해야 한다: " + e.getMessage());
    }

    @Test
    void 빈_sesVersion_으로는_PES_를_만들_수_없다() {
        Map<String, String> origins = Map.of("days", "USER");
        Map<String, Object> values = Map.of("days", 30);
        IllegalArgumentException e = assertThrows(IllegalArgumentException.class,
                () -> new Pes("waste-collection-ses", "  ", values, origins));
        assertTrue(e.getMessage().contains("sesVersion"), "어느 식별자가 비었는지 말해야 한다: " + e.getMessage());
    }

    @Test
    void 출처가_없는_값은_PES_가_거절한다() {
        IllegalArgumentException e = assertThrows(IllegalArgumentException.class,
                () -> new Pes("waste-collection-ses", "1.0.0", Map.of("days", 30), Map.of()));
        assertTrue(e.getMessage().contains("days"),
                "출처 없는 값은 사용자 승인 여부를 판정할 수 없다: " + e.getMessage());
    }

    @Test
    void 승인하지_않은_기본값만_따로_센다() {
        Map<String, Object> values = new LinkedHashMap<>();
        values.put("days", 30);
        values.put("seeds", 30);
        Map<String, String> origins = new LinkedHashMap<>();
        origins.put("days", "USER");
        origins.put("seeds", "MODEL_DEFAULT");
        Pes p = new Pes("waste-collection-ses", "1.0.0", values, origins);
        assertEquals(Map.of("seeds", 30), p.unapprovedDefaults());
    }

    @Test
    void 직업_구성이_문자열_목록으로_실리고_엔진이_그대로_읽는다() {
        Map<String, Object> v = new LinkedHashMap<>();
        v.put("occupationMix", List.of("BlueCollar", "Student", "Housewife"));
        SimulationConfig cfg = flattener.flatten(pes(v));
        assertEquals(List.of("BlueCollar", "Student", "Housewife"), cfg.getOccupationMix());
        assertEquals(com.wastesim.model.OccupationType.baseMix(), cfg.resolveOccupationMix(),
                "기본값을 명시해도 미지정과 같은 구성이어야 결과가 바뀌지 않는다");
        assertTrue(verifier.verify(pes(v), cfg).isEmpty());
    }

    @Test
    void 허용되지_않은_직업은_평탄화가_거절한다() {
        Map<String, Object> v = new LinkedHashMap<>();
        v.put("occupationMix", List.of("BlueCollar", "생산직"));
        assertThrows(IllegalArgumentException.class, () -> flattener.flatten(pes(v)));
    }
}
