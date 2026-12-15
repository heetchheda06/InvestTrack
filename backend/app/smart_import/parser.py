from __future__ import annotations

import base64
import csv
import hashlib
import io
import os
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any, Optional

import filetype

MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024  # 20 MB
MAX_FILES_PER_BATCH = 10
MAX_UNCOMPRESSED_ZIP_BYTES = 50 * 1024 * 1024  # 50 MB zip bomb cap
MAX_ZIP_RATIO = 100
MAX_ROWS_PER_SHEET = 5000
MAX_PDF_PAGES = 50

BLOCKED_EXTENSIONS = {
    ".xlsm", ".docm", ".exe", ".js", ".mjs", ".html", ".htm",
    ".zip", ".bat", ".cmd", ".sh", ".ps1", ".vbs", ".dll", ".svg",
}

ALLOWED_EXTENSIONS = {
    ".xlsx",
    ".xls",
    ".csv",
    ".pdf",
    ".docx",
    ".doc",
    ".txt",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".heic",
    ".heif",
}


class UnsupportedFileError(ValueError):
    pass


class PasswordProtectedPDFError(ValueError):
    pass


class UnreadableFileError(ValueError):
    pass


@dataclass
class ParsedChunk:
    file_name: str
    location: str  # e.g. "Sheet1, Row 4" or "Page 2"
    text: str
    structured_rows: list[dict[str, Any]] = field(default_factory=list)
    image_b64: Optional[str] = None
    image_media_type: Optional[str] = None
    layout: str = "table"


@dataclass
class ParsedDocument:
    file_name: str
    file_type: str
    chunks: list[ParsedChunk] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    file_hash: str = ""
    layout_signature: str = ""


_PAN_RE = re.compile(r"\b([A-Z]{5}[0-9]{4}[A-Z])\b")
_AADHAAR_RE = re.compile(r"\b(\d{4}[\s-]?\d{4}[\s-]?\d{4})\b")
_CARD_RE = re.compile(r"\b(\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4})\b")
_LONG_ACCT_RE = re.compile(r"\b(\d{10,18})\b")


def mask_sensitive_text(text: str) -> str:
    """Mask PAN, Aadhaar, card numbers, and long bank account numbers before sending text to an LLM."""
    if not text:
        return ""
    masked = _PAN_RE.sub(lambda m: f"XXXXX{m.group(1)[-5:]}", text)
    masked = _CARD_RE.sub(lambda m: f"XXXX-XXXX-XXXX-{re.sub(r'[^0-9]', '', m.group(1))[-4:]}", masked)
    masked = _AADHAAR_RE.sub(lambda m: f"XXXX-XXXX-{re.sub(r'[^0-9]', '', m.group(1))[-4:]}", masked)
    masked = _LONG_ACCT_RE.sub(lambda m: f"XXXX{m.group(1)[-4:]}", masked)
    return masked


def mask_identifier_display(val: Optional[str]) -> Optional[str]:
    if not val:
        return val
    s = str(val).strip()
    if len(s) <= 4:
        return s
    return f"XXXX{s[-4:]}"


