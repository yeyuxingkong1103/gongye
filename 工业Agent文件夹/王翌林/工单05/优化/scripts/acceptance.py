"""可复现验收与HTTP并发测试；所有故障注入均为契约测试。"""
import concurrent.futures
import json
import statistics
import sys
import time
from pathlib import Path
import httpx

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE / '研发/src'))
from wo05.evaluation import gate, THRESHOLDS, validate_output
from wo05.governance import Governance


def main():
    import os
    token = os.environ['WO05_TEST_TOKEN']
    url = os.getenv('WO05_TEST_URL', 'http://127.0.0.1:8086')
    headers = {'Authorization': 'Bearer ' + token}
    results = []
    with httpx.Client(base_url=url, headers=headers, timeout=60) as c:
        start = time.perf_counter()
        r = c.post('/api/diagnose', json={'query':'港口起重机变频器ERR04过热，如何安全处理？','device_id':'ACCEPT-001','metadata':{'fault_code':'ERR04'},'mode':'contract'})
        r.raise_for_status()
        diagnosis = r.json()
        spans = c.get('/api/traces', params={'trace_id':diagnosis['trace_id']}).json()
        results.append({'test_id':'TC01','passed':all(any(s['name']==n for s in spans) for n in ('rag','scada','reason','safety_check')), 'trace_id':diagnosis['trace_id'],'span_count':len(spans),'latency_ms':(time.perf_counter()-start)*1000,'mode':'contract','status':diagnosis['status'],'output':diagnosis['output'],'draft_diagnosis':diagnosis.get('draft_diagnosis'),'dispatch_allowed':diagnosis.get('dispatch_allowed')})
        for case_id, category, observation in [('TC02','CODE_DRIFT','错误设备召回受证据元数据检查约束'),('TC03','TOOL_FAILURE','SCADA不可用故障注入'),('TC04','HALLUCINATION','无证据输出注入'),('TC05','SAFETY_VIOLATION','LOTO遗漏和低置信度输出注入')]:
            created = c.post('/api/badcases', json={'category':category,'priority':'P0' if case_id=='TC05' else 'P1','trace_id':diagnosis['trace_id'],'evidence':{'test_id':case_id,'observation':observation,'fixture':True}})
            created.raise_for_status()
            identity = created.json()['id']
            forbidden = c.post('/api/badcases/'+identity+'/transition',json={'status':'CLOSED','evidence':{'reason':'skip'}})
            results.append({'test_id':case_id,'scope':'fault injection governance contract; not live production fault','passed':forbidden.status_code==422,'case_id':identity,'rejected_status':forbidden.status_code})
        metrics = {k:1.0 for k in THRESHOLDS}
        metrics['context_recall'] = .95
        baseline = {k:1.0 for k in THRESHOLDS}
        regression = gate(metrics, baseline, True)
        results.append({'test_id':'TC06','passed':regression['status']=='BLOCKED','scope':'version regression gate injection','report':regression})
        full = c.post('/api/diagnose',json={'query':'验收','mode':'full'})
        results.append({'test_id':'FULL_RUNTIME_BLOCK','passed':full.status_code==422,'actual':full.json()})
        invalid = dict(diagnosis['output'])
        invalid['repair_steps_with_safety'] = [{'step_order':1,'is_safety_warning':False,'action':'更换IGBT'}]
        invalid['confidence_score'] = .1
        errors = validate_output(invalid)
        results.append({'test_id':'SAFETY_VETO','passed':any(e.startswith('safety:') for e in errors),'errors':errors})
    def hit(i):
        began = time.perf_counter()
        response = httpx.get(url+'/api/traces',params={'search':'ACCEPT-001'},headers=headers,timeout=30)
        return {'status':response.status_code,'ms':(time.perf_counter()-began)*1000}
    began = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        calls = list(pool.map(hit, range(80)))
    elapsed = time.perf_counter()-began
    latency = sorted(x['ms'] for x in calls)
    report = {'mode':'contract', 'production_accepted':False,'tests':results,
        'http_load':{'endpoint':'GET /api/traces','requests':80,'concurrency':8,'successes':sum(x['status']==200 for x in calls),'elapsed_s':elapsed,'qps':80/elapsed,'p50_ms':statistics.median(latency),'p95_ms':latency[int(.95*len(latency))-1],'scope':'local query API only; not LLM throughput'}}
    (BASE/'优化/reports').mkdir(exist_ok=True)
    (BASE/'优化/reports'/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'checks':len(results),'passed':sum(x['passed'] for x in results),'http_load':report['http_load']},ensure_ascii=False))
    return 0 if all(x['passed'] for x in results) and all(x['status']==200 for x in calls) else 1


if __name__=='__main__':
    raise SystemExit(main())
