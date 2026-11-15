package com.wastesim.mcp.ses;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.util.Locale;

/** Descriptive interpretation only: no significance or real-world validity claim. */
final class ResultInterpretation {
    private ResultInterpretation() {}

    static ObjectNode summarize(ObjectMapper mapper, ArrayNode runs, JsonNode validation) {
        ObjectNode out = mapper.createObjectNode();
        out.put("metricMeaning", "평균 민원 수는 각 반복의 전체 실험 기간 동안 모델이 발생시킨 민원 건수의 평균입니다. 일평균이나 실제 신고 건수가 아닙니다. 적재 임계 관련 민원과 활성화된 임대인 점검 민원을 포함합니다.");
        out.put("purposeAchievement", "NOT_EVALUATED");
        out.put("scope", "요청한 실행 조건과 결과 지표의 일치를 검사했습니다. 사용자의 이해·의사결정·목적 달성은 평가하지 않았습니다.");
        out.put("variabilityMeaning", "표준편차는 반복 결과의 흩어짐이며 신뢰구간이 아닙니다. 반복을 늘려도 입력 가정이나 현실 재현의 오류가 검증되지는 않습니다.");
        out.put("assumptionImpact", "아래 가정은 해석의 전제입니다. 각 가정이 결과에 미친 영향의 크기는 민감도 실험을 하지 않아 알 수 없습니다.");
        out.set("dataNotice", validation.path("dataNotice"));
        out.set("region", validation.path("region"));
        ArrayNode answers = out.putArray("answers");
        for (int i = 0; i < runs.size(); i++) {
            JsonNode run = runs.get(i);
            ObjectNode answer = answers.addObject();
            answer.put("runIndex", i + 1);
            answer.set("conditions", run.path("conditions"));
            answer.set("assumptions", run.path("assumptionNotes"));
            answer.set("dataQualityFlags", run.path("dataQualityFlags"));
            answer.put("answer", String.format(Locale.ROOT,
                    "조건 %d: %d일 전체의 평균 민원 수는 %.1f건입니다(%d회 반복).",
                    i + 1, run.path("conditions").path("days").asInt(),
                    run.path("meanComplaints").asDouble(), run.path("seeds").asInt()));
            if (run.path("seeds").asInt() > 1) answer.set("stdComplaints", run.path("stdComplaints"));
            else answer.put("variabilityNote", "반복 1회로는 반복 간 변동을 추정할 수 없습니다.");
            if (i == 0) continue;
            JsonNode base = runs.get(0);
            if (!base.path("conditions").path("days").equals(run.path("conditions").path("days"))) {
                answer.put("comparisonNote", "실험 기간이 달라 전체 민원 수로 정책의 우열을 비교하지 않습니다.");
                continue;
            }
            double delta = run.path("meanComplaints").asDouble() - base.path("meanComplaints").asDouble();
            answer.put("differenceFromFirst", delta);
            double baseline = base.path("meanComplaints").asDouble();
            if (baseline != 0) answer.put("percentDifferenceFromFirst", delta / baseline * 100);
            else answer.put("percentNote", "첫 조건의 평균이 0이므로 증감률은 계산하지 않습니다.");
            answer.put("comparisonAnswer", String.format(Locale.ROOT,
                    "첫 조건 대비 평균 민원 수 차이는 %+.1f건입니다. 여러 설정이 바뀌었다면 특정 변수 하나의 효과로 해석할 수 없습니다.", delta));
            JsonNode a = base.path("allTotals"), b = run.path("allTotals");
            if (a.isArray() && b.isArray() && a.size() > 1 && a.size() == b.size()
                    && a.size() == base.path("seeds").asInt() && b.size() == run.path("seeds").asInt()) {
                double mean = 0;
                for (int j = 0; j < a.size(); j++) mean += b.get(j).asDouble() - a.get(j).asDouble();
                mean /= a.size();
                double ss = 0;
                for (int j = 0; j < a.size(); j++) ss += Math.pow(b.get(j).asDouble() - a.get(j).asDouble() - mean, 2);
                answer.put("pairedDifferenceMean", mean);
                answer.put("pairedDifferenceSampleStd", Math.sqrt(ss / (a.size() - 1)));
                answer.put("comparisonNote", "같은 번호의 시드끼리 뺀 차이의 평균과 표본 표준편차입니다. 통계적 유의성·정책 우월성 판정은 하지 않습니다.");
            } else answer.put("comparisonNote", "대응하는 반복 원자료가 부족하여 차이의 변동은 계산하지 않았습니다.");
        }
        out.put("conclusion", runs.size() == 1
                ? "설정 한 벌의 탐색 결과입니다. 비교 대상과 판단 기준이 없어 높고 낮음이나 개선 여부를 판단할 수 없습니다."
                : "첫 조건을 기준으로 한 기술적 비교입니다. 비용·허용 기준·실제 자료 검증 없이 운영 대안을 추천하지 않습니다.");
        return out;
    }
}
