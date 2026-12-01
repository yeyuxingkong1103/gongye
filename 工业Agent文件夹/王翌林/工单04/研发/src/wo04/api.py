"""HTTP JSON接口与同源PWA入口。"""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .store import Store
from .diagnosis import DiagnosisGraph

app = FastAPI(title='工单04 工业诊断Agent',version='0.4.0')
store = Store()
graph = DiagnosisGraph()
bearer = HTTPBearer(auto_error=False)
counts = {'requests':0,'errors':0}


class Login(BaseModel):
    """登录请求约束，密码不回传到响应。"""
    username: str = Field(min_length=1,max_length=80)
    password: str = Field(min_length=1,max_length=200)


class Operation(BaseModel):
    """诊断与建单共享输入及幂等请求标识。"""
    equipment_id: str = Field(min_length=1,max_length=100)
    description: str = Field(min_length=1,max_length=10000)
    request_id: str = Field(min_length=1,max_length=100)


class Feedback(BaseModel):
    """现场反馈内容，由服务端约束工单状态。"""
    result: str = Field(min_length=1,max_length=4000)


class Review(BaseModel):
    """专家审核决定与意见，不接收客户端自报身份。"""
    approved: bool
    comment: str = Field(min_length=1,max_length=4000)


def identity(auth: HTTPAuthorizationCredentials = Depends(bearer)):
    if not auth:
        raise HTTPException(401,'需要Bearer令牌')
    return store.identity(auth.credentials)


@app.middleware('http')
async def observe(request, call_next):
    counts['requests'] += 1
    response = await call_next(request)
    counts['errors'] += int(response.status_code >= 500)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Cache-Control'] = 'no-store' if request.url.path.startswith('/api') else 'no-cache'
    return response


@app.get('/health')
def health():
    with store.connect() as db:
        db.execute('SELECT 1')
    return {'status':'ok','mode':os.getenv('WO04_MODE','mock'),'production_accepted':False}


@app.get('/api/version')
def version():
    return {'version':'0.4.0','model_mode':os.getenv('WO04_MODE','mock'),'production_accepted':False}


@app.post('/api/auth/login')
def login(body: Login):
    return store.login(body.username,body.password)


@app.get('/api/me')
def me(user=Depends(identity)):
    return {**user,'id':user['username']}


@app.post('/api/auth/logout')
def logout(auth: HTTPAuthorizationCredentials=Depends(bearer),user=Depends(identity)):
    with store.connect() as db:
        db.execute('DELETE FROM sessions WHERE token=?',(hashlib.sha256(auth.credentials.encode()).hexdigest(),))
    return {'logged_out':True}


@app.post('/api/diagnose')
def diagnose(body: Operation,user=Depends(identity)):
    store.allowed(user,body.equipment_id)
    payload = body.model_dump_json()
    with store.connect() as db:
        previous = db.execute('SELECT * FROM diagnoses WHERE username=? AND request=?',(user['username'],body.request_id)).fetchone()
    if previous:
        if previous['input'] != payload:
            raise HTTPException(409,'请求标识已绑定不同内容')
        return json.loads(previous['body'])
    result = {**graph.run(body.equipment_id,body.description),'request_id':body.request_id}
    with store.connect() as db:
        db.execute('INSERT OR IGNORE INTO diagnoses VALUES(?,?,?,?)',(user['username'],body.request_id,payload,json.dumps(result,ensure_ascii=False)))
        existing = db.execute('SELECT * FROM diagnoses WHERE username=? AND request=?',(user['username'],body.request_id)).fetchone()
        if existing['input'] != payload:
            raise HTTPException(409,'请求标识冲突')
    return json.loads(existing['body'])


@app.get('/api/workorders')
def orders(user=Depends(identity)):
    with store.connect() as db:
        rows = db.execute('SELECT body FROM orders WHERE base=? ORDER BY rowid DESC',(user['base'],)).fetchall()
    items = [json.loads(row['body']) for row in rows]
    return [item for item in items if user['equipment']=='*' or item['equipment_id']==user['equipment']]


