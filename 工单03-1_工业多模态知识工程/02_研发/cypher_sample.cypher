// 工单03-1 故障知识图谱导入脚本（MOCK数据，来源可追溯）
MERGE (d:Device {name:'DEV-ERR04-01'}) SET d.source='50个故障案例库.md';
MERGE (c:Component {name:'U1'}) SET c.source='50个故障案例库.md';
MERGE (d)-[:HAS_COMPONENT]->(c);
MERGE (f:Fault {code:'ERR04'}) SET f.symptom='过流报警', f.source='50个故障案例库.md';
MERGE (c)-[:EXHIBITS]->(f);
MERGE (r:RootCause {name:'IGBT模块击穿'}) SET r.source='50个故障案例库.md';
MERGE (f)-[:CAUSED_BY]->(r);
MERGE (s:SparePart {code:'SP-INV-IGBT-03'}) SET s.source='50个故障案例库.md';
MERGE (r)-[:REPLACED_BY]->(s);

MERGE (d:Device {name:'DEV-KM-02'}) SET d.source='50个故障案例库.md';
MERGE (c:Component {name:'KM1'}) SET c.source='50个故障案例库.md';
MERGE (d)-[:HAS_COMPONENT]->(c);
MERGE (f:Fault {code:'ERR12'}) SET f.symptom='电机无法启动', f.source='50个故障案例库.md';
MERGE (c)-[:EXHIBITS]->(f);
MERGE (r:RootCause {name:'接触器触点烧蚀'}) SET r.source='50个故障案例库.md';
MERGE (f)-[:CAUSED_BY]->(r);
MERGE (s:SparePart {code:'SP-KM-220V'}) SET s.source='50个故障案例库.md';
MERGE (r)-[:REPLACED_BY]->(s);

// 查询案例：按故障码查完整链路
MATCH (d:Device)-[:HAS_COMPONENT]->(c:Component)-[:EXHIBITS]->(f:Fault {code:'ERR04'})-[:CAUSED_BY]->(r:RootCause)-[:REPLACED_BY]->(s:SparePart) RETURN d.name,c.name,f.code,r.name,s.code;
// 查询案例：查某设备所有故障
MATCH (d:Device {name:'DEV-ERR04-01'})-[:HAS_COMPONENT]->(c:Component)-[:EXHIBITS]->(f:Fault) RETURN c.name,f.code,f.symptom;
// 查询案例：按备件反查适用故障
MATCH (s:SparePart {code:'SP-INV-IGBT-03'})<-[:REPLACED_BY]-(r:RootCause)<-[:CAUSED_BY]-(f:Fault) RETURN r.name,f.code;
