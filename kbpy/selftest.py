# -*- coding: utf-8 -*-
"""
kbpy 自检 —— 不依赖外部服务，纯标准库

跑法：
    python -m kbpy.selftest

覆盖：
  1. 分词（bigram / ASCII / 停用词）
  2. 切块（块长上限、重叠、Markdown 标题、超长单行、\\x01 转义）
  3. 建库 + 检索（FTS / hybrid / 覆盖率）
  4. 增量（未变跳过、变了重算）
  5. 全量重建
  6. 迁移（v2 post 表 -> v3 纯 FTS）
"""
import io
import os
import shutil
import sys
import tempfile
import time

if __name__ == '__main__' and __package__ in (None, ''):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kbpy import build as build_mod
from kbpy import chunk as chunk_mod
from kbpy import search as search_mod
from kbpy import store as store_mod
from kbpy import util
from kbpy.tokenize import tokenize

PASS = [0]
FAIL = []


def check(name, cond, detail=''):
    if cond:
        PASS[0] += 1
        print('  [OK]   %s' % name)
    else:
        FAIL.append(name)
        print('  [FAIL] %s  %s' % (name, detail))


# ---------------------------------------------------------------- 1 分词

def test_tokenize():
    print('\n== 1. 分词 ==')
    t = tokenize('折叠比例 tool The')
    check('中文单字', '折' in t and '叠' in t, t)
    check('中文 bigram', '折叠' in t and '比例' in t, t)
    check('ASCII 小写', 'tool' in t)
    check('停用词丢弃', 'the' not in t, t)
    check('短 ASCII 丢弃', tokenize('a b cd') == ['cd'], tokenize('a b cd'))
    check('多词 ASCII', tokenize('Hello World 中文') ==
          ['hello', 'world', '中', '文', '中文'],
          tokenize('Hello World 中文'))

    multi, single, ascii_ = search_mod.split_tokens(tokenize('折叠比例 abc'))
    check('split: 多字中文', multi == ['折叠', '叠比', '比例'], multi)
    check('split: 单字中文', single == ['折', '叠', '比', '例'], single)
    check('split: ASCII', ascii_ == ['abc'], ascii_)


# ---------------------------------------------------------------- 2 切块

def test_chunk():
    print('\n== 2. 切块 ==')
    cs = chunk_mod.chunk_text('人工智能' * 3000 + '\n尾巴', 'x.txt', '.txt',
                              chars=800, overlap=80)
    mx = max(len(c['text']) for c in cs)
    check('超长单行被切开', mx <= 900, 'max=%d' % mx)
    check('块数合理', len(cs) > 3, 'n=%d' % len(cs))

    md = '# 章一\n内容甲\n## 节一\n内容乙\n'
    cs = chunk_mod.chunk_text(md, 'a.md', '.md', chars=20, overlap=5)
    heads = set(c['heading'] for c in cs)
    check('Markdown 标题入 heading', any('章一' in h for h in heads), heads)
    check('heading 用 \\x01 连接', all('\x01' in h for h in heads), heads)

    check('空文本返回 0 块', chunk_mod.chunk_text('', 'e.txt', '.txt') == [])

    weird = ('内容' + '\x01') * 400
    cs = chunk_mod.chunk_text(weird, 'w.txt', '.txt', chars=800, overlap=80)
    check('正文含 \\x01 仍能切块',
          len(cs) > 0 and all(c['text'].strip() for c in cs), 'n=%d' % len(cs))


# ---------------------------------------------------------------- 3 建库检索

def _mk_corpus(root):
    util.ensure_dir(root)
    files = {
        # 这个文件必须排第一：它同时含「折叠」「比例」，覆盖率最高
        '折叠比例说明.txt':
            '折叠比例的计算方法是：折叠后宽度除以原始宽度。'
            '折叠比例怎么算？先量折叠前的尺寸，再量折叠后的尺寸。',
        '轮椅手册.md':
            '# 轮椅\n## 折叠\n轮椅如何折叠：抬脚板，拉坐垫，向内合拢。车轮也可以拆下。\n',
        '比例无关.txt':
            '这个文件只提到比例，没有折叠相关的内容。比例尺是一种测量工具。',
        '无关内容.txt': '今天天气不错，适合出门散步。春天来了，花开得很好。',
        '长文.txt': '唐诗宋词鉴赏' * 300,
        '机密.txt': 'BEGIN RSA PRIVATE KEY\nMIIEow...',
    }
    for fn, body in files.items():
        with open(os.path.join(root, fn), 'w', encoding='utf-8') as f:
            f.write(body)
    return list(files.keys())


