import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import mt_llm
import mt_tools
import run_multiturn_eval as drv
from run_multiturn_eval import run_case

CASE = dict(id='T1', utterance='덕명동 쓰레기 수거를 돌려줘')
ASK = dict(kind='ASK', question='기간은요?')


class Fake:
    name, model = 'fake', 'm'

    def __init__(self, *actions):
        self.actions, self.dialogs = list(actions), []

    def step(self, dialog):
        self.dialogs.append([dict(t) for t in dialog['turns']])
        a = self.actions.pop(0) if len(self.actions) > 1 else self.actions[0]
        if isinstance(a, Exception):
            raise a
        return a


def user(case, question, offered=None):
    user.offered.append(offered)
    return dict(text='7일', answered=['simulationDuration'], understood=True)


user.offered = []


class DriverTest(unittest.TestCase):
    def setUp(self):  # 승인 · 실행 단계는 test_mt_execute 가 본다. 여기서는 대화만
        p = mock.patch.object(drv.mt_execute, 'stage', lambda case, outcome, turns: dict(approve=False, mismatches=[], reply=None))
        p.start()
        self.addCleanup(p.stop)

    def test_ends_on_ready(self):
        r = run_case(CASE, Fake(ASK, dict(kind='READY', outcome='x')), user)
        users = [t for t in r['turns'] if t['role'] == 'user']
        self.assertEqual(len(users), 2)  # 첫 발화 + 답 1
        self.assertEqual(r['end']['kind'], 'READY')
        self.assertTrue(users[1]['understood'])

    def test_user_turn_limit(self):
        r = run_case(CASE, Fake(ASK), user)
        self.assertEqual(r['end']['kind'], 'LIMIT')
        self.assertEqual(len([t for t in r['turns'] if t['role'] == 'user']) - 1, 8)

    def test_agent_action_limit(self):
        call = dict(kind='CALL', call='x', calls=[])
        r = run_case(CASE, Fake(call), user)
        self.assertEqual((r['end']['kind'], len(r['actions'])), ('LIMIT', 20))
        self.assertEqual(r['end']['message'], '행동 상한')

    def test_action_cap_counts_tool_calls_not_steps(self):
        # 한 걸음에 도구를 여러 번 부르는 방식(C)도 같은 일의 양으로 센다: ASK + 도구 호출 수
        calls = [dict(tool='t', args={}, observation='o')] * 4
        r = run_case(CASE, Fake(dict(kind='CALL', call='x', calls=calls)), user)
        self.assertEqual((r['end']['kind'], r['end']['message'], len(r['actions'])), ('LIMIT', '행동 상한', 5))

    def test_user_turn_limit_reason(self):
        r = run_case(CASE, Fake(ASK), user)
        self.assertEqual(r['end']['message'], '사용자 턴 상한')

    def test_agents_receive_only_id_utterance_prior_turns(self):
        full = dict(CASE, priorTurns=[dict(role='user', text='앞')], expected={'x': 1}, intent={'answers': {}},
                    neededAspects=['regionId'], expectedServer='s', endState='READY')
        seen = []

        class Peek(Fake):
            def step(self, dialog):
                seen.append(dict(dialog['case']))
                return super().step(dialog)
        run_case(full, Peek(ASK, dict(kind='READY')), user)
        for c in seen:
            self.assertEqual(set(c), {'id', 'utterance', 'priorTurns'})

    def test_llm_error_ends_case_not_run(self):
        r = run_case(CASE, Fake(mt_llm.LlmError('boom')), user)
        self.assertEqual(r['end']['kind'], 'ERROR')
        self.assertTrue(r['errors'])

    def test_llm_unavailable_from_agent_stops_run(self):
        with self.assertRaises(mt_llm.LlmUnavailable):
            run_case(CASE, Fake(mt_llm.LlmUnavailable('Ollama 연결 실패')), user)

    def test_user_simulator_schema_error_ends_case_error(self):
        def bad(case, q, offered=None):
            raise mt_llm.LlmError('스키마 위반')
        r = run_case(CASE, Fake(ASK, dict(kind='READY')), bad)
        self.assertEqual(r['end']['kind'], 'ERROR')
        self.assertIn('사용자 시뮬레이터', r['end']['message'])
        self.assertTrue(r['errors'])

    def test_user_simulator_unavailable_stops_run(self):
        def down(case, q, offered=None):
            raise mt_llm.LlmUnavailable('Ollama 연결 실패')
        with self.assertRaises(mt_llm.LlmUnavailable):
            run_case(CASE, Fake(ASK, dict(kind='READY')), down)

    def test_server_down_stops_run(self):
        with self.assertRaises(mt_tools.ServerDown):
            run_case(CASE, Fake(mt_tools.ServerDown('포트 8089')), user)

    def test_prior_turns_are_in_dialog(self):
        case = dict(CASE, priorTurns=[dict(role='user', text='앞'), dict(role='assistant', text='답')])
        a = Fake(dict(kind='READY'))
        run_case(case, a, user)
        t = a.dialogs[0]
        self.assertEqual([x['text'] for x in t], ['앞', '답', CASE['utterance']])
        self.assertEqual(t[1]['role'], 'agent')

    def test_call_steps_again_without_user_turn(self):
        call = dict(kind='CALL', call=dict(tool='t'), calls=[dict(tool='t', args={}, observation='obs')])
        a = Fake(call, dict(kind='READY'))
        r = run_case(CASE, a, user)
        self.assertEqual([t['role'] for t in r['turns']], ['user', 'agent', 'tool', 'agent'])
        self.assertEqual(r['turns'][2]['observation'], 'obs')
        self.assertEqual(r['end']['kind'], 'READY')

    def test_offered_is_passed_to_reply(self):
        user.offered.clear()
        run_case(CASE, Fake(dict(ASK, offered=['a']), dict(kind='READY')), user)
        self.assertEqual(user.offered, [['a']])

    def test_agent_error_message_goes_to_errors(self):
        r = run_case(CASE, Fake(dict(kind='ERROR', message='서버 5xx')), user)
        self.assertEqual((r['end']['kind'], r['errors']), ('ERROR', ['서버 5xx']))

    def test_unknown_action_kind_is_error(self):
        r = run_case(CASE, Fake(dict(kind='DANCE')), user)
        self.assertEqual(r['end']['kind'], 'ERROR')
        self.assertIn('DANCE', r['end']['message'])

    def test_sage_record_keeps_config_and_log(self):
        a = Fake(dict(kind='REFUSE'))
        a.name, a.config, a.log = 'sage', {'gate': 'body'}, {'end': 'REFUSE'}
        r = run_case(CASE, a, user)
        self.assertEqual((r['caseId'], r['agent'], r['model']), ('T1', 'sage', 'm'))
        self.assertEqual((r['config'], r['agentLog']), ({'gate': 'body'}, {'end': 'REFUSE'}))


