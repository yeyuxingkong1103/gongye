import asyncio
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from wo05.api import create_app
from wo05.telemetry import Telemetry


def test_trace_parent_and_alerts(tmp_path):
    t = Telemetry(tmp_path / 'spans.sqlite')
    with t.tracer.start_as_current_span('root') as root:
        trace = f'{root.get_span_context().trace_id:032x}'
        with t.tracer.start_as_current_span('rag') as child:
            child.set_attribute('quality.no_evidence', True)
    rows = t.store.query(trace)
    assert len(trace) == 32 and len(rows) == 2
    assert next(r for r in rows if r['name'] == 'rag')['parent_id'] == f'{root.get_span_context().span_id:016x}'
    assert t.store.alerts()[0]['type'] == 'NO_EVIDENCE'
    t.close()


def test_concurrent_traces(tmp_path):
    t = Telemetry(tmp_path / 'spans.sqlite')
    def run(i):
        with t.tracer.start_as_current_span('request'):
            with t.tracer.start_as_current_span('node'):
                pass
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(run, range(30)))
    rows = t.store.query()
    assert len(rows) == 60
    assert len({r['trace_id'] for r in rows}) == 30
    t.close()


def test_api_auth_evidence_and_rbac(tmp_path):
    app = create_app(tmp_path, {'expert-token': {'id': 'E1', 'role': 'expert'}, 'user-token': {'id': 'U1', 'role': 'user'}})
    c = TestClient(app)
    assert c.get('/api/traces').status_code == 401
    assert c.get('/health').json()['production_accepted'] is False
    assert '工业诊断' in c.get('/').text
    h = {'Authorization': 'Bearer expert-token'}
    bad = {'category': 'HALLUCINATION', 'priority': 'P1', 'trace_id': 'missing', 'evidence': {'test_id': 'TC04'}}
    assert c.post('/api/badcases', headers=h, json=bad).status_code == 422
    with app.state.telemetry.tracer.start_as_current_span('test') as span:
        bad['trace_id'] = f'{span.get_span_context().trace_id:032x}'
    result = c.post('/api/badcases', headers=h, json=bad)
    assert result.status_code == 201
    identity = result.json()['id']
    assert c.post(f'/api/badcases/{identity}/transition', headers={'Authorization': 'Bearer user-token'}, json={'status':'ANALYZED','evidence':{'analysis':'test'}}).status_code == 403
    assert c.post(f'/api/badcases/{identity}/transition', headers=h, json={'status':'CLOSED','evidence':{'reason':'skip'}}).status_code == 422


def test_actual_agent_bridge(tmp_path):
    from wo05.business import DiagnosisService
    t = Telemetry(tmp_path / 'spans.sqlite')
    s = DiagnosisService(t, tmp_path)
    result = asyncio.run(s.diagnose('港口起重机变频器ERR04过热，如何安全处理？', 'CRANE-001', {'fault_code':'ERR04'}))
    rows = t.store.query(result['trace_id'])
    assert len(rows) >= 5
    assert any(r['name'] == 'rag' for r in rows)
    assert any(r['name'] == 'scada' for r in rows)
    assert any(r['name'] == 'reason' for r in rows)
    assert result['mode'] == 'contract'
    assert result['runtime']['llm']['backend'] == 'mock'
    assert result['status'] in ('COMPLETED','WAITING_REVIEW','NEEDS_REVIEW','PENDING_REVIEW','SUCCESS') or result['output']
    if result['status'] == 'WAITING_REVIEW':
        assert result['draft_diagnosis']
        assert not result['dispatch_allowed']


def test_review_requires_real_boolean(tmp_path):
    app = create_app(tmp_path, {'t': {'id':'E','role':'expert'}})
    response = TestClient(app).post('/api/feedback/missing/review',headers={'Authorization':'Bearer t'},json={'approved':'false'})
    assert response.status_code == 422


def test_low_confidence_cannot_create_workorder(tmp_path):
    import pytest
    from wo05.business import DiagnosisService
    t = Telemetry(tmp_path/'spans.sqlite')
    service = DiagnosisService(t,tmp_path)
    with pytest.raises(ValueError):
        service.create_workorder({'confidence_score':0.2}, {'id':'S','role':'supervisor'})
    assert service.workorders is None
