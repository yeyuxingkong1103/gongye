import hashlib
import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / '研发/src'))
from wo05.governance import CATEGORIES, Governance


USER = {'id': 'submitter', 'role': 'user'}
EXPERT = {'id': 'reviewer', 'role': 'expert'}


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'governance.sqlite'
        self.governance = Governance(self.path)

    def case(self):
        return self.governance.create_case('CODE_DRIFT', 'P1', 'trace-1',
                                           {'test_id': 'question-1', 'evidence_refs': ['trace-1/span-1']})

    def approved(self, version='v1'):
        item = self.governance.submit_feedback({'data_version': version, 'text': 'approved correction'}, USER)
        self.governance.review_feedback(item['id'], EXPERT, True)
        return item['id']

    def report(self, **changes):
        document = {'status': 'PASS', 'mode': 'full', 'mock': False, 'run_id': 'real-run-1',
                    'data_version': 'v1', 'results': [{'test_id': 'question-1', 'passed': True}]}
        document.update(changes)
        path = Path(self.temp.name) / 'gate.json'
        raw = json.dumps(document).encode()
        path.write_bytes(raw)
        return {'report_path': str(path), 'sha256': hashlib.sha256(raw).hexdigest()}

    def test_all_categories_and_priorities(self):
        self.assertEqual(len(CATEGORIES), 7)
        for category in CATEGORIES:
            for priority in ('P0', 'P1', 'P2', 'P3'):
                self.governance.create_case(category, priority, 'trace', {'ref': 'log'})
        self.assertEqual(len(self.governance.list_cases()), 28)
        for category, priority in [('UNKNOWN', 'P1'), ('CODE_DRIFT', 'P4')]:
            with self.assertRaises(ValueError):
                self.governance.create_case(category, priority, 'trace', {'ref': 'log'})

    def test_ordered_state_machine_and_retest(self):
        identity = self.case()['id']
        with self.assertRaises(ValueError):
            self.governance.transition(identity, 'FIXED', EXPERT, {'ref': 'patch'})
        with self.assertRaises(ValueError):
            self.governance.transition(identity, 'ANALYZED', EXPERT, {})
        for status in ('ANALYZED', 'FIXED'):
            self.governance.transition(identity, status, EXPERT, {'ref': status})
        for evidence in ({'test_id': 'other', 'passed': True},
                         {'test_id': 'question-1', 'passed': False},
                         {'test_id': 'question-1', 'passed': 1}):
            with self.assertRaises(ValueError):
                self.governance.transition(identity, 'RETESTED', EXPERT, evidence)
        self.governance.transition(identity, 'RETESTED', EXPERT, {'test_id': 'question-1', 'passed': True})
        result = self.governance.transition(identity, 'CLOSED', EXPERT, {'ref': 'acceptance'})
        self.assertEqual([h['status'] for h in result['history']],
                         ['OPEN', 'ANALYZED', 'FIXED', 'RETESTED', 'CLOSED'])
        with self.assertRaises(ValueError):
            self.governance.transition(identity, 'OPEN', EXPERT, {'ref': 'reopen'})

    def test_ai_can_only_reference_evidence_as_hypotheses(self):
        identity = self.case()['id']
        ai = {'id': 'model', 'role': 'ai'}
        for evidence in ({'facts': 'invented'}, {'hypotheses': ['maybe'], 'evidence_refs': ['nonexistent']}):
            with self.assertRaises(ValueError):
                self.governance.transition(identity, 'ANALYZED', ai, evidence)
        self.governance.transition(identity, 'ANALYZED', ai,
                                   {'hypotheses': ['possible drift'], 'evidence_refs': ['trace-1/span-1']})
        with self.assertRaises(ValueError):
            self.governance.transition(identity, 'FIXED', ai, {'ref': 'patch'})

    def test_expert_review_requires_different_server_identity(self):
        identity = self.governance.submit_feedback({'data_version': 'v1'}, USER)['id']
        for actor in (USER, {'id': USER['id'], 'role': 'expert'}, {'id': 'bot', 'role': 'ai'}):
            with self.assertRaises(PermissionError):
                self.governance.review_feedback(identity, actor, True)
        with self.assertRaises(ValueError):
            self.governance.candidate(identity)
        with self.assertRaises(ValueError):
            self.governance.review_feedback(identity, 'expert', True)
        self.governance.review_feedback(identity, EXPERT, False)
        with self.assertRaises(ValueError):
            self.governance.candidate(identity)
        with self.assertRaises(ValueError):
            self.governance.review_feedback(identity, EXPERT, True)

    def test_candidate_recursive_redaction_and_persistence(self):
        payload = {'data_version': 'v1', 'phone': '+86 13812345678', 'email': 'person@example.com',
                   'nested': [{'api_key': 'supersecret', 'password': 'private',
                               'text': 'token=abc123 Bearer abc.def.ghi sk-123456789012'}]}
        identity = self.governance.submit_feedback(payload, USER)['id']
        self.governance.review_feedback(identity, EXPERT, True)
        candidate = Governance(self.path).candidate(identity)
        serialized = json.dumps(candidate)
        for secret in ('13812345678', 'person@example.com', 'supersecret', 'private', 'abc123', 'abc.def.ghi', 'sk-123456789012'):
            self.assertNotIn(secret, serialized)
            self.assertNotIn(secret.encode(), self.path.read_bytes())
        self.assertEqual(payload['nested'][0]['api_key'], 'supersecret')

    def test_publish_requires_full_real_matching_artifact(self):
        identity = self.approved()
        with self.assertRaises(ValueError):
            self.governance.publish(identity, {'status': 'PASS'})
        for changes in ({'status': 'FAIL'}, {'mode': 'smoke'}, {'mock': True}, {'data_version': 'v2'},
                        {'results': []}, {'results': [{'test_id': 'q', 'passed': False}]}, {'run_id': ''}):
            with self.assertRaises(ValueError):
                self.governance.publish(identity, self.report(**changes))
            self.assertEqual(self.governance.current_release(), {})
        report = self.report()
        report['sha256'] = 'forged'
        with self.assertRaises(ValueError):
            self.governance.publish(identity, report)
        release = self.governance.publish(identity, self.report())
        self.assertEqual(release['data_version'], 'v1')
        next_id = self.approved('v2')
        with self.assertRaises(ValueError):
            self.governance.publish(next_id, self.report(status='FAIL', data_version='v2'))
        self.assertEqual(Governance(self.path).current_release(), release)
        self.assertEqual(self.governance.candidate(next_id)['data_version'], 'v2')

    def test_markdown_and_remote_export_are_explicit(self):
        identity = self.case()['id']
        self.assertIn('CODE_DRIFT', self.governance.export_issue(identity))
        adapter = Mock()
        with self.assertRaises(PermissionError):
            self.governance.export_github(identity, adapter)
        adapter.create_issue.assert_not_called()
        self.governance.export_github(identity, adapter, confirmed=True)
        adapter.create_issue.assert_called_once()

    def test_threads_and_reopen(self):
        def create(number):
            return self.governance.create_case('NO_ACTION', 'P2', str(number), {'ref': 'log'})
        with ThreadPoolExecutor(max_workers=8) as executor:
            identities = [case['id'] for case in executor.map(create, range(24))]
        self.assertEqual(len(set(identities)), 24)
        self.assertEqual(len(Governance(self.path).list_cases()), 24)
        identity = identities[0]
        def transition(_):
            try:
                self.governance.transition(identity, 'ANALYZED', EXPERT, {'ref': 'analysis'})
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=4) as executor:
            self.assertEqual(sum(executor.map(transition, range(4))), 1)


if __name__ == '__main__':
    unittest.main()
