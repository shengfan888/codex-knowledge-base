"""只读提取审阅文本。行号从 1 开始，转换后的行另附原件位置。"""

import csv
import io
import json
from importlib import import_module
from pathlib import Path


_OPTIONAL = {
    ".pdf": ("pypdf", "pypdf>=5"),
    ".docx": ("docx", "python-docx>=1.2"),
    ".xlsx": ("openpyxl", "openpyxl>=3.1"),
}
SUPPORTED_EXTENSIONS = frozenset({".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", *_OPTIONAL})

# str.splitlines() 还会拆分这些字符。转义它们以免回查时行号漂移。
_BREAKS = str.maketrans({c: f"\\u{ord(c):04x}" for c in "\v\f\x1c\x1d\x1e\x85\u2028\u2029"})


def _quote(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _table(source, ext, warnings):
    kind = ext[1:].upper()
    reader = csv.reader(source, delimiter="," if ext == ".csv" else "\t", strict=True)
    lines = []
    first = 1
    width = None
    try:
        for row in reader:
            last = reader.line_num
            span = str(first) if first == last else f"{first}-{last}"
            first = last + 1
            if not any(cell.strip() for cell in row):
                continue
            if width is None:
                width = len(row)
            elif width != len(row) and not warnings:
                warnings.append(f"{kind} 第 {span} 行与首条记录列数不同，请核对分隔符及缺失列。")
            lines.append(f"[{kind} 第 {span} 行] {_quote(row)}")
    except csv.Error as exc:
        raise ValueError(f"{kind} 第 {first} 行起的记录无法解析，请检查引号和字段长度。") from exc
    return lines


class _Number(str):
    """保留 JSON 数字的原始写法，避免小数四舍五入或大指数溢出。"""


def _unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"JSON 出现重复键 {_quote(key)}，请先核对原件。")
        obj[key] = value
    return obj


def _invalid_number(token):
    raise ValueError(f"JSON 数字 {token} 无效。")


def _fields(value, location):
    if isinstance(value, dict) and value:
        for key, child in value.items():
            yield from _fields(child, f"{location}[{_quote(key)}]")
    elif isinstance(value, list) and value:
        for i, child in enumerate(value):
            yield from _fields(child, f"{location}[{i}]")
    else:
        literal = value if isinstance(value, _Number) else _quote(value)
        yield f"{location} = {literal}"


def _json(source, ext, warnings):
    is_jsonl = ext == ".jsonl"
    records = enumerate(source, 1) if is_jsonl else [(1, source.read())]
    lines = []
    for number, record in records:
        if not record.strip():
            if is_jsonl and not warnings:
                warnings.append(f"JSONL 第 {number} 行为空，提取时跳过空行并保留原行号。")
            continue
        prefix = f"[JSONL 第 {number} 行] " if is_jsonl else ""
        try:
            value = json.loads(record, parse_int=_Number, parse_float=_Number,
                               parse_constant=_invalid_number, object_pairs_hook=_unique_keys)
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON 第 {number + exc.lineno - 1} 行第 {exc.colno} 列格式有误。") from exc
        except ValueError as exc:
            raise ValueError(prefix + str(exc)) from exc
        if value is None or (isinstance(value, (dict, list)) and not value) or (
            isinstance(value, str) and not value.strip()
        ):
            warnings.append(f"{prefix}JSON 顶层值为空，请核对原件。")
        lines.extend(_fields(value, prefix + "$"))
    return lines


def _text(path, ext, warnings):
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("文本应为 UTF-8 编码，可含 BOM。请先转换编码。") from exc
    if "\x00" in text:
        raise ValueError("文本中含空字节，请检查原件是否为 UTF-8 文本。")
    # 只将 CR、LF、CRLF 视作原件换行。csv.reader 需要保留字段内的原始换行。
    source = io.StringIO(text, newline="")
    if ext in {".csv", ".tsv"}:
        return _table(source, ext, warnings)
    if ext in {".json", ".jsonl"}:
        return _json(source, ext, warnings)
    return [line.rstrip("\r\n") for line in source]


