package com.wastesim.broker;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.springframework.test.annotation.DirtiesContext;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * 브로커가 별개 서버로서 두 문을 갖는가 — LLM 이 부르는 {@code /mcp} 와, 시뮬레이터가
 * 등록하는 {@code /api/simulators}.
 */
@SpringBootTest(properties = "broker.registry.file=")
@AutoConfigureMockMvc
@ExtendWith(OutputCaptureExtension.class)
class BrokerServerTest {

    /** 시험 카드의 주소에는 실제 서버가 없다. 응답 확인은 BrokerVerdictTest 가 따로 본다. */
    @org.springframework.boot.test.context.TestConfiguration
    static class AllServersUp {
        @org.springframework.context.annotation.Bean
        @org.springframework.context.annotation.Primary
        java.util.function.Predicate<String> reachable() { return endpoint -> true; }
    }

    @Autowired MockMvc mvc;
    @Autowired CandidateRegistry registry;
    private final ObjectMapper mapper = new ObjectMapper();

    private JsonNode rpc(String method, String params) throws Exception {
        String body = "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"" + method + "\""
                + (params == null ? "" : ",\"params\":" + params) + "}";
        String out = mvc.perform(post("/mcp").contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
        return mapper.readTree(out);
    }

    @Test
    void 도구는_조회_둘뿐이고_등록은_도구가_아니다() throws Exception {
        List<String> names = new ArrayList<>();
        rpc("tools/list", null).path("result").path("tools").forEach(t -> names.add(t.path("name").asText()));
        assertEquals(List.of("find_simulators", "list_candidates"), names.stream().sorted().toList(),
                "등록을 도구로 내면 LLM 이 카드를 지어 등록하고 스스로 고를 수 있다");
    }

    @Test
    void 시뮬레이터가_등록하면_조회에서_연결_정보와_함께_나온다() throws Exception {
        mvc.perform(post("/api/simulators").contentType(MediaType.APPLICATION_JSON)
                        .content(TestCards.wasteCollection().toString()))
                .andExpect(status().isOk());

        JsonNode res = rpc("tools/call", "{\"name\":\"find_simulators\",\"arguments\":"
                + "{\"domain\":\"쓰레기수거\",\"spatialScale\":\"한 동네\",\"environmentConditions\":[\"평일 교통량\"]}}");
        JsonNode body = mapper.readTree(res.path("result").path("content").get(0).path("text").asText());
        JsonNode top = body.path("recommended");
        assertEquals("waste-collection-sim", top.path("serverId").asText());
        assertEquals("http://localhost:8090/mcp", top.path("endpoint").asText());
    }

    @Test
    void 조회와_매칭을_서버_로그에_한_줄씩_남긴다(CapturedOutput output) throws Exception {
        // LLM 쪽 화면에는 모델이 보낸 것과 받은 것만 보인다. 브로커가 실제로 무엇을 받아 어떻게
        // 판정했는지는 서버 로그에서만 볼 수 있다.
        mvc.perform(post("/api/simulators").contentType(MediaType.APPLICATION_JSON)
                .content(TestCards.wasteCollection().toString())).andExpect(status().isOk());
        rpc("tools/call", "{\"name\":\"find_simulators\",\"arguments\":"
                + "{\"domain\":\"쓰레기수거\",\"spatialScale\":\"장량동 전체\"}}");
        assertTrue(output.getOut().contains("[3 조회] domain=쓰레기수거 · scale=장량동 전체"), output.getOut());
        assertTrue(output.getOut().contains("[4 매칭] ADJUST_REQUEST → waste-collection-sim 쓰려면 고칠 것: [spatialScale='장량동 전체']"),
                output.getOut());
    }

    @Test
    void 조정_요청도_바퀴_줄에_매칭_id_와_후보별_불일치_애매_수를_남긴다(CapturedOutput output) throws Exception {
        mvc.perform(post("/api/simulators").contentType(MediaType.APPLICATION_JSON)
                .content(TestCards.wasteCollection().toString())).andExpect(status().isOk());
        JsonNode res = rpc("tools/call", "{\"name\":\"find_simulators\",\"arguments\":"
                + "{\"domain\":\"쓰레기수거\",\"spatialScale\":\"장량동 전체\",\"comparisonAxes\":[\"수거 시각\"]}}");
        String matchId = mapper.readTree(res.path("result").path("content").get(0).path("text").asText())
                .path("round").path("matchId").asText();
        String log = output.getOut();
        assertTrue(log.contains("comparisonAxes=[수거 시각]") && log.contains("matchId=" + matchId), log);
        assertTrue(log.contains("matchId=" + matchId + " · targetServerId=null — ADJUST_REQUEST"), log);
        assertTrue(log.contains("waste-collection-sim 불일치 1 · 애매 0"), log);
    }

    private JsonNode rpcIn(String session, String method, String params) throws Exception {
        String body = "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"" + method + "\""
                + (params == null ? "" : ",\"params\":" + params) + "}";
        String out = mvc.perform(post("/mcp").contentType(MediaType.APPLICATION_JSON)
                        .header("Mcp-Session-Id", session).content(body))
                .andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
        return mapper.readTree(out);
    }

    @Test
    void 연결을_시작하면_세션_id_를_준다() throws Exception {
        // 표준 MCP HTTP 방식 — 클라이언트는 이 id 를 이후 요청마다 붙인다. 채팅 세션 하나가 곧
        // MCP 세션 하나라, 브로커가 "같은 대화" 를 알아볼 수 있는 유일한 단서다.
        String sid = mvc.perform(post("/mcp").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"initialize\",\"params\":{}}"))
                .andExpect(status().isOk()).andReturn().getResponse().getHeader("Mcp-Session-Id");
        assertNotNull(sid);
        assertFalse(sid.isBlank());
    }

