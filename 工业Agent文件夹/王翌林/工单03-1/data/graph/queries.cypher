// 验收查询案例（参数：$fault_code / $component / $part_no）

// ---- Q1_故障五元组 ----MATCH (d:Device)-[:CONTAINS]->(c:Component)-[:OCCURS_ON]->(f:FaultCode)
      -[:CAUSED_BY]->(cause:Cause)-[:FIXED_BY]->(m:Measure)-[:REQUIRES_PART]->(s:Spare)
WHERE f.code = $fault_code
RETURN d.name AS device, c.name AS component, f.code AS fault_code,
       cause.name AS root_cause, m.name AS measure, s.name AS spare, s.part_no AS part_no

// ---- Q2_根因与证据 ----MATCH (f:FaultCode {code: $fault_code})-[r:CAUSED_BY]->(c:Cause)
RETURN c.name AS cause, c.status AS status, r.evidence AS evidence
ORDER BY status

// ---- Q3_安全规程 ----MATCH (f:FaultCode {code: $fault_code})-[r:GOVERNED_BY]->(s:SafetyRule)
RETURN s.name AS safety_rule, r.evidence AS evidence

// ---- Q4_部件关联故障 ----MATCH (c:Component)-[:OCCURS_ON]->(f:FaultCode)
WHERE c.name CONTAINS $component
RETURN DISTINCT f.code AS fault_code, f.title AS title

// ---- Q5_备件影响面 ----MATCH (m:Measure)-[:REQUIRES_PART]->(s:Spare {part_no: $part_no})<-[:REQUIRES_PART]-(m2)
MATCH (cause:Cause)-[:FIXED_BY]->(m2)<-[:CAUSED_BY]-(f:FaultCode)
RETURN DISTINCT f.code AS fault_code, cause.name AS cause, m2.name AS measure

// ---- Q6_全路径溯源 ----MATCH path = (d:Device)-[:CONTAINS]->(c:Component)-[:OCCURS_ON]->(f:FaultCode)
      -[:CAUSED_BY]->(cause:Cause)-[:FIXED_BY]->(m:Measure)-[:REQUIRES_PART]->(s:Spare)
WHERE f.code = $fault_code
RETURN path, [r IN relationships(path) | r.evidence] AS evidences
