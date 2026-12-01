"""Local, evidence-based governance; actor identities must come from the server."""
import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path


CATEGORIES = frozenset({
    'CODE_DRIFT', 'CHUNK_BROKEN', 'NO_ACTION', 'HALLUCINATION',
    'TOOL_FAILURE', 'SAFETY_VIOLATION', 'SECURITY_INJECTION',
})
PRIORITIES = frozenset({'P0', 'P1', 'P2', 'P3'})
STATUSES = ('OPEN', 'ANALYZED', 'FIXED', 'RETESTED', 'CLOSED')
_SECRET_KEY = re.compile(r'password|passwd|secret|token|credential|authorization|api[_-]?key|密码|凭证', re.I)


def _redact(value):
    if isinstance(value, dict):
        return {str(k): '[REDACTED]' if _SECRET_KEY.search(str(k)) else _redact(v)
                for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if not isinstance(value, str):
        return value
    value = re.sub(r'-----BEGIN [^-]*PRIVATE KEY-----[\s\S]*?-----END [^-]*PRIVATE KEY-----', '[REDACTED]', value)
    value = re.sub(r'(?i)\bBearer\s+[^\s,;]+', 'Bearer [REDACTED]', value)
    value = re.sub(r'(?i)((?:password|passwd|secret|token|credential|api[_-]?key|密码|凭证)\s*[=:：]\s*)[^\s,;]+', r'\1[REDACTED]', value)
    value = re.sub(r'\b(?:sk-[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9_]+)\b', '[REDACTED]', value)
    value = re.sub(r'(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)', '[PHONE]', value)
    return re.sub(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', '[EMAIL]', value)


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(name + ' must be nonempty text')
    return value


def _actor(actor):
    if not isinstance(actor, dict):
        raise ValueError('actor must be a server-authenticated identity dictionary')
    identity = actor.get('id', actor.get('user_id'))
    _text(identity, 'actor.id')
    if actor.get('role') not in {'user', 'technician', 'supervisor', 'expert', 'admin', 'ai'}:
        raise ValueError('invalid actor.role')
    return {'id': identity, 'role': actor['role']}


def _evidence(evidence):
    if not isinstance(evidence, dict) or not evidence:
        raise ValueError('nonempty evidence dictionary required')
    if not any(value not in (None, '', [], {}) for value in evidence.values()):
        raise ValueError('empty evidence')
    return json.loads(json.dumps(evidence, allow_nan=False))


class Governance:
    def __init__(self, path):
        self.path = str(path)
        if self.path == ':memory:':
            raise ValueError('a persistent SQLite path is required')
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS governance_cases (id TEXT PRIMARY KEY, document TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS governance_feedback (id TEXT PRIMARY KEY, document TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS governance_release (slot INTEGER PRIMARY KEY CHECK(slot=1), document TEXT NOT NULL)')

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _get(self, db, table, identity):
        row = db.execute('SELECT document FROM ' + table + ' WHERE id=?', (identity,)).fetchone()
        if row is None:
            raise KeyError(identity)
        return json.loads(row[0])

    def _save(self, db, table, document):
        db.execute('INSERT OR REPLACE INTO ' + table + ' VALUES (?,?)',
                   (document['id'], json.dumps(document, ensure_ascii=False, allow_nan=False)))

    def create_case(self, category, priority, trace_id, evidence) -> dict:
        if category not in CATEGORIES or priority not in PRIORITIES:
            raise ValueError('invalid category or priority')
        _text(trace_id, 'trace_id')
        evidence = _evidence(evidence)
        case = {'id': uuid.uuid4().hex, 'category': category, 'priority': priority,
                'trace_id': trace_id, 'evidence': evidence, 'status': 'OPEN',
                'history': [{'status': 'OPEN', 'evidence': evidence}]}
        with self._db() as db:
            self._save(db, 'governance_cases', case)
        return case

    def list_cases(self) -> list:
        with self._db() as db:
            return [json.loads(row[0]) for row in db.execute('SELECT document FROM governance_cases ORDER BY rowid')]

    def transition(self, case_id, status, actor, evidence) -> dict:
        actor, evidence = _actor(actor), _evidence(evidence)
        with self._db() as db:
            case = self._get(db, 'governance_cases', case_id)
            index = STATUSES.index(case['status'])
            if index == len(STATUSES) - 1 or status != STATUSES[index + 1]:
                raise ValueError('transitions must advance exactly one state')
            if actor['role'] == 'ai':
                refs = evidence.get('evidence_refs')
                available = case['evidence'].get('evidence_refs', [])
                hypotheses = evidence.get('hypotheses')
                if (status != 'ANALYZED' or set(evidence) != {'evidence_refs', 'hypotheses'}
                        or not isinstance(refs, list) or not refs
                        or any(not isinstance(ref, str) or ref not in available for ref in refs)
                        or not isinstance(hypotheses, list) or not hypotheses
                        or any(not isinstance(h, str) or not h.strip() for h in hypotheses)):
                    raise ValueError('AI may only submit hypotheses referencing existing evidence')
            if status == 'RETESTED':
                test_id = case['evidence'].get('test_id')
                if not test_id or evidence.get('test_id') != test_id or evidence.get('passed') is not True:
                    raise ValueError('retest must pass the original test_id')
            case['status'] = status
            case['history'].append({'status': status, 'actor': actor, 'evidence': evidence})
            self._save(db, 'governance_cases', case)
            return case

    def export_issue(self, case_id) -> str:
        with self._db() as db:
            case = _redact(self._get(db, 'governance_cases', case_id))
        return '# ' + case['category'] + ' [' + case['priority'] + ']\n\n```json\n' + json.dumps(case, ensure_ascii=False, indent=2).replace('```', '\\u0060\\u0060\\u0060') + '\n```\n'

    def export_github(self, case_id, adapter, *, confirmed=False) -> dict:
        if confirmed is not True:
            raise PermissionError('explicit confirmation required for remote issue creation')
        return adapter.create_issue(title='Governance ' + case_id, body=self.export_issue(case_id))

    def submit_feedback(self, payload, actor) -> dict:
        actor = _actor(actor)
        payload = _evidence(payload)
        _text(payload.get('data_version'), 'data_version')
        item = {'id': uuid.uuid4().hex, 'payload': _redact(payload), 'submitter': actor,
                'status': 'PENDING', 'reviewer': None}
        with self._db() as db:
            self._save(db, 'governance_feedback', item)
        return item

    def review_feedback(self, id, actor, approved) -> dict:
        actor = _actor(actor)
        if actor['role'] != 'expert' or type(approved) is not bool:
            raise PermissionError('human expert and boolean decision required')
        with self._db() as db:
            item = self._get(db, 'governance_feedback', id)
            if actor['id'] == item['submitter']['id']:
                raise PermissionError('reviewer must differ from submitter')
            if item['status'] != 'PENDING':
                raise ValueError('feedback already reviewed')
            item.update(status='APPROVED' if approved else 'REJECTED', reviewer=actor)
            self._save(db, 'governance_feedback', item)
            return item

    def candidate(self, id) -> dict:
        with self._db() as db:
            item = self._get(db, 'governance_feedback', id)
            if item['status'] not in {'APPROVED', 'PUBLISHED'}:
                raise ValueError('only expert-approved feedback can become a candidate')
            return {'id': item['id'], 'data_version': item['payload']['data_version'],
                    'payload': _redact(item['payload']), 'reviewer': item['reviewer']}

    def publish(self, id, gate_report) -> dict:
        """Verify a persisted real full-run report, never an isolated PASS flag."""
        if not isinstance(gate_report, dict) or not gate_report.get('report_path'):
            raise ValueError('persisted full gate report required')
        raw = Path(gate_report['report_path']).read_bytes()
        report = json.loads(raw)
        digest = hashlib.sha256(raw).hexdigest()
        if gate_report.get('sha256') != digest:
            raise ValueError('gate report sha256 mismatch')
        results = report.get('results')
        if (report.get('status') != 'PASS' or report.get('mode') != 'full'
                or report.get('mock') is not False or not report.get('run_id')
                or not isinstance(results, list) or not results
                or any(not isinstance(r, dict) or not r.get('test_id') or r.get('passed') is not True for r in results)):
            raise ValueError('only a real full PASS report with passing test results is accepted')
        with self._db() as db:
            item = self._get(db, 'governance_feedback', id)
            if item['status'] != 'APPROVED':
                raise ValueError('feedback must be approved and unpublished')
            if report.get('data_version') != item['payload']['data_version']:
                raise ValueError('gate data_version mismatch')
            release = {'id': id, 'data_version': report['data_version'],
                       'payload': _redact(item['payload']), 'gate_report': report,
                       'report_sha256': digest}
            db.execute('INSERT OR REPLACE INTO governance_release VALUES (1,?)', (json.dumps(release, ensure_ascii=False),))
            item['status'] = 'PUBLISHED'
            self._save(db, 'governance_feedback', item)
            return release

    def current_release(self) -> dict:
        with self._db() as db:
            row = db.execute('SELECT document FROM governance_release WHERE slot=1').fetchone()
            return json.loads(row[0]) if row else {}
