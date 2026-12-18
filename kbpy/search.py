# -*- coding: utf-8 -*-
"""
kbpy.search —— 纯 FTS5 检索（BM25 / 混合）

为什么不再自建 bigram 倒排
--------------------------
v2 里自己算了 BM25，需要把倒排载入内存。13.6 万块 / 260 万词条时
倒排有上亿条 posting，载入要 165 秒、3.2 GB 内存，还导致覆盖率算到 200%。
FTS5 的 bm25() 本身就是 BM25（k1=1.2, b=0.75），且索引在磁盘上按 term 走 B 树，
所以现在直接用 SQLite 的 bm25()。

三种模式
--------
`fts(q, k)`      纯 FTS5 bm25 排序（标题列给 2 倍权重）
`bm25(q, k)`     同 fts，保留名字兼容旧调用
`hybrid(q, k)`   两个不同粒度的查询融合：
                   A) bigram 短语 OR  —— 召回广（`"折 叠" OR "比 例"`）
                   B) 全部 bigram AND —— 精度高（`"折 叠" AND "比 例"`）
                 用 RRF 融合两路排名。A 保证有结果，B 保证强相关排前面。

中文查询要点
------------
* 库里 `折叠` 存成 ` 折  叠 `（逐字插空格）
* `"折叠"`      -> 0 条（库里没有连续的「折叠」这个 token）
* `"折" AND "叠"`-> 命中但含「折磨人…溃败」这类假阳性
* `"折 叠"`     -> ✅ 短语，要求相邻

相关度显示
----------
返回 `relevance = bm25分 / 本轮最高分`，落在 0~1。这比 Pascal 版直接显示
RRF 融合分（永远 0.00~0.03）有意义得多。
"""
import heapq
import math

RRF_K = 60

# FTS5 bm25 的列权重：seg(正文)=1.0, hd(标题)=2.0
COL_W = '1.0, 2.0'


class Hit(object):
    __slots__ = ('rid', 'doc_id', 'seq', 'offset', 'heading',
                 'score', 'bm25', 'cos', 'relevance', 'coverage')

    def __init__(self, **kw):
        for s in self.__slots__:
            setattr(self, s, kw.get(s))

    def as_dict(self):
        return {s: getattr(self, s) for s in self.__slots__}

    def __repr__(self):
        return '<Hit rid=%s bm25=%.2f rel=%.3f %s#L%s>' % (
            self.rid, self.bm25 or 0, self.relevance or 0,
            (self.doc_id or '')[:8], self.offset)


# ---------------------------------------------------------------- 查询式

def split_tokens(query_tokens):
    """分 (多字中文, 单字中文, ASCII)，各自去重保序。"""
    multi, single, ascii_ = [], [], []
    seen = set()
    for t in query_tokens:
        if not t or t in seen:
            continue
        seen.add(t)
        cjk = [c for c in t if c > '\x7f']
        if cjk:
            (multi if len(cjk) > 1 else single).append(t)
        else:
            ascii_.append(t)
    return multi, single, ascii_


def _phrase(chars):
    return '"%s"' % ' '.join(chars)


def build_expr(tokens, mode='or'):
    """
    mode='or'   多字短语 OR 连接（召回优先，默认）
    mode='and'  多字短语 AND 连接（精度优先，可能 0 条）
    mode='single' 单字 OR（最后的兜底）
    """
    multi, single, ascii_ = split_tokens(tokens)

    if mode == 'single':
        parts = ['"%s"' % c for c in single]
        parts += ['"%s"' % a for a in ascii_]
        return ' OR '.join(parts)

    base = multi if multi else [[c] for c in single]
    parts = [_phrase([c for c in t if c > '\x7f']) if any(c > '\x7f' for c in t)
             else '"%s"' % t.replace('"', '') for t in base]
    parts += ['"%s"' % a.replace('"', '') for a in ascii_]
    if not parts:
        return ''
    return (' OR ' if mode == 'or' else ' AND ').join(parts)


# ---------------------------------------------------------------- FTS 查询

def _run_fts(index, expr, limit, path_prefix=''):
    """执行一次 FTS5 查询，返回 [(rid, -bm25)]，已按分数降序。"""
    if not expr:
        return []
    sql = ("SELECT rowid, bm25(fts, %s) AS s FROM fts "
           "WHERE fts MATCH ? ORDER BY s LIMIT ?" % COL_W)
    try:
        rows = index.con.execute(sql, (expr, limit)).fetchall()
    except Exception:
        return []

    prefix_low = (path_prefix or '').lower()
    if prefix_low:
        keep = []
        for rid, s in rows:
            info = index.chunk_info(rid)
            if info is None:
                continue
            if prefix_low not in index.path_of(info[0]).lower():
                continue
            keep.append((rid, -s))
        return keep
    return [(rid, -s) for rid, s in rows]


