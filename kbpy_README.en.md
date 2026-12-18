# kbpy — Local Knowledge Base (Python Edition)

A fully local knowledge base tool: a Tk GUI, SQLite + FTS5 for the index,
incremental indexing, Chinese phrase search, and relevance-ranked results.
No network, no server — the index is a single `.db` file.

---

## 1. Quick Start

Double-click **`kbpy_gui.bat`** to launch the GUI (no console window). If the
window does not appear, check `kbpy_gui.log` in the same folder, or use
`kbpy_gui_debug.bat` to see console output.

**You do not need to edit any hard-coded Python path.** All three launcher
scripts detect a usable Python automatically (trying `py -3`, then PATH, then
common install locations), and only accept interpreters that have `tkinter`
installed, so environments missing dependencies are skipped. If detection
picks the wrong one, override it with an environment variable:

```bat
set KBPY_PYTHON=C:\path\to\python.exe
kbpy_gui.bat
```

For the command line, use `kbpy_cli.bat`:

```bat
kbpy_cli.bat build "G:\docs"                 :: build / incremental update
kbpy_cli.bat build "G:\docs" --rebuild       :: full rebuild
kbpy_cli.bat search "折叠比例怎么算" 10       :: search (hybrid by default)
kbpy_cli.bat search "折叠" 5 --mode=fts      :: FTS5 only
kbpy_cli.bat stats                           :: statistics
kbpy_cli.bat list                            :: list documents
kbpy_cli.bat check                           :: consistency check
kbpy_cli.bat backends                        :: available extraction backends
```

- `--root=` sets the index location: CLI defaults to `kb_data` in the current
  directory; the GUI defaults to `kbpy_data`.
- `--config=` sets the config file; otherwise `kb_config.json` is searched up
  to 4 levels up from the current directory.
- The config is JSON with `//` comments (JSONC). The standard `json` module
  cannot parse it, so `util.py` strips comments first.

> Chinese console output may be garbled due to codepage issues. Run
> `chcp 65001` first, or just use the GUI.

---

## 2. Using the GUI

### Building the index

Click "Add Directory…", then "Start Build (Incremental)" or "Full Rebuild".
The progress bar shows a percentage and the log lists files one by one, with
skipped files summarized at the end.

Incremental logic: compare `size + mtime` first; only if both changed is the
content read and compared by md5. **Changing one file only recomputes that
file.**

### Searching

| Control | Description |
|---|---|
| Query | Press Enter to search |
| Results | 3 / 5 / 10 / 20 / 50 |
| Mode | `hybrid` (default) / `bm25` / `fts` |
| Path filter | Only search documents whose path contains this substring |
| RRF k | Fusion smoothing constant, default 60 |
| Show coverage | Display "coverage 100%" in results |

Result line:

```
[1] relevance 1.000  BM25 26.82  coverage 100%  ...\Economics.chm#L450421  (Economics.chm)
    first 400 characters of the chunk…
```

### Statistics and self-check

- **Statistics**: document count / chunk count / index version / database size /
  extraction backend availability.
- **Consistency check**: missing source files, chunk count mismatches, and
  row count mismatches between `fts` and `chunks`.
- **Test**: run all 47 self-checks with one click.

---

## 3. File Layout

```
kbpy/
  kbpy/                      Python package
    __init__.py              version number
    __main__.py              entry point for python -m kbpy
    util.py                  JSONC config / encoding detection / directory scan / filters
    tokenize.py              Chinese bigram tokenization
    chunk.py                 chunking (including long-line splitting)
    extract.py               PDF / DOCX / CHM / DOC / RTF extraction
    store.py                 SQLite + FTS5 (write / read / migrate)
    build.py                 build orchestration (scan / incremental / progress)
    search.py                search (FTS / hybrid)
    cli.py                   command line
    gui.py                   Tk GUI
    selftest.py              self-checks (47 items)
  kbpy_gui.bat               double-click to launch the GUI (no console)
  kbpy_gui_debug.bat         GUI launcher with console
  kbpy_cli.bat               command-line wrapper
  _kbpy_py.bat               Python interpreter auto-detection (used by the three above)
  kbpy_data\kbpy.db          default GUI index
  kb_config.json             optional config (with // comments accepted)
```

---

## 4. Technical Details

### Index structure (`kbpy_data\kbpy.db`)

```sql
meta(key, value)                                  version / next_rid
docs(id, path, size, mtime, hash, chunks, stale)
chunks(rid, doc_id, seq, off, heading, body, dlen)  rid = global chunk id
fts    FTS5(rowid->rid, seg, hd)                    seg = body, hd = heading
```

The inverted index is delegated to SQLite FTS5: terms are stored in a B-tree
on disk, and chunk text is fetched on demand, so memory usage is independent
of database size. An earlier version maintained its own
`post(term, rid, tf)` bigram table; at 136,000 chunks / 2.6 million terms it
ballooned to 140 million rows, and loading those rows into a Python dict took
165 seconds and 3.2 GB of RAM. FTS5 does not have this problem.

