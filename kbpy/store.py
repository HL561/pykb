# -*- coding: utf-8 -*-
"""
kbpy.store —— 索引存储（SQLite + FTS5）

为什么要改成「只用 FTS5」
------------------------
v2 版除 FTS5 外还自建了一张 `post(term, rid, tf)` bigram 倒排表。在 5 万块
的小库上工作正常（检索 0~2ms），但全量建库后有 13.6 万块、260 万词条，
post 表达到 **1.4 亿行**，后果是：

    · 载入要把 1.4 亿行读进 Python dict   -> 165 秒、内存 3.2 GB
    · post 表没有 term 索引，全表扫描      -> COUNT(*) 都跑不完
    · 同块重复 posting 让覆盖率算到 200%   -> 排序错乱

FTS5 本来就是为这个场景设计的：倒排索引在磁盘上，按 term 走 B 树，
内存占用与库大小无关。所以 v3 只剩 FTS5，另外靠 `chunks` 表按需取正文
（用 PRIMARY KEY 查，O(log n)）。

库结构（单个 <index_root>\\kbpy.db）
------------------------------------
  meta(key, value)                                版本 / next_rid
  docs(id, path, size, mtime, hash, chunks, stale)
  chunks(rid, doc_id, seq, off, heading, body, dlen)
                                                  rid = 全局块号
  fts FTS5(rowid->rid, seg, hd)                    seg=正文 hd=标题路径
      中文逐字插空格建 unigram；查询用短语 "折 叠"；bm25(fts,1.0,2.0) 给标题 2 倍权重

读取策略
--------
`Index` 只载入 docs（1823 行，5MB）。块元数据和正文都按 rid **按需查**，
所以启动几乎不耗时，内存与库大小无关。
"""
import array
import os
import sqlite3
from collections import Counter

SCHEMA_VERSION = '3'

SEP = '\x01'          # 标题层级分隔符（沿用 Pascal 版格式）


def connect(db_path):
    con = sqlite3.connect(db_path, timeout=60.0)
    con.execute('PRAGMA journal_mode=WAL')
    con.execute('PRAGMA synchronous=NORMAL')
    con.execute('PRAGMA temp_store=MEMORY')
    con.execute('PRAGMA cache_size=-131072')      # 128 MB page cache
    return con


def create_schema(con):
    con.executescript('''
    CREATE TABLE IF NOT EXISTS meta(
        key TEXT PRIMARY KEY,
        value TEXT
    );
    CREATE TABLE IF NOT EXISTS docs(
        id TEXT PRIMARY KEY,
        path TEXT NOT NULL,
        size INTEGER NOT NULL DEFAULT 0,
        mtime INTEGER NOT NULL DEFAULT 0,
        hash TEXT,
        chunks INTEGER NOT NULL DEFAULT 0,
        stale INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS chunks(
        rid INTEGER PRIMARY KEY,
        doc_id TEXT NOT NULL,
        seq INTEGER NOT NULL,
        off INTEGER NOT NULL,
        heading TEXT,
        body TEXT,
        dlen INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
    ''')
    fts_ok = True
    try:
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(seg, hd)")
    except sqlite3.OperationalError:
        fts_ok = False
    con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('version',?)",
                (SCHEMA_VERSION,))
    con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('fts5',?)",
                ('1' if fts_ok else '0',))
    con.commit()
    return fts_ok


def schema_version(con):
    try:
        row = con.execute("SELECT value FROM meta WHERE key='version'").fetchone()
    except sqlite3.OperationalError:
        return ''
    return row[0] if row else ''


def fts_available(con):
    try:
        row = con.execute("SELECT value FROM meta WHERE key='fts5'").fetchone()
    except sqlite3.OperationalError:
        return False
    return bool(row and row[0] == '1')


def seg_for_fts(text):
    """
    把中文逐字插空格，让 FTS5 的 unicode61 按字切。
    `折叠` -> ` 折  叠 `，于是短语查询 `"折 叠"` 表示「折」紧跟「叠」。
    """
    if not text:
        return ''
    out = []
    ap = out.append
    for ch in text:
        if ch < '\x7f':
            ap(ch)
        else:
            ap(' ')
            ap(ch)
            ap(' ')
    return ''.join(out)