def validate_file_magic(filename: str, data: bytes) -> str:
    """Validate extension, size, and real magic bytes (not just filename extension)."""
    if len(data) == 0:
        raise UnreadableFileError(f"'{filename}' is empty.")
    if len(data) > MAX_FILE_SIZE_BYTES:
        raise UnsupportedFileError(
            f"'{filename}' exceeds the 20 MB per-file limit."
        )

    ext = os.path.splitext(filename.lower())[1]
    if ext in BLOCKED_EXTENSIONS:
        raise UnsupportedFileError(
            f"Macro-enabled, script, archive, and executable files ('{ext}') are not allowed."
        )
    if ext not in ALLOWED_EXTENSIONS:
        raise UnsupportedFileError(
            f"Unsupported file type '{ext or 'unknown'}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )

    # Reject executables / scripts disguised with allowed extension
    if data.startswith(b"MZ") or data.startswith(b"\x7fELF") or data.lstrip().lower().startswith(b"<script"):
        raise UnsupportedFileError(f"'{filename}' appears to be an executable or script.")

    kind = filetype.guess(data[:4096])

    if ext == ".pdf":
        if not data.lstrip().startswith(b"%PDF-") or (kind and kind.extension != "pdf"):
            raise UnsupportedFileError(f"'{filename}' is not a valid PDF file.")
    elif ext == ".png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n") or (kind and kind.extension != "png"):
            raise UnsupportedFileError(f"'{filename}' is not a valid PNG image.")
    elif ext in (".jpg", ".jpeg"):
        if not data.startswith(b"\xff\xd8\xff") or (kind and kind.extension != "jpg"):
            raise UnsupportedFileError(f"'{filename}' is not a valid JPEG image.")
    elif ext == ".webp":
        if not (data.startswith(b"RIFF") and data[8:12] == b"WEBP"):
            raise UnsupportedFileError(f"'{filename}' is not a valid WebP image.")
    elif ext in (".heic", ".heif"):
        if len(data) < 12 or data[4:8] != b"ftyp":
            raise UnsupportedFileError(f"'{filename}' is not a valid HEIC image.")
    elif ext in (".xlsx", ".docx"):
        if not data.startswith(b"PK\x03\x04"):
            raise UnsupportedFileError(f"'{filename}' is not a valid Office Open XML file.")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                total_uncompressed = 0
                for info in zf.infolist():
                    if "vbaproject.bin" in info.filename.lower():
                        raise UnsupportedFileError(f"'{filename}' contains macros and was rejected.")
                    total_uncompressed += info.file_size
                    if total_uncompressed > MAX_UNCOMPRESSED_ZIP_BYTES:
                        raise UnsupportedFileError(f"'{filename}' exceeds the uncompressed size safety limit (possible zip bomb).")
                    if info.compress_size > 0 and (info.file_size / info.compress_size) > MAX_ZIP_RATIO:
                        raise UnsupportedFileError(f"'{filename}' has a suspicious compression ratio (possible zip bomb).")
        except zipfile.BadZipFile:
            raise UnsupportedFileError(f"'{filename}' is a corrupted Office archive.")
    elif ext in (".xls", ".doc"):
        if not data.startswith(b"\xd0\xcf\x11\xe0"):
            raise UnsupportedFileError(f"'{filename}' is not a valid legacy Office file.")
    elif ext in (".csv", ".txt"):
        if b"\x00" in data[:4096]:
            raise UnsupportedFileError(f"'{filename}' appears to be a binary file, not text/CSV.")

    return ext


def _decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise UnreadableFileError("Unable to decode text file encoding.")


_HEADER_KEYWORDS = (
    "policy", "pol", "name", "holder", "assured", "sum assured", "cover", "plan",
    "product", "comm", "doc", "start", "last dt", "maturity", "pay term", "mode",
    "freq", "frequency", "premium", "instalment", "installment", "due", "insurer",
    "symbol", "isin", "qty", "quantity", "price", "nav", "folio", "sip", "principal",
    "rate", "interest", "amount", "date", "sr", "no",
    "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    "january", "february", "march", "april", "june", "july", "august", "september",
    "october", "november", "december",
)


def _score_header_row(vals: list[str]) -> int:
    distinct = {v.strip().lower() for v in vals if v and v.strip()}
    if len(distinct) < 2:
        return -1
    score = len(distinct)
    for cell in distinct:
        if any(kw in cell for kw in _HEADER_KEYWORDS):
            score += 4
        clean_num = cell.replace(".", "")
        if clean_num.isdigit() and not (1 <= int(clean_num) <= 12):
            score -= 2
    return score


def _find_header_index(rows: list[tuple[int, list[str]]]) -> int:
    best_idx = 0
    best_score = -999
    for i, (_, vals) in enumerate(rows[:25]):
        sc = _score_header_row(vals)
        if sc > best_score:
            best_score = sc
            best_idx = i
    return best_idx