### Three pitfalls of Chinese search

In the index, `折叠` is stored as ` 折  叠 ` (spaces inserted between
characters):

| Query | Result |
|---|---|
| `"折叠"` | **0 hits** — there is no continuous `折叠` token in the index |
| `"折" AND "叠"` | Hits, but includes **false positives** such as `折磨人…溃败` |
| `"折 叠"` | ✅ Phrase query requiring adjacency |

But **you cannot AND all tokens**: `折叠比例怎么算` produces 13 tokens
(6 single characters + 6 bigrams + 1), and requiring all of them to be
adjacent gives 0 hits.

So hybrid mode fuses two paths:

```
A) "折 叠" OR "叠 比" OR "比 例" OR ...    ← broad recall, always returns something
B) "折 叠" AND "叠 比" AND "比 例" AND ... ← high precision, may return 0
        ↓
      RRF fusion (k=60)
        ↓
   rerank candidates by "coverage × 1000 + bm25"
```

**Coverage must take part in ranking.** Without it, common bigrams like
`"比 例"` let documents such as "jokes" or "10,000 lyrics" push aside the
documents that actually discuss folding ratios. With it:

```
[折叠比例怎么算]
  1.000  cov=50%  Wealth Dialogue.chm       ← contains both 折叠 and 比例
  0.680  cov=33%  Spinal Cord Rehab.chm     ← contains only one of them
```

### Heading weighting

```sql
bm25(fts, 1.0, 2.0)   -- seg column ×1.0, hd column ×2.0
```

Heading path matches score higher. Every chunk heading of
`Spinal Cord Rehab.chm` contains the book title, so searching for the title
always hits.

### Extraction backends

| Format | Backend |
|---|---|
| txt/md/log/csv/html | Read directly; auto-detect UTF-8 / UTF-8-BOM / GB18030 |
| PDF | `pdftotext` (poppler) first, then `pypdf` |
| DOCX | `zipfile` reads `word/document.xml` directly (no third-party library) |
| CHM | `hh.exe -decompile` (built into Windows) |
| DOC/RTF | Word COM + pywin32, falling back to built-in RTF stripping |

**CHM gotcha**: `hh.exe -decompile` silently fails on **Chinese paths**
(exit code 0, no files extracted). Copy the `.chm` to an ASCII temporary name
before decompiling.

Two chunking fixes:

1. **Very long lines**: a line longer than `chars` is split at punctuation;
   the largest observed chunk is 881 characters, which prevents oversized
   chunks from causing HTTP 500 errors at the embedding service.
2. **Body text containing `\x01`**: if the source contains `\x01` (normally
   the chunk separator), it would be split into a large number of empty
   chunks and produce identical junk vectors. Chunking no longer relies on
   byte separators.

### Version migration

`store.rebuild_fts(index_root)` rebuilds FTS from the `chunks` table
**without re-extracting source files**. Migrating v2 (2.47 GB, including the
post table) to v3 took 152 seconds and reduced the size to 0.97 GB. Old
versions are migrated automatically when building.

---

## 5. Vector Search (Not Enabled)

The Vector tab in the GUI has a connectivity test, but **vector generation is
not implemented**.

The bottleneck is GPU inference, not the language. Measured with bge-m3 on a
GTX 1050 Ti:

```
batch =  8  →  3.64 chunks/s
batch = 16  →  3.74 chunks/s
batch = 32  →  3.72 chunks/s      ← larger batches do not help; compute-bound
```

136,000 chunks ≈ **10 hours**. Rewriting in another language would not help.

If you wire it up, `llama-server`'s **`-ub` must be ≥ 2048**; otherwise long
chunks are rejected by the server (HTTP 500) and the whole batch is lost.

---

## 6. Known Limitations

- Chinese uses bigrams only, with no dictionary: `上下` also matches
  `上下文`. The AND path and coverage suppress this but do not eliminate it;
  a proper tokenizer such as jieba would be needed to fix it.
- 136,000 chunks require 989 MB of disk space and take 5–85 ms to search
  (short queries are fast, long ones slower).
- Scanned PDFs without a text layer cannot be extracted (they are recorded
  under "skipped reasons").
- FTS5 requires SQLite ≥ 3.9; 3.33.0 is available locally.
- `heading` joins levels with `\x01`; the GUI displays it as ` > `.

---

## 7. Quick Verification

```bat
kbpy_cli.bat backends
```

Expected output:

```
Extraction backends:
  pdf   pypdf
  docx  zipfile
  chm   hh.exe -decompile
  doc   Word COM + pywin32
  rtf   Word COM
```

```bat
kbpy_cli.bat build "G:\My Docs\Articles"
kbpy_cli.bat search "折叠" 5
```

```bat
:: 47 self-checks (use the detected Python, or replace %KBPY_PY% with your python.exe)
set PYTHONPATH=.
set PYTHONIOENCODING=utf-8
call _kbpy_py.bat
"%KBPY_PY%" -m kbpy.selftest
```
