import asyncio
import json
from wo05.business import DiagnosisService
from wo05.telemetry import Telemetry, redact
from wo05.governance import Governance
from wo05.evaluation import validate_output


def test_scada_failure_injected_and_traced(tmp_path):
    telemetry = Telemetry(tmp_path / 'spans.sqlite')
    service = DiagnosisService(telemetry, tmp_path)
    runtime = service.get_runtime()
    async def failure(*args, **kwargs):
        raise TimeoutError('SCADA injected outage')
    # 真正注入工具边界，验证编排捕获异常而非只登记一条描述。
    runtime.scada.fetch_for_device = failure
    result = asyncio.run(service.diagnose('起重机ERR04过热如何排查', 'FAULT-001'))
    rows = telemetry.store.query(result['trace_id'])
    assert any(r['name'] == 'scada' and r['status'] == 'ERROR' for r in rows)
    assert 'SCADA injected outage' in json.dumps(result, ensure_ascii=False)
    assert any(a['type'] == 'NODE_ERROR' for a in telemetry.store.alerts())


def test_trace_large_secret_is_valid_json(tmp_path):
    value = {'token':'private-secret','gen_ai.usage.total_tokens':20000,'details':'x'*20000}
    decoded = json.loads(redact(value))
    assert decoded['token'] == '[REDACTED]'
    assert decoded['gen_ai.usage.total_tokens'] == 20000


def test_reproducible_badcase_fix_same_question(tmp_path):
    from pathlib import Path
    # 故意缺LOTO的输出fixture，不是线上Agent实际回答。
    fixture = {'fault_classification':{'device_id':'X','fault_type':'过热','fault_code':'ERR04','root_cause':[{'candidate':'待检测','status':'待验证'}]},'confidence_score':.9,'evidence_sources':[{'source':'fixture/manual','evidence_type':'KNOWLEDGE_BASE'}], 'repair_steps_with_safety':[{'step_order':1,'is_safety_warning':False,'action':'检查模块'}], 'required_spares':[], 'estimated_hours_and_level':{'estimated_hours':2,'urgency_level':'P2','assignee_skill_required':'电工'}}
    before = validate_output(fixture)
    assert before
    g = Governance(tmp_path/'gov.sqlite')
    case = g.create_case('SAFETY_VIOLATION','P0','fixture-trace',{'test_id':'TC05-LOTO','before_errors':before,'fixture':True})
    actor = {'id':'EXPERT-TEST','role':'expert'}
    g.transition(case['id'],'ANALYZED',actor,{'root_cause':'fixture遗漏安全前置步骤'})
    fixture['repair_steps_with_safety'] = [{'step_order':1,'is_safety_warning':True,'action':'停电、验电、放电、接地、挂牌、上锁后检查模块'}]
    after = validate_output(fixture)
    assert not after
    g.transition(case['id'],'FIXED',actor,{'change':'增加安全前置步骤，保留同一测试题'})
    g.transition(case['id'],'RETESTED',actor,{'test_id':'TC05-LOTO','passed':True,'errors':after})
    final = g.transition(case['id'],'CLOSED',actor,{'conclusion':'同题契约回归通过，非生产Badcase'})
    assert final['status']=='CLOSED'
    report = {'test_id':'TC05-LOTO','scope':'deliberately defective fixture, not production defect','before':before,'after':after,'case':final}
    # 写入临时目录，测试不覆盖随交付保留的历史报告。
    target = tmp_path / 'badcase_retest.json'
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