def _make_hits(index, scored, k):
    """[(rid, score)] -> [Hit]，填 coverage（来自 tokens 的重合度另行计算）。"""
    hits = []
    for rid, sc in scored[:k]:
        info = index.chunk_info(rid)
        if info is None:
            continue
        doc_id, seq, off, hd = info
        hits.append(Hit(rid=rid, doc_id=doc_id, seq=seq, offset=off, heading=hd,
                        score=sc, bm25=sc, cos=None, relevance=None, coverage=None))
    if hits:
        mx = max(h.bm25 for h in hits)
        if mx > 0:
            for h in hits:
                h.relevance = h.bm25 / mx
    return hits


# ---------------------------------------------------------------- 对外

def fts(index, query, k=10, path_prefix='', tokens=None, mode='or'):
    """纯 FTS5 bm25 检索。"""
    if not index.use_fts:
        return []
    from kbpy.tokenize import tokenize
    toks = tokens if tokens is not None else tokenize(query)
    expr = build_expr(toks, mode)
    rows = _run_fts(index, expr, k, path_prefix)
    if not rows and mode == 'and':
        rows = _run_fts(index, build_expr(toks, 'or'), k, path_prefix)
    if not rows:
        rows = _run_fts(index, build_expr(toks, 'single'), k, path_prefix)
    hits = _make_hits(index, rows, k)
    _fill_coverage(index, hits, toks)
    return hits


# 兼容旧名字
def bm25(index, query_tokens, k=10, path_prefix='', **kw):
    return fts(index, '', k=k, path_prefix=path_prefix, tokens=query_tokens)


def _fill_coverage(index, hits, tokens):
    """
    覆盖率 = 命中块里出现的 query bigram 数 / query 总 bigram 数。
    只统计多字中文 + ASCII 词（单字太普遍，不参与）。
    """
    multi, single, ascii_ = split_tokens(tokens)
    group = [t for t in multi] + [t for t in ascii_]
    if not group:
        for h in hits:
            h.coverage = 1.0 if (h.bm25 or 0) > 0 else 0.0
        return
    n = float(len(group))
    for h in hits:
        body = index.body_of(h.rid)
        hd = (h.heading or '').replace('\x01', ' ')
        text = body + ' ' + hd
        cov = sum(1 for t in group if t in text) / n
        h.coverage = min(cov, 1.0)


def hybrid(index, query, k=10, path_prefix='',
           rrf_k=RRF_K, cand=None, **_ignored):
    """
    两路融合：
      A) bigram 短语 OR   —— 召回广
      B) bigram 短语 AND  —— 精度高
    RRF 融合。返回 (hits, info)。
    """
    from kbpy.tokenize import tokenize
    toks = tokenize(query)
    cand = cand or max(k * 5, 50)

    rows_a = _run_fts(index, build_expr(toks, 'or'), cand, path_prefix)
    rows_b = _run_fts(index, build_expr(toks, 'and'), cand, path_prefix)
    if not rows_a:
        rows_a = _run_fts(index, build_expr(toks, 'single'), cand, path_prefix)

    fused = {}
    for rank, (rid, _s) in enumerate(rows_a):
        fused[rid] = fused.get(rid, 0.0) + 1.0 / (rrf_k + rank + 1)
    for rank, (rid, _s) in enumerate(rows_b):
        fused[rid] = fused.get(rid, 0.0) + 1.0 / (rrf_k + rank + 1)

    if not fused:
        return [], {'or': 0, 'and': 0, 'fts': 0}

    score_of = {}
    for rid, s in rows_a:
        score_of[rid] = max(score_of.get(rid, 0.0), s)
    for rid, s in rows_b:
        score_of[rid] = max(score_of.get(rid, 0.0), s)

    # 取候选池：融合分前 cand 名，再按「覆盖率 x 融合分」重排。
    # 不这么做的话，`"折 叠" OR "比 例"` 这种 OR 查询里，
    # 命中一个常见 bigram（如「比例」）的块会靠 bm25 挤掉真正相关的块。
    pool = sorted(fused.items(), key=lambda x: -x[1])[:cand]
    scored = [(rid, score_of.get(rid, 0.0)) for rid, _ in pool]
    cand_hits = _make_hits(index, scored, cand)
    _fill_coverage(index, cand_hits, toks)

    # 排序键：覆盖率为主，融合分为次。
    # relevance 也用同一个复合键归一，避免「排第一但相关度显示不是 1.0」的困惑。
    for h in cand_hits:
        h.score = (h.coverage or 0) * 1000.0 + (h.bm25 or 0)
    cand_hits.sort(key=lambda h: -h.score)
    hits = cand_hits[:k]
    if hits:
        mx = max(h.score for h in hits)
        if mx > 0:
            for h in hits:
                h.relevance = h.score / mx

    info = {'or': len(rows_a), 'and': len(rows_b),
            'fts': len(rows_a) + len(rows_b),
            'expr_or': build_expr(toks, 'or'),
            'expr_and': build_expr(toks, 'and')}
    return hits, info
