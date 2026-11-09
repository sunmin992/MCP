package com.wastesim.broker;

import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 브로커가 <b>근거와 함께</b> 고르는가.
 *
 * <p>후보가 하나뿐일 때는 물을 수 없던 질문이다 — 무엇을 고르든 정답이었다. 도메인이 같은
 * 둘 사이에서 갈리고, 왜 갈렸는지 말할 수 있어야 매칭이라 부를 수 있다.
 */
class CandidateMatcherTest {

    private final CandidateMatcher matcher = new CandidateMatcher(
            new CandidateRegistry(TestCards.wasteCollection(),
                    "classpath*:/mcp/candidates/*.json"));

    /** 명세 1단계 발화에서 뽑은 프로필. */
    private RequestProfile 장량동_요청() {
        return new RequestProfile("쓰레기수거", "한 동네", List.of("평일 교통량"),
                "민원이 가장 적은 수거 시각", List.of("수거 시각"));
    }

    private RequestProfile 거주민_요청(String... population) {
        return new RequestProfile("쓰레기수거", "한 동네", null, null, null, List.of(population));
    }

    private MatchResult byId(List<MatchResult> results, String serverId) {
        return results.stream().filter(m -> m.serverId().equals(serverId)).findFirst()
                .orElseThrow(() -> new AssertionError(serverId + " 가 결과에 없다"));
    }

    @Test
    void 장량동은_그대로_맞고_후보A는_어긋난_점이_있다() {
        List<MatchResult> r = matcher.match(장량동_요청());
        assertTrue(byId(r, "waste-collection-sim").fitsAsIs());
        assertFalse(byId(r, "district-waste-sim").fitsAsIs(),
                "점수가 없으니 갈리는 것은 어긋난 점이 있느냐다");
    }

    @Test
    void 도메인이_다른_후보는_아예_없다() {
        List<String> ids = matcher.match(장량동_요청()).stream().map(MatchResult::serverId).toList();
        assertFalse(ids.contains("water-leak-sim"),
                "도메인이 다른 서버는 다른 축이 아무리 맞아도 답을 낼 수 없다 — 점수로 깎지 않고 뺀다");
    }

    @Test
    void 장량동의_근거에_규모와_교통이_둘_다_적힌다() {
        MatchResult top = byId(matcher.match(장량동_요청()), "waste-collection-sim");
        String 근거 = String.join(" | ", top.reasons());
        assertTrue(근거.contains("한 동네"), "요청의 어느 항목이 맞았는지 없다: " + 근거);
        assertTrue(근거.contains("평일 교통량"), "교통 근거가 없다: " + 근거);
        assertTrue(근거.contains("원룸촌") || 근거.contains("block"),
                "카드의 어느 칸과 맞았는지 없다 — 한쪽만 적으면 근거가 아니라 결론이다: " + 근거);
    }

    @Test
    void 후보A는_교통_미지원이_어긋난_점으로_적힌다() {
        MatchResult a = matcher.match(장량동_요청()).stream()
                .filter(m -> m.serverId().equals("district-waste-sim")).findFirst().orElseThrow();
        String 어긋남 = String.join(" | ", a.mismatches());
        assertTrue(어긋남.contains("교통"),
                "점수만 깎고 넘어가면 '왜 저 서버가 아닌가' 를 되물을 수 없다: " + 어긋남);
    }

    @Test
    void 상수도_요청에는_후보B만_남는다() {
        List<MatchResult> r = matcher.match(
                new RequestProfile("상수도 누수", null, null, "누수 지점을 찾고 싶다", null));
        assertEquals(List.of("water-leak-sim"), r.stream().map(MatchResult::serverId).toList());
    }

    @Test
    void 아무_도메인도_안_맞으면_빈_목록이다() {
        List<MatchResult> r = matcher.match(
                new RequestProfile("교통 신호 최적화", "교차로", null, null, null));
        assertEquals(List.of(), r, "억지로 일등을 만들면 사용자가 엉뚱한 서버로 간다");
    }

    @Test
    void 조건을_안_준_요청도_도메인만으로_후보를_낸다() {
        List<MatchResult> r = matcher.match(new RequestProfile("쓰레기수거", null, null, null, null));
        assertEquals(2, r.size());
        assertEquals(List.of("district-waste-sim", "waste-collection-sim"),
                r.stream().map(MatchResult::serverId).sorted().toList());
    }

