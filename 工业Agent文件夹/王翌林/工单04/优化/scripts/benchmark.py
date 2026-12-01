"""同负载HTTP基准；仅工程链路，不代表模型性能。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import statistics
import time
import uuid
import httpx


class Benchmark:
    """测量HTTP工程链路，不将Mock吞吐解释为模型性能。"""

    def run(self, args):
        """使用明确提供的既有账号密码测量并输出报告。"""
        password = os.environ['WO04_DEMO_PASSWORD']
        with httpx.Client(base_url=args.url,timeout=60,trust_env=False) as client:
            response = client.post('/api/auth/login',json={'username':'operator','password':password})
            response.raise_for_status()
            headers = {'Authorization':'Bearer '+response.json()['access_token']}
            def one(index):
                start = time.perf_counter()
                try:
                    result = client.post('/api/diagnose',headers=headers,json={'equipment_id':'PUMP-A-023','description':'ERR04 KM1轴承振动温升','request_id':str(uuid.uuid4())})
                    return time.perf_counter()-start,result.status_code==200,bool(result.json().get('mock'))
                except (httpx.HTTPError,ValueError):
                    return time.perf_counter()-start,False,False
            start = time.perf_counter()
            with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
                results = list(pool.map(one,range(args.requests)))
            elapsed = time.perf_counter()-start
            client.post('/api/auth/logout',headers=headers)
        values = sorted(row[0]*1000 for row in results)
        passed = sum(row[1] for row in results)
        report = {'kind':'http_engineering_only','requests':args.requests,'concurrency':args.concurrency,'success':passed,'errors':args.requests-passed,'mock':any(row[2] for row in results),'elapsed_seconds':elapsed,'qps':passed/elapsed,'p50_ms':statistics.median(values),'p95_ms':values[min(len(values)-1,int(len(values)*.95))],'model_speedup':None,'production_accepted':False}
        Path(args.output).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False))
        return 0 if passed==args.requests else 1


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url',default='http://127.0.0.1:8084')
    parser.add_argument('--requests',type=int,default=100)
    parser.add_argument('--concurrency',type=int,default=10)
    parser.add_argument('--output',default=str(Path(__file__).resolve().parents[1]/'reports/benchmark.json'))
    args = parser.parse_args()
    if args.requests<1 or args.concurrency<1:
        parser.error('requests和concurrency必须大于0')
    raise SystemExit(Benchmark().run(args))
