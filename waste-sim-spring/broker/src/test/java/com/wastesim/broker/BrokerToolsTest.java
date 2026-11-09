package com.wastesim.broker;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.*;

/**
 * 브로커 도구가 이름·스키마를 내고 호출에 답하는가.
 *
 * <p>후보를 못 고른 것은 <b>오류가 아니다.</b> 그 서버가 없다는 사실을 답으로 내야 하고,
 * 오류로 내면 LLM 이 다시 시도하거나 사용자에게 장애라고 말한다.
 */
class BrokerToolsTest {

    private final ObjectMapper mapper = new ObjectMapper();
    private final CandidateRegistry registry = new CandidateRegistry(
            TestCards.wasteCollection(), "classpath*:/mcp/candidates/*.json");
    private final CandidateMatcher matcher = new CandidateMatcher(registry);
    private final FindSimulatorsTool find = new FindSimulatorsTool(matcher, mapper);
    private final ListCandidatesTool list = new ListCandidatesTool(registry, mapper);

    private JsonNode call(com.wastesim.mcp.McpToolProvider tool, JsonNode args) throws Exception {
        var result = tool.call(args);
        assertTrue(result.ready(), "도구가 거절했다: " + result);
        return mapper.readTree(result.result().toString());
    }

    @Test
    void 이름과_스키마가_유효하다() throws Exception {
        assertEquals("find_simulators", find.toolName());
        assertEquals("list_candidates", list.toolName());
        for (var t : List.of(find, list)) {
            JsonNode schema = mapper.readTree(t.inputSchemaJson());
            assertEquals("object", schema.path("type").asText(), t.toolName());
            assertFalse(t.description().isBlank(), t.toolName());
        }
    }

    @Test
    void 스키마가_도메인을_필수로_요구한다() throws Exception {
        JsonNode required = mapper.readTree(find.inputSchemaJson()).path("required");
        List<String> keys = new java.util.ArrayList<>();
        required.forEach(n -> keys.add(n.asText()));
        assertEquals(List.of("domain"), keys,
                "도메인을 선택으로 두면 LLM 이 도메인 없는 조회를 만들고, 그러면 거를 축이 없다");
    }

    @Test
    void 장량동_요청에서_장량동을_추천한다() throws Exception {
        var args = mapper.createObjectNode();
        args.put("domain", "쓰레기수거");
        args.put("spatialScale", "한 동네");
        args.putArray("environmentConditions").add("평일 교통량");
        args.put("objective", "민원이 가장 적은 수거 시각");

        JsonNode out = call(find, args);
        assertEquals(2, out.path("matchCount").asInt());
        // matches 는 서버 id 순이라 순서에 추천의 뜻이 없다. 고른 서버는 recommended 에 있다.
        JsonNode top = out.path("recommended");
        assertEquals("waste-collection-sim", top.path("serverId").asText());
        assertFalse(top.path("reasons").isEmpty(), "근거 없이 추천만 내면 되물을 수 없다");
    }

    @Test
    void 후보가_없으면_오류가_아니라_빈_목록과_사유를_낸다() throws Exception {
        var args = mapper.createObjectNode();
        args.put("domain", "교통 신호 최적화");

        var result = find.call(args);
        assertTrue(result.ready(), "못 고른 것은 오류가 아니다 — 오류로 내면 장애로 오해된다");
        JsonNode out = mapper.readTree(result.result().toString());
        assertEquals(0, out.path("matchCount").asInt());
        assertTrue(out.path("matches").isEmpty());
        assertFalse(out.path("note").asText().isBlank(), "왜 없는지 말하지 않으면 요청을 고칠 수 없다");
    }

    @Test
    void 도메인이_없으면_거절한다() {
        var result = find.call(mapper.createObjectNode());
        assertFalse(result.ready());
        assertTrue(result.toString().contains("도메인"));
    }

    @Test
    void 후보_목록이_가상_여부를_밝힌다() throws Exception {
        JsonNode out = call(list, mapper.createObjectNode());
        assertEquals(3, out.path("candidates").size());

        boolean 장량동확인 = false, 가상확인 = false;
        for (JsonNode c : out.path("candidates")) {
            assertFalse(c.path("serverId").asText().isBlank());
            assertFalse(c.path("scope").asText().isBlank());
            if (c.path("serverId").asText().equals("waste-collection-sim")) {
                assertFalse(c.path("fictional").asBoolean(), "실재하는 서버를 가상으로 내면 안 된다");
                장량동확인 = true;
            } else {
                assertTrue(c.path("fictional").asBoolean(),
                        "가상 후보를 실재하는 것처럼 내면 누가 그 endpoint 를 부른다");
                가상확인 = true;
            }
        }
        assertTrue(장량동확인 && 가상확인);
    }

    @Test
    void 발화를_보내면_요구의_근거를_대조하고_어긋나면_매칭_전에_돌려보낸다() throws Exception {
        String said = "한 블록에서 이틀 동안 쓰레기 수거 민원 수 보여줘";
        var bad = find.call(mapper.readTree("""
            {"domain":"쓰레기수거","userUtterances":["%s"],
             "requirements":{"simulationDuration":{"value":3,"unit":"day"},"evidence":{"simulationDuration":"3일 동안"}}}
            """.formatted(said)));
        assertFalse(bad.ready(), "발화에 없는 3일은 막아야 한다");
        assertTrue(bad.toString().contains("근거 검사"), bad.toString());

        JsonNode ok = call(find, mapper.readTree("""
            {"domain":"쓰레기수거","userUtterances":["%s"],
             "requirements":{"simulationDuration":{"value":2,"unit":"day"},"requiredOutputs":["meanComplaints"],
               "evidence":{"simulationDuration":"이틀 동안","requiredOutputs":"민원 수 보여줘"}}}
            """.formatted(said)));
        assertEquals("PARTIAL", ok.path("requirementEvidence").path("status").asText());

        JsonNode unchecked = call(find, mapper.readTree("{\"domain\":\"쓰레기수거\"}"));
        assertEquals("NOT_CHECKED", unchecked.path("requirementEvidence").path("status").asText());
    }

