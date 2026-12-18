# -*- coding: utf-8 -*-
"""
kbpy.gui —— Tk 图形界面（测试用）

五个页签，对应 Pascal 版 kb_test_gui.exe 的布局：
    建库   选目录 / 文件、全量重建、增量更新、进度与日志
    检索   BM25 / FTS / 混合三种模式，显示相关度、路径#偏移、正文
    向量   Embedding 接口探测与批量生成（可选，走 bge-m3 服务）
    统计   文档数 / 块数 / 词条数 / 库体积 / 后端可用性
    测试   跑自检

启动：
    python -m kbpy.gui
或双击 kbpy_gui.bat
"""
import os
import queue
import sys
import threading
import time
import tkinter as tk
import traceback
from tkinter import filedialog, messagebox, ttk

# pythonw 启动时没有 stdout/stderr，print 或异常回溯会直接丢失。
# 这里把两者都重定向到 exe/脚本同目录的 kbpy_gui.log，出错时弹窗告知。
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        os.pardir, 'kbpy_gui.log')
LOG_PATH = os.path.abspath(LOG_PATH)


class _Tee(object):
    """把 stdout/stderr 同时写到文件（无控制台时文件是唯一出口）。"""

    def __init__(self, path, stream=None):
        self.f = open(path, 'a', encoding='utf-8', errors='replace')
        self.stream = stream

    def write(self, s):
        try:
            if self.stream is not None:
                self.stream.write(s)
        except Exception:
            pass
        try:
            self.f.write(s)
            self.f.flush()
        except Exception:
            pass

    def flush(self):
        try:
            if self.stream is not None:
                self.stream.flush()
        except Exception:
            pass
        try:
            self.f.flush()
        except Exception:
            pass


def _install_log():
    """pythonw / consoleless 时把输出落到 kbpy_gui.log。"""
    try:
        out = sys.stdout
        err = sys.stderr
        sys.stdout = _Tee(LOG_PATH, out)
        sys.stderr = _Tee(LOG_PATH, err)
    except Exception:
        pass


def _fatal(msg):
    """没有控制台时，致命错误用弹窗显示。"""
    try:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror('kbpy 启动失败', msg)
        root.destroy()
    except Exception:
        pass

if __name__ == '__main__' and __package__ in (None, ''):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kbpy import __version__, build as build_mod, extract, store as store_mod
from kbpy import search as search_mod, util
from kbpy.tokenize import tokenize

APP_TITLE = 'kbpy —— 本地知识库（Python 版 v%s）' % __version__
DEFAULT_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            'kbpy_data')


