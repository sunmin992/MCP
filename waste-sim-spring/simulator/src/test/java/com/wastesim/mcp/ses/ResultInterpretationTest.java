package com.wastesim.mcp.ses;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class ResultInterpretationTest {
    private final ObjectMapper mapper = new ObjectMapper();

    private void add(ArrayNode runs, int days, int... totals) {
        var r = runs.addObject();
        r.putObject("conditions").put("days", days);
        r.put("seeds", totals.length);
        r.put("meanComplaints", java.util.Arrays.stream(totals).average().orElseThrow());
        r.put("stdComplaints", 1.0);
        r.set("allTotals", mapper.valueToTree(totals));
        r.putArray("assumptionNotes").add("건물 수는 가정값");
    }

    @Test void singleRunDoesNotClaimAchievementOrEstimateVariabilityFromOneSeed() {
        var runs = mapper.createArrayNode();
        add(runs, 2, 10);
        var out = ResultInterpretation.summarize(mapper, runs, mapper.createObjectNode());
        assertEquals("NOT_EVALUATED", out.path("purposeAchievement").asText());
        assertTrue(out.path("conclusion").asText().contains("판단할 수 없습니다"));
        var answer = out.path("answers").get(0);
        assertTrue(answer.path("answer").asText().contains("2일 전체"));
        assertFalse(answer.has("stdComplaints"));
        assertEquals("건물 수는 가정값", answer.path("assumptions").get(0).asText());
    }

    @Test void computesPairedVariabilityRatherThanConfusingMarginalStandardDeviations() {
        var runs = mapper.createArrayNode();
        add(runs, 2, 10, 20, 30);
        add(runs, 2, 12, 24, 36);
        var answer = ResultInterpretation.summarize(mapper, runs, mapper.createObjectNode()).path("answers").get(1);
        assertEquals(4, answer.path("differenceFromFirst").asDouble());
        assertEquals(20, answer.path("percentDifferenceFromFirst").asDouble());
        assertEquals(4, answer.path("pairedDifferenceMean").asDouble());
        assertEquals(2, answer.path("pairedDifferenceSampleStd").asDouble());
    }

    @Test void zeroBaselineUnequalSeedsAndDifferentPeriodsDoNotProduceMisleadingComparisons() {
        var runs = mapper.createArrayNode();
        add(runs, 2, 0, 0);
        add(runs, 2, 3);
        add(runs, 30, 100, 110);
        var answers = ResultInterpretation.summarize(mapper, runs, mapper.createObjectNode()).path("answers");
        assertFalse(answers.get(1).has("percentDifferenceFromFirst"));
        assertFalse(answers.get(1).has("pairedDifferenceSampleStd"));
        assertFalse(answers.get(2).has("differenceFromFirst"));
    }
}