@app.post('/api/workorders')
def create(body: Operation,user=Depends(identity)):
    store.allowed(user,body.equipment_id)
    item = {**body.model_dump(),'id':'WO-'+secrets.token_hex(8),'status':'pending','created_at':datetime.now(timezone.utc).isoformat()}
    with store.connect() as db:
        db.execute('INSERT OR IGNORE INTO orders VALUES(?,?,?,?,?,?)',(item['id'],user['username'],user['base'],body.equipment_id,body.request_id,json.dumps(item,ensure_ascii=False)))
        row = db.execute('SELECT body FROM orders WHERE username=? AND request=?',(user['username'],body.request_id)).fetchone()
    saved = json.loads(row['body'])
    if any(saved[key] != getattr(body,key) for key in ('equipment_id','description')):
        raise HTTPException(409,'请求标识已绑定不同内容')
    return saved


@app.get('/api/workorders/{order_id}')
def detail(order_id: str,user=Depends(identity)):
    return store.order(user,order_id)


@app.post('/api/workorders/{order_id}/feedback')
def feedback(order_id: str,body: Feedback,user=Depends(identity)):
    item = store.order(user,order_id)
    if item['status'] == 'approved':
        raise HTTPException(409,'已审核工单不可修改')
    item.update(feedback=body.result,status='pending_review')
    store.update(item)
    return item


@app.post('/api/workorders/{order_id}/review')
def review(order_id: str,body: Review,user=Depends(identity)):
    if user['role'] != 'expert':
        raise HTTPException(403,'仅专家可审核')
    item = store.order(user,order_id)
    if item['status'] != 'pending_review':
        raise HTTPException(409,'工单尚未反馈或已审核')
    item.update(status='approved' if body.approved else 'rejected',review_comment=body.comment,reviewer=user['username'])
    store.update(item)
    return item


@app.get('/api/spares')
def spares(user=Depends(identity)):
    return [{'id':'DEMO-6205','name':'【演示库存】深沟球轴承','model':'6205-2RS','stock':0,'mock':True}]


@app.post('/api/webhooks/eam')
async def webhook(request: Request):
    secret = os.getenv('WO04_WEBHOOK_SECRET','')
    if len(secret)<32:
        raise HTTPException(503,'Webhook密钥未配置')
    raw = await request.body()
    if len(raw)>65536:
        raise HTTPException(413,'请求过大')
    stamp = request.headers.get('X-Timestamp','')
    try:
        if abs(time.time()-int(stamp))>300:
            raise ValueError()
    except ValueError:
        raise HTTPException(401,'时间戳失效')
    expected = hmac.new(secret.encode(),stamp.encode()+b'.'+raw,hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected,request.headers.get('X-Signature','')):
        raise HTTPException(401,'签名错误')
    try:
        value = json.loads(raw)
        event = value['event_id']
        if not isinstance(event,str) or not 1<=len(event)<=100:
            raise ValueError()
    except (ValueError,KeyError,TypeError):
        raise HTTPException(422,'需要event_id JSON事件')
    with store.connect() as db:
        old = db.execute('SELECT body FROM events WHERE id=?',(event,)).fetchone()
        text = raw.decode()
        if old and old['body'] != text:
            raise HTTPException(409,'事件冲突')
        db.execute('INSERT OR IGNORE INTO events VALUES(?,?)',(event,text))
    return {'accepted':True,'duplicate':bool(old),'applied_to_business':False}


@app.get('/metrics',response_class=PlainTextResponse)
def metrics(user=Depends(identity)):
    if user['role'] != 'expert':
        raise HTTPException(403,'无监控权限')
    return '\n'.join(f'wo04_{key}_total {value}' for key,value in counts.items())+'\n'


# 静态资源锚定研发目录，不依赖服务启动时的工作目录。
web = Path(__file__).resolve().parents[2] / 'web'
app.mount('/',StaticFiles(directory=web,html=True),name='web')
