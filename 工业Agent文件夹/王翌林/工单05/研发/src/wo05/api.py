import json
import os
import secrets
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBearer
from pydantic import BaseModel, Field
from .telemetry import Telemetry
from .business import DiagnosisService

BASE = Path(__file__).resolve().parents[2]


class DiagnoseRequest(BaseModel):
    query: str = Field(min_length=1, max_length=10000)
    device_id: str = ''
    metadata: dict = Field(default_factory=dict)
    mode: str = 'contract'
    scenario: str | None = None


class CaseRequest(BaseModel):
    category: str
    priority: str
    trace_id: str
    evidence: dict


class ReviewRequest(BaseModel):
    approved: bool = Field(strict=True)


class Transition(BaseModel):
    status: str
    evidence: dict


def create_app(directory=None, accounts=None):
    from .governance import Governance
    directory = Path(directory or os.getenv('WO05_RUNTIME_DIR', BASE.parent / 'runtime'))
    telemetry = Telemetry(directory / 'spans.sqlite')
    governance = Governance(directory / 'governance.sqlite')
    service = DiagnosisService(telemetry, directory)
    app = FastAPI(title='工单05 全链路质量治理', version='1.0.0')
    app.state.telemetry = telemetry
    app.state.governance = governance
    app.state.service = service
    bearer = HTTPBearer(auto_error=False)
    configured = accounts if accounts is not None else json.loads(os.getenv('WO05_ACCOUNTS', '{}'))

    def actor(credentials=Depends(bearer)):
        if credentials:
            for token, identity in configured.items():
                if secrets.compare_digest(token, credentials.credentials):
                    return identity
        raise HTTPException(401, '请使用已配置的访问令牌')

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse({'detail': str(exc)}, status_code=422)

    @app.exception_handler(PermissionError)
    async def forbidden(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse({'detail': str(exc)}, status_code=403)

    @app.get('/health')
    def health():
        return {'status': 'ok', 'production_accepted': False, 'default_mode': 'contract'}

    @app.get('/', response_class=HTMLResponse)
    def index():
        return (BASE / 'web' / 'index.html').read_text(encoding='utf-8')

    @app.post('/api/diagnose')
    async def diagnose(body: DiagnoseRequest, identity=Depends(actor)):
        return await service.diagnose(body.query, body.device_id, body.metadata, body.mode, body.scenario)

    @app.get('/api/traces')
    def traces(trace_id: str = '', search: str = '', identity=Depends(actor)):
        return telemetry.store.query(trace_id, search)

    @app.get('/api/alerts')
    def alerts(identity=Depends(actor)):
        return telemetry.store.alerts()

    @app.get('/api/badcases')
    def cases(identity=Depends(actor)):
        return governance.list_cases()

    @app.post('/api/badcases', status_code=201)
    def create_case(body: CaseRequest, identity=Depends(actor)):
        if not telemetry.store.query(body.trace_id):
            raise ValueError('Trace不存在，不能创建无原始证据Badcase')
        return governance.create_case(**body.model_dump())

    @app.post('/api/badcases/{case_id}/transition')
    def transition(case_id: str, body: Transition, identity=Depends(actor)):
        if identity['role'] not in ('expert', 'supervisor', 'admin'):
            raise PermissionError('需要治理角色')
        return governance.transition(case_id, body.status, identity, body.evidence)

    @app.post('/api/workorders')
    def workorder(body: dict, identity=Depends(actor)):
        return service.create_workorder(body, identity)

    @app.post('/api/feedback', status_code=201)
    def feedback(body: dict, identity=Depends(actor)):
        return governance.submit_feedback(body, identity)

    @app.post('/api/feedback/{feedback_id}/review')
    def review(feedback_id: str, body: ReviewRequest, identity=Depends(actor)):
        return governance.review_feedback(feedback_id, identity, body.approved)

    @app.post('/api/feedback/{feedback_id}/candidate')
    def candidate(feedback_id: str, identity=Depends(actor)):
        if identity['role'] not in ('expert', 'admin'):
            raise PermissionError('expert required')
        return governance.candidate(feedback_id)

    return app


app = create_app()
