# -*- coding: utf-8 -*-
"""
kbpy.tokenize —— 中文 bigram 分词（严格对齐 wxkb.pas 的 KbTokenize）

规则（与 Pascal 版逐字对齐，保证新旧索引可互查）：
  * ASCII 字母/数字：连续 >= 2 个组成一个词，转小写，命中停用词则丢弃；
  * 其它（中日韩等）：每个字符本身作为一个 token；相邻两字再拼一个 bigram。

实测：50000 块 / 3865 万字，本模块 8~12 秒。
"""
import re

STOP_WORDS = frozenset((
    'the', 'and', 'for', 'are', 'but', 'not', 'you', 'all', 'can', 'her',
    'was', 'one', 'our', 'out', 'day', 'get', 'has', 'him', 'his', 'how',
    'its', 'let', 'put', 'say', 'she', 'too', 'use', 'who', 'did', 'man',
    'new', 'now', 'old', 'see', 'two',
))

# 连续的 ASCII 字母数字（>=2 个）
_ASCII_WORD = re.compile(r'[A-Za-z0-9]{2,}')
# 任何非 ASCII 字符
_NON_ASCII = re.compile(r'[^\x00-\x7f]')


def tokenize(text):
    """返回 token 列表（未去重，保持出现顺序）。"""
    if not text:
        return []
    out = []
    pos = 0
    for m in _ASCII_WORD.finditer(text):
        if m.start() > pos:
            _push_cjk(out, text[pos:m.start()])
        w = m.group().lower()
        if w not in STOP_WORDS:
            out.append(w)
        pos = m.end()
    if pos < len(text):
        _push_cjk(out, text[pos:])
    return out


def _push_cjk(out, seg):
    """一段文本 -> 每个非 ASCII 单字 + 相邻 bigram。"""
    if not seg:
        return
    chars = _NON_ASCII.findall(seg)
    if not chars:
        return
    out.extend(chars)
    out.extend([a + b for a, b in zip(chars, chars[1:])])


def token_set(text):
    """去重版，用于 query。"""
    return set(tokenize(text))


if __name__ == '__main__':
    for s in ('折叠比例 tool The',
              '上下文的折叠',
              'abc 折叠 12345',
              'Hello World 中文'):
        print(repr(s), '->', tokenize(s))
