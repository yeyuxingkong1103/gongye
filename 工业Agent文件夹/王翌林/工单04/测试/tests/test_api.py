"""HTTP契约、安全边界及业务闭环回归。"""
import hashlib
import hmac
import importlib
import json
import time
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path,monkeypatch):
    monkeypatch.setenv('WO04_DATABASE_URL','sqlite:///'+str(tmp_path/'test.db'))
    monkeypatch.setenv('WO04_DEMO_PASSWORD','LocalTest-Password-2026')
    monkeypatch.setenv('WO04_ENV','demo')
    monkeypatch.setenv('WO04_MODE','mock')
    monkeypatch.setenv('WO04_WEBHOOK_SECRET','test-secret-'*4)
    import wo04.api as module
    module = importlib.reload(module)
    with TestClient(module.app) as value:
        yield value


def auth(client,name='operator'):
    response = client.post('/api/auth/login',json={'username':name,'password':'LocalTest-Password-2026'})
    assert response.status_code==200
    return {'Authorization':'Bearer '+response.json()['access_token']}


def operation(request='r1'):
    return {'equipment_id':'PUMP-A-023','description':'ERR04 KM1轴承温升异常','request_id':request}


def test_closed_loop(client):
    headers = auth(client)
    body = operation()
    diagnosis = client.post('/api/diagnose',json=body,headers=headers)
    assert diagnosis.status_code==200
    assert diagnosis.json()['mock'] is True
    assert [x['node'] for x in diagnosis.json()['trace']]==['safety','inference']
    assert client.post('/api/diagnose',json=body,headers=headers).json()==diagnosis.json()
    order = client.post('/api/workorders',json=body,headers=headers).json()
    assert client.post('/api/workorders',json=body,headers=headers).json()['id']==order['id']
    url = '/api/workorders/'+order['id']
    assert client.post(url+'/review',json={'approved':True,'comment':'检查'},headers=headers).status_code==403
    assert client.post(url+'/feedback',json={'result':'隔离能源后更换轴承'},headers=headers).status_code==200
    expert = auth(client,'expert')
    assert client.post(url+'/review',json={'approved':True,'comment':'已核验'},headers=expert).json()['status']=='approved'
    assert client.post(url+'/feedback',json={'result':'再次修改'},headers=headers).status_code==409
    assert client.get(url,headers=auth(client,'other')).status_code==403


def test_auth_and_logout(client):
    assert client.get('/api/me').status_code==401
    assert client.post('/api/auth/login',json={'username':'operator','password':'wrong'}).status_code==401
    headers = auth(client)
    assert client.post('/api/auth/logout',headers=headers).status_code==200
    assert client.get('/api/me',headers=headers).status_code==401


def test_scope_idempotency_validation(client):
    headers = auth(client)
    body = operation()
    assert client.post('/api/workorders',json=body,headers=headers).status_code==200
    body['description']='different'
    assert client.post('/api/workorders',json=body,headers=headers).status_code==409
    body['equipment_id']='PUMP-B-001'
    assert client.post('/api/diagnose',json=body,headers=headers).status_code==403
    body['description']=''
    assert client.post('/api/diagnose',json=body,headers=headers).status_code==422
    assert client.get('/api/workorders',headers=auth(client,'other')).json()==[]
    assert client.get('/metrics',headers=headers).status_code==403
    assert client.get('/metrics',headers=auth(client,'expert')).status_code==200


def test_model_failure_not_mock(client,monkeypatch):
    headers = auth(client)
    monkeypatch.setenv('WO04_MODE','vllm')
    monkeypatch.setenv('WO04_MODEL_URL','https://8.8.8.8/v1')
    assert client.post('/api/diagnose',json=operation(),headers=headers).status_code==503


def test_webhook(client):
    raw = json.dumps({'event_id':'event-1','status':'done'}).encode()
    stamp = str(int(time.time()))
    signature = hmac.new(('test-secret-'*4).encode(),stamp.encode()+b'.'+raw,hashlib.sha256).hexdigest()
    headers = {'X-Timestamp':stamp,'X-Signature':signature,'Content-Type':'application/json'}
    assert client.post('/api/webhooks/eam',content=raw).status_code==401
    assert client.post('/api/webhooks/eam',content=raw,headers=headers).json()['duplicate'] is False
    result = client.post('/api/webhooks/eam',content=raw,headers=headers).json()
    assert result['duplicate'] is True
    assert result['applied_to_business'] is False
    headers['X-Timestamp']='0'
    assert client.post('/api/webhooks/eam',content=raw,headers=headers).status_code==401


def test_web_contract(client):
    assert client.get('/').status_code==200
    assert client.get('/app.js').status_code==200
    assert client.get('/styles.css').status_code==200
    assert client.get('/openapi.json').json()['info']['version']=='0.4.0'
    assert client.get('/health').json()['production_accepted'] is False


def test_database_default_independent_of_cwd(tmp_path,monkeypatch):
    """替换连接避免访问真实数据库，只验证默认路径与显式配置优先级。"""
    from pathlib import Path
    import sqlite3
    from wo04.store import Store
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('WO04_DATABASE_URL',raising=False)
    monkeypatch.delenv('WO04_DEMO_PASSWORD',raising=False)
    monkeypatch.setenv('WO04_ENV','demo')
    monkeypatch.setattr(Store,'connect',lambda self: sqlite3.connect(tmp_path/'isolated.db'))
    expected = Path(__file__).resolve().parents[2]/'var/wo04.db'
    assert Path(Store().path)==expected
    explicit = tmp_path/'explicit.db'
    monkeypatch.setenv('WO04_DATABASE_URL','sqlite:///'+str(explicit))
    assert Path(Store().path)==explicit
