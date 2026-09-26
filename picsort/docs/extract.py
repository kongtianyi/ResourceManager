# -*- coding: utf-8 -*-
"""文档文本抽取：PDF/Word/PPT/Excel/纯文本 → [(页码或None, 文本块)]。

- 依赖按需检测：缺哪个库就对该类型抛 DocUnavailable（含安装提示），不影响其他类型。
- 文本块按 ~CHUNK 字符聚合，兼顾搜索粒度与索引体积。
- 页码：PDF=页、PPT=幻灯片序号、Excel=工作表序号；Word/纯文本无页概念记 None。
"""
import os

CHUNK = 400
DOC_EXT = {'.pdf', '.docx', '.pptx', '.xlsx', '.txt', '.md', '.log', '.csv'}


class DocUnavailable(RuntimeError):
    """缺少解析某类型所需的依赖。"""
    pass


def _chunks(paras, page=None):
    out, buf = [], ""
    for p in paras:
        p = (p or '').strip()
        if not p:
            continue
        if buf and len(buf) + len(p) + 1 > CHUNK:
            out.append((page, buf)); buf = p
        else:
            buf = (buf + "\n" + p) if buf else p
    if buf:
        out.append((page, buf))
    return out


def _read_text(path):
    for enc in ('utf-8-sig', 'utf-8', 'gb18030'):
        try:
            with open(path, encoding=enc) as f:
                return f.read()
        except (UnicodeDecodeError, UnicodeError):
            continue
    with open(path, encoding='utf-8', errors='replace') as f:
        return f.read()


def extract(path):
    """返回 (units:[(page_or_None, text)], meta:{'pages': int})。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in ('.txt', '.md', '.log', '.csv'):
        return _chunks(_read_text(path).splitlines()), {'pages': 0}
    if ext == '.pdf':
        return _pdf(path)
    if ext == '.docx':
        return _docx(path)
    if ext == '.pptx':
        return _pptx(path)
    if ext == '.xlsx':
        return _xlsx(path)
    raise DocUnavailable("不支持的文档类型: %s" % ext)


def _pdf(path):
    try:
        import fitz                      # PyMuPDF：快且抽取质量好，优先
        doc = fitz.open(path)
        units = []
        for i in range(doc.page_count):
            units += _chunks((doc[i].get_text() or '').splitlines(), page=i + 1)
        n = doc.page_count
        doc.close()
        return units, {'pages': n}
    except ImportError:
        pass
    try:
        from pypdf import PdfReader
    except ImportError:
        raise DocUnavailable("解析 PDF 需要安装 pymupdf 或 pypdf：pip install pymupdf")
    rd = PdfReader(path)
    units = []
    for i, pg in enumerate(rd.pages, 1):
        units += _chunks((pg.extract_text() or '').splitlines(), page=i)
    return units, {'pages': len(rd.pages)}


def _docx(path):
    try:
        import docx
    except ImportError:
        raise DocUnavailable("解析 Word 需要安装 python-docx：pip install python-docx")
    d = docx.Document(path)
    paras = [p.text for p in d.paragraphs]
    for tb in d.tables:
        for row in tb.rows:
            paras.append(" | ".join(c.text for c in row.cells))
    return _chunks(paras), {'pages': 0}


def _pptx(path):
    try:
        from pptx import Presentation
    except ImportError:
        raise DocUnavailable("解析 PPT 需要安装 python-pptx：pip install python-pptx")
    pres = Presentation(path)
    units = []
    n = 0
    for i, slide in enumerate(pres.slides, 1):
        n = i
        texts = []
        for shape in slide.shapes:
            if getattr(shape, 'has_text_frame', False):
                texts += [p.text for p in shape.text_frame.paragraphs]
        units += _chunks(texts, page=i)
    return units, {'pages': n}


def _xlsx(path):
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise DocUnavailable("解析 Excel 需要安装 openpyxl：pip install openpyxl")
    wb = load_workbook(path, read_only=True, data_only=True)
    units = []
    n = len(wb.worksheets)
    for si, ws in enumerate(wb.worksheets, 1):
        rows = []
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) for c in row if c is not None and str(c).strip()]
            if cells:
                rows.append(" | ".join(cells))
        units += _chunks(rows, page=si)      # 页 = 工作表序号
    wb.close()
    return units, {'pages': n}
