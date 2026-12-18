# kbpy — Local Knowledge Base (Python Edition)

A fully local knowledge base tool: Tk GUI + SQLite FTS5 index, with incremental
indexing, Chinese phrase search, and relevance ranking. No network, no server —
the index is a single `.db` file.

[中文](README.md)

## Quick Start

Double-click `kbpy_gui.bat` to launch the GUI (it auto-detects Python; no path
editing needed). For the command line, use `kbpy_cli.bat`:

```bat
kbpy_cli.bat build "G:\docs"          :: build / incremental update
kbpy_cli.bat search "折叠比例怎么算" 10 :: search
kbpy_cli.bat stats                    :: statistics
kbpy_cli.bat check                    :: consistency check
```

If detection picks the wrong interpreter, override it:

```bat
set KBPY_PYTHON=C:\path\to\python.exe
```

## Documentation

- [Full documentation (English)](kbpy_README.en.md)
- [完整说明（中文）](kbpy_README.md)

## License

MIT — see [LICENSE](LICENSE).