def _maybe_transpose_block(block: list[tuple[int, list[str]]]) -> list[tuple[int, list[str]]]:
    """If month names appear as rows in col 0 (transposed schedule), transpose into standard columns."""
    if len(block) < 4:
        return block
    first_col = [vals[0].strip().lower() if vals else "" for _, vals in block]
    month_row_hits = sum(1 for c in first_col if c in _MONTH_NAMES)
    if month_row_hits >= 4:
        max_c = max(len(vals) for _, vals in block)
        padded = [vals + [""] * (max_c - len(vals)) for _, vals in block]
        transposed = [[padded[r][c] for r in range(len(padded))] for c in range(max_c)]
        return [(idx + 1, row) for idx, row in enumerate(transposed) if any(v.strip() for v in row)]
    return block


def _parse_csv(filename: str, data: bytes) -> ParsedDocument:
    text = _decode_text(data)
    lines = text.splitlines()
    if not lines:
        raise UnreadableFileError(f"CSV '{filename}' is empty.")

    reader = csv.reader(io.StringIO(text))
    all_rows = [[cell.strip() for cell in row] for row in reader]
    non_empty = [(idx + 1, r) for idx, r in enumerate(all_rows) if any(c != "" for c in r)]
    if not non_empty:
        raise UnreadableFileError(f"CSV '{filename}' has no data rows.")

    non_empty = _maybe_transpose_block(non_empty)
    header_idx = _find_header_index(non_empty)

    headers = [c or f"col_{j+1}" for j, c in enumerate(non_empty[header_idx][1])]
    lower_headers = [h.strip().lower() for h in headers]
    structured = []
    snippet_lines = [" | ".join(headers)]
    for row_num, r in non_empty[header_idx + 1 :]:
        if [c.strip().lower() for c in r[: len(headers)]] == lower_headers:
            continue
        row_dict = {
            headers[j]: (r[j] if j < len(r) else "")
            for j in range(len(headers))
        }
        row_dict["_row"] = row_num
        structured.append(row_dict)
        snippet_lines.append(f"Row {row_num}: " + " | ".join(r))

    chunk = ParsedChunk(
        file_name=filename,
        location="CSV",
        text=mask_sensitive_text("\n".join(snippet_lines)),
        structured_rows=structured,
        layout=_detect_chunk_layout(headers),
    )
    return ParsedDocument(file_name=filename, file_type="csv", chunks=[chunk])


