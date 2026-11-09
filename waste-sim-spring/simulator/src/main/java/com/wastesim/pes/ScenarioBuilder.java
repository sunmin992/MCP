package com.wastesim.pes;

import com.wastesim.model.SimulationConfig;
import com.wastesim.template.SubtaskInstance;
import com.wastesim.template.SubtaskPlanner;
import com.wastesim.template.SubtaskStatus;
import com.wastesim.tool.SimulationConfigValidator;
import com.wastesim.tool.ValidationError;
import com.wastesim.tool.ValidationResult;
import org.springframework.stereotype.Component;

import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

/**
 * PES + 실험 프레임 → 검증된 실행 설정 N벌 + 확인 토큰.
 *
 * <p>범위 검증은 {@link SimulationConfigValidator}에 위임한다. 새 검증기가 범위를 다시
 * 정의하면 두 곳이 갈라지고, 갈라진 뒤에는 어느 쪽이 정본인지 알 수 없다.
 *
 * <p><b>서브태스크 완결은 서버가 다시 센다.</b> 실행 설정마다(실험 변수 값을 넣은 PES 로) 생성 조건을
 * 평가해, 물어야 할 결정이 비어 있거나 판정이 보류된 채면 막는다. LLM 이 {@code plan_subtasks} 의
 * {@code complete} 를 건너뛰고 불러도 빠진 값이 실행 설정의 초기값으로 조용히 돌지 않게 하기 위해서다.
 * 실행 설정마다 따로 세는 이유는, 실험 변수에 따라 생기는 결정이 다르기 때문이다(차량 1대와 3대).
 */
@Component
public class ScenarioBuilder {

    private final PesFlattener flattener;
    private final PesBackVerifier backVerifier;
    private final SimulationConfigValidator validator;
    private final SubtaskPlanner planner;

    public ScenarioBuilder(PesFlattener flattener,
                           PesBackVerifier backVerifier,
                           SimulationConfigValidator validator,
                           SubtaskPlanner planner) {
        this.flattener = flattener;
        this.backVerifier = backVerifier;
        this.validator = validator;
        this.planner = planner;
        java.util.Set<String> declaredKeys = new java.util.HashSet<>();
        planner.plan(Map.of()).instances().forEach(i -> declaredKeys.add(i.answerKey()));
        manifest().verifyCoverage(declaredKeys);
    }

    private final String loadedResources = manifest().resourceFingerprint(ScenarioBuilder.class);

    public com.wastesim.readiness.TaskManifest manifest() {
        return com.wastesim.readiness.TaskManifest.load(ScenarioBuilder.class, java.util.Set.of("INPUTS", "CONFIG", "ROUNDTRIP", "SCENARIO", "REGION"));
    }

    public com.wastesim.readiness.TaskCompletion.Report readiness(Pes pes, ExperimentFrame frame, Scenario scenario) {
        var manifest = manifest();
        java.util.Set<String> keys = new java.util.HashSet<>();
        planner.plan(Map.of()).instances().forEach(i -> keys.add(i.answerKey()));
        manifest.verifyCoverage(keys);
        List<com.wastesim.readiness.TaskCompletion.Task> tasks = new ArrayList<>();
        Map<String, String> statuses = new LinkedHashMap<>();
        int runIndex = 0;
        for (Object value : frame.values()) {
            Map<String, Object> values = new LinkedHashMap<>(pes.values());
            values.put(frame.variableAnswerKey(), value);
            String prefix = "run-" + runIndex + "/";
            for (SubtaskInstance i : planner.plan(values).instances()) {
                String status = i.status().name();
                statuses.put(prefix + i.answerKey(), status);
            }
            Map<String, List<String>> errors = new LinkedHashMap<>();
            errors.put("INPUTS", List.of());
            errors.put("REGION", runIndex < scenario.runs().size()
                    ? new com.wastesim.region.RegionCatalog().check(scenario.runs().get(runIndex)) : List.of("실행 설정 누락"));
            List<String> configErrors = new ArrayList<>(scenario.blocks());
            if (scenario.runs().size() != frame.values().size()) configErrors.add("실험 조건과 실행 설정 수가 다릅니다");
            if (runIndex < scenario.runs().size()) {
                var actualValidation = validator.validate(scenario.runs().get(runIndex));
                actualValidation.errors().forEach(e -> configErrors.add(e.message()));
            }
            errors.put("CONFIG", configErrors);
            errors.put("ROUNDTRIP", scenario.backVerificationBlocks());
            errors.put("SCENARIO", scenario.valid() ? List.of() : List.of("시나리오 통합 검증 실패"));
            tasks.addAll(manifest.instantiate(prefix, errors));
            runIndex++;
        }
        return com.wastesim.readiness.TaskCompletion.evaluate(tasks, statuses);
    }