class App(tk.Tk):
    def __init__(self, start_tab=0):
        tk.Tk.__init__(self)
        self.title(APP_TITLE)
        self.geometry('1100x720')
        self.minsize(880, 560)

        self.msg_q = queue.Queue()
        self.index = None            # store.Index，延迟加载
        self.index_root = tk.StringVar(value=DEFAULT_ROOT)
        self.cfg = {}
        self.cfg_path = ''
        self.sources = []
        self._worker = None
        self._stop_flag = False
        self._search_t0 = 0.0

        self._load_cfg()
        self._build_ui()
        if start_tab and self.nb.tabs():
            idx = max(0, min(start_tab, len(self.nb.tabs()) - 1))
            self.nb.select(idx)
        self._pump()

    # ------------------------------------------------------------ 配置

    def _load_cfg(self):
        p = util.find_config(os.getcwd()) or util.find_config(
            os.path.dirname(os.path.abspath(__file__)))
        if p:
            self.cfg_path = p
            self.cfg = util.load_jsonc(p)
            root = self.cfg.get('index_root')
            # 只有当该目录下确实有 kbpy.db 时才用，否则用本模块自己的默认目录，
            # 避免误把 Pascal 版的 书_索引 当成 Python 索引。
            if root and os.path.exists(os.path.join(root, 'kbpy.db')):
                self.index_root.set(root)
        else:
            self.cfg = {}

    def _chunk_cfg(self):
        ck = self.cfg.get('chunk', {})
        return (int(ck.get('chars', 800) or 800),
                int(ck.get('overlap', 80) or 80),
                int(ck.get('byte_cap', 3200) or 3200))

    # ------------------------------------------------------------ UI

    def _build_ui(self):
        top = ttk.Frame(self, padding=(8, 6))
        top.pack(fill='x')
        ttk.Label(top, text='索引目录：').pack(side='left')
        e = ttk.Entry(top, textvariable=self.index_root, width=70)
        e.pack(side='left', fill='x', expand=True, padx=4)
        ttk.Button(top, text='浏览…', command=self._pick_root).pack(side='left')
        ttk.Button(top, text='重新载入索引', command=self._reload_index).pack(side='left', padx=4)

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill='both', expand=True, padx=8, pady=(0, 8))
        self._tab_build()
        self._tab_search()
        self._tab_vec()
        self._tab_stats()
        self._tab_test()

        bar = ttk.Frame(self, padding=(8, 0, 8, 6))
        bar.pack(fill='x')
        self.status = tk.StringVar(value='就绪')
        ttk.Label(bar, textvariable=self.status, anchor='w').pack(side='left', fill='x', expand=True)

    # ---- 建库页

    def _tab_build(self):
        f = ttk.Frame(self.nb, padding=8)
        self.nb.add(f, text='建库')

        row = ttk.Frame(f)
        row.pack(fill='x', pady=(0, 6))
        ttk.Button(row, text='添加目录…', command=self._add_dir).pack(side='left')
        ttk.Button(row, text='添加文件…', command=self._add_files).pack(side='left', padx=4)
        ttk.Button(row, text='清空列表', command=self._clear_sources).pack(side='left')
        ttk.Separator(row, orient='vertical').pack(side='left', fill='y', padx=8)
        ttk.Button(row, text='开始建库（增量）', command=lambda: self._start_build(False)).pack(side='left')
        ttk.Button(row, text='全量重建', command=lambda: self._start_build(True)).pack(side='left', padx=4)
        ttk.Button(row, text='停止', command=self._stop_work).pack(side='left')

        lf = ttk.LabelFrame(f, text='待建库来源', padding=4)
        lf.pack(fill='x', pady=(0, 6))
        self.src_list = tk.Listbox(lf, height=5, activestyle='none')
        self.src_list.pack(fill='x', side='left', expand=True)
        sb = ttk.Scrollbar(lf, orient='vertical', command=self.src_list.yview)
        sb.pack(side='right', fill='y')
        self.src_list.config(yscrollcommand=sb.set)

        pbar = ttk.Frame(f)
        pbar.pack(fill='x', pady=(4, 2))
        self.pb = ttk.Progressbar(pbar, mode='determinate', length=600)
        self.pb.pack(side='left', fill='x', expand=True)
        self.build_info = tk.StringVar(value='未开始')
        tk.Label(pbar, textvariable=self.build_info, anchor='w', width=26,
                 bg=self.cget('bg')).pack(side='left', padx=8)

        lf2 = ttk.LabelFrame(f, text='日志', padding=4)
        lf2.pack(fill='both', expand=True, pady=(6, 0))
        self.build_log = tk.Text(lf2, height=18, wrap='none', font=('Consolas', 9))
        self.build_log.pack(fill='both', expand=True, side='left')
        sb2 = ttk.Scrollbar(lf2, orient='vertical', command=self.build_log.yview)
        sb2.pack(side='right', fill='y')
        self.build_log.config(yscrollcommand=sb2.set)

    # ---- 检索页

    def _tab_search(self):
        f = ttk.Frame(self.nb, padding=8)
        self.nb.add(f, text='检索')

        row = ttk.Frame(f)
        row.pack(fill='x', pady=(0, 4))
        ttk.Label(row, text='查询：').pack(side='left')
        self.q = tk.StringVar()
        ent = ttk.Entry(row, textvariable=self.q, width=48)
        ent.pack(side='left', padx=4)
        ent.bind('<Return>', lambda e: self._do_search())
        ttk.Label(row, text='条数').pack(side='left', padx=(8, 2))
        self.k = tk.StringVar(value='10')
        ttk.Combobox(row, textvariable=self.k, values=('3', '5', '10', '20', '50'),
                     width=5, state='readonly').pack(side='left')
        ttk.Label(row, text='模式').pack(side='left', padx=(12, 2))
        self.mode = tk.StringVar(value='hybrid')
        ttk.Combobox(row, textvariable=self.mode, values=('hybrid', 'bm25', 'fts'),
                     width=8, state='readonly').pack(side='left')
        ttk.Button(row, text='检索', command=self._do_search).pack(side='left', padx=8)

        row2 = ttk.Frame(f)
        row2.pack(fill='x', pady=(0, 2))
        ttk.Label(row2, text='路径过滤：').pack(side='left')
        self.path_filter = tk.StringVar()
        ttk.Entry(row2, textvariable=self.path_filter, width=42).pack(side='left', padx=4)
        self.search_info = tk.StringVar(value='')
        tk.Label(row2, textvariable=self.search_info, fg='#0057a0',
                 bg=self.cget('bg')).pack(side='left', padx=10)

        row3 = ttk.Frame(f)
        row3.pack(fill='x', pady=(0, 4))
        ttk.Label(row3, text='RRF k').pack(side='left')
        self.rrf_k = tk.StringVar(value='60')
        ttk.Combobox(row3, textvariable=self.rrf_k, width=5, state='readonly',
                     values=('10', '30', '60', '100')).pack(side='left', padx=(2, 12))
        self.show_cov = tk.BooleanVar(value=True)
        ttk.Checkbutton(row3, text='显示覆盖率', variable=self.show_cov).pack(side='left')
        ttk.Label(row3, text='（覆盖率 = 命中块里出现的查询 bigram 比例）',
                  foreground='#888').pack(side='left', padx=10)

        lf = ttk.LabelFrame(f, text='结果', padding=4)
        lf.pack(fill='both', expand=True)
        self.result = tk.Text(lf, wrap='word', font=('Microsoft YaHei UI', 9))
        self.result.pack(fill='both', expand=True, side='left')
        sb = ttk.Scrollbar(lf, orient='vertical', command=self.result.yview)
        sb.pack(side='right', fill='y')
        self.result.config(yscrollcommand=sb.set)
        self.result.tag_config('head', foreground='#0a5', font=('Microsoft YaHei UI', 9, 'bold'))
        self.result.tag_config('path', foreground='#666')
        self.result.tag_config('body', foreground='#222')

    # ---- 向量页

    def _tab_vec(self):
        f = ttk.Frame(self.nb, padding=8)
        self.nb.add(f, text='向量')

        row = ttk.Frame(f)
        row.pack(fill='x', pady=2)
        self.vec_on = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text='启用向量检索', variable=self.vec_on).pack(side='left')
        ttk.Label(row, text='接口地址：').pack(side='left', padx=(12, 2))
        emb = (self.cfg.get('embed') or {})
        self.base_url = tk.StringVar(value=emb.get('base_url', 'http://127.0.0.1:18080/v1'))
        ttk.Entry(row, textvariable=self.base_url, width=40).pack(side='left')
        ttk.Label(row, text='模型：').pack(side='left', padx=(8, 2))
        self.model = tk.StringVar(value=emb.get('model', 'bge-m3'))
        ttk.Entry(row, textvariable=self.model, width=22).pack(side='left')
        ttk.Label(row, text='Key：').pack(side='left', padx=(8, 2))
        self.api_key = tk.StringVar(value=emb.get('api_key', 'sk-local'))
        ttk.Entry(row, textvariable=self.api_key, width=14, show='*').pack(side='left')

        row2 = ttk.Frame(f)
        row2.pack(fill='x', pady=(6, 2))
        ttk.Button(row2, text='连通性测试', command=self._probe_embed).pack(side='left')
        ttk.Button(row2, text='生成向量', command=self._build_vecs).pack(side='left', padx=4)
        ttk.Button(row2, text='清空向量', command=self._clear_vecs).pack(side='left')
        self.vec_info = tk.StringVar(value='')
        tk.Label(row2, textvariable=self.vec_info, fg='#0057a0', bg=self.cget('bg')).pack(side='left', padx=12)

        lf = ttk.LabelFrame(f, text='说明', padding=6)
        lf.pack(fill='both', expand=True, pady=(8, 0))
        tk.Message(lf, width=1000, justify='left', text=(
            '向量检索需要本地 embedding 服务（OpenAI 兼容 /v1/embeddings）。\n\n'
            '本机已验证的启动方式：\n'
            '    cd /d "E:\\ld model\\llama.cpp\\cuda"\n'
            '    llama-server.exe -m "E:\\ld model\\BGE\\bge-m3-GGUF\\bge-m3-Q8_0.gguf" ^\n'
            '        --embeddings -ngl 99 -c 16384 -b 2048 -ub 2048 --port 18080 -np 8\n\n'
            '注意：-ub 必须 >= 2048，否则长文本块会被服务端拒绝（HTTP 500），\n'
            '      整批 16 条会一起作废，导致「生成向量」每次都在同一位置失败。\n\n'
            '当前版本：向量功能已留接口，但未启用（先用 BM25 + FTS5 混合检索，\n'
            '实测 50000 块检索 2ms 级，精度足够）。'
        )).pack(fill='both', expand=True)

    # ---- 统计页

    def _tab_stats(self):
        f = ttk.Frame(self.nb, padding=8)
        self.nb.add(f, text='统计')
        row = ttk.Frame(f)
        row.pack(fill='x')
        ttk.Button(row, text='刷新', command=self._refresh_stats).pack(side='left')
        ttk.Button(row, text='一致性自检', command=self._check_index).pack(side='left', padx=4)
        self.stats_txt = tk.Text(f, height=24, wrap='none', font=('Consolas', 9))
        self.stats_txt.pack(fill='both', expand=True, pady=(6, 0))

    # ---- 测试页

    def _tab_test(self):
        f = ttk.Frame(self.nb, padding=8)
        self.nb.add(f, text='测试')
        row = ttk.Frame(f)
        row.pack(fill='x')
        ttk.Button(row, text='跑自检（31 项）', command=self._run_selftest).pack(side='left')
        self.test_txt = tk.Text(f, height=28, wrap='none', font=('Consolas', 9))
        self.test_txt.pack(fill='both', expand=True, pady=(6, 0))

    # ------------------------------------------------------------ 后台任务

    def _pump(self):
        try:
            while True:
                kind, payload = self.msg_q.get_nowait()
                if kind == 'log':
                    self.build_log.insert('end', payload + '\n')
                    self.build_log.see('end')
                elif kind == 'progress':
                    i, total = payload
                    self.pb['maximum'] = max(total, 1)
                    self.pb['value'] = i
                    pct = (100.0 * i / total) if total else 0
                    self.build_info.set('%d / %d  (%.1f%%)' % (i, total, pct))
                elif kind == 'build_done':
                    self._on_build_done(payload)
                elif kind == 'text':
                    self.test_txt.insert('end', payload + '\n')
                    self.test_txt.see('end')
                elif kind == 'status':
                    self.status.set(payload)
        except queue.Empty:
            pass
        self.after(80, self._pump)

    def _worker_run(self, fn):
        if self._worker and self._worker.is_alive():
            messagebox.showinfo('提示', '已有任务在跑，请等它结束或先点停止。')
            return False
        self._stop_flag = False
        self._worker = threading.Thread(target=fn, daemon=True)
        self._worker.start()
        return True

    def _stop_work(self):
        self._stop_flag = True
        self.status.set('正在停止…（当前文件处理完即停）')

    # ------------------------------------------------------------ 建库

    def _add_dir(self):
        d = filedialog.askdirectory(title='选择要建库的目录')
        if d:
            self.sources.append(d)
            self.src_list.insert('end', d)

    def _add_files(self):
        fs = filedialog.askopenfilenames(title='选择文件')
        for f in fs:
            self.sources.append(f)
            self.src_list.insert('end', f)

    def _clear_sources(self):
        self.sources = []
        self.src_list.delete(0, 'end')

    def _start_build(self, rebuild):
        if not self.sources:
            messagebox.showinfo('提示', '先添加目录或文件。')
            return
        if rebuild and not messagebox.askyesno(
                '确认', '全量重建会清空现有索引，确定吗？'):
            return
        root = self.index_root.get().strip()
        if not root:
            messagebox.showinfo('提示', '先填索引目录。')
            return

        self.build_log.delete('1.0', 'end')
        self.pb['value'] = 0
        self._close_index()
        sources = list(self.sources)
        chars, overlap, byte_cap = self._chunk_cfg()

        def run():
            self.msg_q.put(('status', '建库中…'))
            self.msg_q.put(('log', '索引：%s' % root))
            self.msg_q.put(('log', '切块：%d 字 / 重叠 %d 字 / 字节上限 %d'
                            % (chars, overlap, byte_cap)))
            last = [0.0]

            def progress(i, total, path):
                now = time.time()
                if now - last[0] > 0.08:
                    last[0] = now
                    self.msg_q.put(('progress', (i + 1, total)))
                    self.msg_q.put(('log', '[%d/%d] %s' % (i + 1, total, path)))
                if self._stop_flag:
                    raise KeyboardInterrupt

            try:
                st = build_mod.build(root, sources, self.cfg,
                                     progress=progress, rebuild=rebuild)
                self.msg_q.put(('log', ''))
                self.msg_q.put(('log', '── 完成 ──'))
                self.msg_q.put(('log', st.summary()))
                info = build_mod.stats_of(root)
                if info:
                    self.msg_q.put(('log', '索引：%d 篇 · %d 块 · %d 词条 · %s' % (
                        info['docs'], info['chunks'], info['terms'],
                        util.fmt_bytes(info['db_bytes']))))
                if st.errors:
                    self.msg_q.put(('log', ''))
                    self.msg_q.put(('log', '跳过的文件（%d 个）：' % len(st.errors)))
                    for p, why in st.errors[:60]:
                        self.msg_q.put(('log', '  %s -> %s' % (os.path.basename(p), why)))
                self.msg_q.put(('build_done', None))
            except KeyboardInterrupt:
                self.msg_q.put(('log', '已停止。'))
                self.msg_q.put(('build_done', None))
            except Exception as e:
                import traceback
                self.msg_q.put(('log', '出错：%s' % e))
                self.msg_q.put(('log', traceback.format_exc()))
                self.msg_q.put(('build_done', None))

        self._worker_run(run)

    def _on_build_done(self, _):
        self.pb['value'] = 0
        self.status.set('建库结束')
        self.index = None      # 强制下次检索重新加载
        self._refresh_stats()

    # ------------------------------------------------------------ 检索

    def _open_index(self):
        if self.index is not None:
            return self.index
        root = self.index_root.get().strip()
        db = os.path.join(root, 'kbpy.db')
        if not os.path.exists(db):
            messagebox.showinfo('提示', '索引不存在：\n%s\n\n先到「建库」页建索引。' % db)
            return None
        self.status.set('正在加载索引…')
        self.update_idletasks()
        t0 = time.time()
        try:
            self.index = store_mod.Index(db)
        except Exception as e:
            messagebox.showerror('加载失败', str(e))
            return None
        self.status.set('索引已加载（%.3f 秒，%d 篇 / %d 块）'
                        % (time.time() - t0, len(self.index.docs),
                           self.index.n_chunks))
        return self.index

    def _close_index(self):
        if self.index is not None:
            try:
                self.index.close()
            except Exception:
                pass
            self.index = None

    def _do_search(self):
        q = self.q.get().strip()
        if not q:
            return
        ix = self._open_index()
        if ix is None:
            return
        k = int(self.k.get() or 10)
        mode = self.mode.get()
        pf = self.path_filter.get().strip()

        t0 = time.time()
        try:
            if mode in ('bm25', 'fts'):
                hits = search_mod.fts(ix, q, k=k, path_prefix=pf)
                extra = '（FTS5 bm25）'
            else:
                hits, info = search_mod.hybrid(ix, q, k=k, path_prefix=pf,
                                               rrf_k=int(self.rrf_k.get() or 60))
                extra = '（OR %d / AND %d，RRF k=%s）' % (
                    info.get('or', 0), info.get('and', 0), self.rrf_k.get())
        except Exception as e:
            messagebox.showerror('检索出错', str(e))
            return
        dt = (time.time() - t0) * 1000

        self.result.delete('1.0', 'end')
        if not hits:
            self.result.insert('end', '没有命中。\n\n可以试试：\n'
                                      '  · 换更短的词（中文按字+相邻两字建索引，太长的词组反而查不到）\n'
                                      '  · 切换到 bm25 / fts 单模式对比\n'
                                      '  · 确认索引里有相关内容（看「统计」页）\n')
            self.search_info.set('0 条，%.1f ms' % dt)
            return

        self.search_info.set('%d 条，%.1f ms %s' % (len(hits), dt, extra))
        for i, h in enumerate(hits):
            path = ix.path_of(h.doc_id)
            body = ix.body_of(h.rid).replace('\r', ' ').replace('\n', ' ')
            if len(body) > 400:
                body = body[:400] + '…'
            cov = ''
            if self.show_cov.get():
                cov = '   覆盖 %.0f%%' % (100.0 * (h.coverage or 0))
            head = '[%d] 相关度 %.3f   BM25 %.2f%s   %s#L%d  （%s）\n' % (
                i + 1, h.relevance or 0, h.bm25 or 0, cov, path, h.offset,
                (h.heading or '').replace('\x01', ' > '))
            self.result.insert('end', head, 'head')
            self.result.insert('end', '    ' + body + '\n\n', 'body')

    # ------------------------------------------------------------ 向量

    def _vec_cfg(self):
        return {
            'base_url': self.base_url.get().strip(),
            'model': self.model.get().strip(),
            'api_key': self.api_key.get().strip(),
        }

    def _probe_embed(self):
        import json
        import urllib.request
        cfg = self._vec_cfg()
        url = cfg['base_url'].rstrip('/')
        if not url.endswith('/embeddings'):
            url = url + '/embeddings'
        body = json.dumps({'input': ['连通性测试'], 'model': cfg['model']}).encode()
        req = urllib.request.Request(url, body, {'Content-Type': 'application/json'})
        if cfg['api_key']:
            req.add_header('Authorization', 'Bearer ' + cfg['api_key'])
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                d = json.loads(r.read().decode('utf-8'))
            dim = len(d['data'][0]['embedding'])
            self.vec_info.set('连通正常，维度 %d' % dim)
        except Exception as e:
            self.vec_info.set('失败：%s' % e)

    def _build_vecs(self):
        messagebox.showinfo('暂未启用',
                            '向量生成功能还没接进来。\n\n'
                            '当前混合检索用 BM25 + FTS5 两路，不需要向量服务。')
        self.vec_info.set('未启用')

    def _clear_vecs(self):
        self.vec_info.set('未启用')

    # ------------------------------------------------------------ 统计

    def _refresh_stats(self):
        root = self.index_root.get().strip()
        info = build_mod.stats_of(root) if root else None
        self.stats_txt.delete('1.0', 'end')
        if not info:
            self.stats_txt.insert('end', '索引不存在：%s\n' % root)
            return
        chars, overlap, byte_cap = self._chunk_cfg()
        lines = [
            '索引目录   : %s' % root,
            '库文件     : %s' % info['db_path'],
            '库体积     : %s' % util.fmt_bytes(info['db_bytes']),
            '文档数     : %d 篇' % info['docs'],
            '块数       : %d 个' % info['chunks'],
            '索引版本   : v%s   FTS5=%s' % (info.get('version', '?'),
                                            info.get('fts')),
            '',
            '切块配置   : %d 字 / 重叠 %d 字 / 字节上限 %d' % (chars, overlap, byte_cap),
            '分词方式   : 中文单字 + 相邻两字 bigram；ASCII 连续字母数字(>=2)',
            '检索方式   : FTS5 bm25（OR 路召回 + AND 路精度） → RRF 融合 → 覆盖率重排',
            '中文分词   : 每字 unigram（库内逐字插空格）+ 查询用 bigram 短语',
            '标题加权   : bm25(fts, 1.0, 2.0)  —— heading 列 2 倍',
            '',
            '抽取后端：',
        ]
        for k, v in sorted(extract.backends().items()):
            lines.append('  %-5s %s' % (k, v or '（不可用）'))
        self.stats_txt.insert('end', '\n'.join(lines))

    def _check_index(self):
        root = self.index_root.get().strip()
        db = os.path.join(root, 'kbpy.db')
        if not os.path.exists(db):
            messagebox.showinfo('提示', '索引不存在。')
            return
        self.stats_txt.delete('1.0', 'end')
        con = store_mod.connect(db)
        issues = []
        try:
            for did, path, nch in con.execute('SELECT id,path,chunks FROM docs'):
                if not os.path.exists(path):
                    issues.append('源文件不存在：%s' % path)
                    continue
                real = con.execute('SELECT COUNT(*) FROM chunks WHERE doc_id=?',
                                   (did,)).fetchone()[0]
                if real != nch:
                    issues.append('%s 声明 %d 块，实际 %d 块'
                                  % (os.path.basename(path), nch, real))
            orphan = con.execute(
                'SELECT COUNT(*) FROM chunks WHERE doc_id NOT IN (SELECT id FROM docs)'
            ).fetchone()[0]
            if orphan:
                issues.append('孤儿块：%d 个' % orphan)
            n_fts = con.execute('SELECT COUNT(*) FROM fts').fetchone()[0]
            n_ch = con.execute('SELECT COUNT(*) FROM chunks').fetchone()[0]
            if n_fts != n_ch:
                issues.append('fts 行数 %d 与 chunks %d 不一致（需重建 FTS）'
                              % (n_fts, n_ch))
        finally:
            con.close()
        if not issues:
            self.stats_txt.insert('end', '一致性自检通过，没发现问题。\n')
        else:
            self.stats_txt.insert('end', '发现 %d 处问题：\n' % len(issues))
            for x in issues[:80]:
                self.stats_txt.insert('end', '  ' + x + '\n')

    # ------------------------------------------------------------ 测试

    def _run_selftest(self):
        self.test_txt.delete('1.0', 'end')

        def run():
            import io
            import contextlib
            buf = io.StringIO()
            try:
                from kbpy import selftest
                with contextlib.redirect_stdout(buf):
                    rc = selftest.main()
                txt = buf.getvalue()
                for line in txt.splitlines():
                    self.msg_q.put(('text', line))
                self.msg_q.put(('text', ''))
                self.msg_q.put(('text', '退出码 = %d' % rc))
            except Exception as e:
                import traceback
                self.msg_q.put(('text', '出错：%s' % e))
                self.msg_q.put(('text', traceback.format_exc()))

        self._worker_run(run)

    def _reload_index(self):
        self._close_index()
        self._open_index()
        self._refresh_stats()

    def _pick_root(self):
        d = filedialog.askdirectory(title='选择索引目录')
        if d:
            self.index_root.set(d)
            self._reload_index()


