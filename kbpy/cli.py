# -*- coding: utf-8 -*-
"""
kbpy.cli —— 命令行入口

用法
----
  python -m kbpy build  <目录或文件>...   [--root=索引目录] [--rebuild] [--chars=800]
  python -m kbpy search <查询> [k]        [--root=...] [--mode=bm25|fts|hybrid]
  python -m kbpy stats                    [--root=...]
  python -m kbpy list                     [--root=...]
  python -m kbpy check                    [--root=...]
  python -m kbpy clear                    [--root=...]
  python -m kbpy backends                 看抽取后端可用性

默认索引目录：当前目录下的 kb_data（与 Pascal 版一致可用 --root 指到 书_索引）
"""
import argparse
import os
import sys
import time

if __name__ == '__main__' and __package__ in (None, ''):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kbpy import __version__
from kbpy import build as build_mod
from kbpy import extract
from kbpy import search as search_mod
from kbpy import store as store_mod
from kbpy import util


def _default_root():
    return os.path.join(os.getcwd(), 'kb_data')


def _load_cfg(explicit):
    if explicit:
        return util.load_jsonc(explicit), explicit
    p = util.find_config(os.getcwd())
    if p:
        return util.load_jsonc(p), p
    return {}, ''


def cmd_build(args):
    cfg, cfg_path = _load_cfg(args.config)
    root = args.root or cfg.get('index_root') or _default_root()

    if cfg_path:
        print('配置：%s' % cfg_path)
    print('索引：%s' % root)
    ck = cfg.get('chunk', {})
    print('切块：%s 字 / 重叠 %s 字 / 字节上限 %s' % (
        ck.get('chars', 800), ck.get('overlap', 80), ck.get('byte_cap', 3200)))

    if len(args.items) == 1 and os.path.isdir(args.items[0]):
        flt = util.Filter(cfg)
        from kbpy.build import open_index
        all_files = sum(1 for _ in util.iter_files(args.items[0], flt))
        print('预估收录：%d 个文件' % all_files)

    last = [0.0]

    def progress(i, total, path):
        now = time.time()
        if now - last[0] < 0.1 and i + 1 < total:
            return
        last[0] = now
        name = os.path.basename(path)
        if len(name) > 40:
            name = name[:37] + '...'
        sys.stdout.write('\r[%d/%d] %-45s' % (i + 1, total, name))
        sys.stdout.flush()

    t0 = time.time()
    st = build_mod.build(root, args.items, cfg, progress=progress,
                         rebuild=args.rebuild, incremental=not args.full)
    sys.stdout.write('\r' + ' ' * 70 + '\r')

    print(st.summary())
    info = build_mod.stats_of(root)
    if info:
        print('索引：%d 篇 · %d 块 · %s · v%s' % (
            info['docs'], info['chunks'],
            util.fmt_bytes(info['db_bytes']), info.get('version', '?')))
    if st.errors:
        print('\n跳过的文件（前 20 个）：')
        for p, why in st.errors[:20]:
            print('  %s -> %s' % (os.path.basename(p), why))
        if len(st.errors) > 20:
            print('  ... 还有 %d 个' % (len(st.errors) - 20))
    return 0


def _open_index(root):
    db = os.path.join(root, 'kbpy.db')
    if not os.path.exists(db):
        print('索引不存在：%s' % db)
        print('先跑：python -m kbpy build <目录> --root=%s' % root)
        return None
    return store_mod.Index(db)


def cmd_search(args):
    cfg, _ = _load_cfg(args.config)
    root = args.root or cfg.get('index_root') or _default_root()
    t0 = time.time()
    ix = _open_index(root)
    if ix is None:
        return 1
    t_load = time.time() - t0

    t1 = time.time()
    mode = args.mode
    if mode in ('bm25', 'fts'):
        hits = search_mod.fts(ix, args.query, k=args.k, path_prefix=args.path)
        extra = ''
    else:
        hits, info = search_mod.hybrid(ix, args.query, k=args.k, path_prefix=args.path)
        extra = ' (OR %d / AND %d)' % (info.get('or', 0), info.get('and', 0))
    t_search = time.time() - t1

    print('索引加载 %s | 检索 %s | %s 模式%s | 命中 %d' % (
        util.fmt_secs(t_load), util.fmt_secs(t_search), mode, extra, len(hits)))
    print('')
    for i, h in enumerate(hits):
        path = ix.path_of(h.doc_id)
        body = ix.body_of(h.rid).replace('\n', ' ')
        if len(body) > 200:
            body = body[:200] + '...'
        print('[%d] 相关度 %.3f  BM25 %.2f  覆盖 %.0f%%  %s#L%d  (%s)' % (
            i + 1, h.relevance or 0, h.bm25 or 0, 100 * (h.coverage or 0),
            path, h.offset, (h.heading or '').replace('\x01', ' > ')))
        print('    ' + body)
        print('')
    ix.close()
    return 0