    /** Only indicators actually emitted under every run's settings can satisfy a purpose. */
    public java.util.Set<String> availableObservations(Scenario scenario) {
        var metrics = new java.util.LinkedHashSet<>(manifest().observations());
        if (scenario.runs().stream().anyMatch(c -> c.resolveTravelTimeMode() == com.wastesim.model.TravelTimeMode.LEGACY_CONSTANT
                && c.getRouteTravelMinutes() == 0)) metrics.remove("avgRouteDurationMinutes");
        if (scenario.runs().stream().anyMatch(c -> c.getWasteTypes() != null && !c.getWasteTypes().isEmpty())) {
            metrics.remove("peakFillRatio"); metrics.remove("siteCapacityKg"); metrics.remove("complaintThresholdRatio");
        }
        return metrics;
    }

    /** Freeze the proof to provider resources, requested purpose and the actual mutable run settings. */
    public String validationFingerprint(Pes pes, ExperimentFrame frame, Scenario scenario,
                                        com.fasterxml.jackson.databind.JsonNode purpose) {
        String liveResources = manifest().resourceFingerprint(ScenarioBuilder.class);
        if (!loadedResources.equals(liveResources))
            throw new IllegalStateException("제공자 데이터·명세가 바뀌었습니다. 서버를 재시작하고 시나리오를 다시 생성하십시오");
        var json = new com.fasterxml.jackson.databind.ObjectMapper();
        var proof = json.createObjectNode();
        proof.put("resources", liveResources);
        proof.set("inputs", json.valueToTree(pes));
        proof.set("frame", json.valueToTree(frame));
        proof.set("runs", json.valueToTree(scenario.runs()));
        proof.set("purpose", purpose);
        return com.wastesim.readiness.ValidationReceipt.fingerprint(proof);
    }

    public List<Object> comparisonValues(ExperimentFrame frame, Scenario scenario) {
        String field = planner.template(frame.variableAnswerKey()).orElseThrow().configField();
        String suffix = Character.toUpperCase(field.charAt(0)) + field.substring(1);
        List<Object> values = new ArrayList<>();
        for (var run : scenario.runs()) {
            try {
                java.lang.reflect.Method getter;
                try { getter = run.getClass().getMethod("get" + suffix); }
                catch (NoSuchMethodException e) { getter = run.getClass().getMethod("is" + suffix); }
                values.add(getter.invoke(run));
            } catch (ReflectiveOperationException e) { throw new IllegalArgumentException("비교 변수의 실행 설정을 읽을 수 없습니다: " + field, e); }
        }
        return values;
    }

    public com.wastesim.template.SubtaskPlan selection(Map<String, Object> values) { return planner.plan(values); }

    public Scenario build(Pes pes, ExperimentFrame frame) {
        return build(pes, frame, new com.wastesim.region.RegionCatalog().region(com.wastesim.region.RegionCatalog.ASSUMED_NEIGHBORHOOD));
    }