    @Test
    void 같은_대화에서_매칭_뒤_다시_조회하면_알리고_로그에_남긴다(CapturedOutput output) throws Exception {
        mvc.perform(post("/api/simulators").contentType(MediaType.APPLICATION_JSON)
                .content(TestCards.wasteCollection().toString())).andExpect(status().isOk());
        String call = "{\"name\":\"find_simulators\",\"arguments\":{\"domain\":\"쓰레기수거\","
                + "\"spatialScale\":\"한 동네\",\"environmentConditions\":[\"평일 교통량\"]}}";

        JsonNode first = rpcIn("chat-1", "tools/call", call);
        JsonNode firstBody = mapper.readTree(first.path("result").path("content").get(0).path("text").asText());
        assertTrue(firstBody.path("previousMatch").isMissingNode(), "처음 조회에는 붙지 않는다");

        JsonNode again = rpcIn("chat-1", "tools/call", call);
        JsonNode body = mapper.readTree(again.path("result").path("content").get(0).path("text").asText());
        assertEquals("MATCH", body.path("verdict").asText(),
                "막지는 않는다 — 같은 대화에서 전혀 다른 시뮬레이션을 새로 물을 수도 있다");
        assertEquals("waste-collection-sim", body.path("previousMatch").path("serverId").asText(),
                "이미 연결된 서버를 알려야 LLM 이 되풀이인지 새 요청인지 가를 수 있다");
        assertTrue(output.getOut().contains("이미 waste-collection-sim 로 연결된 대화에서 다시 조회"), output.getOut());

        JsonNode other = rpcIn("chat-2", "tools/call", call);
        JsonNode otherBody = mapper.readTree(other.path("result").path("content").get(0).path("text").asText());
        assertTrue(otherBody.path("previousMatch").isMissingNode(), "다른 대화의 매칭은 섞지 않는다");
    }

    @Test
    void 연결_정보_없는_등록은_400_이다() throws Exception {
        mvc.perform(post("/api/simulators").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"serverId\":\"no-endpoint\"}"))
                .andExpect(status().isBadRequest());
        assertTrue(registry.byServerId("no-endpoint").isEmpty());
    }

    @Test
    @DirtiesContext
    void 동등한_후보로_보낸_뒤_다시_조회하면_알린다() throws Exception {
        mvc.perform(post("/api/simulators").contentType(MediaType.APPLICATION_JSON)
                .content(TestCards.wasteCollection().toString())).andExpect(status().isOk());
        ObjectNode twin = (ObjectNode) TestCards.wasteCollection().deepCopy();
        twin.put("serverId", "waste-collection-twin");
        twin.put("endpoint", "http://localhost:9999/mcp");
        mvc.perform(post("/api/simulators").contentType(MediaType.APPLICATION_JSON)
                .content(twin.toString())).andExpect(status().isOk());
        String call = "{\"name\":\"find_simulators\",\"arguments\":{\"domain\":\"쓰레기수거\","
                + "\"spatialScale\":\"한 동네\",\"environmentConditions\":[\"평일 교통량\"]}}";

        JsonNode first = mapper.readTree(rpcIn("chat-same", "tools/call", call)
                .path("result").path("content").get(0).path("text").asText());
        assertEquals("CHOOSE", first.path("verdict").asText());
        assertEquals(0, first.path("differences").size());

        JsonNode again = mapper.readTree(rpcIn("chat-same", "tools/call", call)
                .path("result").path("content").get(0).path("text").asText());
        assertEquals("waste-collection-sim", again.path("previousMatch").path("serverId").asText(),
                "차이가 없으면 브로커가 첫 서버로 보냈다 — MATCH 와 같이 기억해야 되풀이를 알린다");
    }

    @Test
    void 시뮬레이터가_해제하면_목록에서_빠진다() throws Exception {
        ObjectNode card = (ObjectNode) TestCards.wasteCollection().deepCopy();
        card.put("serverId", "leaving-sim");
        mvc.perform(post("/api/simulators").contentType(MediaType.APPLICATION_JSON).content(card.toString()))
                .andExpect(status().isOk());

        mvc.perform(delete("/api/simulators/leaving-sim")).andExpect(status().isOk());

        assertFalse(registry.serverIds().contains("leaving-sim"));
    }

    @Test
    void 후보_파일의_서버를_해제하려_하면_400_이다() throws Exception {
        mvc.perform(delete("/api/simulators/district-waste-sim")).andExpect(status().isBadRequest());
    }
}