def cmd_stats(args):
    cfg, _ = _load_cfg(args.config)
    root = args.root or cfg.get('index_root') or _default_root()
    info = build_mod.stats_of(root)
    if not info:
        print('索引不存在：%s' % root)
        return 1
    print('索引目录：%s' % root)
    print('文档：%d 篇' % info['docs'])
    print('块：%d 个' % info['chunks'])
    print('版本：v%s  FTS5=%s' % (info.get('version', '?'), info.get('fts')))
    print('库文件：%s (%s)' % (info['db_path'], util.fmt_bytes(info['db_bytes'])))
    return 0


def cmd_list(args):
    cfg, _ = _load_cfg(args.config)
    root = args.root or cfg.get('index_root') or _default_root()
    db = os.path.join(root, 'kbpy.db')
    if not os.path.exists(db):
        print('索引不存在：%s' % db)
        return 1
    con = store_mod.connect(db)
    try:
        rows = con.execute(
            'SELECT id,chunks,stale,size,path FROM docs ORDER BY path').fetchall()
        print('共 %d 篇' % len(rows))
        for did, nch, stale, size, path in rows:
            flag = '失效' if stale else '正常'
            print('%s  %5d块  %-4s  %8s  %s' % (
                did, nch, flag, util.fmt_bytes(size), path))
    finally:
        con.close()
    return 0


def cmd_check(args):
    cfg, _ = _load_cfg(args.config)
    root = args.root or cfg.get('index_root') or _default_root()
    db = os.path.join(root, 'kbpy.db')
    if not os.path.exists(db):
        print('索引不存在：%s' % db)
        return 1
    con = store_mod.connect(db)
    issues = []
    try:
        docs = con.execute('SELECT id,path,chunks FROM docs').fetchall()
        for did, path, nch in docs:
            if not os.path.exists(path):
                issues.append('源文件不存在：%s' % path)
                continue
            real = con.execute('SELECT COUNT(*) FROM chunks WHERE doc_id=?', (did,)).fetchone()[0]
            if real != nch:
                issues.append('%s 声明 %d 块，实际 %d 块' % (os.path.basename(path), nch, real))
        orphan = con.execute(
            'SELECT COUNT(*) FROM chunks WHERE doc_id NOT IN (SELECT id FROM docs)').fetchone()[0]
        if orphan:
            issues.append('孤儿块：%d 个' % orphan)
        n_fts = con.execute('SELECT COUNT(*) FROM fts').fetchone()[0]
        n_ch = con.execute('SELECT COUNT(*) FROM chunks').fetchone()[0]
        if n_fts != n_ch:
            issues.append('fts 行数 %d 与 chunks %d 不一致（跑 rebuild_fts 修复）'
                          % (n_fts, n_ch))
    finally:
        con.close()
    if not issues:
        print('索引一致，没发现问题。')
        return 0
    print('发现 %d 处问题：' % len(issues))
    for x in issues[:50]:
        print('  ' + x)
    return 1


def cmd_clear(args):
    root = args.root or _default_root()
    db = os.path.join(root, 'kbpy.db')
    if not os.path.exists(db):
        print('索引不存在：%s' % db)
        return 0
    if not args.yes:
        print('将删除：%s' % db)
        print('确认请加 --yes')
        return 1
    for suffix in ('', '-wal', '-shm'):
        p = db + suffix
        if os.path.exists(p):
            os.remove(p)
    print('已清空。')
    return 0


def cmd_backends(args):
    print('抽取后端可用性：')
    for k, v in extract.backends().items():
        print('  %-5s %s' % (k, v or '（不可用）'))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog='kbpy', description='本地知识库（Python 版）')
    ap.add_argument('--version', action='version', version='kbpy %s' % __version__)
    sub = ap.add_subparsers(dest='cmd')

    p = sub.add_parser('build', help='建库/增量更新')
    p.add_argument('items', nargs='+', help='文件或目录')
    p.add_argument('--root', help='索引目录')
    p.add_argument('--config', help='kb_config.json 路径')
    p.add_argument('--rebuild', action='store_true', help='清空后全量重建')
    p.add_argument('--full', action='store_true', help='不跳过未变文件')
    p.set_defaults(func=cmd_build)

    p = sub.add_parser('search', help='检索')
    p.add_argument('query')
    p.add_argument('k', nargs='?', type=int, default=10)
    p.add_argument('--root')
    p.add_argument('--config')
    p.add_argument('--mode', default='hybrid', choices=['bm25', 'fts', 'hybrid'])
    p.add_argument('--path', default='', help='路径过滤子串')
    p.set_defaults(func=cmd_search)

    for name, fn, hlp in (('stats', cmd_stats, '统计'),
                          ('list', cmd_list, '列出文档'),
                          ('check', cmd_check, '一致性自检'),
                          ('backends', cmd_backends, '抽取后端')):
        p = sub.add_parser(name, help=hlp)
        if name != 'backends':
            p.add_argument('--root')
            p.add_argument('--config')
        p.set_defaults(func=fn)

    p = sub.add_parser('clear', help='清空索引')
    p.add_argument('--root')
    p.add_argument('--yes', action='store_true')
    p.set_defaults(func=cmd_clear)

    args = ap.parse_args(argv)
    if not getattr(args, 'func', None):
        ap.print_help()
        return 1
    return args.func(args) or 0


if __name__ == '__main__':
    sys.exit(main())