    public Scenario build(Pes pes, ExperimentFrame frame, com.fasterxml.jackson.databind.JsonNode region) {
        List<SimulationConfig> runs = new ArrayList<>();
        List<String> blocks = new ArrayList<>();
        List<String> backBlocks = new ArrayList<>();
        List<String> branchBlocks = new ArrayList<>();
        Map<String, List<String>> droppedDefaults = new LinkedHashMap<>();

        // 비교 값 가운데 하나에서라도 생기는 결정. values 는 모든 실행에 공통이라, 그 결정의 값은
        // 다른 실행에서 가지친 쪽이 되어도 사용자 실수가 아니다 — 1대 대 3대 비교의 배차 간격처럼.
        Set<String> generatedSomewhere = new HashSet<>();
        for (Object value : frame.values()) {
            Map<String, Object> values = new LinkedHashMap<>(pes.values());
            values.put(frame.variableAnswerKey(), value);
            for (SubtaskInstance i : planner.plan(values).instances()) {
                if (i.status() != SubtaskStatus.NOT_GENERATED) generatedSomewhere.add(i.answerKey());
            }
        }

        for (Object value : frame.values()) {
            Map<String, Object> values = new LinkedHashMap<>(pes.values());
            values.put(frame.variableAnswerKey(), value);
            // 실험 변수의 출처는 실험 프레임이다 — 따로 적혀 오지 않았으면 사용자가 정한 비교로
            // 본다. LLM 이 제안한 값(MODEL_DEFAULT)이면 그 출처를 지킨다. 삽입 순서를 유지해야
            // 같은 입력이 같은 시나리오 식별자를 낸다 — HashMap 을 쓰면 순서가 흔들린다.
            Map<String, String> origins = new LinkedHashMap<>(pes.origins());
            origins.putIfAbsent(frame.variableAnswerKey(), "USER");
            Pes runPes = new Pes(pes.sesId(), pes.sesVersion(), values, origins);

            // 물어야 할 결정을 먼저, 보류된 결정을 뒤에 적는다. 보류는 다른 값이 정해져야 필요한지 알 수
            // 있다는 뜻이라, 섞어 적으면 LLM 이 필요 없을 수도 있는 질문을 먼저 한다.
            String run = frame.variableAnswerKey() + "=" + value + ": ";
            List<SubtaskInstance> instances = planner.plan(values).instances();
            for (SubtaskInstance i : instances) {
                if (i.status() == SubtaskStatus.UNFILLED) {
                    // 기본값이 없는 결정에 "기본값을 받아들였으면" 이라고 쓰면, LLM 이 질문 문구의 예시 값을
                    // 기본값처럼 넣는다(2026-10-19 재실행 R10). 없으면 없다고, 있으면 그 값을 적는다.
                    Object dflt = planner.defaultFor(i.answerKey(), values);
                    String how = dflt == null
                            ? " (기본값이 없습니다 — 사용자에게 물어 값을 받으십시오. 질문의 예시 값을 대신 넣지 마십시오)"
                            : " (사용자가 기본값 " + dflt + " 을(를) 받아들였으면 그 값을 MODEL_DEFAULT 출처로 넣으십시오)";
                    String why = i.reason() == null ? "" : " — " + i.reason().message();
                    blocks.add(run + "물어야 할 결정 " + i.answerKey() + " — " + i.question() + why + how);
                }
            }
            for (SubtaskInstance i : instances) {
                if (i.status() == SubtaskStatus.DEFERRED) {
                    blocks.add(run + "보류된 결정 " + i.answerKey() + " — "
                            + String.join(", ", planner.waitingOn(i.answerKey(), values))
                            + " 이(가) 정해져야 필요한지 알 수 있습니다. 먼저 정한 뒤 plan_subtasks 로 다시 확인하십시오");
                }
            }

            // 가지친(생성 조건이 거짓인) 결정에 실린 값. 기본값으로 실린 것은 LLM 이 일괄로 넣은
            // 것이라 평탄화 전에 조용히 뺀다. 다른 비교 값에서는 생기는 결정의 값도 이 실행에서만 뺀다.
            // 어느 실행에서도 생기지 않는 사용자 · 파생 값은 무엇을 뜻했는지 알 수 없어 막는다.
            // 보류(DEFERRED)는 생길 수도 있는 결정이라 여기서 보지 않는다.
            // 실험 변수 자체가 가지친 쪽이면 출처와 무관하게 막는다 — 빼면 같은 설정 N벌이 통과한다.
            // 빼고 나서 다시 계획하지 않는다: 가지친 결정의 하위 결정은 생성 조건이 그 결정의 조건을
            // AND 로 이어받아 같은 계획에서 이미 함께 거짓(NOT_GENERATED)으로 나온다.
            boolean dropped = false;
            for (SubtaskInstance i : instances) {
                if (i.status() != SubtaskStatus.NOT_GENERATED || !values.containsKey(i.answerKey())) continue;
                if (("MODEL_DEFAULT".equals(origins.get(i.answerKey())) || generatedSomewhere.contains(i.answerKey()))
                        && !i.answerKey().equals(frame.variableAnswerKey())) {
                    values.remove(i.answerKey());
                    origins.remove(i.answerKey());
                    droppedDefaults.computeIfAbsent(i.answerKey(), k -> new ArrayList<>())
                            .add(frame.variableAnswerKey() + "=" + value);
                    dropped = true;
                } else {
                    branchBlocks.add(run + i.answerKey() + " — 가지친 쪽의 값입니다. 생성 조건 "
                            + planner.template(i.answerKey()).map(t -> String.valueOf(t.generateWhen())).orElse("?")
                            + " 이(가) 거짓입니다 — 빼십시오");
                }
            }
            if (dropped) runPes = new Pes(pes.sesId(), pes.sesVersion(), values, origins);

            SimulationConfig cfg = flattener.flatten(runPes);
            cfg.setRegionId(region.path("id").asText());
            com.wastesim.region.RegionCatalog.applyOverrides(region, cfg);
            cfg.setRegionDataDigest(com.wastesim.region.RegionCatalog.digest(region));
            blocks.addAll(new com.wastesim.region.RegionCatalog().check(cfg));
            runs.add(cfg);

            ValidationResult result = validator.validate(cfg);
            if (!result.ready()) {
                for (ValidationError e : result.errors()) {
                    blocks.add(frame.variableAnswerKey() + "=" + value + ": " + e.message());
                }
            }
            backBlocks.addAll(backVerifier.verify(runPes, cfg));
        }

        // 실험 프레임까지 넣어야 식별자가 된다. 값을 빼면 같은 PES 에 조건만 다른
        // 시나리오 둘이 같은 id 를 갖고 보관소에서 서로를 덮는다.
        String scenarioId = "scn-" + Integer.toHexString(
                Objects.hash(pes.values(), frame.variableAnswerKey(), frame.values(), region.path("id").asText()));

        // 토큰은 여기서 주지 않는다. 검증 통과는 "돌릴 수 있다" 이지 "사용자가 확인했다"가
        // 아니다. 확인 단계(confirm)가 발급하며, 그래서 토큰 없음 = 미확인이 된다.
        return new Scenario(scenarioId, runs, blocks, backBlocks, branchBlocks, null, droppedDefaults);
    }