def _parse_excel(filename: str, data: bytes, ext: str) -> ParsedDocument:
    import openpyxl

    chunks: list[ParsedChunk] = []
    if ext == ".xlsx":
        try:
            wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        except Exception as exc:
            raise UnreadableFileError(f"Could not read Excel '{filename}': {exc}")

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            # Expand merged cells into top-left values
            merged_values: dict[tuple[int, int], Any] = {}
            for m_range in list(ws.merged_cells.ranges):
                top_val = ws.cell(m_range.min_row, m_range.min_col).value
                for r_idx in range(m_range.min_row, m_range.max_row + 1):
                    for c_idx in range(m_range.min_col, m_range.max_col + 1):
                        merged_values[(r_idx, c_idx)] = top_val

            rows_with_num: list[tuple[int, list[str]]] = []
            for r_idx in range(1, ws.max_row + 1):
                vals = []
                for c_idx in range(1, ws.max_column + 1):
                    v = merged_values.get((r_idx, c_idx), ws.cell(r_idx, c_idx).value)
                    vals.append("" if v is None else str(v).strip())
                rows_with_num.append((r_idx, vals))

            # Split into table blocks separated by blank rows
            blocks: list[list[tuple[int, list[str]]]] = []
            current: list[tuple[int, list[str]]] = []
            for r_num, vals in rows_with_num:
                if any(v != "" for v in vals):
                    current.append((r_num, vals))
                elif current:
                    blocks.append(current)
                    current = []
            if current:
                blocks.append(current)

            for b_idx, block in enumerate(blocks):
                if len(block) < 2:
                    text_line = " | ".join(v for v in block[0][1] if v)
                    chunks.append(
                        ParsedChunk(
                            file_name=filename,
                            location=f"Sheet '{sheet_name}', Row {block[0][0]}",
                            text=mask_sensitive_text(text_line),
                        )
                    )
                    continue
                block = _maybe_transpose_block(block)
                header_pos = _find_header_index(block)
                headers = [
                    v or f"col_{j+1}" for j, v in enumerate(block[header_pos][1])
                ]
                lower_headers = [h.strip().lower() for h in headers]
                structured = []
                lines = [" | ".join(headers)]
                for r_num, vals in block[header_pos + 1 :]:
                    if [c.strip().lower() for c in vals[: len(headers)]] == lower_headers:
                        continue
                    row_dict = {
                        headers[j]: (vals[j] if j < len(vals) else "")
                        for j in range(len(headers))
                    }
                    row_dict["_row"] = r_num
                    structured.append(row_dict)
                    lines.append(f"Row {r_num}: " + " | ".join(vals))
                chunks.append(
                    ParsedChunk(
                        file_name=filename,
                        location=f"Sheet '{sheet_name}'" + (f" (Table {b_idx+1})" if len(blocks) > 1 else ""),
                        text=mask_sensitive_text("\n".join(lines)),
                        structured_rows=structured,
                        layout=_detect_chunk_layout(headers),
                    )
                )
    else:
        # Legacy .xls via pandas
        import pandas as pd

        try:
            excel_dict = pd.read_excel(io.BytesIO(data), sheet_name=None, dtype=str)
        except Exception as exc:
            raise UnreadableFileError(f"Could not read .xls file '{filename}': {exc}")
        for sheet_name, df in excel_dict.items():
            df = df.fillna("")
            headers = [str(c) for c in df.columns]
            structured = []
            lines = [" | ".join(headers)]
            for idx, row in df.iterrows():
                row_dict = {h: str(row[h]).strip() for h in headers}
                row_dict["_row"] = int(idx) + 2
                structured.append(row_dict)
                lines.append(" | ".join(row_dict.values()))
            chunks.append(
                ParsedChunk(
                    file_name=filename,
                    location=f"Sheet '{sheet_name}'",
                    text=mask_sensitive_text("\n".join(lines)),
                    structured_rows=structured,
                )
            )

    return ParsedDocument(file_name=filename, file_type="excel", chunks=chunks)


def _parse_pdf(
    filename: str, data: bytes, password: Optional[str] = None
) -> ParsedDocument:
    import pdfplumber
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise UnreadableFileError(f"Could not open PDF '{filename}': {exc}")

    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            raise PasswordProtectedPDFError(
                f"'{filename}' is password-protected. Please enter the PDF password."
            )

    chunks: list[ParsedChunk] = []
    warnings: list[str] = []

    # Extract tables with pdfplumber if possible
    plumber_tables: dict[int, list[list[list[str]]]] = {}
    try:
        with pdfplumber.open(io.BytesIO(data), password=password) as pdf:
            for p_idx, page in enumerate(pdf.pages):
                tables = page.extract_tables() or []
                if tables:
                    plumber_tables[p_idx] = tables
    except Exception:
        pass

    for page_idx in range(len(doc)):
        page = doc[page_idx]
        text = (page.get_text("text") or "").strip()
        tables = plumber_tables.get(page_idx, [])
        structured_rows: list[dict[str, Any]] = []
        table_lines: list[str] = []
        for tbl in tables:
            if not tbl or len(tbl) < 2:
                continue
            headers = [(c or "").strip() or f"col_{j+1}" for j, c in enumerate(tbl[0])]
            table_lines.append(" | ".join(headers))
            for r_i, row in enumerate(tbl[1:], start=2):
                cleaned = [(c or "").strip() for c in row]
                if not any(cleaned):
                    continue
                row_dict = {
                    headers[j]: (cleaned[j] if j < len(cleaned) else "")
                    for j in range(len(headers))
                }
                row_dict["_row"] = r_i
                structured_rows.append(row_dict)
                table_lines.append(" | ".join(cleaned))

        combined_text = text
        if table_lines:
            combined_text = (text + "\n\n[Extracted Tables]\n" + "\n".join(table_lines)).strip()

        if len(text) < 25 and not table_lines:
            # Scanned PDF page -> resize to <=1600px JPEG for vision AI (no local OCR)
            pix = page.get_pixmap(dpi=140)
            jpeg_bytes, is_blurry = _resize_image_to_jpeg(pix.tobytes("png"))
            img_b64 = base64.b64encode(jpeg_bytes).decode("ascii")
            chunks.append(
                ParsedChunk(
                    file_name=filename,
                    location=f"Page {page_idx + 1}",
                    text="[Scanned PDF page]",
                    image_b64=img_b64,
                    image_media_type="image/jpeg",
                    layout="image",
                )
            )
            if is_blurry:
                warnings.append(f"We couldn't read page {page_idx + 1} clearly. The scan looks blurry or blank.")
            else:
                warnings.append(f"Page {page_idx + 1} is a scanned page; reading it visually.")
        else:
            chunks.append(
                ParsedChunk(
                    file_name=filename,
                    location=f"Page {page_idx + 1}",
                    text=mask_sensitive_text(combined_text),
                    structured_rows=structured_rows,
                )
            )

    return ParsedDocument(
        file_name=filename, file_type="pdf", chunks=chunks, warnings=warnings
    )


