# kbpy —— 本地知识库（Python 版）

一个纯本地的知识库工具：Tk 图形界面 + SQLite FTS5 索引，支持增量建库、
中文短语检索与相关性排序。不联网、不依赖服务端，索引就是一个 `.db` 文件。

[English](README.en.md)

## 快速开始

双击 `kbpy_gui.bat` 启动界面（会自动探测本机 Python，无需改路径）。
命令行用 `kbpy_cli.bat`：

```bat
kbpy_cli.bat build "G:\资料"          :: 建库 / 增量更新
kbpy_cli.bat search "折叠比例怎么算" 10 :: 检索
kbpy_cli.bat stats                    :: 统计
kbpy_cli.bat check                    :: 一致性自检
```

若自动探测选错了解释器，设环境变量即可：

```bat
set KBPY_PYTHON=C:\path\to\python.exe
```

## 文档

- [完整说明（中文）](kbpy_README.md)
- [Full documentation (English)](kbpy_README.en.md)

## 许可

MIT — 见 [LICENSE](LICENSE)。
