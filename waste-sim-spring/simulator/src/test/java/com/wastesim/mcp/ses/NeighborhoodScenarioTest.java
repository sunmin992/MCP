package com.wastesim.mcp.ses;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.wastesim.contract.*;
import com.wastesim.pes.*;
import com.wastesim.template.*;
import com.wastesim.service.*;
import com.wastesim.site.CollectionSiteRegistry;
import com.wastesim.tool.SimulationConfigValidator;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;
import java.util.List;

class NeighborhoodScenarioTest {
    private final ObjectMapper json = new ObjectMapper();
    private final TemplateCatalog catalog = new TemplateCatalog();
    private final SubtaskPlanner planner = new SubtaskPlanner(catalog, new AnswerNormalizer());
    private final ScenarioStore store = new ScenarioStore();
    private final ScenarioBuilder builder = new ScenarioBuilder(new PesFlattener(catalog),new PesBackVerifier(catalog),
            new SimulationConfigValidator(new TrafficDataService(), CollectionSiteRegistry.empty()), planner);
    private final CreateNeighborhoodScenarioTool tool = new CreateNeighborhoodScenarioTool(
            new BuildScenarioTool(builder,store,catalog,json), catalog,planner,store,json,new GetScenarioStatusTool(store,json,8090));
    private ObjectNode args(String region) {
        var a = json.createObjectNode().put("request", region + " 시뮬레이터 실행해줘").put("regionName",region);
        a.putObject("values").put("days",2).put("seeds",1);
        return a;
    }
    private JsonNode call(ObjectNode args) throws Exception {
        var result = tool.call(args); assertTrue(result.ready(),result.toString());
        return json.readTree(result.result().toString());
    }
    /** 사용자가 정할 결정의 기본값 목록을 받으면, 사용자가 "그대로 해줘" 라고 답한 것으로 두고 다시 부른다. */
    static JsonNode consentingToDefaults(ObjectNode args, java.util.function.Function<ObjectNode, JsonNode> call) {
        var out = call.apply(args);
        if (!out.path("state").asText().equals("NEEDS_CHOICE")) return out;
        if (args.has("userUtterances")) ((com.fasterxml.jackson.databind.node.ArrayNode) args.get("userUtterances")).add("그대로 해줘");
        var evidence = args.has("evidence") ? (ObjectNode) args.get("evidence") : args.putObject("evidence");
        out.path("choices").forEach(c -> evidence.put(c.path("answerKey").asText(), "그대로 해줘"));
        return call.apply(args);
    }
    private JsonNode create(ObjectNode args) {
        return consentingToDefaults(args, a -> { try { return call(a); } catch (Exception e) { throw new RuntimeException(e); } });
    }
    @Test void arbitraryNamesProduceExplicitAssumedBlocksWithoutCodeOrCatalogChanges() throws Exception {
        for (String name : List.of("덕명동","사용자가 지정한 처음 보는 동네","Somewhere-123")) {
            var out = create(args(name)); assertTrue(out.path("valid").asBoolean(),out.toPrettyString());
            assertEquals(name,out.path("region").path("id").asText());
            assertTrue(out.path("region").path("synthetic").asBoolean());
            assertEquals("ASSUMED_BLOCK",out.path("scenarioMode").asText());
            assertEquals("UNCONFIRMED",out.path("state").asText());
            assertFalse(out.has("confirmToken"));
            assertTrue(out.path("confirmUrl").asText().contains("confirm.html?id="));
            var entry = store.entry(out.path("scenarioId").asText()).orElseThrow();
            assertEquals(4,entry.scenario().runs().get(0).getNumBuildings());
            assertEquals("MODEL_DEFAULT",entry.pes().origins().get("numBuildings"));
            assertFalse(entry.scenario().runs().get(0).isTrafficEnabled());
        }
    }
    @Test void noRegionOrInputsUsesCompleteProviderDefaultsButStillRequiresApproval() throws Exception {
        var out = create(json.createObjectNode().put("request","아무 동네 시뮬레이터 실행해줘"));
        assertTrue(out.path("valid").asBoolean(),out.toPrettyString());
        assertEquals("가상 동네",out.path("region").path("id").asText());
        assertEquals(1,out.path("runCount").asInt());
        var entry=store.entry(out.path("scenarioId").asText()).orElseThrow();
        assertEquals(30,entry.scenario().runs().get(0).getDays());
        assertEquals("RUN",out.path("purposeCheck").path("specification").path("mode").asText());
        assertTrue(entry.pes().reviewRequiredValues().containsKey("routeAvailableCapacityKg"));
    }
    @Test void knownRegionDefaultsTakePrecedenceOverGenericTemplateDefaults() throws Exception {
        var out=create(args("synthetic-block")); assertTrue(out.path("valid").asBoolean(),out.toPrettyString());
        var cfg=store.entry(out.path("scenarioId").asText()).orElseThrow().scenario().runs().get(0);
        assertEquals(6,cfg.getNumBuildings()); assertEquals(12,cfg.getResidentsPerBuilding());
    }
    @Test void brokerConditionalRegionBecomesVerifiedOnlyAfterActualComposition() throws Exception {
        var a=args("덕명동");
        var req=json.createObjectNode().put("regionId","덕명동");
        req.putObject("simulationDuration").put("value",2).put("unit","day");
        var card=new com.wastesim.capability.CapabilityCardLoader().rawJson();
        assertEquals("CONDITIONAL",RequirementContract.evaluate(req,card).get(0).status());
        a.set("selection",SelectionContract.handoff("match-deokmyeong",card,req));
        var out=create(a); assertTrue(out.path("valid").asBoolean(),out.toPrettyString());
        assertTrue(out.path("requirementReady").asBoolean());
        assertEquals("CONFIGURATION_VERIFIED",out.path("requirementChecks").get(0).path("code").asText());
        assertEquals("match-deokmyeong",out.path("validation").path("matchId").asText());
    }
    @Test void requestedValuesAreKeptAndInvalidValuesAreNeverSilentlyReplaced() throws Exception {
        var a=args("덕명동"); ((ObjectNode)a.get("values")).put("numBuildings",8).put("truckCount",2);
        var out=create(a); assertTrue(out.path("valid").asBoolean(),out.toPrettyString());
        var cfg=store.entry(out.path("scenarioId").asText()).orElseThrow().scenario().runs().get(0);
        assertEquals(8,cfg.getNumBuildings()); assertEquals(2,cfg.getNumTrucks());
        ((ObjectNode)a.get("values")).put("numBuildings",100);
        var blocked=create(a); assertFalse(blocked.path("valid").asBoolean());
        assertEquals("NEEDS_INPUT",blocked.path("state").asText());
        assertFalse(blocked.path("missingInputs").isEmpty());
    }
    @Test void anotherRegionsTrafficAndDischargePoliciesCannotLeakIntoAssumedRegions() throws Exception {
        for (var setting : List.of(new String[]{"trafficMode","APPLY"},new String[]{"travelTimeMode","ZONE_PROXY_HYBRID"},
                new String[]{"dischargeTimeMode","POHANG_ACTUAL"})) {
            var a=args("덕명동"); ((ObjectNode)a.get("values")).put(setting[0],setting[1]);
            var out=create(a); assertFalse(out.path("valid").asBoolean(),out.toPrettyString());
        }
    }
    @Test void realExecutionRetainsAssumedRegionNoticeAndRejectsUnapprovedRun() throws Exception {
        var out=create(args("덕명동")); String id=out.path("scenarioId").asText();
        var runner=new RunScenarioByTokenTool(builder,store,
                new SimulationService(new com.wastesim.simulation.SimulationEngine(new TrafficDataService())),json);
        var runArgs=json.createObjectNode().put("scenarioId",id);
        assertFalse(runner.call(runArgs).ready());
        // Approval simulation confined to this in-memory test store.
        var confirmed=new ConfirmScenarioTool(builder,store,json).call(runArgs); assertTrue(confirmed.ready());
        runArgs.put("confirmToken",json.readTree(confirmed.result().toString()).path("confirmToken").asText());
        var result=runner.call(runArgs); assertTrue(result.ready(),result.toString());
        var executed=json.readTree(result.result().toString());
        assertEquals("EXECUTED",executed.path("state").asText());
        assertEquals("덕명동",executed.path("region").path("id").asText());
        assertEquals("ASSUMED_BLOCK",executed.path("scenarioMode").asText());
        assertFalse(executed.path("dataNotice").asText().isBlank());
        assertFalse(executed.path("runs").get(0).path("meanComplaints").isMissingNode());
    }
    @Test void changingRegionInvalidatesEarlierApprovalEvenWhenTheNewRequestFails() throws Exception {
        var a=args("덕명동"); a.put("requestId","region-revision");
        var out=create(a); String id=out.path("scenarioId").asText();
        var runArgs=json.createObjectNode().put("scenarioId",id);
        assertTrue(new ConfirmScenarioTool(builder,store,json).call(runArgs).ready());
        a.put("regionName",""); assertFalse(tool.call(a).ready());
        assertFalse(store.validationCurrent(id));
    }

