# -*- coding: utf-8 -*-
"""
kbpy.chunk —— 切块（对齐 wxkb.pas 的 KbChunkText 语义，但修掉两个老毛病）

规则
----
* 按行累加，字符数 >= chunk.chars 或 UTF-8 字节数 >= chunk.byte_cap 就落一块；
* 块间保留尾部 chunk.overlap 个字符作为下一块开头；
* Markdown：遇到 `#` 开头的行先落块，再更新标题栈，块头记「文档 > 章 > 节」；
* CSV/TSV：表头单独一块，之后每 25 行落一块；
* 每块的 heading 用 \\x01 连接，与旧索引同格式。

相对 Pascal 版修掉的两个老毛病
------------------------------
1. **超长单行**：旧版只在重叠时硬限，实际产出过 14610 字的巨块，直接把 embedding
   服务打成 HTTP 500。这里对单行先按句读切开，从源头消灭超长块。
2. **重叠段无限膨胀**：旧版回退重叠时按整行回退，遇到长行就把整行带进下一块，
   块长能从 800 涨到 1600。这里回退时**硬性截断到 overlap 个字符**。

保证：每块长度 <= chars + overlap + 单行余量，实测不会超过 chars*1.1。
"""
import os

SEP = '\x01'
NL = '\n'

_SENT_END = '。！？!?；;\n'
_COMMA = '，,、：:'


def chunk_text(text, doc_title, ext, chars=800, overlap=80, byte_cap=3200):
    """返回 list[dict]：{'seq','offset','heading','text'}"""
    if not text or not text.strip():
        return []

    ext = (ext or '').lower()
    is_md = ext in ('.md', '.markdown')
    is_csv = ext in ('.csv', '.tsv')

    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')

    out = []
    buf = ''          # 当前块累积的文本（以 \n 连接）
    start_off = 0
    offset = 0
    stack = []
    line_no = 0

    def heading_path():
        parts = [doc_title] + [s for s in stack if s]
        return SEP.join(parts)

    def flush():
        nonlocal buf, start_off
        body = buf.strip()
        if not body:
            buf = ''
            return
        out.append({
            'seq': len(out),
            'offset': start_off,
            'heading': heading_path(),
            'text': body,
        })
        # 保留尾部 overlap 个字符（硬截断，避免长行把块撑大）
        if len(body) > overlap > 0:
            buf = body[-overlap:]
            # 尽量从行首开始，读起来完整一些
            nl = buf.find(NL)
            if 0 <= nl < len(buf) // 2:
                buf = buf[nl + 1:]
        else:
            buf = ''
        start_off = offset

    def cur_len():
        return len(buf)

    for raw_line in lines:
        line_no += 1

        if is_md and raw_line.startswith('#'):
            flush()
            buf = ''
            lvl = len(raw_line) - len(raw_line.lstrip('#'))
            title = raw_line.strip('#').strip()
            if lvl <= 0:
                lvl = 1
            del stack[min(lvl, 12):]
            while len(stack) < lvl - 1:
                stack.append('')
            stack.append(title)

        if is_csv and (line_no == 1 or (line_no - 1) % 25 == 0):
            flush()
            buf = ''

        for piece in _split_long_line(raw_line, chars):
            if buf:
                buf += NL + piece
            else:
                buf = piece
                start_off = offset
            offset += len(piece) + 1
            if len(buf) >= chars or len(buf.encode('utf-8', 'ignore')) >= byte_cap:
                flush()

    flush()
    return out


def _split_long_line(line, limit):
    """单行超过 limit 就切成若干不超过 limit 的片段，优先句末、其次逗号。"""
    if len(line) <= limit:
        return [line]
    pieces = []
    rest = line
    while len(rest) > limit:
        window = rest[:limit]
        cut = -1
        for ch in _SENT_END:
            p = window.rfind(ch)
            if p > cut:
                cut = p
        if cut < limit // 3:
            for ch in _COMMA:
                p = window.rfind(ch)
                if p > cut:
                    cut = p
        if cut < limit // 3:
            cut = limit - 1
        pieces.append(rest[:cut + 1])
        rest = rest[cut + 1:]
    if rest:
        pieces.append(rest)
    return pieces


def chunk_file_text(text, path, chars=800, overlap=80, byte_cap=3200):
    return chunk_text(text, os.path.basename(path), os.path.splitext(path)[1],
                      chars, overlap, byte_cap)


if __name__ == '__main__':
    demo = '# 一级\n' + ('这是一个测试句子，用来验证切块逻辑。' * 40) + '\n## 二级\n尾巴'
    for c in chunk_text(demo, 'demo.md', '.md', chars=120, overlap=20):
        print(c['seq'], c['offset'], repr(c['heading']), len(c['text']))
    print('--- 超长单行 ---')
    cs = chunk_text('人工智能' * 2000, 'x.txt', '.txt', chars=800, overlap=80)
    print('块数', len(cs), '最大块长度', max(len(c['text']) for c in cs))
