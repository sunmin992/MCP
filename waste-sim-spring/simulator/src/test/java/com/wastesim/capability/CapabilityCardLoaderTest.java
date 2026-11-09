package com.wastesim.capability;

import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Optional;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 능력 카드가 읽히는가, 그리고 미지원 항목을 자연어로 찾을 수 있는가.
 *
 * <p>매칭이 안 되면 브로커가 "요청 중 미지원"을 낼 수 없고, 지원하지 않는 요청이
 * 7단계까지 살아남는다.
 */
class CapabilityCardLoaderTest {

    private final CapabilityCardLoader loader = new CapabilityCardLoader();

    @Test
    void 능력카드를_읽는다() {
        CapabilityCard card = loader.card();
        assertEquals("waste-collection-sim", card.serverId());
        assertTrue(card.domain().contains("waste-collection"));
    }

    @Test
    void 카드의_주소가_서버가_실제로_듣는_포트를_가리킨다() throws Exception {
        // 모델은 카드의 endpoint 를 믿고 사용자에게 주소를 안내한다. 포트가 어긋나면
        // 확인 화면이 열리지 않고, 확인을 못 하면 아무것도 실행되지 않는다.
        var props = new java.util.Properties();
        try (var in = getClass().getResourceAsStream("/application.properties")) {
            props.load(in);
        }
        String port = props.getProperty("server.port");
        assertEquals("http://localhost:" + port + "/mcp", loader.card().endpoint());
    }

    @Test
    void 미지원_항목이_열한개다_다른_지역은_미지원이_아니다() {
        assertEquals(11, loader.card().unsupported().size());
        assertTrue(loader.card().unsupported().stream().noneMatch(u -> u.toString().contains("region:other")));
    }

    @Test
    void 비용이라는_말로_미지원을_찾는다() {
        Optional<UnsupportedItem> hit = loader.matchOne("가장 적은 비용으로 돌려줘");
        assertTrue(hit.isPresent(), "'비용'이 매칭 키에 있는데 못 찾았다");
        assertEquals("UNSUPPORTED_METRIC", hit.get().code());
        assertEquals("NOT_IN_MODEL", hit.get().reasonType());
        assertFalse(hit.get().alternatives().isEmpty(), "대안 없이 거절만 하면 안 된다");
    }

    @Test
    void 실제도로라는_말로_미지원을_찾는다() {
        Optional<UnsupportedItem> hit = loader.matchOne("실제 도로 기준으로 계산해줘");
        assertTrue(hit.isPresent());
        assertEquals("DATA_UNAVAILABLE", hit.get().code());
        assertEquals("NO_DATA", hit.get().reasonType());
    }

    @Test
    void 지원되는_요청은_매칭되지_않는다() {
        assertTrue(loader.matchOne("민원이 가장 적은 수거 시각").isEmpty());
    }

    @Test
    void 여러_구절을_한꺼번에_대조한다() {
        List<UnsupportedItem> hits = loader.matchAll(
                List.of("가장 적은 비용", "실제 도로", "민원 수"));
        assertEquals(2, hits.size(), "비용과 실제 도로 둘만 걸려야 한다");
    }

    @Test
    void 모든_미지원_항목에_문안과_근거가_있다() {
        for (UnsupportedItem u : loader.card().unsupported()) {
            assertNotNull(u.code(), u.capability() + ": 코드 없음");
            assertFalse(u.matchKeys().isEmpty(), u.capability() + ": 매칭 키 없음 — 브로커가 찾을 수 없다");
            assertNotNull(u.message(), u.capability() + ": 거절 문안 없음");
            assertNotNull(u.reason(), u.capability() + ": 근거 없음");
        }
    }

    @Test
    void 능력카드_리소스가_없으면_빈_카드로_넘어가지_않고_예외를_던진다() {
        IllegalStateException ex = assertThrows(IllegalStateException.class,
                () -> new CapabilityCardLoader("/mcp/존재하지-않는-능력카드.json"));
        assertNotNull(ex.getMessage(), "예외 메시지가 없다 — 운영에서 원인을 알 수 없다");
        assertTrue(ex.getMessage().contains("/mcp/존재하지-않는-능력카드.json"),
                "예외 메시지가 어떤 리소스가 없는지 말하지 않는다: " + ex.getMessage());
    }

    @Test
    void 리소스와_문서의_능력카드가_같다() throws Exception {
        var mapper = new com.fasterxml.jackson.databind.ObjectMapper();
        var fromResource = mapper.readTree(
                CapabilityCardLoaderTest.class.getResourceAsStream("/mcp/waste-collection-capability-card.json"));
        var fromDocs = mapper.readTree(
                new java.io.File("../docs/superpowers/specs/waste-collection-capability-card.json"));
        assertEquals(fromDocs, fromResource,
                "문서의 정본과 서빙 리소스가 갈라졌다. 문서를 고쳤으면 리소스에도 복사하라");
    }

    @Test
    void 카드의_거주민_유형이_템플릿의_직업_선택지와_같다() throws Exception {
        var mapper = new com.fasterxml.jackson.databind.ObjectMapper();
        var templates = mapper.readTree(
                CapabilityCardLoaderTest.class.getResourceAsStream("/ses/waste-collection-templates.json"));
        java.util.Set<String> allowed = new java.util.TreeSet<>();
        for (var t : templates.path("templates")) {
            if (t.path("answerKey").asText().equals("occupationMix")) {
                t.path("allowed").forEach(a -> allowed.add(a.asText()));
            }
        }
        java.util.Set<String> declared = new java.util.TreeSet<>();
        loader.rawJson().path("populationTypes").forEach(p -> declared.add(p.path("key").asText()));

        assertFalse(allowed.isEmpty(), "템플릿에서 occupationMix 선택지를 찾지 못했다");
        assertEquals(allowed, declared,
                "카드가 선언한 거주민과 시뮬레이터가 받는 직업이 다르다 — 브로커가 못 하는 직업으로 "
                        + "이 서버를 고르거나, 할 수 있는 직업으로 이 서버를 떨어뜨린다");
    }
}
