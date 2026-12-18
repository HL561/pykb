# -*- coding: utf-8 -*-
"""
kbpy.extract —— 文本抽取（PDF / DOCX / CHM / DOC / RTF / 纯文本）

与 Pascal 版一致的后端选择：
    PDF  : pdftotext（poppler，若有）> pypdf > 报错
    DOCX : zipfile 直接读 word/document.xml（无需第三方库）
    CHM  : hh.exe -decompile（Windows 自带）
    DOC  : Word COM（pywin32）
    RTF  : Word COM 优先，失败退回内置剥离
    其它 : 按文本读，自动识别 UTF-8 / GB18030

抽取结果统一 UTF-8 str。任何后端缺失都只让该文件失败，不影响其它文件。
"""
import os
import re
import shutil
import subprocess
import tempfile

from kbpy.util import read_text

# ---------------------------------------------------------------- 后端探测

def _which(exe):
    return shutil.which(exe)


_HAS_PDFTOTEXT = None
_HAS_PYPDF = None
_HAS_HH = None
_HAS_WORD = None


def has_pdftotext():
    global _HAS_PDFTOTEXT
    if _HAS_PDFTOTEXT is None:
        _HAS_PDFTOTEXT = _which('pdftotext') is not None
    return _HAS_PDFTOTEXT


def has_pypdf():
    global _HAS_PYPDF
    if _HAS_PYPDF is None:
        try:
            import pypdf  # noqa: F401
            _HAS_PYPDF = True
        except Exception:
            try:
                import PyPDF2  # noqa: F401
                _HAS_PYPDF = True
            except Exception:
                _HAS_PYPDF = False
    return _HAS_PYPDF


def has_hh():
    global _HAS_HH
    if _HAS_HH is None:
        _HAS_HH = (os.path.exists(r'C:\Windows\hh.exe') or _which('hh') is not None)
    return _HAS_HH


def has_word():
    global _HAS_WORD
    if _HAS_WORD is None:
        try:
            import win32com.client  # noqa: F401
            _HAS_WORD = True
        except Exception:
            _HAS_WORD = False
    return _HAS_WORD


def backends():
    return {
        'pdf': 'pdftotext' if has_pdftotext() else ('pypdf' if has_pypdf() else ''),
        'docx': 'zipfile',
        'chm': 'hh.exe -decompile' if has_hh() else '',
        'doc': 'Word COM + pywin32' if has_word() else '',
        'rtf': 'Word COM' if has_word() else 'builtin',
    }


# ---------------------------------------------------------------- 主入口

def extract_text(path, cfg=None):
    """返回 (text, backend_note)。失败返回 ('', 原因)。"""
    ext = os.path.splitext(path)[1].lower()
    if ext == '.pdf':
        return _pdf(path)
    if ext == '.docx':
        return _docx(path)
    if ext == '.chm':
        return _chm(path)
    if ext == '.doc':
        return _doc(path)
    if ext == '.rtf':
        return _rtf(path)
    if ext in ('.html', '.htm'):
        text, enc = read_text(path)
        return _strip_html(text), 'html(%s)' % enc
    text, enc = read_text(path)
    return text, 'text(%s)' % enc


# ---------------------------------------------------------------- PDF

def _pdf(path):
    if has_pdftotext():
        try:
            out = subprocess.run(
                ['pdftotext', '-enc', 'UTF-8', '-layout', path, '-'],
                capture_output=True, timeout=600)
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.decode('utf-8', 'replace'), 'pdftotext'
            if out.returncode == 0:
                return '', 'pdftotext（PDF 无文本层，可能是扫描件）'
        except Exception as e:
            pass
    if has_pypdf():
        try:
            import pypdf
        except Exception:
            import PyPDF2 as pypdf
        try:
            parts = []
            with open(path, 'rb') as f:
                rd = pypdf.PdfReader(f)
                for pg in rd.pages:
                    try:
                        parts.append(pg.extract_text() or '')
                    except Exception:
                        parts.append('')
            txt = '\n'.join(parts)
            return (txt, 'pypdf') if txt.strip() else ('', 'pypdf（PDF 无文本层）')
        except Exception as e:
            return '', 'pypdf 失败：%s' % e
    return '', '没有 PDF 后端（pdftotext / pypdf 都不可用）'