    @Test
    void 지표가_발화에_없거나_카드와_닿지_않을_뿐이면_거절_전에_무엇을_볼지_묻게_한다() throws Exception {
        String args = """
            {"domain":"쓰레기수거","userUtterances":["%s"],
             "requirements":{"requiredOutputs":["%s"],"evidence":{"requiredOutputs":"%s"}}}""";
        String unsaid = "쓰레기 수거 시뮬레이션 해줘";
        JsonNode out = call(find, mapper.readTree(args.formatted(unsaid, "탄소 배출량", unsaid)));
        assertEquals("ADJUST_REQUEST", out.path("verdict").asText());
        assertEquals("[\"waste-collection-sim\"]", out.path("interpretationCheck").path("unblocks").toString(), out.toString());
        assertEquals("[\"탄소 배출량\"]", out.path("interpretationCheck").path("unsaid").toString());
        assertTrue(out.path("nextStep").asText().startsWith("요구의 결과 지표 [탄소 배출량]"), out.path("nextStep").asText());

        // 측정값이지만 카드 지표와 닿지 않는 말 — 발화에 있어도 무엇을 볼지 묻는다
        String output = "쓰레기 수거 시뮬레이션으로 남은 폐기물량 보여줘";
        JsonNode unmatched = call(find, mapper.readTree(args.formatted(output, "남은 폐기물량", output)));
        assertEquals("[\"남은 폐기물량\"]", unmatched.path("interpretationCheck").path("doubtful").toString(), unmatched.toString());

        String said = "쓰레기 수거 시뮬레이션으로 수거 예산 보여줘";
        JsonNode real = call(find, mapper.readTree(args.formatted(said, "수거 예산", said)));
        assertEquals("ADJUST_REQUEST", real.path("verdict").asText());
        assertTrue(real.path("interpretationCheck").isMissingNode(), "카드가 못 한다고 적은 지표면 그대로 전한다: " + real);
    }

    @Test
    void 요청_동작을_결과_지표_칸에_넣으면_빼라고_돌려보낸다() throws Exception {
        String args = """
            {"domain":"쓰레기수거","userUtterances":["%s"],
             "requirements":{"requiredOutputs":["%s"],"evidence":{"requiredOutputs":"%s"}}}""";
        String said = "쓰레기 수거를 2주 동안 실행해줘";
        var blocked = find.call(mapper.readTree(args.formatted(said, "쓰레기 수거", said)));
        assertFalse(blocked.ready(), "요청 동작은 결과 지표가 아니다");
        assertTrue(blocked.toString().contains("requiredOutputs 에서 빼십시오"), blocked.toString());
        // 측정값으로 끝나거나 카드가 지표를 부르는 말로 끝나면 통과한다
        for (String output : List.of("평균 민원 수", "민원", "직업별 민원", "탄소 배출량을")) {
            String s = "쓰레기 수거 결과로 " + output + " 보여줘";
            assertTrue(find.call(mapper.readTree(args.formatted(s, output, s))).ready(), output);
        }
    }

    @Test
    void 결과와_조건을_사용자_말로_받아_카드의_이름으로_대응시킨다() throws Exception {
        JsonNode r = call(find, mapper.readTree("""
            {"domain":"쓰레기수거","requirements":{"requiredOutputs":["평균 민원 수","차량 가동률"],
              "constraints":[{"name":"배차 간격","value":1,"unit":"시간"}]}}
            """));
        assertEquals("MATCH", r.path("verdict").asText(), r.toPrettyString());
        var fields = new java.util.ArrayList<String>();
        r.path("recommended").path("conditionChecks").forEach(c -> fields.add(c.path("field").asText() + "=" + c.path("status").asText()));
        assertTrue(fields.contains("requiredOutputs.meanComplaints=SATISFIED"), fields.toString());
        assertTrue(fields.contains("requiredOutputs.truckUtilizationPercent=SATISFIED"), fields.toString());
        assertTrue(fields.contains("constraints.dispatchIntervalMinutes=SATISFIED"), fields.toString());

        JsonNode unknown = call(find, mapper.readTree("""
            {"domain":"쓰레기수거","requirements":{"requiredOutputs":["탄소 배출량"]}}
            """));
        assertNotEquals("MATCH", unknown.path("verdict").asText(), "대응되지 않는 표현을 버리고 MATCH 하면 안 된다");
    }

    @Test
    void 예문이_어긋난_카드는_등록되지_않는다() throws Exception {
        var card = (com.fasterxml.jackson.databind.node.ObjectNode) TestCards.wasteCollection().deepCopy();
        var examples = (com.fasterxml.jackson.databind.node.ArrayNode) card.path("capabilities").path("terms").path("examples");
        examples.addObject().put("output", "평균 민원 수").put("expect", "stdComplaints");
        card.put("serverId", "broken-terms-sim");
        var e = assertThrows(IllegalArgumentException.class, () -> registry.register(card));
        assertTrue(e.getMessage().contains("예문"), e.getMessage());
    }
}
