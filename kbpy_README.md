# kbpy —— 本地知识库（Python 版）

一个纯本地的知识库工具：Tk 图形界面，SQLite + FTS5 存索引，支持增量建库、
中文短语检索与结果相关性排序。不联网、不依赖服务端，索引就是一个 `.db` 文件。

---

## 一、快速开始

双击 **`kbpy_gui.bat`** 启动界面（无黑框；若界面没出现，看同目录的
`kbpy_gui.log`，或改用 `kbpy_gui_debug.bat` 看控制台输出）。

**不需要改脚本里的 Python 路径**：三个启动脚本会自动探测本机可用的 Python
（按 `py -3` → PATH → 常见安装目录的顺序，且只选装了 `tkinter` 的解释器，
避开缺依赖的环境）。如果自动探测选错了，设环境变量指定即可：

```bat
set KBPY_PYTHON=C:\path\to\python.exe
kbpy_gui.bat
```

命令行用 `kbpy_cli.bat`：

```bat
kbpy_cli.bat build "G:\资料"                 :: 建库 / 增量更新
kbpy_cli.bat build "G:\资料" --rebuild       :: 全量重建
kbpy_cli.bat search "折叠比例怎么算" 10       :: 检索（默认 hybrid）
kbpy_cli.bat search "折叠" 5 --mode=fts      :: 只用 FTS5
kbpy_cli.bat stats                           :: 统计
kbpy_cli.bat list                            :: 列出文档
kbpy_cli.bat check                           :: 一致性自检
kbpy_cli.bat backends                        :: 抽取后端可用性
```

- `--root=` 指定索引位置：命令行默认当前目录 `kb_data`，界面默认 `kbpy_data`。
- `--config=` 指定配置文件；不指定时从当前目录向上最多找 4 层 `kb_config.json`。
- 配置是带 `//` 注释的 JSON（JSONC），标准 `json` 模块解析不了，由 `util.py` 先剥注释。

> 命令行在中文控制台可能乱码（codepage 问题），先执行 `chcp 65001`，或直接用界面。

---

## 二、界面用法

### 建库

「添加目录…」→「开始建库（增量）」或「全量重建」。
进度条显示百分比，日志逐个文件列出，跳过原因汇总在末尾。

增量判断：先比 `size + mtime`，都变了才读正文比 md5。
**改一个文件只重算那一个。**

### 检索

| 控件 | 说明 |
|---|---|
| 查询 | 回车即搜 |
| 条数 | 3 / 5 / 10 / 20 / 50 |
| 模式 | `hybrid`（默认）/ `bm25` / `fts` |
| 路径过滤 | 只搜路径含该子串的文档 |
| RRF k | 融合平滑常数，默认 60 |
| 显示覆盖率 | 结果里显示「覆盖 100%」 |

结果行：

```
[1] 相关度 1.000  BM25 26.82  覆盖 100%  ...\经济学原理.chm#L450421  （经济学原理.chm）
    正文前 400 字…
```

### 统计与自检

- **统计**：文档数 / 块数 / 索引版本 / 库体积 / 抽取后端可用性。
- **一致性自检**：查源文件缺失、块数不符、fts 与 chunks 行数不一致。
- **测试**：一键跑 47 项自检。

---

## 三、文件清单

```
kbpy/
  kbpy/                      Python 包
    __init__.py              版本号
    __main__.py              python -m kbpy 入口
    util.py                  JSONC 配置 / 编码识别 / 目录扫描 / 过滤规则
    tokenize.py              中文 bigram 分词
    chunk.py                 切块（含超长行切分）
    extract.py               PDF / DOCX / CHM / DOC / RTF 抽取
    store.py                 SQLite + FTS5（写入 / 读取 / 迁移）
    build.py                 建库编排（扫描 / 增量 / 进度）
    search.py                检索（FTS / hybrid）
    cli.py                   命令行
    gui.py                   Tk 界面
    selftest.py              自检（47 项）
  kbpy_gui.bat               双击启动界面（无控制台）
  kbpy_gui_debug.bat         带控制台的界面启动器
  kbpy_cli.bat               命令行包装
  _kbpy_py.bat               Python 解释器自动探测（被上面三个调用）
  kbpy_data\kbpy.db          界面默认索引
  kb_config.json             可选配置（带 // 注释也认）
```

---

## 四、技术要点

### 索引结构（`kbpy_data\kbpy.db`）

```sql
meta(key, value)                                  版本 / next_rid
docs(id, path, size, mtime, hash, chunks, stale)
chunks(rid, doc_id, seq, off, heading, body, dlen)   rid = 全局块号
fts    FTS5(rowid->rid, seg, hd)                     seg=正文 hd=标题
```

倒排索引交给 SQLite FTS5：在磁盘上按 term 走 B 树，按需查 chunks 取正文，
内存占用与库大小无关。早期版本自建 `post(term, rid, tf)` bigram 倒排表，
在 13.6 万块 / 260 万词时膨胀到 1.4 亿行，载入要读 1.4 亿行进 Python dict，
耗时 165 秒且吃掉 3.2 GB 内存；FTS5 没有这个问题。

