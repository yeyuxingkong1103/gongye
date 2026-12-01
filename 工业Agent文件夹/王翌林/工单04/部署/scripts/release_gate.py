"""上线证据门禁；不代替人工审批，不执行部署。"""
import argparse
import json
from pathlib import Path


class ReleaseGate:
    """按真实验收证据阻断不满足条件的生产发布。"""

    def check(self, path):
        """只检查并输出缺项，不启动服务或执行发布。"""
        evidence = json.loads(Path(path).read_text(encoding='utf-8'))
        required = ['previous_workorders_accepted','security_accepted','quality_accepted','restore_accepted','real_integration_accepted','offline_container_accepted','human_approved']
        failures = [key for key in required if evidence.get(key) is not True]
        performance = evidence.get('performance',{})
        if performance.get('same_hardware_data_load') is not True or performance.get('mock') is not False:
            failures.append('真实同硬件同数据同负载性能证据')
        baseline = performance.get('baseline_qps',0)
        candidate = performance.get('candidate_qps',0)
        if not isinstance(baseline,(int,float)) or not isinstance(candidate,(int,float)) or baseline<=0 or candidate/baseline<3.2:
            failures.append('吞吐提升未达到3.2倍')
        for key in ['git_sha','tag','model_revision','knowledge_version','prompt_version','raw_performance_report']:
            if not evidence.get(key):
                failures.append(key)
        print(json.dumps({'allowed':not failures,'failures':failures,'deployment_executed':False},ensure_ascii=False,indent=2))
        return 1 if failures else 0


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('evidence')
    raise SystemExit(ReleaseGate().check(parser.parse_args().evidence))