def _parse_docx(filename: str, data: bytes) -> ParsedDocument:
    from docx import Document

    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise UnreadableFileError(f"Could not read Word file '{filename}': {exc}")

    chunks: list[ParsedChunk] = []
    paras = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
    if paras:
        chunks.append(
            ParsedChunk(
                file_name=filename,
                location="Document Text",
                text=mask_sensitive_text("\n".join(paras)),
            )
        )

    for t_idx, table in enumerate(doc.tables, start=1):
        rows = []
        for row in table.rows:
            rows.append([cell.text.strip().replace("\n", " ") for cell in row.cells])
        if len(rows) < 2:
            continue
        headers = [c or f"col_{j+1}" for j, c in enumerate(rows[0])]
        structured = []
        lines = [" | ".join(headers)]
        for r_i, vals in enumerate(rows[1:], start=2):
            if not any(vals):
                continue
            row_dict = {
                headers[j]: (vals[j] if j < len(vals) else "")
                for j in range(len(headers))
            }
            row_dict["_row"] = r_i
            structured.append(row_dict)
            lines.append(" | ".join(vals))
        chunks.append(
            ParsedChunk(
                file_name=filename,
                location=f"Table {t_idx}",
                text=mask_sensitive_text("\n".join(lines)),
                structured_rows=structured,
            )
        )

    if not chunks:
        raise UnreadableFileError(f"Word file '{filename}' contains no readable text or tables.")
    return ParsedDocument(file_name=filename, file_type="docx", chunks=chunks)


_MONTH_NAMES = {
    "jan", "january", "feb", "february", "mar", "march", "apr", "april",
    "may", "jun", "june", "jul", "july", "aug", "august", "sep", "sept",
    "september", "oct", "october", "nov", "november", "dec", "december",
}


def _detect_chunk_layout(headers: list[str]) -> str:
    month_hits = sum(1 for h in headers if h.strip().lower() in _MONTH_NAMES)
    num_month_hits = sum(1 for h in headers if h.strip() in {str(i) for i in range(1, 13)})
    return "month_grid" if (month_hits >= 3 or num_month_hits >= 6) else "table"


def _compute_layout_signature(doc: ParsedDocument) -> str:
    tokens: list[str] = [doc.file_type]
    for ch in doc.chunks[:4]:
        tokens.append(ch.layout)
        if ch.structured_rows:
            keys = sorted(k.strip().lower() for k in ch.structured_rows[0].keys() if k != "_row")
            tokens.extend(keys[:12])
        else:
            words = re.findall(r"[a-z]{3,}", (ch.text or "")[:400].lower())
            tokens.extend(sorted(set(words))[:10])
    return hashlib.sha256("|".join(tokens).encode("utf-8")).hexdigest()[:16]


