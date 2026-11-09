package com.wastesim.tool;

import com.fasterxml.jackson.databind.JsonNode;
import com.wastesim.model.SimulationConfig;

import java.util.ArrayList;
import java.util.List;

/**
 * MCP 도구 인자(JSON) → SimulationConfig 매핑.
 * collectionTime("HH:MM")을 collectionTimeMinutes로 변환하는 등, 도구 스키마와
 * 내부 DTO의 필드명 차이를 흡수한다.
 */
public final class ConfigArgs {

    private ConfigArgs() {}

    public static SimulationConfig fromJson(JsonNode p) {
        SimulationConfig c = new SimulationConfig();
        if (p == null || p.isNull() || !p.isObject()) return c;

        // 시나리오 규모를 **먼저** 얹는다 — 아래의 개별 값들이 이것을 덮을 수 있어야 한다.
        // 규모는 출발점이고 최종 결정이 아니다. 순서를 뒤집으면 "26동 규모에 동당 60명"처럼
        // 규모를 고른 뒤 한 축만 조정하는 요청이 조용히 무시된다.
        if (p.hasNonNull("scenarioScale")) {
            String scale = p.get("scenarioScale").asText();
            c.setScenarioScale(scale);
            try {
                com.wastesim.model.ScenarioScale.fromName(scale).applyTo(c);
            } catch (IllegalArgumentException ignored) {
                // 알 수 없는 이름은 검증기(V-S1)가 사용자에게 보고한다. 여기서 던지면
                // 도구 호출이 스택트레이스로 끝나고 어느 필드가 문제인지 알 수 없다.
            }
        }

        if (p.hasNonNull("collectionTime")) c.setCollectionTimeLabel(p.get("collectionTime").asText());
        if (p.has("days"))                 c.setDays(p.get("days").asInt(30));
        if (p.has("seeds"))                c.setSeeds(p.get("seeds").asInt(30));
        if (p.has("leaveSigma"))           c.setLeaveSigma(p.get("leaveSigma").asDouble(30.0));
        if (p.has("wasteSigma"))           c.setWasteSigma(p.get("wasteSigma").asDouble(0.3));
        if (p.has("wasteMeanKg"))          c.setWasteMeanKg(p.get("wasteMeanKg").asDouble(0.9));
        if (p.has("capacity"))             c.setCapacity(p.get("capacity").asDouble(30.0));
        if (p.has("threshold"))            c.setThreshold(p.get("threshold").asDouble(0.8));
        if (p.has("numBuildings"))         c.setNumBuildings(p.get("numBuildings").asInt(4));
        if (p.has("residentsPerBuilding")) c.setResidentsPerBuilding(p.get("residentsPerBuilding").asInt(25));
        // 수거 주기 — 엔진이 이 값으로 차량 운행일을 정한다(SimulationEngine#isTruckDay).
        // 여기서 읽지 않으면 MCP로는 주기를 바꿀 방법이 없어, 격일 수거를 요청해도 매일
        // 수거한 결과가 돌아온다.
        if (p.has("collectionIntervalDays")) c.setCollectionIntervalDays(p.get("collectionIntervalDays").asInt(1));
        if (p.has("collectionDaysOfWeek") && p.get("collectionDaysOfWeek").isArray()) {
            List<Integer> days = new ArrayList<>();
            for (JsonNode n : p.get("collectionDaysOfWeek")) days.add(n.asInt());
            c.setCollectionDaysOfWeek(days);
        }
        if (p.hasNonNull("dischargeTimeMode"))
            c.setDischargeTimeMode(p.get("dischargeTimeMode").asText());
        if (p.has("dischargeWindowStartMinutes"))
            c.setDischargeWindowStartMinutes(p.get("dischargeWindowStartMinutes").asInt());
        if (p.has("dischargeWindowEndMinutes"))
            c.setDischargeWindowEndMinutes(p.get("dischargeWindowEndMinutes").asInt());

        if (p.has("occupationMix") && p.get("occupationMix").isArray()) {
            List<String> mix = new ArrayList<>();
            for (JsonNode n : p.get("occupationMix")) mix.add(n.asText());
            if (!mix.isEmpty()) c.setOccupationMix(mix);
        }

        // 실행 지역. 말하지 않으면 가상 동네(가정 기반)이고, 장량동 교통 · 이동 방식은 장량동을 명시할 때만 통과한다.
        if (p.hasNonNull("regionId"))      c.setRegionId(p.get("regionId").asText());

        // ── 교통 레이어 (TRAFFIC_EXTENSION_DESIGN.md §3, §6.1) ──────────────
        if (p.has("trafficEnabled"))       c.setTrafficEnabled(p.get("trafficEnabled").asBoolean(false));
        if (p.hasNonNull("trafficProfileId")) c.setTrafficProfileId(p.get("trafficProfileId").asText());
        if (p.hasNonNull("truckType"))     c.setTruckType(p.get("truckType").asText());
        if (p.hasNonNull("routeAvailableCapacityKg"))
            c.setRouteAvailableCapacityKg(p.get("routeAvailableCapacityKg").asDouble());
        if (p.has("initialTruckLoadKg"))
            c.setInitialTruckLoadKg(p.get("initialTruckLoadKg").asDouble(0.0));
        if (p.has("truckCount"))           c.setTruckCount(p.get("truckCount").asInt(1));
        if (p.has("dispatchIntervalMinutes")) c.setDispatchIntervalMinutes(p.get("dispatchIntervalMinutes").asInt(0));
        if (p.has("routeTravelMinutes"))   c.setRouteTravelMinutes(p.get("routeTravelMinutes").asInt(0));
        if (p.hasNonNull("travelTimeMode")) c.setTravelTimeMode(p.get("travelTimeMode").asText());
        if (p.hasNonNull("zoneAssignmentRule"))
            c.setZoneAssignmentRule(p.get("zoneAssignmentRule").asText());
        if (p.has("serviceMinutesPerSite"))
            c.setServiceMinutesPerSite(p.get("serviceMinutesPerSite").asInt());
        if (p.has("intraZoneTravelMinutes"))
            c.setIntraZoneTravelMinutes(p.get("intraZoneTravelMinutes").asInt());
        if (p.has("trafficComplaintWeight"))  c.setTrafficComplaintWeight(p.get("trafficComplaintWeight").asDouble(1.0));
        if (p.has("routeSequence") && p.get("routeSequence").isArray()) {
            List<String> seq = new ArrayList<>();
            for (JsonNode n : p.get("routeSequence")) seq.add(n.asText());
            if (!seq.isEmpty()) c.setRouteSequence(seq);
        }
        return c;
    }
}