def seg_heading(heading):
    """标题里的 \\x01 换成分隔，再按中文逐字插空格。"""
    return seg_for_fts((heading or '').replace(SEP, ' / '))


# ---------------------------------------------------------------- 写入

class Writer(object):
    """流式写库：一篇一篇写，绝不把全部块/token 留在内存。"""

    def __init__(self, con, use_fts=True, tokenizer=None):
        self.con = con
        self.cur = con.cursor()
        self.use_fts = bool(use_fts) and fts_available(con)
        self.tokenizer = tokenizer
        self.next_rid = self._max_rid() + 1
        self.stats = {'docs': 0, 'chunks': 0, 'skipped': 0}

    def _max_rid(self):
        row = self.cur.execute('SELECT MAX(rid) FROM chunks').fetchone()
        return row[0] if row and row[0] is not None else -1

    def remove_doc(self, doc_id):
        rids = [r[0] for r in self.cur.execute(
            'SELECT rid FROM chunks WHERE doc_id=?', (doc_id,)).fetchall()]
        if rids:
            if self.use_fts:
                self.cur.executemany('DELETE FROM fts WHERE rowid=?',
                                     [(r,) for r in rids])
            self.cur.execute('DELETE FROM chunks WHERE doc_id=?', (doc_id,))
        self.cur.execute('DELETE FROM docs WHERE id=?', (doc_id,))

    def add_doc(self, doc_id, path, size, mtime, fhash, chunk_list):
        """chunk_list 来自 chunk.chunk_text；返回写入块数。"""
        self.remove_doc(doc_id)
        if not chunk_list:
            self.stats['skipped'] += 1
            return 0

        tok = self.tokenizer
        chunk_rows = []
        fts_rows = []
        for c in chunk_list:
            rid = self.next_rid
            self.next_rid += 1
            body = c['text']
            hd = c['heading'] or ''
            dlen = len(tok(body)) if tok else 0
            chunk_rows.append((rid, doc_id, c['seq'], c['offset'], hd, body, dlen))
            if self.use_fts:
                fts_rows.append((rid, seg_for_fts(body), seg_heading(hd)))

        self.cur.executemany(
            'INSERT INTO chunks(rid,doc_id,seq,off,heading,body,dlen) '
            'VALUES(?,?,?,?,?,?,?)', chunk_rows)
        if fts_rows:
            self.cur.executemany(
                'INSERT INTO fts(rowid,seg,hd) VALUES(?,?,?)', fts_rows)

        self.cur.execute(
            'INSERT OR REPLACE INTO docs(id,path,size,mtime,hash,chunks,stale) '
            'VALUES(?,?,?,?,?,?,0)',
            (doc_id, path, size, mtime, fhash, len(chunk_rows)))
        self.stats['docs'] += 1
        self.stats['chunks'] += len(chunk_rows)
        return len(chunk_rows)

    def mark_stale(self, doc_id, stale=True):
        self.cur.execute('UPDATE docs SET stale=? WHERE id=?',
                         (1 if stale else 0, doc_id))

    def finish(self):
        self.cur.execute(
            "INSERT OR REPLACE INTO meta(key,value) VALUES('next_rid',?)",
            (str(self.next_rid),))
        self.con.commit()

    def doc_meta(self, doc_id):
        return self.cur.execute(
            'SELECT path,size,mtime,hash,chunks,stale FROM docs WHERE id=?',
            (doc_id,)).fetchone()


# ---------------------------------------------------------------- 迁移