    @Test
    void 순서는_서버_id_오름차순이다() {
        // 조건이 갈리는 요청으로 본다 — 조건이 없으면 예전 점수도 동점이라 이 시험이 아무것도 가르지 못한다.
        List<String> ids = matcher.match(장량동_요청()).stream().map(MatchResult::serverId).toList();
        assertEquals(List.of("district-waste-sim", "waste-collection-sim"), ids,
                "순서에 추천의 뜻이 없다 — 환경에 따라 흔들리지 않게 id 로 고정한다");
    }

    @Test
    void 미제시_조건은_근거로도_어긋남으로도_세지_않는다() {
        MatchResult top = matcher.match(
                new RequestProfile("쓰레기수거", null, null, null, null)).get(0);
        assertFalse(String.join(" ", top.reasons()).contains("null"));
        assertTrue(top.mismatches().isEmpty(),
                "묻지 않아 모르는 것을 어긋난 점으로 세면 서버가 못하는 일로 둔갑한다");
    }

    @Test
    void 거주민_조건이_맞으면_근거에_유형이_적힌다() {
        MatchResult j = byId(matcher.match(거주민_요청("학생이 많음", "주부가 많음")), "waste-collection-sim");
        assertTrue(j.fitsAsIs(), j.mismatches().toString());
        String 근거 = String.join(" | ", j.reasons());
        assertTrue(근거.contains("학생이 많음") && 근거.contains("Student"), 근거);
        assertTrue(근거.contains("주부가 많음") && 근거.contains("Housewife"), 근거);
    }

    @Test
    void 생산직도_거주민으로_받는다() {
        MatchResult j = byId(matcher.match(거주민_요청("생산직이 많음")), "waste-collection-sim");
        assertTrue(j.fitsAsIs(), j.mismatches().toString());
        assertTrue(String.join(" | ", j.reasons()).contains("BlueCollar"));
    }

    @Test
    void 한_구절에_직업이_둘이어도_통과한다() {
        MatchResult j = byId(matcher.match(거주민_요청("학생과 주부가 많음")), "waste-collection-sim");
        assertTrue(j.fitsAsIs(), j.mismatches().toString());
    }

    @Test
    void 거주민을_적지_않은_카드는_거주민을_애매로_본다() {
        MatchResult d = byId(matcher.match(거주민_요청("학생이 많음")), "district-waste-sim");
        assertTrue(String.join(" | ", d.ambiguities()).contains("적지 않았습니다"), d.ambiguities().toString());
        assertTrue(d.mismatches().isEmpty(), d.mismatches().toString());
        assertEquals(Classification.AMBIGUOUS, d.requestAdjustments().stream()
                .filter(x -> x.axis().equals("population")).findFirst().orElseThrow().classification());
    }

    @Test
    void 모델링하지_않는_거주민이면_다루는_거주민을_조정_제안으로_보인다() {
        MatchResult j = byId(matcher.match(거주민_요청("노인이 많음")), "waste-collection-sim");
        assertFalse(j.fitsAsIs());
        RequestAdjustment a = j.requestAdjustments().stream()
                .filter(x -> x.axis().equals("population")).findFirst().orElseThrow();
        assertEquals("노인이 많음", a.current());
        assertTrue(a.suggestion().contains("생산직") && a.suggestion().contains("학생"), a.suggestion());
        assertFalse(a.changesPurpose());
    }

    @Test
    void 거주민을_말하지_않으면_거주민으로_거르지_않는다() {
        MatchResult j = byId(matcher.match(new RequestProfile("쓰레기수거", "한 동네", null, null, null)),
                "waste-collection-sim");
        assertTrue(j.requestAdjustments().stream().noneMatch(a -> a.axis().equals("population")));
    }

    @Test
    void 거주민이_빈_목록이면_거르지_않는다() {
        MatchResult d = byId(matcher.match(거주민_요청()), "district-waste-sim");
        assertTrue(d.requestAdjustments().stream().noneMatch(a -> a.axis().equals("population")),
                "'거주민 조건 없음' 을 '거주민을 못 다룸' 으로 세면 안 된다");
    }

    @Test
    void 한_구절에_직업이_둘이면_근거에_둘_다_적힌다() {
        MatchResult j = byId(matcher.match(거주민_요청("학생과 주부가 많음")), "waste-collection-sim");
        String 근거 = String.join(" | ", j.reasons());
        assertTrue(근거.contains("Student") && 근거.contains("Housewife"),
                "첫 유형만 적으면 구절이 좁혀진 것을 아무도 모른다: " + 근거);
    }

