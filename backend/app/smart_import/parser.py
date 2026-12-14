from __future__ import annotations

import base64
import csv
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


@dataclass
class ParsedDocument:
    file_name: str
    file_type: str
    chunks: list[ParsedChunk] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


_PAN_RE = re.compile(r"\b([A-Z]{5}[0-9]{4}[A-Z])\b")
_AADHAAR_RE = re.compile(r"\b(\d{4}[\s-]?\d{4}[\s-]?\d{4})\b")
_LONG_ACCT_RE = re.compile(r"\b(\d{10,18})\b")


def mask_sensitive_text(text: str) -> str:
    """Mask PAN, Aadhaar, and long bank account numbers before sending text to an LLM."""
    if not text:
        return ""
    masked = _PAN_RE.sub(lambda m: f"XXXXX{m.group(1)[-5:]}", text)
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

    # Detect header row (first row with >= 2 non-empty cells)
    header_idx = 0
    for i, (_, r) in enumerate(non_empty):
        if sum(1 for c in r if c) >= 2:
            header_idx = i
            break

    headers = [c or f"col_{j+1}" for j, c in enumerate(non_empty[header_idx][1])]
    structured = []
    snippet_lines = [" | ".join(headers)]
    for row_num, r in non_empty[header_idx + 1 :]:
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
                header_pos = 0
                for i, (_, vals) in enumerate(block):
                    if sum(1 for v in vals if v) >= 2:
                        header_pos = i
                        break
                headers = [
                    v or f"col_{j+1}" for j, v in enumerate(block[header_pos][1])
                ]
                structured = []
                lines = [" | ".join(headers)]
                for r_num, vals in block[header_pos + 1 :]:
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
            # Scanned PDF page -> render PNG for vision / OCR
            pix = page.get_pixmap(dpi=150)
            img_b64 = base64.b64encode(pix.tobytes("png")).decode("ascii")
            ocr_text = _try_tesseract_bytes(pix.tobytes("png"))
            chunks.append(
                ParsedChunk(
                    file_name=filename,
                    location=f"Page {page_idx + 1}",
                    text=mask_sensitive_text(ocr_text or "[Scanned PDF page]"),
                    image_b64=img_b64,
                    image_media_type="image/png",
                )
            )
            if not ocr_text:
                warnings.append(f"Page {page_idx + 1} appears scanned; using vision extraction.")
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


def _try_tesseract_bytes(img_bytes: bytes) -> str:
    try:
        import pytesseract
        from PIL import Image

        img = Image.open(io.BytesIO(img_bytes))
        return (pytesseract.image_to_string(img) or "").strip()
    except Exception:
        return ""


def _parse_image(filename: str, data: bytes, ext: str) -> ParsedDocument:
    from PIL import Image

    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
    except Exception as exc:
        raise UnreadableFileError(f"Could not read image '{filename}': {exc}")

    media_type = "image/png" if ext == ".png" else "image/jpeg"
    b64 = base64.b64encode(data).decode("ascii")
    ocr_text = _try_tesseract_bytes(data)

    chunk = ParsedChunk(
        file_name=filename,
        location="Image",
        text=mask_sensitive_text(ocr_text or "[Uploaded investment screenshot/image]"),
        image_b64=b64,
        image_media_type=media_type,
    )
    return ParsedDocument(file_name=filename, file_type="image", chunks=[chunk])


def parse_uploaded_file(
    filename: str, data: bytes, pdf_password: Optional[str] = None
) -> ParsedDocument:
    """Validate and parse any supported investment file into masked text/tables/images."""
    ext = validate_file_magic(filename, data)
    if ext == ".csv":
        return _parse_csv(filename, data)
    if ext in (".xlsx", ".xls"):
        return _parse_excel(filename, data, ext)
    if ext == ".pdf":
        return _parse_pdf(filename, data, password=pdf_password)
    if ext in (".docx", ".doc"):
        if ext == ".doc":
            # Best-effort text extraction if legacy .doc
            text = _decode_text(data)
            return ParsedDocument(
                file_name=filename,
                file_type="doc",
                chunks=[ParsedChunk(file_name=filename, location="Document", text=mask_sensitive_text(text))],
            )
        return _parse_docx(filename, data)
    if ext == ".txt":
        text = _decode_text(data)
        return ParsedDocument(
            file_name=filename,
            file_type="txt",
            chunks=[ParsedChunk(file_name=filename, location="Text", text=mask_sensitive_text(text))],
        )
    if ext in (".png", ".jpg", ".jpeg"):
        return _parse_image(filename, data, ext)
    raise UnsupportedFileError(f"Unsupported extension: {ext}")