# ---------------------------------------------------------------- DOCX

_DOCX_P = re.compile(r'</w:p>', re.I)
_DOCX_TAB = re.compile(r'<w:tab[^>]*/>', re.I)
_DOCX_BR = re.compile(r'<w:br[^>]*/>', re.I)
_TAG = re.compile(r'<[^>]+>')


def _docx(path):
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if 'word/document.xml' not in names:
                return '', 'DOCX 里没有 word/document.xml'
            xml = z.read('word/document.xml').decode('utf-8', 'replace')
    except Exception as e:
        return '', 'DOCX 解压失败：%s' % e
    xml = _DOCX_TAB.sub('\t', xml)
    xml = _DOCX_BR.sub('\n', xml)
    xml = _DOCX_P.sub('\n', xml)
    txt = _TAG.sub('', xml)
    txt = (txt.replace('&lt;', '<').replace('&gt;', '>')
              .replace('&amp;', '&').replace('&quot;', '"').replace('&apos;', "'"))
    return txt, 'zipfile'


# ---------------------------------------------------------------- CHM

def _chm(path):
    """
    解包 CHM。

    坑：hh.exe -decompile 对**中文路径**会静默失败（返回码 0，但一个文件都不出）。
    所以先把 .chm 复制到纯 ASCII 临时名再解包。Pascal 版也是这么绕的。
    """
    if not has_hh():
        return '', '没有 hh.exe，无法解包 CHM'

    tmp = tempfile.mkdtemp(prefix='kbpy_chm_')
    try:
        hh = r'C:\Windows\hh.exe' if os.path.exists(r'C:\Windows\hh.exe') else 'hh'

        ascii_src = os.path.join(tmp, 'src.chm')
        try:
            shutil.copy2(path, ascii_src)
        except Exception as e:
            return '', 'CHM 复制到临时目录失败：%s' % e

        out = os.path.join(tmp, 'out')
        os.makedirs(out, exist_ok=True)

        try:
            subprocess.run([hh, '-decompile', out, ascii_src],
                           capture_output=True, timeout=600)
        except subprocess.TimeoutExpired:
            return '', 'CHM 解包超时（>600 秒）'

        # hh 有时异步返回，等一下落盘
        import time
        n = 0
        for _ in range(30):
            n = sum(len(f) for _, _, f in os.walk(out))
            if n > 0:
                break
            time.sleep(0.3)
        if n == 0:
            return '', 'CHM 解包后没有文件（可能不是标准 CHM 或已损坏）'

        parts = []
        for dirpath, _, filenames in os.walk(out):
            for fn in sorted(filenames):
                if fn.lower().endswith(('.htm', '.html', '.xhtml')):
                    p2 = os.path.join(dirpath, fn)
                    t, _ = read_text(p2)
                    t = _strip_html(t)
                    if t.strip():
                        parts.append(t)
        if not parts:
            return '', 'CHM 解包出 %d 个文件，但没有 htm/html' % n
        return '\n'.join(parts), 'hh.exe -decompile'
    except Exception as e:
        return '', 'CHM 解包失败：%s' % e
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- DOC / RTF

_WD_FMT_TEXT = 2


def _word_convert(path, target_ext):
    import win32com.client
    src = os.path.abspath(path)
    tmpdir = tempfile.mkdtemp(prefix='kbpy_word_')
    # Word 对中文路径挑剔：先复制成 ASCII 临时名
    ascii_src = os.path.join(tmpdir, 'in' + os.path.splitext(src)[1].lower())
    shutil.copy2(src, ascii_src)
    dst = os.path.join(tmpdir, 'out.txt')
    word = None
    try:
        word = win32com.client.DispatchEx('Word.Application')
        word.Visible = False
        word.DisplayAlerts = 0
        doc = word.Documents.Open(ascii_src, ReadOnly=True, AddToRecentFiles=False)
        doc.SaveAs2(dst, FileFormat=_WD_FMT_TEXT, Encoding=65001)
        doc.Close(False)
        with open(dst, 'rb') as f:
            return f.read().decode('utf-8', 'replace'), 'Word COM'
    finally:
        try:
            if word is not None:
                word.Quit()
        except Exception:
            pass
        shutil.rmtree(tmpdir, ignore_errors=True)


