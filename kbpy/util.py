# -*- coding: utf-8 -*-
"""
kbpy.util —— 配置解析 / 编码识别 / 目录扫描

设计要点
--------
* kb_config.json 是「带 // 注释的 JSON」，标准 json 模块解析不了，这里先剥注释。
* 中文 Windows 上的文本编码很杂：UTF-8 / UTF-8-BOM / GB18030，
  统一走 sniff 后解码，解不了就 replace，绝不让一个坏文件拖死整批。
"""
import fnmatch
import hashlib
import io
import json
import os
import re

# ---------------------------------------------------------------- JSONC

def _strip_jsonc(text):
    """去掉 // 行注释和尾逗号，保留字符串内的字符。"""
    out = []
    i, n = 0, len(text)
    in_str = False
    esc = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == '/' and i + 1 < n and text[i + 1] == '/':
            while i < n and text[i] not in '\r\n':
                i += 1
            continue
        out.append(ch)
        i += 1
    s = ''.join(out)
    return re.sub(r',(\s*[}\]])', r'\1', s)


def load_jsonc(path, default=None):
    default = {} if default is None else default
    if not os.path.exists(path):
        return default
    raw = None
    for enc in ('utf-8-sig', 'utf-8', 'gb18030'):
        try:
            with io.open(path, 'r', encoding=enc) as f:
                raw = f.read()
            break
        except UnicodeDecodeError:
            continue
        except OSError:
            return default
    if raw is None:
        return default
    try:
        return json.loads(_strip_jsonc(raw))
    except Exception:
        return default


def find_config(start_dir):
    """从 start_dir 向上找 kb_config.json（最多 4 层）。"""
    d = os.path.abspath(start_dir)
    for _ in range(4):
        p = os.path.join(d, 'kb_config.json')
        if os.path.exists(p):
            return p
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    return ''


# ---------------------------------------------------------------- 编码

def sniff_decode(raw):
    """字节 -> (str, encoding)"""
    if not raw:
        return '', 'empty'
    if raw.startswith(b'\xef\xbb\xbf'):
        try:
            return raw[3:].decode('utf-8'), 'utf-8-sig'
        except UnicodeDecodeError:
            pass
    try:
        return raw.decode('utf-8'), 'utf-8'
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode('gb18030'), 'gb18030'
    except UnicodeDecodeError:
        pass
    return raw.decode('utf-8', 'replace'), 'utf-8/replace'


def read_text(path):
    try:
        with open(path, 'rb') as f:
            raw = f.read()
    except OSError:
        return '', 'error'
    return sniff_decode(raw)


# ---------------------------------------------------------------- 扫描

DEFAULT_EXTS = [
    '.md', '.markdown', '.txt', '.log', '.csv', '.tsv', '.json', '.html', '.htm',
    '.pdf', '.docx', '.chm', '.doc', '.rtf',
    '.c', '.h', '.cpp', '.pas', '.py',
]

DEFAULT_EXCLUDE_DIRS = [
    '.git', '.svn', '.hg', 'node_modules', '__pycache__', '.wzxp',
    '.idea', '.vscode', 'obj', 'bin', '$recycle.bin', 'system volume information',
]

DEFAULT_EXCLUDE_NAMES = [
    '.env', '.env.*', '*.key', '*.pem', '*.pfx', '*.p12', 'id_rsa*', '*.kdbx',
    '*密码*', '*密钥*', '*口令*', '*证件*', '*身份证*', '*.ovpn',
]

DEFAULT_EXCLUDE_CONTENT = [
    'BEGIN RSA PRIVATE KEY',
    'BEGIN OPENSSH PRIVATE KEY',
    'BEGIN PRIVATE KEY',
]


def _match_any(patterns, name):
    low = name.lower()
    for p in patterns:
        if fnmatch.fnmatchcase(low, p.lower()):
            return True
    return False


class Filter(object):
    """收录规则"""

    def __init__(self, cfg=None):
        cfg = cfg or {}
        f = cfg.get('filter', {}) or {}
        self.exts = set(x.lower() for x in (f.get('exts') or DEFAULT_EXTS))
        self.exclude_dirs = f.get('exclude_dirs') or DEFAULT_EXCLUDE_DIRS
        self.exclude_names = f.get('exclude_names') or DEFAULT_EXCLUDE_NAMES
        self.exclude_content = f.get('exclude_content') or DEFAULT_EXCLUDE_CONTENT
        self.min_bytes = int(f.get('min_bytes', 1) or 1)
        self.skip_hidden = bool(f.get('skip_hidden', True))
        lim = cfg.get('limits', {}) or {}
        self.max_file_mb = float(lim.get('max_file_mb', 8) or 8)
        self.max_files = int(lim.get('max_files', 2000) or 2000)
        self.max_chunks = int(lim.get('max_chunks', 50000) or 50000)
        ch = cfg.get('chunk', {}) or {}
        self.max_depth = int(ch.get('max_depth', 8) or 8)

    def accept_name(self, name):
        low = name.lower()
        if _match_any(self.exclude_names, low):
            return False
        ext = os.path.splitext(low)[1]
        return ext in self.exts

    def accept_dir(self, name):
        return not _match_any(self.exclude_dirs, name.lower())

    def accept_size(self, size):
        return self.min_bytes <= size <= self.max_file_mb * 1024 * 1024

    def has_secret(self, text_head):
        for pat in self.exclude_content:
            if pat in text_head:
                return pat
        return None


def iter_files(root, flt, max_depth=None):
    """递归产出 (path, size, mtime)。遵守过滤规则与层数限制。"""
    if max_depth is None:
        max_depth = flt.max_depth
    root = os.path.abspath(root)
    if os.path.isfile(root):
        try:
            st = os.stat(root)
        except OSError:
            return
        if flt.accept_name(os.path.basename(root)) and flt.accept_size(st.st_size):
            yield root, st.st_size, int(st.st_mtime)
        return

    base = root.rstrip('\\/')
    base_depth = base.count(os.sep)
    for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: None):
        d = dirpath.rstrip('\\/')
        depth = d.count(os.sep) - base_depth
        if depth >= max_depth:
            dirnames[:] = []
        else:
            dirnames[:] = sorted(x for x in dirnames if flt.accept_dir(x))
        for fn in sorted(filenames):
            if not flt.accept_name(fn):
                continue
            p = os.path.join(dirpath, fn)
            try:
                st = os.stat(p)
            except OSError:
                continue
            if not flt.accept_size(st.st_size):
                continue
            yield p, st.st_size, int(st.st_mtime)


# ---------------------------------------------------------------- 杂项

def doc_id_for(path):
    """稳定 doc id：绝对路径 md5 前 12 位。"""
    return hashlib.md5(os.path.abspath(path).encode('utf-8', 'replace')).hexdigest()[:12]


def ensure_dir(d):
    try:
        os.makedirs(d, exist_ok=True)
        return True
    except Exception:
        return os.path.isdir(d)


def fmt_bytes(n):
    if n < 1024:
        return '%d B' % n
    n /= 1024.0
    if n < 1024:
        return '%.1f KB' % n
    n /= 1024.0
    if n < 1024:
        return '%.1f MB' % n
    return '%.2f GB' % (n / 1024.0)


def fmt_secs(s):
    if s < 1:
        return '%.0f ms' % (s * 1000)
    if s < 60:
        return '%.2f s' % s
    return '%d 分 %.0f 秒' % (int(s // 60), s % 60)