    @Test
    void 교대생은_야간_교대로_읽지_않는다() {
        MatchResult j = byId(matcher.match(거주민_요청("교대생이 많음")), "waste-collection-sim");
        assertTrue(j.reasons().stream().noneMatch(r -> r.contains("NightShift")), j.reasons().toString());
    }

    @Test
    void 자취하는_직장인은_학생으로_읽지_않는다() {
        MatchResult j = byId(matcher.match(거주민_요청("자취하는 직장인이 많음")), "waste-collection-sim");
        String 근거 = String.join(" | ", j.reasons());
        assertTrue(근거.contains("OfficeWorker"), 근거);
        assertFalse(근거.contains("Student"), 근거);
    }

    @Test
    void 넘치는_일은_최대_적재량으로_읽는다() {
        MatchResult j = byId(matcher.match(new RequestProfile("쓰레기수거", "주택가 한 블록", null,
                "쓰레기장이 넘치는 일", List.of("차종"))), "waste-collection-sim");
        assertTrue(j.fitsAsIs(), j.mismatches().toString());
        assertTrue(String.join(" | ", j.reasons()).contains("최대 적재량"), j.reasons().toString());
    }

    @Test
    void 도메인_구절이_미지원에_걸리면_어긋난다() throws Exception {
        var card = new com.fasterxml.jackson.databind.ObjectMapper().readTree("""
                {"serverId":"food-less","endpoint":"http://localhost:1/mcp","domain":["waste-collection"],"domainAliases":["쓰레기"],
                 "unsupported":[{"capability":"재활용 · 음식물","matchKeys":["음식물"],"reason":"일반 쓰레기만 다룬다"}]}""");
        var m = new CandidateMatcher(new CandidateRegistry(card, "classpath*:/none/*.json"));
        MatchResult r = m.match(new RequestProfile("음식물 쓰레기 수거", null, null, null, null)).get(0);
        assertFalse(r.fitsAsIs(), "음식물을 다루지 않는 서버가 '쓰레기' 별칭으로 그대로 맞으면 안 된다");
        assertTrue(r.requestAdjustments().get(0).changesPurpose(), "음식물을 빼면 다른 질문이 된다");
    }

    private static CandidateMatcher 쓰레기와_주차() throws Exception {
        var mapper = new com.fasterxml.jackson.databind.ObjectMapper();
        var waste = mapper.readTree("""
                {"serverId":"waste","endpoint":"http://localhost:1/mcp","domain":["waste-collection"],"domainAliases":["쓰레기"],
                 "applicability":{"objectiveMatchKeys":[{"label":"수거 시각","matchKeys":["수거 시각"]}]}}""");
        var parking = mapper.readTree("""
                {"serverId":"parking","endpoint":"http://localhost:2/mcp","domain":["public-parking"],"domainAliases":["주차장"],
                 "applicability":{"objectiveMatchKeys":[{"label":"요금 정책 효과","matchKeys":["요금"]}]}}""");
        var registry = new CandidateRegistry(waste, "classpath*:/none/*.json");
        registry.register(parking);
        return new CandidateMatcher(registry);
    }

    @Test
    void 여러_도메인에_걸린_구절은_애매다() throws Exception {
        List<MatchResult> r = 쓰레기와_주차().match(new RequestProfile("주차장 쓰레기 수거", null, null, null, null));
        assertEquals(2, r.size());
        r.forEach(m -> {
            assertFalse(m.fitsAsIs(), "주차 서버와 쓰레기 서버가 한 CHOOSE 에 섞이면 안 된다: " + m.serverId());
            assertTrue(m.requestAdjustments().stream().anyMatch(a -> a.axis().equals("domain")
                    && a.classification() == Classification.AMBIGUOUS), m.toString());
        });
    }

    @Test
    void 비교_축이_카드에_없으면_어긋난다() throws Exception {
        MatchResult p = 쓰레기와_주차().match(new RequestProfile("주차장", null, null, null, List.of("수거 시각"))).get(0);
        assertFalse(p.fitsAsIs(), "주차 서버는 수거 시각을 바꿔 볼 수 없다");
        MatchResult w = 쓰레기와_주차().match(new RequestProfile("쓰레기", null, null, null, List.of("수거 시각"))).get(0);
        assertTrue(w.fitsAsIs(), w.mismatches().toString());
        assertTrue(String.join(" | ", w.reasons()).contains("비교 축"), w.reasons().toString());
    }

