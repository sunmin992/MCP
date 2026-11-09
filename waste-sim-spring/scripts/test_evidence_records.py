"""서버 없이 도는 evidence_records 의 분류 로직 검사."""
import evidence_records as er


def test_guard_keys():
    msg = ('검증 실패: [{"message":"근거 검사(GUARD): trafficProfileId: 사용자에게 묻거나 동의받지 않은 기본값입니다"},'
           '{"message":"근거 검사(GUARD): seeds: 사용자에게 묻거나 동의받지 않은 기본값입니다"}]')
    assert er.guard_keys(msg) == ['trafficProfileId', 'seeds']
    assert er.guard_keys(None) == []


def test_diff():
    assert er.diff({'a': 1, 'b': 2}, {'a': 1, 'b': 3, 'c': 4}) == {'b': [2, 3], 'c': [None, 4]}


def test_compare():
    def v(mode, rule, metric):
        return dict(planStatuses={'zoneAssignmentRule': rule},
                    structureSelection={'travelTimeMode': dict(selected=True, status='FILLED', value=mode)},
                    engineConfig={'travelTimeMode': mode}, run=dict(metrics=[{'avgRouteDurationMinutes': metric}]))
    d = er.compare(v('LEGACY_CONSTANT', 'NOT_GENERATED', 45.0), v('ZONE_PROXY_HYBRID', 'FILLED', 10.0))
    assert d['planStatusDiff'] == {'zoneAssignmentRule': ['NOT_GENERATED', 'FILLED']}
    assert d['engineConfigDiff'] == {'travelTimeMode': ['LEGACY_CONSTANT', 'ZONE_PROXY_HYBRID']}
    assert d['metricsDiff'] == {'avgRouteDurationMinutes': [45.0, 10.0]}


if __name__ == '__main__':
    test_guard_keys(); test_diff(); test_compare()
    print('PASS')