### 中文检索的三个坑

库里 `折叠` 存成 ` 折  叠 `（逐字插空格）：

| 写法 | 结果 |
|---|---|
| `"折叠"` | **0 条** —— 库里没有「折叠」这个连续 token |
| `"折" AND "叠"` | 命中，但含「折磨人…溃败」这类**假阳性** |
| `"折 叠"` | ✅ 短语查询，要求相邻 |

但**不能把所有 token 都 AND**：`折叠比例怎么算` 产生 13 个 token
（6 单字 + 6 bigram + 1），全 AND 相邻命中 → 0 条。

所以 hybrid 走两路融合：

```
A) "折 叠" OR "叠 比" OR "比 例" OR ...    ← 召回广，保证有结果
B) "折 叠" AND "叠 比" AND "比 例" AND ... ← 精度高，可能 0 条
        ↓
      RRF 融合 (k=60)
        ↓
   候选池按「覆盖率 × 1000 + bm25」重排
```

**覆盖率**必须参与排序。不加的话，`"比 例"` 这种常见 bigram 会让
「笑话」「歌词一万首」挤掉真正讲折叠比例的文档。加了之后：

```
【折叠比例怎么算】
  1.000  cov=50%  财富对话.chm          ← 同时含「折叠」「比例」
  0.680  cov=33%  脊髓损伤的康复.chm     ← 只含其中一个
```

### 标题加权

```sql
bm25(fts, 1.0, 2.0)   -- seg 列 1.0 倍，hd 列 2.0 倍
```

标题路径命中时得分更高。`脊髓损伤的康复.chm` 的所有块 heading 里都有
书名，所以搜书名时必定命中。

### 抽取后端

| 类型 | 后端 |
|---|---|
| txt/md/log/csv/html | 直接读，自动识别 UTF-8 / UTF-8-BOM / GB18030 |
| PDF | `pdftotext`（poppler）优先，其次 `pypdf` |
| DOCX | `zipfile` 直接读 `word/document.xml`（无需第三方库） |
| CHM | `hh.exe -decompile`（Windows 自带） |
| DOC/RTF | Word COM + pywin32，失败退回内置 RTF 剥离 |

**CHM 的坑**：`hh.exe -decompile` 对**中文路径**会静默失败（返回码 0，
一个文件都不出）。必须先把 .chm 复制到 ASCII 临时名再解包。

切块方面有两个处理：

1. **超长单行**：单行超过 `chars` 就按句读切开，实测最大块 881 字，
   避免超长块把 embedding 服务打成 HTTP 500。
2. **正文含 `\x01`**：原文里若含 `\x01`（本是块分隔符），会被切成大量空块，
   产生内容完全相同的垃圾向量。现在切块不依赖字节分隔符。

### 版本迁移

`store.rebuild_fts(index_root)` 可以从 `chunks` 表重建 FTS，
**不重新抽取源文件**。v2（2.47 GB，含 post 表）迁到 v3 用了 152 秒，
体积降到 0.97 GB。建库时检测到旧版本会自动迁移。

---

## 五、向量检索（未启用）

界面「向量」页留了连通性测试，但**生成未实现**。

瓶颈在 GPU 推理，不在语言层。实测 bge-m3 在 GTX 1050 Ti 上：

```
batch =  8  →  3.64 块/秒
batch = 16  →  3.74 块/秒
batch = 32  →  3.72 块/秒      ← batch 加大没用，卡在算力
```

13.6 万块 ≈ **10 小时**。换任何语言写都一样。

如果要接，`llama-server` 的 **`-ub` 必须 ≥ 2048**，否则长文本块会被
服务端拒绝（HTTP 500），整批一起作废。

---

## 六、已知限制

- 中文只有 bigram，没有词典，「上下」也会命中「上下文」。
  靠 AND 路 + 覆盖率压制，但不是根治。彻底解决需要 jieba 之类分词器。
- 13.6 万块要 989 MB 磁盘、检索 5~85 ms（短查询快，长查询慢）。
- PDF 扫描件没有文本层时抽不出来（会记到「跳过原因」里）。
- FTS5 需要 SQLite ≥ 3.9。本机 3.33.0 可用。
- `heading` 用 `\x01` 连接层级，界面显示时替换成 ` > `。

---

## 七、快速验证

```bat
kbpy_cli.bat backends
```

应输出：

```
抽取后端可用性：
  pdf   pypdf
  docx  zipfile
  chm   hh.exe -decompile
  doc   Word COM + pywin32
  rtf   Word COM
```

```bat
kbpy_cli.bat build "G:\我的资料\文章"
kbpy_cli.bat search "折叠" 5
```

```bat
:: 自检 47 项（用已探测到的 Python；或把 %KBPY_PY% 换成你的 python.exe）
set PYTHONPATH=.
set PYTHONIOENCODING=utf-8
call _kbpy_py.bat
"%KBPY_PY%" -m kbpy.selftest
```