    @Test void spokenRequirementsAreMappedToThisSimulatorsFields() throws Exception {
        var a=args("덕명동");
        a.set("requirements", json.readTree("""
            {"requiredOutputs":["평균 민원 수"],"constraints":[{"name":"배차 간격","value":1,"unit":"시간"}]}"""));
        ((ObjectNode)a.get("values")).put("truckCount",2);
        var out=create(a); assertTrue(out.path("valid").asBoolean(),out.toPrettyString());
        var cfg=store.entry(out.path("scenarioId").asText()).orElseThrow().scenario().runs().get(0);
        assertEquals(60,cfg.getDispatchIntervalMinutes());
        assertTrue(out.path("purposeCheck").path("specification").path("observations").toString().contains("meanComplaints"));
    }

    @Test void valuesAreGroupedByWhoCanDecideThem() throws Exception {
        var a=args("덕명동"); ((ObjectNode)a.get("values")).put("truckCount",1);
        a.putObject("origins").put("truckCount","USER").put("seeds","USER").put("days","USER");
        var roles=create(a).path("decisionRoles");
        assertTrue(roles.path("intentGiven").has("truckCount"), roles.toPrettyString());
        // 사용자가 정해야 하는데 말하지 않은 것 — 수거 시각 · 민원 기준
        assertTrue(roles.path("intentDefaults").has("collectionTimeMinutes"), roles.toPrettyString());
        assertTrue(roles.path("intentDefaults").has("complaintThreshold"));
        // 가상 블록이라 건물 수 · 세대 수는 자료가 아니라 기본값이다
        assertTrue(roles.path("dataGaps").has("numBuildings"));
        assertTrue(roles.path("dataGaps").has("routeAvailableCapacityKg"));
        assertTrue(roles.path("assumptions").has("travelTimeMode"));
        for (String g : List.of("intentGiven","intentDefaults","dataFromRegion","dataGaps","assumptions"))
            roles.path(g).fieldNames().forEachRemaining(k -> assertFalse(k.isBlank()));
    }