def _resize_image_to_jpeg(data: bytes, max_side: int = 1600) -> tuple[bytes, bool]:
    """Convert any supported image (including HEIC/WebP/PNG) to <=1600px JPEG and check blurriness."""
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except Exception:
        pass
    from PIL import Image, ImageFilter, ImageStat

    img = Image.open(io.BytesIO(data))
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    elif img.mode == "L":
        img = img.convert("RGB")

    w, h = img.size
    if max(w, h) > max_side:
        scale = max_side / float(max(w, h))
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)

    # Lightweight blur / blank check using edge filter mean (crop 2px border artifact)
    gray = img.convert("L").resize((256, 256))
    gray_std = ImageStat.Stat(gray).stddev[0]
    edges = gray.filter(ImageFilter.FIND_EDGES).crop((2, 2, 254, 254))
    edge_mean = ImageStat.Stat(edges).mean[0]
    is_blurry = gray_std < 3.0 or edge_mean < 1.2

    out = io.BytesIO()
    img.save(out, format="JPEG", quality=82, optimize=True)
    return out.getvalue(), is_blurry


def _parse_image(filename: str, data: bytes, ext: str) -> ParsedDocument:
    try:
        jpeg_bytes, is_blurry = _resize_image_to_jpeg(data, max_side=1600)
    except Exception as exc:
        raise UnreadableFileError(
            f"We couldn't read '{filename}'. Please try a clearer JPG or PNG photo."
        ) from exc

    if is_blurry:
        raise UnreadableFileError(
            f"We couldn't read '{filename}'. The photo looks blurry or blank. Try a clearer photo."
        )

    b64 = base64.b64encode(jpeg_bytes).decode("ascii")
    chunk = ParsedChunk(
        file_name=filename,
        location="Image",
        text="[Uploaded investment photo/screenshot]",
        image_b64=b64,
        image_media_type="image/jpeg",
        layout="image",
    )
    return ParsedDocument(file_name=filename, file_type="image", chunks=[chunk])


def parse_uploaded_file(
    filename: str, data: bytes, pdf_password: Optional[str] = None
) -> ParsedDocument:
    """Validate and parse any supported investment file into masked text/tables/images."""
    ext = validate_file_magic(filename, data)
    fhash = hashlib.sha256(data).hexdigest()

    if ext == ".csv":
        doc = _parse_csv(filename, data)
    elif ext in (".xlsx", ".xls"):
        doc = _parse_excel(filename, data, ext)
    elif ext == ".pdf":
        doc = _parse_pdf(filename, data, password=pdf_password)
    elif ext in (".docx", ".doc"):
        if ext == ".doc":
            text = _decode_text(data)
            doc = ParsedDocument(
                file_name=filename,
                file_type="doc",
                chunks=[ParsedChunk(file_name=filename, location="Document", text=mask_sensitive_text(text), layout="document")],
            )
        else:
            doc = _parse_docx(filename, data)
    elif ext == ".txt":
        text = _decode_text(data)
        doc = ParsedDocument(
            file_name=filename,
            file_type="txt",
            chunks=[ParsedChunk(file_name=filename, location="Text", text=mask_sensitive_text(text), layout="document")],
        )
    elif ext in (".png", ".jpg", ".jpeg", ".webp", ".heic", ".heif"):
        doc = _parse_image(filename, data, ext)
    else:
        raise UnsupportedFileError(f"Unsupported extension: {ext}")

    for ch in doc.chunks:
        if ch.structured_rows:
            headers = [k for k in ch.structured_rows[0].keys() if k != "_row"]
            ch.layout = _detect_chunk_layout(headers)
    doc.file_hash = fhash
    doc.layout_signature = _compute_layout_signature(doc)
    return doc
