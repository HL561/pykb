# -*- coding: utf-8 -*-
"""
kbpy.build —— 建库编排（扫描 / 抽取 / 切块 / 增量 / 写库）

流程
----
  扫描目录 -> 逐个文件：
      1) 比 size + mtime：都没变就跳过（连文件都不读）
      2) 抽取文本（txt 直接读；pdf/docx/chm 走 extract）
      3) 内容 md5 再比一次（size 变了但内容没变的情形）
      4) 切块 + 写库（流式，写完这篇立刻丢正文）
  每 50 篇提交一次事务，可安全中断。

内存：实测 13.6 万块峰值 < 400 MB（正文不驻留，倒排在 SQLite 里）。
"""
import hashlib
import os
import time

from kbpy import chunk as chunk_mod
from kbpy import extract
from kbpy import store as store_mod
from kbpy import util


class BuildStats(object):
    def __init__(self):
        self.scanned = 0
        self.skipped_same = 0
        self.skipped_err = 0
        self.docs = 0
        self.chunks = 0
        self.bytes_read = 0
        self.t0 = time.time()
        self.errors = []          # [(path, reason)]

    def elapsed(self):
        return time.time() - self.t0

    def summary(self):
        return ('扫描 %d 篇，更新 %d 篇，跳过（未变）%d 篇，跳过（失败）%d 篇；'
                '共 %d 块，用时 %s'
                % (self.scanned, self.docs, self.skipped_same,
                   self.skipped_err, self.chunks, util.fmt_secs(self.elapsed())))


def open_index(index_root, cfg=None, migrate=True):
    """打开/新建索引，返回 (con, db_path)。旧版本会自动迁移。"""
    util.ensure_dir(index_root)
    db_path = os.path.join(index_root, 'kbpy.db')
    con = store_mod.connect(db_path)

    ver = store_mod.schema_version(con)
    has_docs = con.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='docs'"
    ).fetchone()[0]

    if has_docs and ver and ver != store_mod.SCHEMA_VERSION and migrate:
        # 旧版索引：从 chunks 重建 fts，删掉 v2 的 post 表
        con.close()
        print('[迁移] 索引版本 %s -> %s，正在从 chunks 重建 FTS（不重新抽取源文件）…'
              % (ver, store_mod.SCHEMA_VERSION))
        t0 = time.time()
        r = store_mod.rebuild_fts(index_root, progress=_migrate_progress)
        print('\n[迁移] 完成，%d 块，用时 %s'
              % (r.get('chunks', 0), util.fmt_secs(time.time() - t0)))
        con = store_mod.connect(db_path)

    fts_ok = store_mod.create_schema(con)
    if not fts_ok:
        print('[警告] 当前 SQLite 不支持 FTS5，无法建索引')
    return con, db_path


def _migrate_progress(done, total):
    if total:
        pct = 100.0 * done / total
        import sys
        sys.stdout.write('\r  重建 FTS %d/%d (%.1f%%)' % (done, total, pct))
        sys.stdout.flush()


def build(index_root, sources, cfg=None, progress=None, rebuild=False,
          incremental=True):
    """sources: 文件或目录列表。返回 BuildStats。"""
    cfg = cfg or {}
    ck = cfg.get('chunk', {})
    chars = int(ck.get('chars', 800) or 800)
    overlap = int(ck.get('overlap', 80) or 80)
    byte_cap = int(ck.get('byte_cap', 3200) or 3200)

    flt = util.Filter(cfg)
    con, db_path = open_index(index_root, cfg)
    from kbpy.tokenize import tokenize
    w = store_mod.Writer(con, use_fts=True, tokenizer=tokenize)

    st = BuildStats()

    old = {}
    if incremental and not rebuild:
        for did, path, size, mtime, h, nch, stale in con.execute(
                'SELECT id,path,size,mtime,hash,chunks,stale FROM docs'):
            old[path] = (did, size, mtime, h, nch, stale)

    if rebuild:
        con.execute('DELETE FROM chunks')
        con.execute('DELETE FROM docs')
        con.execute('DELETE FROM fts')
        con.execute('DROP TABLE IF EXISTS post')   # v2 遗留
        con.commit()
        w.next_rid = 0
        old = {}

    files = []
    for src in sources:
        for p, size, mtime in util.iter_files(src, flt):
            files.append((p, size, mtime))
    total = len(files)

    for i, (path, size, mtime) in enumerate(files):
        st.scanned += 1
        if progress:
            progress(i, total, path)

        did = util.doc_id_for(path)
        prev = old.get(path)

        if prev and prev[1] == size and prev[2] == mtime and not prev[5]:
            st.skipped_same += 1
            continue

        text, backend = extract.extract_text(path)
        if not text or not text.strip():
            st.skipped_err += 1
            st.errors.append((path, '抽取后无文本（%s）' % backend))
            if prev:
                w.mark_stale(prev[0])
            continue
        st.bytes_read += len(text)

        bad = flt.has_secret(text[:8192])
        if bad:
            st.skipped_err += 1
            st.errors.append((path, '正文含敏感特征：%s' % bad))
            continue

        h = hashlib.md5(text.encode('utf-8', 'ignore')).hexdigest()[:16]
        if prev and prev[3] == h and not prev[5] and prev[4] > 0:
            w.cur.execute('UPDATE docs SET size=?,mtime=? WHERE id=?',
                          (size, mtime, prev[0]))
            st.skipped_same += 1
            continue

        cl = chunk_mod.chunk_text(text, os.path.basename(path),
                                  os.path.splitext(path)[1],
                                  chars, overlap, byte_cap)
        if not cl:
            st.skipped_err += 1
            st.errors.append((path, '切块后无内容'))
            continue
        n = w.add_doc(did, path, size, mtime, h, cl)
        st.docs += 1
        st.chunks += n
        text = None
        cl = None

        if st.docs % 50 == 0:
            con.commit()

    con.commit()
    w.finish()
    con.close()
    return st


def stats_of(index_root):
    """只读统计，不加载任何索引内容。"""
    db = os.path.join(index_root, 'kbpy.db')
    if not os.path.exists(db):
        return None
    con = store_mod.connect(db)
    try:
        ndoc = con.execute('SELECT COUNT(*) FROM docs').fetchone()[0]
        nch = con.execute('SELECT COUNT(*) FROM chunks').fetchone()[0]
        size = os.path.getsize(db)
        ver = store_mod.schema_version(con)
        fts = store_mod.fts_available(con)
        return {'docs': ndoc, 'chunks': nch, 'db_bytes': size, 'db_path': db,
                'version': ver, 'fts': fts}
    finally:
        con.close()