    @Test
    void 비교_축은_결정_지점의_말과도_맞는다() throws Exception {
        var card = new com.fasterxml.jackson.databind.ObjectMapper().readTree("""
                {"serverId":"parking","endpoint":"http://localhost:2/mcp","domain":["public-parking"],"domainAliases":["주차장"],
                 "applicability":{"objectiveMatchKeys":[{"label":"요금 정책 효과","matchKeys":["요금"]}]},
                 "sesDigest":{"decisionPoints":[{"path":"이용자집합","field":"dailyArrivals","matchKeys":["도착 차량"]}]}}""");
        var m = new CandidateMatcher(new CandidateRegistry(card, "classpath*:/none/*.json"));
        MatchResult r = m.match(new RequestProfile("주차장", null, null, null, List.of("하루 도착 차량"))).get(0);
        assertTrue(r.fitsAsIs(), "답할 수 있는 질문에 없어도 결정 지점이면 바꿔 볼 수 있다: " + r.mismatches());
        assertTrue(String.join(" | ", r.reasons()).contains("이용자집합"), r.reasons().toString());
    }

    /** 목적 · 비교 축 · 거주민 표가 모두 없는 카드 한 장짜리 매칭기. */
    private static CandidateMatcher 표가_없는_카드(boolean 거주민표) throws Exception {
        var card = new com.fasterxml.jackson.databind.ObjectMapper().readTree("""
                {"serverId":"bare","endpoint":"http://localhost:3/mcp","domain":["waste-collection"],"domainAliases":["쓰레기"]%s}"""
                .formatted(거주민표 ? ",\"populationTypes\":[{\"key\":\"Student\",\"matchKeys\":[\"학생\"]}]" : ""));
        return new CandidateMatcher(new CandidateRegistry(card, "classpath*:/none/*.json"));
    }

    @Test
    void 목적표가_없는_카드는_목적을_애매로_본다() throws Exception {
        MatchResult r = 표가_없는_카드(false).match(new RequestProfile("쓰레기", null, null, "민원 최소", null)).get(0);
        assertEquals(1, r.ambiguities().size(), r.ambiguities().toString());
        assertTrue(r.mismatches().isEmpty());
        assertFalse(r.fitsAsIs());
        assertTrue(r.blockedOnlyByAmbiguity());
    }

    @Test
    void 비교축표가_없는_카드는_비교축을_애매로_본다() throws Exception {
        MatchResult r = 표가_없는_카드(false).match(new RequestProfile("쓰레기", null, null, null, List.of("아무 말"))).get(0);
        assertEquals(1, r.requestAdjustments().size());
        assertEquals(Classification.AMBIGUOUS, r.requestAdjustments().get(0).classification());
        assertTrue(r.mismatches().isEmpty());
    }

    @Test
    void 거주민을_적지_않은_카드는_거주민을_애매로_본다_단독() throws Exception {
        MatchResult r = 표가_없는_카드(false).match(new RequestProfile("쓰레기", null, null, null, null, List.of("학생"))).get(0);
        assertEquals(Classification.AMBIGUOUS, r.requestAdjustments().get(0).classification());
        MatchResult ok = 표가_없는_카드(true).match(new RequestProfile("쓰레기", null, null, null, null, List.of("학생"))).get(0);
        assertTrue(ok.fitsAsIs(), "거주민 표가 있고 맞으면 일치다");
    }

    @Test
    void 환경조건표가_없거나_비어_있으면_환경_조건은_애매다() throws Exception {
        var mapper = new com.fasterxml.jackson.databind.ObjectMapper();
        for (String applicability : new String[]{"", ",\"applicability\":{\"environmentMatchKeys\":[]}"}) {
            var card = mapper.readTree("""
                    {"serverId":"bare","endpoint":"http://localhost:3/mcp","domain":["waste-collection"],"domainAliases":["쓰레기"]%s}"""
                    .formatted(applicability));
            var m = new CandidateMatcher(new CandidateRegistry(card, "classpath*:/none/*.json"));
            MatchResult r = m.match(new RequestProfile("쓰레기", null, List.of("평일 교통량"), null, null)).get(0);
            assertEquals(1, r.ambiguities().size(), r.toString());
            assertTrue(r.mismatches().isEmpty(), "적지 않은 칸을 못 한다고 하면 안 된다: " + r.mismatches());
            assertEquals(Classification.AMBIGUOUS, r.requestAdjustments().get(0).classification());
        }
    }

