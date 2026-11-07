import unittest

import mt_llm
import mt_tools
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

    def test_llm_error_ends_case_not_run(self):
        r = run_case(CASE, Fake(mt_llm.LlmError('boom')), user)
        self.assertEqual(r['end']['kind'], 'ERROR')
        self.assertTrue(r['errors'])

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


if __name__ == '__main__':
    unittest.main()
