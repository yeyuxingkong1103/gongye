"""SQLite持久化、认证与工单访问控制。"""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path
from fastapi import HTTPException


class Store:
    """集中管理持久化、会话及设备访问权限，不重置既有账号。"""

    def __init__(self):
        """默认数据库锚定工单根目录，显式环境配置保持优先。"""
        default = Path(__file__).resolve().parents[3] / 'var' / 'wo04.db'
        url = os.getenv('WO04_DATABASE_URL', 'sqlite:///' + str(default))
        if not url.startswith('sqlite:///'):
            raise RuntimeError('本地服务仅支持SQLite；PostgreSQL迁移未经验证，禁止据此上线')
        self.path = url.removeprefix('sqlite:///')
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY,password TEXT,role TEXT,base TEXT,equipment TEXT);
            CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,username TEXT,expires REAL);
            CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,username TEXT,base TEXT,equipment TEXT,request TEXT,body TEXT,UNIQUE(username,request));
            CREATE TABLE IF NOT EXISTS diagnoses(username TEXT,request TEXT,input TEXT,body TEXT,PRIMARY KEY(username,request));
            CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,body TEXT);
            ''')
        if os.getenv('WO04_ENV', 'demo') == 'production':
            raise RuntimeError('当前版本生产验收未通过，禁止production模式启动')
        password = os.getenv('WO04_DEMO_PASSWORD')
        if password:
            for name, role, base, equipment in [('operator','operator','A','PUMP-A-023'),('expert','expert','A','*'),('other','operator','B','PUMP-B-001')]:
                with self.connect() as db:
                    db.execute('INSERT OR IGNORE INTO users VALUES(?,?,?,?,?)', (name,self.hash(password),role,base,equipment))

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA journal_mode=WAL')
        return db

    @staticmethod
    def hash(password, salt=None):
        salt = salt or secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 120000).hex()
        return salt + ':' + digest

    def login(self, username, password):
        """校验既有密码摘要，只存储会话令牌的哈希。"""
        with self.connect() as db:
            user = db.execute('SELECT * FROM users WHERE username=?',(username,)).fetchone()
            salt = user['password'].split(':')[0] if user else 'invalid'
            valid = hmac.compare_digest(self.hash(password,salt),user['password'] if user else '')
            if not valid:
                raise HTTPException(401,'用户名或密码错误')
            token = secrets.token_urlsafe(32)
            db.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),username,time.time()+3600))
        return {'access_token':token,'token_type':'bearer','expires_in':3600}

    def identity(self, token):
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self.connect() as db:
            row = db.execute('SELECT users.* FROM sessions JOIN users USING(username) WHERE token=? AND expires>?',(digest,time.time())).fetchone()
        if not row:
            raise HTTPException(401,'会话失效')
        return {key:row[key] for key in ('username','role','base','equipment')}

    @staticmethod
    def allowed(user, equipment):
        if user['equipment'] != '*' and equipment != user['equipment']:
            raise HTTPException(403,'无设备权限')
        if not equipment.startswith('PUMP-' + user['base'] + '-'):
            raise HTTPException(403,'无基地权限')

    def order(self, user, order_id):
        with self.connect() as db:
            row = db.execute('SELECT * FROM orders WHERE id=?',(order_id,)).fetchone()
        if not row:
            raise HTTPException(404,'工单不存在')
        self.allowed(user,row['equipment'])
        return json.loads(row['body'])

    def update(self, order):
        with self.connect() as db:
            db.execute('UPDATE orders SET body=? WHERE id=?',(json.dumps(order,ensure_ascii=False),order['id']))
