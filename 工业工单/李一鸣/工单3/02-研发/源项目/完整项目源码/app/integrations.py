"""Explicit, opt-in HTTP adapters. No network is used by local-mock diagnosis."""

from __future__ import annotations

import asyncio
import json
import os
import time
from http.cookiejar import CookieJar
from urllib.parse import quote
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen

from app import core


class CircuitBreaker:
    def __init__(self, failures=3, cooldown=30):
        self.limit = failures
        self.cooldown = cooldown
        self.failures = 0
        self.open_until = 0

    def check(self):
        if self.open_until > time.monotonic():
            raise ConnectionError("circuit_open")

    def success(self):
        self.failures = 0
        self.open_until = 0

    def failure(self):
        self.failures += 1
        if self.failures >= self.limit:
            self.open_until = time.monotonic() + self.cooldown


async def bounded_call(function, *args, timeout=5, retries=2, backoff=0.1):
    errors = []
    for attempt in range(retries + 1):
        try:
            return {
                "ok": True,
                "data": await asyncio.wait_for(asyncio.to_thread(function, *args), timeout=timeout),
                "attempts": attempt + 1,
            }
        except Exception as exc:
            errors.append({"attempt": attempt + 1, "type": type(exc).__name__, "message": str(exc)[:180]})
            if attempt < retries:
                await asyncio.sleep(backoff * 2**attempt)
    return {
        "ok": False,
        "data": None,
        "attempts": retries + 1,
        "errors": errors,
        "data_status": "UNAVAILABLE",
    }


class ScadaClient:
    def __init__(self, base_url=None):
        self.base = (base_url or os.environ.get("SCADA_BASE_URL", "")).rstrip("/")
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))
        self.breaker = CircuitBreaker()

    def _json(self, path, method="GET", payload=None):
        self.breaker.check()
        if not self.base:
            raise ValueError("SCADA_BASE_URL未配置")
        request = Request(
            self.base + path,
            method=method,
            data=json.dumps(payload).encode() if payload else None,
            headers={"Content-Type": "application/json"},
        )
        try:
            with self.opener.open(request, timeout=5) as response:
                raw = response.read().decode("utf-8")
                try:
                    value = json.loads(raw)
                except json.JSONDecodeError:
                    value = raw
            self.breaker.success()
            return value
        except Exception:
            self.breaker.failure()
            raise

    def login(self):
        username = os.environ.get("SCADA_USERNAME", "")
        password = os.environ.get("SCADA_PASSWORD", "")
        if not username or not password:
            raise ValueError("缺少SCADA_USERNAME/SCADA_PASSWORD")
        from urllib.parse import quote

        result = self._json("/api/auth/" + quote(username, safe="") + "/" + quote(password, safe=""))
        if result is not True and str(result).lower() != "true":
            raise PermissionError("Scada-LTS认证失败")
        return {
            "username": username,
            "authenticated": True,
            "credential_storage": "environment-variable",
            "session_cookie_managed": True,
        }

    async def point(self, xid):
        login = await bounded_call(self.login, timeout=5, retries=0)
        if not login["ok"]:
            return {"xid": xid, "data_status": "UNAVAILABLE", "quality": "UNKNOWN", "call": login}
        result = await bounded_call(
            self._json, "/api/point_value/getValue/" + quote(xid, safe=""), timeout=5, retries=2
        )
        # Scada-LTS ValueToJSON has no universal quality flag in this source version.
        return {
            "xid": xid,
            "response": result.get("data"),
            "data_status": "LIVE_UNVALIDATED" if result["ok"] else "UNAVAILABLE",
            "quality": "UNKNOWN",
            "at": core.utc_now(),
            "call": result,
        }

    async def events(self, filters):
        login = await bounded_call(self.login, timeout=5, retries=0)
        if not login["ok"]:
            return login
        return await bounded_call(self._json, "/api/events/search", "POST", filters, timeout=5, retries=2)

    async def points(self, xids):
        return await asyncio.gather(*(self.point(xid) for xid in xids))


class OpenAICompatibleModel:
    def __init__(self):
        self.base = os.environ.get("OPENAI_BASE_URL", "").rstrip("/")
        self.key = os.environ.get("OPENAI_API_KEY", "")
        self.model = os.environ.get("MODEL_NAME", "")

    def generate_json(self, messages, schema):
        if not self.base or not self.model:
            raise ValueError("未配置本地推理地址/模型；禁止自动外发生产数据")
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "IndustrialDiagnosis", "strict": True, "schema": schema},
            },
        }
        request = Request(
            self.base + "/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + self.key},
            method="POST",
        )
        with urlopen(request, timeout=60) as response:
            raw = json.load(response)
        parsed = json.loads(raw["choices"][0]["message"]["content"])
        from jsonschema import validate

        validate(parsed, schema)
        return {
            "result": parsed,
            "usage": raw.get("usage"),
            "model": self.model,
            "data_status": "LIVE_MODEL_UNVALIDATED",
        }
