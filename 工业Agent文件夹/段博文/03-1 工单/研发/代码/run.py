# -*- coding: utf-8 -*-
"""PyCharm 直接运行入口（无需配置模块参数）。"""
from kb_engine.pipeline import KnowledgePipeline

if __name__ == "__main__":
    result = KnowledgePipeline().run()
    print("知识工程流水线完成：", result)
