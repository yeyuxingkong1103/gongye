# 1-设计

工单 Schema 与状态机设计：状态流转 created→dispatched→accepted→in_progress→completed→verified→archived，高风险/低置信度（<0.85）在 verified→archived 前必须专家审核。

