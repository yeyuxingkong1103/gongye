import json
import os
import re
import sqlite3
from pathlib import Path
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult, SimpleSpanProcessor, BatchSpanProcessor


def redact(value):
    from .governance import _redact
    def bounded(item):
        if isinstance(item, dict):
            return {key: bounded(val) if key.startswith(('gen_ai.', 'version.', 'quality.')) else
                    ('[REDACTED]' if re.search(r'password|secret|authorization|api[_-]?key|^token$', key, re.I) else bounded(val))
                    for key, val in item.items()}
        if isinstance(item, (list, tuple)):
            return [bounded(val) for val in item[:100]]
        if isinstance(item, str):
            return _redact(item)[:12000]
        return item
    return json.dumps(bounded(value), ensure_ascii=False, default=str)


class SpanStore(SpanExporter):
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS spans (trace_id TEXT, span_id TEXT PRIMARY KEY, parent_id TEXT, name TEXT, duration_ms REAL, status TEXT, attributes TEXT, started INTEGER)')
            db.execute('CREATE INDEX IF NOT EXISTS trace_idx ON spans(trace_id)')

    def connect(self):
        return sqlite3.connect(self.path, timeout=30)

    def export(self, spans):
        with self.connect() as db:
            for s in spans:
                db.execute('INSERT OR REPLACE INTO spans VALUES (?,?,?,?,?,?,?,?)', (
                    f'{s.context.trace_id:032x}', f'{s.context.span_id:016x}',
                    f'{s.parent.span_id:016x}' if s.parent else '', s.name,
                    (s.end_time-s.start_time)/1e6, s.status.status_code.name,
                    redact(dict(s.attributes or {})), s.start_time))
        return SpanExportResult.SUCCESS

    def query(self, trace_id='', search='', limit=1000):
        sql, args = 'SELECT * FROM spans WHERE 1=1', []
        if trace_id:
            sql += ' AND trace_id=?'; args.append(trace_id)
        if search:
            sql += ' AND (attributes LIKE ? OR trace_id LIKE ?)'; args += [f'%{search}%', f'%{search}%']
        sql += ' ORDER BY started DESC LIMIT ?'; args.append(min(limit, 5000))
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            return [{**dict(row), 'attributes': json.loads(row['attributes'])} for row in db.execute(sql, args)]

    def alerts(self):
        alerts = []
        for row in self.query(limit=5000):
            a = row['attributes']
            reasons = []
            if row['status'] == 'ERROR': reasons.append('NODE_ERROR')
            if row['duration_ms'] > float(os.getenv('WO05_SLOW_MS', '5000')): reasons.append('SLOW_NODE')
            if a.get('quality.no_evidence'): reasons.append('NO_EVIDENCE')
            if a.get('quality.safety_veto'): reasons.append('SAFETY_VETO')
            if a.get('gen_ai.usage.total_tokens', 0) > 16000: reasons.append('TOKEN_BUDGET')
            for reason in reasons:
                alerts.append({'type': reason, 'trace_id': row['trace_id'], 'span_id': row['span_id']})
        return alerts


class Telemetry:
    def __init__(self, path):
        self.store = SpanStore(path)
        self.provider = TracerProvider(resource=Resource.create({'service.name': 'wo05-diagnosis-quality', 'service.version': '1.0.0'}))
        self.provider.add_span_processor(SimpleSpanProcessor(self.store))
        endpoint = os.getenv('OTEL_EXPORTER_OTLP_TRACES_ENDPOINT')
        if endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            self.provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        self.tracer = self.provider.get_tracer('wo05.agent')

    def close(self):
        self.provider.shutdown()