def _pdf(path, module, warnings):
    warnings.append("PDF 只提取文字层，未做 OCR。分栏、表格、阅读顺序和字符可能失真，请按页核对。")
    lines = []
    with path.open("rb") as stream:
        reader = module.PdfReader(stream)
        if reader.is_encrypted:
            raise ValueError("PDF 已加密，请提供可直接阅读的版本。")
        for page_no, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            if not text.strip():
                warnings.append(f"PDF 第 {page_no} 页没有可提取文字，可能是空白页或扫描件。")
            for line in text.splitlines():
                if line.strip():
                    lines.append(f"[PDF 第 {page_no} 页] {line}")
    if not lines:
        raise ValueError("PDF 没有可提取的文字。扫描件请先做 OCR 并校对。")
    return lines


def _docx(path, module, warnings):
    warnings.append("DOCX 仅提取正文段落和顶层表格。格式、合并单元格、嵌套表格、图片、修订及页眉页脚需核对。")
    document = module.Document(str(path))
    if not hasattr(document, "iter_inner_content"):
        raise ValueError("请安装或升级 python-docx>=1.2。")
    lines = []
    paragraph = table = 0
    for block in document.iter_inner_content():
        if isinstance(block, module.text.paragraph.Paragraph):
            paragraph += 1
            if block.text.strip():
                lines.append(f"[DOCX 第 {paragraph} 段] {_quote(block.text)}")
        else:
            table += 1
            for row_no, row in enumerate(block.rows, 1):
                values = [cell.text for cell in row.cells]
                if any(value.strip() for value in values):
                    lines.append(f"[DOCX 表 {table} 第 {row_no} 行] {_quote(values)}")
    return lines


def _xlsx(path, module, warnings):
    warnings.append("XLSX 提取范围包括隐藏行列及隐藏表。公式未计算，格式、单位、日期、合并单元格和图表需核对。")
    lines = []
    book = module.load_workbook(path, read_only=True, data_only=False, keep_links=False)
    try:
        for sheet in book.worksheets:
            # 不依赖可能过期的工作表范围，按文件中实际存在的行列读取。
            sheet.reset_dimensions()
            for number, row in enumerate(sheet.iter_rows(), 1):
                cells = []
                for cell in row:
                    value = cell.value
                    if value is None or (isinstance(value, str) and not value.strip()):
                        continue
                    if cell.data_type == "f" and not isinstance(value, str):
                        value = getattr(value, "text", None) or "（特殊公式，请查原件）"
                    cells.append(f"{cell.coordinate}={_quote(value)}")
                if cells:
                    lines.append(f"[XLSX 工作表 {_quote(sheet.title)} 第 {number} 行] {' | '.join(cells)}")
    finally:
        book.close()
    return lines


def extract(path: Path) -> tuple[list[str], list[str]]:
    """返回单行文本和中文核查提示。缺文件、缺依赖、无法解析或无内容时抛出 ValueError。"""
    path = Path(path)
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"不支持的文件类型 {ext or '（无扩展名）'}。")
    warnings: list[str] = []
    try:
        if not path.is_file():
            raise ValueError(f"找不到源文件或路径不是文件。请检查 {path.name}")
        if not path.stat().st_size:
            raise ValueError("源文件为空。")
        if ext in _OPTIONAL:
            name, package = _OPTIONAL[ext]
            try:
                module = import_module(name)
            except ImportError as exc:
                raise ValueError(f"读取 {ext} 需要可选依赖，请安装 {package}。") from exc
            reader = {".pdf": _pdf, ".docx": _docx, ".xlsx": _xlsx}[ext]
            lines = reader(path, module, warnings)
        else:
            lines = _text(path, ext, warnings)
        if not any(line.strip() for line in lines):
            raise ValueError("未提取到非空内容，请核对原件。")
        changed = False
        for i, line in enumerate(lines):
            safe_line = line.translate(_BREAKS)
            safe_line.encode("utf-8")
            if safe_line != line:
                lines[i] = safe_line
                changed = True
        if changed:
            warnings.append("特殊换行字符已转为 Unicode 转义序列，方便按行回查。")
        return lines, warnings
    except UnicodeEncodeError as exc:
        raise ValueError("文本含无效 Unicode 字符，请核对原件。") from exc
    except ValueError:
        raise
    except Exception as exc:
        # 各可选解析器使用不同的异常类型，对外统一提供可处理的错误。
        raise ValueError(f"无法读取 {path.name}，请检查格式、文件完整性和读取权限。") from exc
