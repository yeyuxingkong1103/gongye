# 1-设计

MVP 最小闭环设计（见本工单 README）：离线建库链路（挂载→固定切块→向量化→入库）+ 在线问答链路（提问→Dense Top-3→简单 Prompt 生成→白盒观测）；基线技术栈固定为 RecursiveCharacterTextSplitter(500/50)、BGE-large-zh、HNSW、Dense-only、简单 Prompt，不做任何工业增强。