    @Test void userDecisionsAreAskedWithTheirDefaultsInsteadOfFilledSilently() throws Exception {
        var a=args("덕명동"); ((ObjectNode)a.get("values")).put("truckCount",2);
        a.putArray("userUtterances").add("덕명동에서 차량 2대로 이틀 동안 1회만 돌려줘");
        a.putObject("evidence").put("days","이틀 동안").put("seeds","1회만").put("truckCount","차량 2대");
        var asked=call(a);
        assertEquals("NEEDS_CHOICE",asked.path("state").asText(),asked.toPrettyString());
        assertFalse(asked.has("scenarioId"),"묻기 전에는 시나리오를 만들지 않는다");
        var keys=new java.util.HashSet<String>();
        asked.path("choices").forEach(c -> { keys.add(c.path("answerKey").asText()); assertTrue(c.has("defaultValue"),c.toString()); });
        // 사용자가 정할 결정(INTENT)만 묻는다. 말한 값 · 지역 자료 · 모델 가정은 묻지 않는다.
        assertTrue(keys.containsAll(List.of("truckType","collectionTimeMinutes","trafficMode","complaintThreshold")),keys.toString());
        assertFalse(keys.contains("truckCount")); assertFalse(keys.contains("days"));
        assertFalse(keys.contains("numBuildings")); assertFalse(keys.contains("travelTimeMode"));

        // 사용자가 하지 않은 말로 동의를 대면 다시 묻는다
        keys.forEach(k -> ((ObjectNode)a.get("evidence")).put(k,"그대로 해줘"));
        assertEquals("NEEDS_CHOICE",call(a).path("state").asText());
        ((com.fasterxml.jackson.databind.node.ArrayNode)a.get("userUtterances")).add("기본값 그대로 해줘");
        var out=call(a); assertTrue(out.path("valid").asBoolean(),out.toPrettyString());
        assertTrue(out.path("decisionRoles").path("intentDefaults").has("collectionTimeMinutes"),"동의한 기본값은 확인 화면에 기본값으로 남는다");
    }

    @Test void confirmScreenShowsSpokenInterpretationAndRequiresAcknowledgement() throws Exception {
        var a=args("덕명동");
        a.putArray("userUtterances").add("덕명동 이틀 동안 1회만 돌려줘. 나머지는 기본값으로 해줘");
        a.putObject("evidence").put("days","이틀 동안").put("seeds","1회만").put("collectionTimeMinutes","나머지는 기본값으로");
        // 요구의 근거 구절은 시뮬레이터가 막지 않으므로, 발화에 없는 구절이면 확인 화면에 그대로 드러나야 한다
        a.set("requirements", json.readTree("{\"regionId\":\"덕명동\",\"evidence\":{\"regionId\":\"합정동에서\"}}"));
        var out=create(a); String id=out.path("scenarioId").asText();
        var spoken=store.validation(id).path("spoken");
        assertTrue(spoken.path("requiresAcknowledgement").asBoolean(), spoken.toPrettyString());
        assertTrue(spoken.path("utterancesProvided").asBoolean());
        var found=new java.util.HashMap<String,JsonNode>();
        spoken.path("interpretation").forEach(i -> found.put(i.path("key").asText(), i));
        assertTrue(found.get("days").path("quoteFound").asBoolean(), spoken.toPrettyString());
        assertTrue(found.get("seeds").path("quoteFound").asBoolean());
        assertFalse(found.get("regionId").path("quoteFound").asBoolean(true), "발화에 없는 근거 구절은 표시되어야 한다");

        var controller=new com.wastesim.controller.ScenarioConfirmController(store,new ConfirmScenarioTool(builder,store,json),json,"",catalog,
                new com.wastesim.plan.PlanRounds(catalog,new com.wastesim.capability.CapabilityCardLoader(),json));
        assertEquals(400,controller.confirm(id,false).getStatusCode().value(),"발화·해석 확인 없이 승인하면 안 된다");
        assertEquals("UNCONFIRMED",store.entry(id).orElseThrow().state());
        assertEquals(200,controller.confirm(id,true).getStatusCode().value());
    }
}
