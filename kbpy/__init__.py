# -*- coding: utf-8 -*-
"""kbpy —— 本地知识库（Python 实现，对齐 kb-module 的 Pascal 版语义）

模块划分
--------
  util      配置解析(JSONC) / 编码识别 / 目录扫描 / 过滤规则
  tokenize  中文 bigram 分词（与 wxkb.pas 的 KbTokenize 逐字对齐）
  chunk     切块（对齐 KbChunkText，并修掉超长块问题）
  store     SQLite + FTS5 + array 倒排（流式写、紧凑读）
  build     建库流程编排（扫描 / 增量 / 进度 / 统计）
  search    BM25 / FTS5 / 混合检索
  cli       命令行入口

版本：0.1
"""
__version__ = '0.1'