class MainTest(unittest.TestCase):
    CASES = [dict(CASE, id='E01', priorTurns=[dict(role='user', text='앞'), dict(role='assistant', text='답')]),
             dict(CASE, id='E02')]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.made = []

        def factory(model):
            a = Fake(ASK, dict(kind='REFUSE'))
            a.model = model
            self.made.append(a)
            return a
        for x in (mock.patch.object(drv, 'EVAL', Path(self.tmp.name)),
                  mock.patch.object(drv, 'FACTORIES', dict(ours=factory)),
                  mock.patch.object(drv, 'reply', user),
                  mock.patch.object(drv.mt_cases, 'load_cases', lambda path, allow: [dict(c) for c in self.CASES])):
            x.start()
            self.addCleanup(x.stop)

    def main(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            drv.main(['--model', 'qwen2.5:7b', '--agents', 'ours', *argv])
        return out.getvalue()

    def test_draft_path_model_name_and_record_fields(self):
        log = self.main('--allow-draft')
        f = Path(self.tmp.name) / 'draft' / 'ours-qwen2.5-7b' / 'E01.json'
        rec = json.loads(f.read_text(encoding='utf-8'))
        self.assertEqual((rec['caseId'], rec['agent'], rec['model']), ('E01', 'fake', 'qwen2.5:7b'))
        self.assertIn('ours E01 end=REFUSE 질문답=1', log)  # 앞 대화의 사용자 턴은 세지 않는다
        self.assertEqual(list(f.parent.glob('*.tmp')), [])

    def test_runs_path_and_skip_existing(self):
        out = Path(self.tmp.name) / 'runs' / 'ours-qwen2.5-7b'
        out.mkdir(parents=True)
        keep = dict(keep=1, provenance=drv.provenance(self.CASES[0], 'qwen2.5:7b', 'ours'))
        (out / 'E01.json').write_text(json.dumps(keep), encoding='utf-8')
        self.main()
        self.assertEqual(json.loads((out / 'E01.json').read_text(encoding='utf-8')), keep)
        self.assertEqual(len(self.made), 1)  # E02 만 돌았다

    def test_record_has_provenance(self):
        self.main('--allow-draft', '--cases', 'E02')
        rec = json.loads((Path(self.tmp.name) / 'draft' / 'ours-qwen2.5-7b' / 'E02.json').read_text(encoding='utf-8'))
        p = rec['provenance']
        self.assertEqual(set(p), {'caseHash', 'harnessHash', 'agentModel', 'userModel', 'judgeModel',
                                  'agentTemperature', 'userTemperature'})
        self.assertEqual((p['agentModel'], p['userModel'], p['agentTemperature']), ('qwen2.5:7b', 'gemma2:9b', 0.5))
        self.assertEqual(len(p['caseHash']), 64)

    def test_changed_case_or_commit_is_rerun(self):
        out = Path(self.tmp.name) / 'runs' / 'ours-qwen2.5-7b'
        out.mkdir(parents=True)
        old = dict(dict(self.CASES[0]), utterance='바뀌기 전 발화')
        (out / 'E01.json').write_text(json.dumps(dict(keep=1, provenance=drv.provenance(old, 'qwen2.5:7b', 'ours'))),
                                      encoding='utf-8')
        stale = drv.provenance(self.CASES[1], 'qwen2.5:7b', 'ours')
        (out / 'E02.json').write_text(json.dumps(dict(keep=1, provenance=dict(stale, harnessHash='0' * 64))),
                                      encoding='utf-8')
        log = self.main()
        self.assertEqual(len(self.made), 2)
        self.assertNotIn('keep', json.loads((out / 'E01.json').read_text(encoding='utf-8')))
        self.assertIn('다시 돌림', log)

    def test_harness_hash_follows_harness_files_only(self):
        d = Path(self.tmp.name) / 'scripts'
        d.mkdir()
        for n in ('mt_x.py', 'run_multiturn_eval.py', 'test_mt_x.py', 'other.py'):
            (d / n).write_text(n, encoding='utf-8')
        out = Path(self.tmp.name) / 'runs' / 'ours-qwen2.5-7b'
        out.mkdir(parents=True)
        with mock.patch.object(drv, 'SCRIPTS', d):
            for c in self.CASES:
                (out / f"{c['id']}.json").write_text(
                    json.dumps(dict(keep=1, provenance=drv.provenance(c, 'qwen2.5:7b', 'ours'))), encoding='utf-8')
            (d / 'other.py').write_text('바뀜', encoding='utf-8')  # 하네스 밖 파일 · 테스트 파일
            (d / 'test_mt_x.py').write_text('바뀜', encoding='utf-8')
            self.main()
            self.assertEqual(self.made, [])  # 건너뜀
            (d / 'mt_x.py').write_text('바뀜', encoding='utf-8')  # 커밋하지 않은 하네스 수정도
            self.main()
        self.assertEqual(len(self.made), 2)

    def test_harness_hash_ignores_line_endings(self):
        d = Path(self.tmp.name) / 'scripts'
        d.mkdir()
        with mock.patch.object(drv, 'SCRIPTS', d):
            (d / 'mt_x.py').write_bytes(b'a = 1\r\nb = 2\r\n')
            crlf = drv._harness_hash()
            (d / 'mt_x.py').write_bytes(b'a = 1\nb = 2\n')
            self.assertEqual(drv._harness_hash(), crlf)

    def test_old_format_record_is_rerun(self):
        out = Path(self.tmp.name) / 'runs' / 'ours-qwen2.5-7b'
        out.mkdir(parents=True)
        prov = drv.provenance(self.CASES[0], 'qwen2.5:7b', 'ours')
        prov['harnessCommit'] = prov.pop('harnessHash')  # 이 변경 전 기록
        (out / 'E01.json').write_text(json.dumps(dict(keep=1, provenance=prov)), encoding='utf-8')
        self.main('--cases', 'E01')
        self.assertEqual(len(self.made), 1)

    def test_unknown_case_id_fails(self):
        with self.assertRaises(SystemExit):
            self.main('--cases', 'E01,E99')

    def test_unknown_agent_fails_before_running(self):
        with self.assertRaises(SystemExit):
            drv.main(['--model', 'm', '--agents', 'ours,nope'])
        self.assertEqual(self.made, [])

    def test_llm_unavailable_exits_naming_ollama_and_writes_nothing(self):
        def factory(model):
            return Fake(mt_llm.LlmUnavailable('연결 거부'))
        with mock.patch.object(drv, 'FACTORIES', dict(ours=factory)):
            with self.assertRaises(SystemExit) as c:
                self.main('--allow-draft')
        self.assertIn('Ollama', str(c.exception))
        self.assertEqual(list((Path(self.tmp.name) / 'draft').rglob('*.json')), [])

    def test_failed_write_leaves_no_partial_file(self):
        real = Path.write_text

        def boom(self_, text, **kw):
            real(self_, text[:5], **kw)
            raise OSError('disk full')
        with mock.patch.object(Path, 'write_text', boom):
            with self.assertRaises(OSError):
                self.main('--allow-draft', '--cases', 'E02')
        self.assertFalse((Path(self.tmp.name) / 'draft' / 'ours-qwen2.5-7b' / 'E02.json').exists())


if __name__ == '__main__':
    unittest.main()


class LlmTimeoutTest(unittest.TestCase):
    """생성 시간 초과: Ollama 가 살아 있으면 사례만 끝내고(LlmError, '응답 시간 초과'), 죽었으면 평가를 멈춘다."""

    def _run(self, alive):
        import urllib.request
        orig, orig_alive = urllib.request.urlopen, mt_llm._alive
        def boom(*a, **k):
            raise TimeoutError('timed out')
        urllib.request.urlopen, mt_llm._alive = boom, (lambda: alive)
        try:
            mt_llm._post('/api/chat', {})
        finally:
            urllib.request.urlopen, mt_llm._alive = orig, orig_alive

    def test_alive_server_ends_only_the_case(self):
        with self.assertRaises(mt_llm.LlmError) as cm:
            self._run(alive=True)
        self.assertIn('응답 시간 초과', str(cm.exception))

    def test_dead_server_stops_the_run(self):
        with self.assertRaises(mt_llm.LlmUnavailable):
            self._run(alive=False)
