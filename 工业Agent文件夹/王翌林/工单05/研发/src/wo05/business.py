import contextvars
import os
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path
from opentelemetry.trace import Status, StatusCode
from .telemetry import redact

ROOT = Path(__file__).resolve().parents[4]
for folder in ('工单03-3', '工单03-4', '工单03-2'):
    sys.path.insert(0, str(ROOT / folder / '研发/src'))

_active = contextvars.ContextVar('wo05_telemetry', default=None)


def install_bridge():
    from wo033.common.tracing import TraceRecorder
    import wo033.agent.runner as runner

    class Recorder(TraceRecorder):
        @contextmanager
        def span(self, name, node='', attributes=None, parent_span_id=''):
            telemetry = _active.get()
            if telemetry is None:
                with super().span(name, node, attributes, parent_span_id) as record:
                    yield record
                return
            with telemetry.tracer.start_as_current_span(node or name) as span:
                with super().span(name, node, attributes, parent_span_id) as record:
                    try:
                        yield record
                    finally:
                        span.set_attribute('legacy.trace_id', self.trace_id)
                        span.set_attribute('node.details', redact(record))
                        tokens = record.get('tokens', {})
                        span.set_attribute('gen_ai.usage.total_tokens', sum(tokens.values()))
                        if record.get('status') == 'ERROR':
                            span.set_status(Status(StatusCode.ERROR))

    runner.new_trace = lambda name='diagnosis': Recorder(name=name, persist=False)


class DiagnosisService:
    def __init__(self, telemetry, directory):
        self.telemetry = telemetry
        self.directory = Path(directory)
        self.runtime = None
        self.workorders = None
        install_bridge()

    def get_runtime(self):
        if self.runtime is None:
            from wo033.agent.runtime import AgentRuntime
            from wo033.common.config import CONFIG
            for key, folder in [('MEMORY_DIR', 'memory'), ('STORE_DIR', 'store'),
                                ('TRACE_DIR', 'traces'), ('LOG_DIR', 'logs')]:
                path = self.directory / folder
                path.mkdir(parents=True, exist_ok=True)
                setattr(CONFIG, key, path)
            self.runtime = AgentRuntime(rag_backend='local', scada_mode='mock')
        return self.runtime

    async def diagnose(self, query, device_id='', metadata=None, mode='contract', scenario=None):
        if mode not in ('contract', 'full'):
            raise ValueError('mode must be contract or full')
        runtime = self.get_runtime()
        info = runtime.info()
        if mode == 'full':
            # 当前旧运行时 SCADA/ERP 仍为模拟适配，不能宣称生产集成。
            raise ValueError('BLOCKED: full requires validated live RAG/SCADA/ERP adapters; current integration is contract-only')
        from wo033.agent.runner import run_diagnosis
        with self.telemetry.tracer.start_as_current_span('diagnosis.request') as span:
            trace_id = f'{span.get_span_context().trace_id:032x}'
            for key, value in {'device.id': device_id, 'fault.code': (metadata or {}).get('fault_code', ''), 'execution.mode': mode,
                               'version.model': info['llm']['model'], 'version.prompt': info['prompt']['sha1'],
                               'version.commit': info['commit_sha']}.items():
                span.set_attribute(key, str(value))
            token = _active.set(self.telemetry)
            try:
                from wo033.agent.runner import get_app
                session_id = uuid.uuid4().hex
                result = await run_diagnosis(runtime, query, session_id=session_id,
                    device_id=device_id, mode='batch', trace_id=trace_id,
                    query_metadata=metadata, scenario=scenario)
                raw_output = result.get('output', {})
                draft = None
                if result['status'] == 'WAITING_REVIEW':
                    snapshot = await get_app(runtime, 'batch', 'none').aget_state(
                        {'configurable': {'thread_id': session_id}})
                    draft = snapshot.values.get('diagnosis')
                output = raw_output.get('diagnosis', raw_output)
                state = result.get('state', {})
                span.set_attribute('quality.no_evidence', not bool(output.get('evidence_sources')))
                span.set_attribute('quality.safety_veto', bool(state.get('review_required')))
                span.set_attribute('execution.status', result['status'])
                span.set_attribute('output.summary', redact(output))
                return {'trace_id': trace_id, 'mode': mode, 'runtime': info,
                        'status': result['status'], 'output': output,
                        'draft_diagnosis': draft, 'dispatch_allowed': False,
                        'interrupt': result.get('interrupt'), 'state': state,
                        'legacy_summary': result.get('summary', {})}
            finally:
                _active.reset(token)

    def create_workorder(self, diagnosis, actor):
        from wo034.common.rbac import Actor
        from wo034.orchestrator.runtime import Runtime
        from .evaluation import validate_output
        problems = validate_output(diagnosis)
        if problems:
            raise ValueError('; '.join(problems))
        if actor['role'] != 'supervisor':
            raise PermissionError('supervisor required')
        if self.workorders is None:
            self.workorders = Runtime(base_dir=self.directory / 'business')
        with self.telemetry.tracer.start_as_current_span('workorder.create.pending_approval') as span:
            result = self.workorders.workorders.create_from_diagnosis(
                diagnosis, Actor(actor['id'], actor['id'], actor['role'], '华东'), site_id='华东')
            span.set_attribute('workorder.id', result['workorder']['workorder_id'])
            return result