def test_build_search(tmp):
    print('\n== 3. 建库 + 检索 ==')
    src = os.path.join(tmp, 'src')
    _mk_corpus(src)
    idx = os.path.join(tmp, 'idx')
    cfg = {}

    st = build_mod.build(idx, [src], cfg, incremental=False)
    check('建库成功', st.docs >= 4, 'docs=%d' % st.docs)
    check('块数 > 0', st.chunks > 0, 'chunks=%d' % st.chunks)
    check('敏感文件被拒', any('敏感特征' in why for _, why in st.errors), st.errors)

    t0 = time.time()
    ix = store_mod.Index(os.path.join(idx, 'kbpy.db'))
    load_s = time.time() - t0
    check('索引可加载', ix.n_chunks > 0)
    check('加载 < 1 秒', load_s < 1.0, '%.3fs' % load_s)
    check('FTS 可用', ix.use_fts)

    # 纯 FTS
    fh = search_mod.fts(ix, '折叠比例', k=5)
    check('FTS 有命中', len(fh) > 0, 'n=%d' % len(fh))
    if fh:
        top = ix.path_of(fh[0].doc_id)
        check('FTS 首选正确文件', '折叠比例说明' in top, top)

    # 短语查询不应命中「只有单字分散」的块
    for h in fh[:3]:
        body = ix.body_of(h.rid)
        hd = (h.heading or '')
        check('FTS 命中块确实含"折叠"',
              ('折叠' in body) or ('折叠' in hd), body[:40])

    # hybrid
    hits, info = search_mod.hybrid(ix, '折叠比例怎么算', k=5)
    check('hybrid 有命中', len(hits) > 0)
    check('hybrid info 完整', 'or' in info and 'and' in info and 'fts' in info, info)
    if hits:
        top = ix.path_of(hits[0].doc_id)
        check('hybrid 首选正确文件', '折叠比例说明' in top, top)
        check('hybrid 首条覆盖率最高',
              (hits[0].coverage or 0) >= max(h.coverage or 0 for h in hits), '')
        check('relevant ≤ 1', 0 < (hits[0].relevance or 0) <= 1.0000001,
              hits[0].relevance)
        check('覆盖率 ≤ 1', (hits[0].coverage or 0) <= 1.0000001, hits[0].coverage)

    # 覆盖率必须惩罚只命中部分词的块
    allh, _ = search_mod.hybrid(ix, '折叠比例', k=10)
    covs = [h.coverage or 0 for h in allh]
    check('覆盖率单调不增', covs == sorted(covs, reverse=True), covs)

    long_hits = search_mod.fts(ix, '宋词鉴赏', k=3)
    check('长文可检索', len(long_hits) > 0)

    check('正文可取回', len(ix.body_of(hits[0].rid)) > 0 if hits else False)
    ix.close()

    # 增量：再跑一次应全部跳过
    st2 = build_mod.build(idx, [src], cfg, incremental=True)
    check('增量：未变全部跳过',
          st2.docs == 0 and st2.skipped_same > 0,
          'docs=%d skip=%d' % (st2.docs, st2.skipped_same))

    # 改一个文件
    p = os.path.join(src, '无关内容.txt')
    with open(p, 'w', encoding='utf-8') as f:
        f.write('内容换成了新的：折叠门怎么安装。折叠门的折叠方式是上翻。')
    time.sleep(0.01)
    os.utime(p, None)
    st3 = build_mod.build(idx, [src], cfg, incremental=True)
    check('增量：改动后被更新', st3.docs == 1, 'docs=%d' % st3.docs)

    ix = store_mod.Index(os.path.join(idx, 'kbpy.db'))
    hits = search_mod.fts(ix, '折叠门', k=3)
    check('改动后能搜到', len(hits) > 0)
    ix.close()

    info = build_mod.stats_of(idx)
    check('统计可读', info and info['docs'] >= 4, info)
    return idx


# ---------------------------------------------------------------- 4 重建

def test_rebuild(tmp, idx):
    print('\n== 4. 全量重建 ==')
    src = os.path.join(tmp, 'src')
    st = build_mod.build(idx, [src], {}, rebuild=True)
    check('rebuild 成功', st.docs >= 4, 'docs=%d' % st.docs)
    ix = store_mod.Index(os.path.join(idx, 'kbpy.db'))
    check('rebuild 后块数一致', ix.n_chunks > 0, ix.n_chunks)
    # fts 行数必须与 chunks 一致
    n_fts = ix.con.execute('SELECT COUNT(*) FROM fts').fetchone()[0]
    check('fts 与 chunks 行数一致', n_fts == ix.n_chunks,
          'fts=%d chunks=%d' % (n_fts, ix.n_chunks))
    ix.close()


# ---------------------------------------------------------------- 5 迁移

def test_migrate(tmp):
    print('\n== 5. 迁移（v2 -> v3）==')
    idx = os.path.join(tmp, 'idx_mig')
    src = os.path.join(tmp, 'src')
    build_mod.build(idx, [src], {}, incremental=False)

    db = os.path.join(idx, 'kbpy.db')
    con = store_mod.connect(db)
    # 伪造 v2 状态：降版本号 + 建一张 post 表 + 删掉 hd 列（用旧单列 fts 模拟不了，这里只测 post 清理）
    con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('version','2')")
    con.execute('CREATE TABLE IF NOT EXISTS post(term TEXT, rid INT, tf INT)')
    con.execute("INSERT INTO post VALUES('x', 0, 1)")
    con.commit()
    con.close()

    r = store_mod.rebuild_fts(idx)
    check('迁移执行', not r.get('skipped'), r)
    con = store_mod.connect(db)
    ver = store_mod.schema_version(con)
    has_post = con.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='post'"
    ).fetchone()[0]
    ncol = con.execute("SELECT COUNT(*) FROM pragma_table_info('fts')").fetchone()[0]
    con.close()
    check('版本升到 v%s' % store_mod.SCHEMA_VERSION, ver == store_mod.SCHEMA_VERSION, ver)
    check('post 表已删除', has_post == 0, has_post)
    check('fts 有 seg+hd 两列', ncol >= 2, ncol)

    ix = store_mod.Index(db)
    hits = search_mod.fts(ix, '折叠比例', k=3)
    check('迁移后仍可检索', len(hits) > 0)
    ix.close()


def main():
    tmp = tempfile.mkdtemp(prefix='kbpy_test_')
    try:
        test_tokenize()
        test_chunk()
        idx = test_build_search(tmp)
        test_rebuild(tmp, idx)
        test_migrate(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print('\n通过 %d 项' % PASS[0], end='')
    if FAIL:
        print('，失败 %d 项：' % len(FAIL))
        for x in FAIL:
            print('  - ' + x)
        return 1
    print('，全部通过。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
