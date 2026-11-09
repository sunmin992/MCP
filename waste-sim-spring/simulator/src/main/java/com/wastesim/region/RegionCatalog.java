package com.wastesim.region;

import com.fasterxml.jackson.databind.*;
import com.wastesim.model.SimulationConfig;
import com.wastesim.readiness.ValidationReceipt;
import java.nio.file.*;
import java.util.*;

/** Provider-owned region bundles. Synthetic inputs never borrow Jangnyang traffic. */
public final class RegionCatalog {
    public static final String RESOURCE = "/regions/catalog.json";
    /** 지역을 말하지 않았을 때 쓰는 이름. 공통 기본값의 가상 블록이며 장량동이 아니다. */
    public static final String ASSUMED_NEIGHBORHOOD = "가상 동네";
    private static final ObjectMapper JSON = new ObjectMapper();
    private final Map<String, JsonNode> regions = new LinkedHashMap<>();
    private JsonNode genericProfile;
    public RegionCatalog() {
        try (var in = RegionCatalog.class.getResourceAsStream(RESOURCE)) {
            if (in == null) throw new IllegalArgumentException("지역 데이터 묶음이 없습니다");
            load(JSON.readTree(in));
        } catch (java.io.IOException e) { throw new IllegalArgumentException("지역 데이터 읽기 실패", e); }
    }
    public RegionCatalog(JsonNode data) { load(data); }
    private void load(JsonNode data) {
        com.wastesim.contract.RequirementContract.version(data);
        if (!data.path("regions").isArray() || data.path("regions").isEmpty())
            throw new IllegalArgumentException("지역 목록이 없습니다");
        for (JsonNode r : data.get("regions")) {
            for (String key : List.of("id", "version", "label", "source"))
                if (!r.path(key).isTextual() || r.path(key).asText().isBlank())
                    throw new IllegalArgumentException("지역 필수 정보 누락: " + key);
            if (!r.path("defaults").isObject() || !r.path("synthetic").isBoolean()
                    || !r.path("allowProviderTraffic").isBoolean() || !r.path("supportedTravelModes").isArray()
                    || r.path("supportedTravelModes").isEmpty()) throw new IllegalArgumentException("불완전한 지역 설정");
            r.get("defaults").fields().forEachRemaining(e -> {
                if (!Set.of("numBuildings", "residentsPerBuilding", "capacity").contains(e.getKey())
                        || !e.getValue().canConvertToInt() || !e.getValue().isIntegralNumber()
                        || e.getValue().asInt() < 1 || e.getKey().equals("numBuildings") && e.getValue().asInt() > 26)
                    throw new IllegalArgumentException("지원하지 않거나 잘못된 지역 기본값: " + e.getKey());
            });
            if (r.has("modelOverrides")) {
                var o = r.get("modelOverrides");
                if (!o.isObject() || o.size() != 1 || !o.path("routeTravelMinutes").isIntegralNumber()
                        || o.get("routeTravelMinutes").asInt() < 1 || o.get("routeTravelMinutes").asInt() > 600)
                    throw new IllegalArgumentException("지원하지 않거나 잘못된 지역 모델 값");
            }
            if (r.path("basis").asText().equals("PUBLIC_MAP_DATA") && (r.path("synthetic").asBoolean()
                    || r.path("allowProviderTraffic").asBoolean() || r.path("supportedTravelModes").size() != 1
                    || !r.path("supportedTravelModes").get(0).asText().equals("LEGACY_CONSTANT")))
                throw new IllegalArgumentException("공개 지도 블록은 상수 이동 모델만 쓰고 장량동 교통을 빌리지 않습니다");
            if (regions.putIfAbsent(r.get("id").asText(), r.deepCopy()) != null)
                throw new IllegalArgumentException("중복 지역 ID");
        }
        if (data.has("genericProfile")) {
            var profile = data.get("genericProfile");
            var wrapper = JSON.createObjectNode();
            wrapper.putArray("regions").add(profile);
            new RegionCatalog(wrapper); // Apply the same admission rules to the fallback.
            if (!profile.path("synthetic").asBoolean() || profile.path("allowProviderTraffic").asBoolean()
                    || !profile.path("basis").asText().equals("COMMON_MODEL_ASSUMPTIONS")
                    || profile.path("supportedTravelModes").size() != 1
                    || !profile.path("supportedTravelModes").get(0).asText().equals("LEGACY_CONSTANT"))
                throw new IllegalArgumentException("공통 지역은 가정 기반 상수 이동 모델이어야 합니다");
            genericProfile = profile.deepCopy();
        }
    }
    public JsonNode region(String id) {
        if (id == null || id.isBlank() || id.length() > 120 || id.chars().anyMatch(Character::isISOControl))
            throw new IllegalArgumentException("지역 이름은 제어 문자가 없는 1~120자여야 합니다");
        JsonNode r = regions.get(id);
        if (r == null) r = BuiltInBlocks.BY_ID.get(id);
        if (r == null) r = cached(cacheDir(), id);
        if (r == null) r = TRANSIENT.get(id);
        if (r == null && genericProfile != null) {
            var assumed = (com.fasterxml.jackson.databind.node.ObjectNode) genericProfile.deepCopy();
            assumed.put("id", id);
            if (id.equals(ASSUMED_NEIGHBORHOOD) || id.endsWith(ASSUMED_SUFFIX)) {
                // 지역을 말하지 않은 가상 동네, 또는 확인된 장소의 지도 블록 대신 고른 가정 기반 블록
                assumed.put("label", id + " — 공통 기본값으로 구성한 가상 블록");
                assumed.put("identityStatus", id.equals(ASSUMED_NEIGHBORHOOD) ? "NOT_SPECIFIED" : "ASSUMED_BLOCK_OF_CONFIRMED_PLACE");
            } else {
                // 지도에서 확인하지 못한 이름: 실제 지역과 연결되지 않은 가상 원룸촌 블록
                assumed.put("label", "가상 원룸촌 블록 (지역 미확정: " + id + ")");
                assumed.put("identityStatus", "USER_LABEL_NOT_GEOCODED");
            }
            return assumed;
        }
        if (r == null) throw new IllegalArgumentException("지역 데이터가 없습니다: " + id + "; 지원 지역: " + regions.keySet());
        return r.deepCopy();
    }
    /**
     * 재배포 가능한 기본 제공 지도 블록(OSM 자료 · ODbL). 온라인 조회와 캐시가 모두 실패했을 때만, 요청 범위를
     * 그 블록이 충족하면 쓴다. 각 묶음은 defaultBlock(defaultFor · baseDate · scope · source · extent)을 싣는다.
     */
    public static final List<String> BUILT_IN_BLOCKS = List.of("/regions/defaults/jangnyang-default-block.json");
    private static final class BuiltInBlocks {
        static final Map<String, JsonNode> BY_ID = load();
        private static Map<String, JsonNode> load() {
            Map<String, JsonNode> out = new LinkedHashMap<>();
            for (String resource : BUILT_IN_BLOCKS)
                try (var in = RegionCatalog.class.getResourceAsStream(resource)) {
                    if (in == null) continue;
                    JsonNode r = JSON.readTree(in);
                    var wrapper = JSON.createObjectNode().put("schemaVersion", "1.0.0");
                    wrapper.putArray("regions").add(r);
                    new RegionCatalog(wrapper);
                    if (!r.path("defaultBlock").path("defaultFor").isTextual()) throw new IllegalArgumentException("기본 블록 정보 누락: " + resource);
                    out.put(r.path("id").asText(), r);
                } catch (java.io.IOException e) { throw new IllegalArgumentException("기본 제공 블록 읽기 실패: " + resource, e); }
            return out;
        }
    }
    /** 이 장소 이름(예: "장량동")의 기본 제공 블록. */
    public static Optional<JsonNode> builtInBlockFor(String place) {
        return BuiltInBlocks.BY_ID.values().stream().filter(r -> r.path("defaultBlock").path("defaultFor").asText().equals(place))
                .findFirst().map(JsonNode::deepCopy);
    }
    public static Set<String> builtInPlaces() {
        Set<String> out = new LinkedHashSet<>();
        BuiltInBlocks.BY_ID.values().forEach(r -> out.add(r.path("defaultBlock").path("defaultFor").asText()));
        return out;
    }
    /** 블록의 위치와 범위: 건물 수 · 중심 좌표 · 경계 상자. 건물 좌표가 없으면 빈 객체. */
    public static com.fasterxml.jackson.databind.node.ObjectNode extent(JsonNode region) {
        var out = JSON.createObjectNode();
        JsonNode b = region.path("block").path("buildings");
        if (!b.isArray() || b.isEmpty()) return out;
        double minLat = 90, maxLat = -90, minLon = 180, maxLon = -180, sumLat = 0, sumLon = 0;
        for (JsonNode x : b) {
            double lat = x.path("lat").asDouble(), lon = x.path("lon").asDouble();
            minLat = Math.min(minLat, lat); maxLat = Math.max(maxLat, lat); minLon = Math.min(minLon, lon); maxLon = Math.max(maxLon, lon);
            sumLat += lat; sumLon += lon;
        }
        out.put("buildingCount", b.size());
        out.putObject("center").put("lat", r6(sumLat / b.size())).put("lon", r6(sumLon / b.size()));
        out.putObject("bbox").put("minLat", r6(minLat)).put("minLon", r6(minLon)).put("maxLat", r6(maxLat)).put("maxLon", r6(maxLon));
        return out;
    }
    private static double r6(double v) { return Math.round(v * 1e6) / 1e6; }
    /** 기본 제공 블록이면 그 사실 · 기준일 · 위치 · 범위를 밝히는 문구(끝에 공백). 아니면 빈 문자열. */
    public static String defaultBlockNotice(JsonNode region) {
        JsonNode d = region.path("defaultBlock");
        if (!d.isObject()) return "";
        String place = d.path("defaultFor").asText();
        return "기본 제공 블록입니다(기준일 " + d.path("baseDate").asText() + ", " + extentText(region) + "). "
                + place + " 전체가 아니라 " + place + " 안의 블록 하나입니다. ";
    }
    /** 지도 블록의 위치 · 범위와 "동 전체가 아니라 블록 하나"임을 밝히는 문구(끝에 공백). 지도 블록이 아니면 빈 문자열. */
    public static String blockNotice(JsonNode region) {
        if (region.path("defaultBlock").isObject()) return defaultBlockNotice(region);
        if (!region.path("basis").asText().equals("PUBLIC_MAP_DATA")) return "";
        String id = region.path("id").asText();
        return "지도 블록 위치: " + extentText(region) + ". " + id + " 전체가 아니라 " + id + " 안의 블록 하나입니다. ";
    }
    /** 같은 이름의 지도 블록과 구별하는 가정 기반 블록 이름의 꼬리. */
    public static final String ASSUMED_SUFFIX = " (가정 기반)";
    /** 이 이름의 가정 기반 가상 블록. 같은 이름의 지도 블록(캐시 · 기본 제공)이 있으면 이름 뒤에 ASSUMED_SUFFIX 를 붙여 구별한다. */
    public JsonNode assumedBlock(String name) {
        JsonNode r = region(name);
        return r.path("synthetic").asBoolean() ? r : region(name + ASSUMED_SUFFIX);
    }
    /** applied 가 requested 장소 자신의 가정 기반 블록(이름 + ASSUMED_SUFFIX)인가. 다른 장소의 블록은 아니다. */
    public static boolean isAssumedBlockOf(String applied, String requested) {
        return applied != null && requested != null && applied.equals(requested + ASSUMED_SUFFIX);
    }
    /** 사람이 읽는 위치 · 범위 한 줄. */
    public static String extentText(JsonNode region) {
        var e = extent(region);
        if (e.isEmpty()) return "";
        return "중심 (" + e.at("/center/lat").asDouble() + ", " + e.at("/center/lon").asDouble() + "), 범위 위도 "
                + e.at("/bbox/minLat").asDouble() + "~" + e.at("/bbox/maxLat").asDouble() + " · 경도 "
                + e.at("/bbox/minLon").asDouble() + "~" + e.at("/bbox/maxLon").asDouble() + ", " + e.path("buildingCount").asInt() + "동";
    }