def _parse_argv(argv):
    start_tab = 0
    query = None
    for a in argv:
        if a.startswith('--tab='):
            try:
                start_tab = int(a.split('=', 1)[1])
            except ValueError:
                start_tab = 0
        elif a.startswith('--query='):
            query = a.split('=', 1)[1]
    return start_tab, query


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    _install_log()
    start_tab, query = _parse_argv(argv)
    try:
        app = App(start_tab=start_tab)
    except Exception:
        tb = traceback.format_exc()
        print(tb)
        _fatal('界面初始化失败（详细见 kbpy_gui.log）\n\n' + tb[-1200:])
        return 1

    # 未捕获异常：写日志 + 弹窗，别让窗口静默消失
    def _tk_exc(exc_type, exc_value, exc_tb):
        tb = ''.join(traceback.format_exception(exc_type, exc_value, exc_tb))
        print(tb)
        try:
            messagebox.showerror('kbpy 出错', tb[-1200:])
        except Exception:
            pass

    app.report_callback_exception = _tk_exc
    sys.excepthook = lambda t, v, tb: _tk_exc(t, v, tb)

    try:
        app._refresh_stats()
    except Exception:
        print(traceback.format_exc())

    if query:
        app.q.set(query)
        app.after(400, app._do_search)

    app.mainloop()
    return 0


if __name__ == '__main__':
    sys.exit(main() or 0)