def _doc(path):
    if not has_word():
        return '', '没有 pywin32/Word，无法读 .doc'
    try:
        return _word_convert(path, '.txt')
    except Exception as e:
        return '', 'Word 转换失败：%s' % e


def _rtf(path):
    if has_word():
        try:
            t, note = _word_convert(path, '.txt')
            if t.strip():
                return t, note
        except Exception:
            pass
    # 内置剥离
    raw, enc = read_text(path)
    return _strip_rtf(raw), 'builtin-rtf'


_RTF_TOKEN = re.compile(r'\\[a-zA-Z]+-?\d* ?|[{}]|\\[^a-zA-Z]')


def _strip_rtf(s):
    """粗剥 RTF：去控制字、fonttbl、pict，处理 \\'hh 与 \\uN。"""
    out = []
    i, n = 0, len(s)
    skip_depth = 0
    depth = 0
    while i < n:
        c = s[i]
        if c == '{':
            depth += 1
            i += 1
            # 忽略 fonttbl / colortbl / pict / stylesheet 等
            for kw in ('\\fonttbl', '\\colortbl', '\\stylesheet', '\\pict', '\\info'):
                if s.startswith(kw, i):
                    skip_depth = depth
                    while i < n and s.startswith(kw[:4], i - 0):
                        break
                    break
            continue
        if c == '}':
            if skip_depth and depth <= skip_depth:
                skip_depth = 0
            depth -= 1
            i += 1
            continue
        if c == '\\':
            if skip_depth:
                # 跳过整个控制组
                d = depth
                while i < n:
                    if s[i] == '{':
                        depth += 1
                    elif s[i] == '}':
                        depth -= 1
                        if depth < d:
                            i += 1
                            break
                    i += 1
                skip_depth = 0
                continue
            m = re.match(r"\\'([0-9a-fA-F]{2})", s[i:])
            if m:
                out.append(bytes([int(m.group(1), 16)]).decode('gb18030', 'replace'))
                i += 4
                continue
            m = re.match(r'\\u(-?\d+)\s?\??', s[i:])
            if m:
                v = int(m.group(1))
                if v < 0:
                    v += 65536
                out.append(chr(v))
                i += m.end()
                continue
            m = re.match(r'\\([a-zA-Z]+)(-?\d+)? ?', s[i:])
            if m:
                name = m.group(1)
                if name in ('par', 'line'):
                    out.append('\n')
                elif name == 'tab':
                    out.append('\t')
                i += m.end()
                continue
            i += 2
            continue
        out.append(c)
        i += 1
    return ''.join(out)


# ---------------------------------------------------------------- HTML

_SCRIPT = re.compile(r'<(script|style)[^>]*>.*?</\1>', re.S | re.I)


def _strip_html(s):
    s = _SCRIPT.sub('', s)
    s = re.sub(r'<br\s*/?>', '\n', s, flags=re.I)
    s = re.sub(r'</(p|div|tr|li|h\d)>', '\n', s, flags=re.I)
    s = _TAG.sub('', s)
    s = (s.replace('&nbsp;', ' ').replace('&lt;', '<').replace('&gt;', '>')
          .replace('&amp;', '&').replace('&quot;', '"'))
    s = re.sub(r'\n{3,}', '\n\n', s)
    return s


if __name__ == '__main__':
    import sys
    print(backends())
    for p in sys.argv[1:]:
        t, note = extract_text(p)
        print('%-60s %-20s %d 字' % (os.path.basename(p), note, len(t)))