    @Test
    void 환경조건표가_없어도_unsupported_는_불일치다() throws Exception {
        var card = new com.fasterxml.jackson.databind.ObjectMapper().readTree("""
                {"serverId":"bare","endpoint":"http://localhost:3/mcp","domain":["waste-collection"],"domainAliases":["쓰레기"],
                 "unsupported":[{"capability":"교통","matchKeys":["교통"],"reason":"못 한다"}]}""");
        var m = new CandidateMatcher(new CandidateRegistry(card, "classpath*:/none/*.json"));
        MatchResult r = m.match(new RequestProfile("쓰레기", null, List.of("평일 교통량"), null, null)).get(0);
        assertEquals(1, r.mismatches().size(), r.toString());
        assertTrue(r.ambiguities().isEmpty());
    }

    @Test
    void 분석단위_키가_없거나_비어_있으면_공간_규모는_애매다() throws Exception {
        var mapper = new com.fasterxml.jackson.databind.ObjectMapper();
        for (String unit : new String[]{"", ",\"analysisUnit\":{\"label\":\"동\",\"matchKeys\":[]}"}) {
            var card = mapper.readTree("""
                    {"serverId":"bare","endpoint":"http://localhost:3/mcp","domain":["waste-collection"],"domainAliases":["쓰레기"]%s}"""
                    .formatted(unit));
            var m = new CandidateMatcher(new CandidateRegistry(card, "classpath*:/none/*.json"));
            MatchResult r = m.match(new RequestProfile("쓰레기", "한 동네", null, null, null)).get(0);
            assertEquals(1, r.ambiguities().size(), r.toString());
            assertTrue(r.mismatches().isEmpty(), r.mismatches().toString());
            assertEquals(Classification.AMBIGUOUS, r.requestAdjustments().get(0).classification());
        }
    }

    @Test
    void 도메인_구절이_걸리는_도메인_집합을_낸다() throws Exception {
        var m = 쓰레기와_주차();
        assertEquals(java.util.Set.of("waste-collection"), m.domainsOf("쓰레기 수거"));
        assertEquals(java.util.Set.of("waste-collection", "public-parking"), m.domainsOf("주차장 쓰레기 수거"));
        assertTrue(m.domainsOf("교통 신호").isEmpty());
    }

    @Test
    void unsupported_에_걸리면_지원어휘가_있어도_불일치다() throws Exception {
        var card = new com.fasterxml.jackson.databind.ObjectMapper().readTree("""
                {"serverId":"x","endpoint":"http://localhost:4/mcp","domain":["waste-collection"],"domainAliases":["쓰레기"],
                 "applicability":{"objectiveMatchKeys":[{"label":"수거 시각","matchKeys":["수거 시각"]}]},
                 "unsupported":[{"capability":"시각 자동 최적화","matchKeys":["수거 시각 자동"],"reason":"못 한다"}]}""");
        var m = new CandidateMatcher(new CandidateRegistry(card, "classpath*:/none/*.json"));
        MatchResult r = m.match(new RequestProfile("쓰레기", null, null, "수거 시각 자동 선택", null)).get(0);
        assertEquals(1, r.mismatches().size(), r.toString());
        assertTrue(r.ambiguities().isEmpty());
        assertEquals(Classification.MISMATCH, r.requestAdjustments().get(0).classification());
    }

    private MatchResult 장량동_환경(String 구절) {
        return byId(matcher.match(new RequestProfile("쓰레기수거", "한 동네", List.of(구절), null, null)),
                "waste-collection-sim");
    }

    @Test
    void 평일_교통량은_교통_조건_하나로_걸린다() {
        MatchResult j = 장량동_환경("평일 교통량");
        assertTrue(String.join(" | ", j.reasons()).contains("traffic-profile"), j.reasons().toString());
        assertTrue(j.ambiguities().isEmpty(), j.ambiguities().toString());
    }

    @Test
    void 평일_교통은_두_조건에_걸려_애매다() {
        MatchResult j = 장량동_환경("평일 교통");
        assertEquals(1, j.ambiguities().size(), j.toString());
        RequestAdjustment a = j.requestAdjustments().get(0);
        assertEquals(Classification.AMBIGUOUS, a.classification());
        assertTrue(a.suggestion().contains("traffic-profile") && a.suggestion().contains("weekday-schedule"),
                a.suggestion());
        assertFalse(j.fitsAsIs());
    }
}