    /**
     * 지역은 확인됐지만 지도 자료를 이번에 받지 못한 묶음. 일시 오류라 캐시 파일에 남기지 않고 이 프로세스 동안만 기억한다
     * (재시작 뒤에는 미확정 가정 블록이 되어 그 묶음으로 만든 시나리오는 지역 식별값 검사에 걸린다).
     */
    private static final Map<String, JsonNode> TRANSIENT = new java.util.concurrent.ConcurrentHashMap<>();
    public static void rememberTransient(JsonNode region) {
        var wrapper = JSON.createObjectNode().put("schemaVersion", "1.0.0");
        wrapper.putArray("regions").add(region);
        new RegionCatalog(wrapper);
        TRANSIENT.put(region.path("id").asText(), region.deepCopy());
    }

    /** 공개 지도에서 수집한 지역 묶음의 보관 위치. 수집 원문도 함께 둔다. */
    public static Path cacheDir() {
        String dir = System.getProperty("wastesim.region-cache", System.getenv().getOrDefault("REGION_CACHE_DIR", "data/regions"));
        return Path.of(dir);
    }
    private static String key(String id) {
        return ValidationReceipt.fingerprint(JSON.getNodeFactory().textNode(id.strip())).replaceAll("[^A-Za-z0-9]", "").substring(0, 24);
    }
    /** 캐시된 묶음을 같은 등록 규칙으로 검사해 읽는다. 없거나 다른 이름의 묶음이면 null. */
    public static JsonNode cached(Path dir, String id) {
        if (dir == null || id == null || id.isBlank()) return null;
        Path file = dir.resolve(key(id) + ".json");
        if (!Files.isRegularFile(file)) return null;
        try {
            JsonNode r = JSON.readTree(file.toFile());
            if (!id.strip().equals(r.path("id").asText())) return null;
            // 예전 규칙의 묶음은 그대로 쓰지 않는다 — 보관한 조회 원문으로 지금 규칙대로 다시 만들어 고쳐 쓰고,
            // 원문이 없거나 다시 만들 수 없으면(출처를 확인할 수 없음) 버린다(null → 해석기가 다시 받는다).
            if (r.path("basis").asText().equals("PUBLIC_MAP_DATA") && !OsmRegionResolver.BUNDLE_VERSION.equals(r.path("version").asText())) {
                Path rawFile = dir.resolve(key(id) + ".raw.json");
                JsonNode raw = Files.isRegularFile(rawFile) ? JSON.readTree(rawFile.toFile()) : null;
                JsonNode rebuilt = OsmRegionResolver.rebuild(id.strip(), raw, r.path("retrievedAt").asText(null));
                if (rebuilt == null) return null;
                store(dir, rebuilt, raw);
                r = JSON.readTree(file.toFile());
            }
            var wrapper = JSON.createObjectNode().put("schemaVersion", "1.0.0");
            wrapper.putArray("regions").add(r);
            new RegionCatalog(wrapper);
            return r;
        } catch (java.io.IOException e) { throw new IllegalArgumentException("지역 캐시 읽기 실패: " + id, e); }
    }
    public static void store(Path dir, JsonNode region, JsonNode raw) {
        try {
            Files.createDirectories(dir);
            String k = key(region.path("id").asText());
            // 원문을 먼저, 묶음을 나중에 쓴다. 각각 임시 파일에 쓴 뒤 원자적으로 옮겨, 다른 요청이 반쯤 쓴 파일을 읽지 않게 한다.
            writeAtomically(dir, k + ".raw.json", raw);
            writeAtomically(dir, k + ".json", region);
        } catch (java.io.IOException e) { throw new IllegalArgumentException("지역 캐시 저장 실패", e); }
    }
    private static void writeAtomically(Path dir, String name, JsonNode value) throws java.io.IOException {
        Path tmp = Files.createTempFile(dir, name, ".tmp");
        try {
            JSON.writerWithDefaultPrettyPrinter().writeValue(tmp.toFile(), value);
            try { Files.move(tmp, dir.resolve(name), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING); }
            catch (AtomicMoveNotSupportedException e) { Files.move(tmp, dir.resolve(name), StandardCopyOption.REPLACE_EXISTING); }
        } finally { Files.deleteIfExists(tmp); }
    }
    /** 템플릿으로 들어가지 않는 지역 모델 값(구간 이동시간)을 실행 설정에 옮긴다. */
    public static void applyOverrides(JsonNode region, SimulationConfig cfg) {
        var o = region.path("modelOverrides");
        if (o.has("routeTravelMinutes")) cfg.setRouteTravelMinutes(o.get("routeTravelMinutes").asInt());
    }
    public boolean registered(String name) { return regions.containsKey(name); }
    /** 장량동 검증용 등록 지역의 ID. 테스트 · 시연에서 검증 데이터를 그대로 쓸 때 명시한다. */
    public static final String JANGNYANG = "jangnyang";
    /**
     * 장량동 자체인가 — 검증용 등록 지역(jangnyang)이거나, 공개 지도 블록의 모든 건물 좌표가 포항시 북구 장량동
     * 행정경계 안에 있다. 이름(displayName)으로는 정하지 않는다. 장량동의 지역 자료(교통 프로파일 · 구역 이동시간 ·
     * 수거 지점 · 포항 배출 시간대)는 이때만 쓴다.
     */
    public static boolean isJangnyang(JsonNode region) { return jangnyangStatus(region).inside(); }
    public static final String JANGNYANG_BOUNDARY = "/regions/boundaries/jangnyang-boundary.json";
    /** 장량동 판정과 그 사유(안내 문구에 그대로 싣는다). */
    public record JangnyangStatus(boolean inside, String reason) {}
    public static JangnyangStatus jangnyangStatus(JsonNode region) {
        if (region.path("id").asText().equals(JANGNYANG)) return new JangnyangStatus(true, "장량동 검증용 등록 지역입니다");
        if (!region.path("basis").asText().equals("PUBLIC_MAP_DATA"))
            return new JangnyangStatus(false, "지도에서 찾은 블록이 아니라 장량동인지 확인할 수 없습니다");
        double[][] ring = JangnyangBoundary.RING;
        if (ring == null) return new JangnyangStatus(false, "장량동 행정경계 자료를 읽지 못해 장량동인지 확인할 수 없습니다");
        JsonNode buildings = region.path("block").path("buildings");
        if (!buildings.isArray() || buildings.isEmpty())
            return new JangnyangStatus(false, "블록 건물 좌표가 없어 장량동인지 확인할 수 없습니다");
        int in = 0;
        for (JsonNode b : buildings) {
            if (!b.path("lat").isNumber() || !b.path("lon").isNumber())
                return new JangnyangStatus(false, "블록 건물 좌표가 빠져 장량동인지 확인할 수 없습니다");
            if (inside(ring, b.get("lon").asDouble(), b.get("lat").asDouble())) in++;
        }
        if (in == buildings.size()) return new JangnyangStatus(true, "블록 건물 " + in + "동이 모두 장량동 행정경계 안에 있습니다");
        if (in == 0) return new JangnyangStatus(false, "블록이 장량동 행정경계 밖에 있습니다");
        return new JangnyangStatus(false, "블록이 장량동 행정경계에 걸칩니다(안 " + in + "동, 밖 " + (buildings.size() - in) + "동)");
    }
    /** 짝수-홀수 규칙의 점-다각형 판정. ring 은 [경도, 위도] 목록. */
    static boolean inside(double[][] ring, double lon, double lat) {
        boolean c = false;
        for (int i = 0, j = ring.length - 1; i < ring.length; j = i++) {
            if ((ring[i][1] > lat) != (ring[j][1] > lat)
                    && lon < (ring[j][0] - ring[i][0]) * (lat - ring[i][1]) / (ring[j][1] - ring[i][1]) + ring[i][0]) c = !c;
        }
        return c;
    }
    /** GeoJSON 경계의 바깥 고리. 쓸 수 없는 모양이면 null. */
    static double[][] ring(JsonNode g) {
        // 구멍 · 여러 고리가 있는 경계는 바깥 고리만으로 판정하면 틀린다 — 쓰지 않는다(장량동이 아니라고 본다).
        if (!g.path("type").asText().equals("Polygon") || g.path("coordinates").size() != 1) return null;
        JsonNode outer = g.path("coordinates").path(0);
        if (outer.size() < 4) return null;
        double[][] ring = new double[outer.size()][];
        for (int i = 0; i < outer.size(); i++) ring[i] = new double[]{outer.get(i).get(0).asDouble(), outer.get(i).get(1).asDouble()};
        return ring;
    }
    /** 경계 자료는 처음 쓸 때 한 번 읽는다. 읽지 못하면 null — 장량동이 아니라고 본다. */
    private static final class JangnyangBoundary {
        static final double[][] RING = load();
        private static double[][] load() {
            try (var in = RegionCatalog.class.getResourceAsStream(JANGNYANG_BOUNDARY)) {
                if (in == null) return null;
                return ring(JSON.readTree(in).path("geometry"));
            } catch (java.io.IOException | RuntimeException e) { return null; }
        }
    }
    /** 이 지역에 지역 교통 자료가 있는가와 그 사유. 확인 화면과 교통 검사가 같은 판정을 쓴다. */
    public record TrafficAvailability(boolean available, String reason) {}
    public static TrafficAvailability trafficAvailability(JsonNode region) {
        var status = jangnyangStatus(region);
        if (status.inside()) return new TrafficAvailability(true, "장량동 교통 자료를 쓸 수 있습니다 — " + status.reason());
        if (region.path("allowProviderTraffic").asBoolean()) return new TrafficAvailability(true, "등록 지역 자료에 교통이 있습니다");
        return new TrafficAvailability(false, "교통 자료가 없습니다 — " + (region.path("basis").asText().equals("PUBLIC_MAP_DATA")
                ? "장량동 판정: " + status.reason() : kind(region) + "이라 지역 교통을 재현하지 않습니다"));
    }
    /** 확인 화면에 보이는 지역 요약: 요청 지역 · 적용 지역 · 종류 · 지도 기반 여부 · 교통 가능 여부와 사유. */
    public static com.fasterxml.jackson.databind.node.ObjectNode withSummary(JsonNode region, String requested) {
        var out = (com.fasterxml.jackson.databind.node.ObjectNode) region.deepCopy();
        var traffic = trafficAvailability(region);
        out.put("requestedRegion", requested == null || requested.isBlank() ? "(지정하지 않음)" : requested)
                .put("appliedRegion", region.path("id").asText()).put("regionKind", kind(region))
                .put("mapBased", region.path("basis").asText().equals("PUBLIC_MAP_DATA"))
                .put("trafficAvailable", traffic.available()).put("trafficReason", traffic.reason())
                .put("regionStatus", regionStatus(region));
        if (out.path("mapBased").asBoolean()) out.set("extent", extent(region));
        return out;
    }
    /** 지역 확인 상태: NOT_SPECIFIED(지역을 말하지 않음) · UNCONFIRMED(지도에서 이름을 확인하지 못함) · CONFIRMED. */
    public static String regionStatus(JsonNode region) {
        String identity = region.path("identityStatus").asText();
        if (identity.equals("NOT_SPECIFIED")) return "NOT_SPECIFIED";
        if (identity.equals("USER_LABEL_NOT_GEOCODED")) return "UNCONFIRMED";
        return "CONFIRMED";
    }
    /** 가정 기반 블록의 안내: 지역 미확정 · 확인된 지역의 자료 부족 · 그 밖(가상 동네 · 고른 가정 기반)을 구별한다. */
    public static String assumedNotice(JsonNode region) {
        String id = region.path("id").asText();
        if (regionStatus(region).equals("UNCONFIRMED"))
            return "지역 미확정: '" + id + "'을(를) 지도에서 확인하지 못해 실제 지역과 연결되지 않은 가상 원룸촌 블록입니다. "
                    + "공통 기본값(가정)과 지정한 입력을 사용하며 어느 실제 지역의 지리 · 인구 · 도로 · 교통도 재현하지 않습니다.";
        if (region.path("identityStatus").asText().equals("GEOCODED"))
            return "지도에서 확인한 지역(" + region.path("osm").path("displayName").asText(id) + ")이지만 "
                    + (region.path("dataFetch").asText().equals("FAILED_THIS_TIME") ? "이번에 지도 자료를 받지 못해 " : "블록 자료가 부족해 ")
                    + "건물 수 · 세대 수 · 이동시간 · 용량을 공통 가정값으로 채운 초안입니다. 부족한 자료: " + gaps(region) + ".";
        return "요청 지역명의 가상 블록입니다. 공통 기본값과 지정한 입력을 사용하며 실제 지역의 지리·인구·도로·교통을 재현하지 않습니다.";
    }
    private static String gaps(JsonNode region) {
        List<String> out = new ArrayList<>();
        region.path("dataGaps").forEach(g -> out.add(g.asText()));
        return String.join("; ", out);
    }
    /** 지도 블록에서 구역 근사 · 도로 이동 모드를 거절하는 이유. */
    public static final String NO_ZONE_ON_MAP_BLOCK = "지도 블록 건물을 교통 구역에 좌표로 배정하지 않아 구역 근사를 쓸 수 없습니다";
    /**
     * 이 지역의 자료로 할 수 없는 설정과 그 이유. 실행 검사(check)와 시나리오 구성 첫 단계가 같은 판정을 쓴다.
     * 이동 모드는 지역의 supportedTravelModes 만 허용한다 — 지도 블록(장량동 블록 포함)은 LEGACY_CONSTANT 뿐이다.
     * 지역 교통 · 포항 배출 시간대는 지역 교통 자료가 있을 때(장량동 · 등록 지역)만 허용한다.
     */
    public static List<String> regionDataRefusals(JsonNode r, String regionLabel, String travelMode, boolean traffic, boolean pohangDischarge) {
        List<String> errors = new ArrayList<>();
        String where = "지역 '" + regionLabel + "'(" + kind(r) + ")";
        Set<String> modes = new LinkedHashSet<>();
        r.path("supportedTravelModes").forEach(m -> modes.add(m.asText()));
        if (!modes.contains(travelMode))
            errors.add(where + "에는 이동 모드 " + travelMode + "를 쓸 수 없습니다 — "
                    + (r.path("basis").asText().equals("PUBLIC_MAP_DATA") ? NO_ZONE_ON_MAP_BLOCK : "필요한 구역 · 도로 자료가 없습니다")
                    + ". 지원 모드 " + modes + "로 실행하거나 사용자에게 물으십시오");
        var available = trafficAvailability(r);
        String why = r.path("basis").asText().equals("PUBLIC_MAP_DATA") ? " (장량동 판정: " + jangnyangStatus(r).reason() + ")" : "";
        if (!available.available() && traffic)
            errors.add(where + "에는 교통 자료가 없어 교통을 적용할 수 없습니다. 교통 없이 실행하거나 사용자에게 물으십시오. "
                    + "장량동 교통 자료는 사용자가 장량동을 요청했을 때만 씁니다" + why);
        if (!available.available() && pohangDischarge)
            errors.add(where + "에는 포항 배출 시간대를 적용할 수 없습니다. 기본 배출 시각(PAPER_BASELINE)으로 실행하거나 사용자에게 물으십시오");
        return errors;
    }
    /** 사람이 읽는 지역 종류: 공개 지도 블록 · 가정 기반 블록 · 등록 지역. */
    public static String kind(JsonNode region) {
        return region.path("basis").asText().equals("PUBLIC_MAP_DATA") ? "공개 지도 블록"
                : region.path("synthetic").asBoolean() ? "가정 기반 블록" : "등록 지역";
    }
    public List<JsonNode> all() { return regions.values().stream().<JsonNode>map(JsonNode::deepCopy).toList(); }
    public JsonNode genericProfile() { return genericProfile == null ? JSON.nullNode() : genericProfile.deepCopy(); }
    public static String digest(JsonNode region) { return ValidationReceipt.fingerprint(region); }
    public List<String> check(SimulationConfig cfg) {
        try {
            JsonNode r = region(cfg.getRegionId());
            List<String> errors = new ArrayList<>();
            if (!java.util.Objects.equals(cfg.getRegionDataDigest(), digest(r))) errors.add("지역 데이터 식별값 불일치");
            // 공개 지도에서 찾은 장량동 블록은 장량동 자신의 자료(교통 · 구역 이동)를 함께 쓸 수 있다.
            var o = r.path("modelOverrides");
            if (o.has("routeTravelMinutes") && cfg.getRouteTravelMinutes() != o.get("routeTravelMinutes").asInt())
                errors.add("지역 자료의 구간 이동시간과 실행 설정이 다릅니다");
            errors.addAll(regionDataRefusals(r, cfg.getRegionId(), cfg.resolveTravelTimeMode().name(), cfg.isTrafficEnabled(),
                    cfg.resolveDischargeTimeMode() == com.wastesim.model.DischargeTimeMode.POHANG_ACTUAL));
            return errors;
        } catch (IllegalArgumentException e) { return List.of(e.getMessage()); }
    }
}