def rebuild_fts(index_root, progress=None):
    """
    从 chunks 表重建 fts 虚表（不解包源文件，纯文本重灌）。
    用于从 v2 升级到 v3：省掉重新抽取 CHM/PDF 的几个小时。
    顺便删掉 v2 遗留的 post 表，回收空间。
    """
    db = os.path.join(index_root, 'kbpy.db')
    if not os.path.exists(db):
        raise IOError('索引不存在：%s' % db)
    con = connect(db)
    try:
        ver = schema_version(con)
        if ver == SCHEMA_VERSION:
            fts_ok = fts_available(con)
            ncol = con.execute("SELECT COUNT(*) FROM pragma_table_info('fts')").fetchone()[0]
            if fts_ok and ncol >= 2:
                return {'skipped': True, 'version': ver}

        total = con.execute('SELECT COUNT(*) FROM chunks').fetchone()[0]
        con.execute('DROP TABLE IF EXISTS fts')
        con.execute('CREATE VIRTUAL TABLE fts USING fts5(seg, hd)')
        con.commit()

        cur = con.execute('SELECT rid, heading, body FROM chunks ORDER BY rid')
        buf = []
        done = 0
        while True:
            rows = cur.fetchmany(2000)
            if not rows:
                break
            for rid, hd, body in rows:
                buf.append((rid, seg_for_fts(body or ''), seg_heading(hd)))
            con.executemany('INSERT INTO fts(rowid,seg,hd) VALUES(?,?,?)', buf)
            done += len(buf)
            buf = []
            con.commit()
            if progress:
                progress(done, total)

        # v2 遗留的自建倒排表，删掉回收空间
        has_post = con.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='post'"
        ).fetchone()[0]
        if has_post:
            con.execute('DROP TABLE post')
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('version',?)",
                    (SCHEMA_VERSION,))
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('fts5','1')")
        con.commit()
        con.execute('VACUUM')
        con.commit()
        return {'skipped': False, 'chunks': total, 'version': SCHEMA_VERSION}
    finally:
        con.close()


# ---------------------------------------------------------------- 读取

class Index(object):
    """
    只读索引。只把 docs 载进内存（几千行），块与正文按需查。
    实测 13.6 万块：加载 < 0.2 秒，常驻 < 20 MB。
    """

    def __init__(self, db_path):
        if not os.path.exists(db_path):
            raise IOError('索引不存在：%s' % db_path)
        self.db_path = db_path
        self.con = connect(db_path)
        self.use_fts = fts_available(self.con)
        self.docs = {}
        for row in self.con.execute(
                'SELECT id,path,size,mtime,hash,chunks FROM docs'):
            self.docs[row[0]] = row[1:]
        self.n_chunks = self.con.execute(
            'SELECT COUNT(*) FROM chunks').fetchone()[0]
        # 用 LRU 缓存少量块，避免同一 rid 反复查
        self._cache = {}
        self._cache_order = []

    # -- 查询辅助 --

    def chunk_info(self, rid):
        """返回 (doc_id, seq, off, heading) 或 None。"""
        v = self._cache.get(rid)
        if v is not None:
            return v
        row = self.con.execute(
            'SELECT doc_id, seq, off, heading FROM chunks WHERE rid=?',
            (rid,)).fetchone()
        if row:
            self._cache_put(rid, row)
        return row

    def body_of(self, rid):
        row = self.con.execute('SELECT body FROM chunks WHERE rid=?',
                               (rid,)).fetchone()
        return row[0] if row else ''

    def _cache_put(self, rid, val):
        self._cache[rid] = val
        self._cache_order.append(rid)
        if len(self._cache_order) > 4096:
            old = self._cache_order.pop(0)
            self._cache.pop(old, None)

    def path_of(self, doc_id):
        d = self.docs.get(doc_id)
        return d[0] if d else ''

    def rid_for(self, doc_id, seq):
        row = self.con.execute(
            'SELECT rid FROM chunks WHERE doc_id=? AND seq=?',
            (doc_id, seq)).fetchone()
        return row[0] if row else None

    def close(self):
        try:
            self.con.close()
        except Exception:
            pass


if __name__ == '__main__':
    import tempfile
    from kbpy.tokenize import tokenize
    p = os.path.join(tempfile.gettempdir(), 'kbpy_selftest.db')
    if os.path.exists(p):
        os.remove(p)
    con = connect(p)
    print('FTS5:', create_schema(con))
    w = Writer(con, tokenizer=tokenize)
    w.add_doc('d1', 'a.txt', 10, 0, 'h1',
              [{'seq': 0, 'offset': 0, 'heading': 'a.txt', 'text': '折叠比例怎么算'},
               {'seq': 1, 'offset': 10, 'heading': 'a.txt', 'text': '轮椅如何折叠'}])
    w.finish()
    print('统计:', w.stats)
    con.close()
    ix = Index(p)
    print('块数:', ix.n_chunks)
    for rid, in ix.con.execute('SELECT rid FROM chunks'):
        print(' ', rid, ix.chunk_info(rid), ix.body_of(rid)[:20])
    ix.close()