    /** 이 시나리오의 현재 설정에 대한 확인 토큰. 확인 단계만 부른다. */
    public String tokenFor(Scenario scenario) {
        return "cft-" + hashOf(scenario.runs());
    }

    /** 토큰이 이 시나리오의 현재 설정과 맞는가. 설정이 바뀌면 맞지 않는다. */
    public boolean tokenMatches(Scenario scenario, String token) {
        if (token == null || scenario.confirmToken() == null) return false;
        return scenario.confirmToken().equals(token)
                && token.equals("cft-" + hashOf(scenario.runs()));
    }

    /**
     * 이 설정이 시나리오가 확인받은 설정 중 하나인가. 기존 실행 도구는 설정을 따로 들고
     * 오므로, 토큰이 맞아도 그 설정이 확인받은 것인지는 여기서 따로 대조해야 한다.
     */
    public boolean isConfirmedRun(Scenario scenario, SimulationConfig cfg) {
        String h = hashOf(List.of(cfg));
        return scenario.runs().stream().anyMatch(r -> h.equals(hashOf(List.of(r))));
    }

    /**
     * 실행 설정 전체의 해시.
     *
     * <p>{@code SimulationConfig}의 문자열 표현을 쓰지 않는 이유는 그것이 재정의돼 있지
     * 않으면 객체 신원이 섞이기 때문이다. 게터를 이름순으로 훑어 값만 모은다.
     */
    private String hashOf(List<SimulationConfig> runs) {
        StringBuilder sb = new StringBuilder();
        List<Method> getters = Arrays.stream(SimulationConfig.class.getMethods())
                .filter(m -> m.getParameterCount() == 0)
                .filter(m -> m.getName().startsWith("get") || m.getName().startsWith("is"))
                .filter(m -> m.getDeclaringClass() == SimulationConfig.class)
                .sorted(Comparator.comparing(Method::getName))
                .toList();
        for (SimulationConfig cfg : runs) {
            for (Method m : getters) {
                sb.append(m.getName()).append('=');
                try {
                    Object v = m.invoke(cfg);
                    sb.append(v instanceof double[] d ? Arrays.toString(d) : v);
                } catch (ReflectiveOperationException e) {
                    sb.append("<읽기실패>");
                }
                sb.append(';');
            }
            sb.append('|');
        }
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(sb.toString().getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder();
            for (int i = 0; i < 8; i++) hex.append(String.format("%02x", digest[i]));
            return hex.toString();
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 을 쓸 수 없습니다", e);
        }
    }
}
