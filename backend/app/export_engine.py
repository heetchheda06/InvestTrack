from __future__ import annotations

import csv
import io
import os
import re
import zipfile
import zlib
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from .alerts import ALERT_TYPE_LABELS, compute_alerts
from .calculations import (
    ASSET_TYPE_LABELS,
    FREQUENCY_MONTHS,
    calculate_investment_metrics,
    calculate_portfolio_summary,
)

IST = timezone(timedelta(hours=5, minutes=30))

INR_FORMAT = "₹#,##,##0.00"
PCT_FORMAT = "0.00%"
DATE_FORMAT = "DD-MMM-YYYY"

CATEGORY_HEADER_COLORS = {
    "summary": "047857",
    "all": "047857",
    "stock_etf": "047857",
    "mutual_fund": "0284C7",
    "fd": "D97706",
    "lic": "EA580C",
    "other": "475569",
    "transactions": "065F46",
    "alerts": "D97706",
    "about": "1E293B",
}

CATEGORY_SHEET_NAMES = {
    "stock_etf": "Stocks & ETFs",
    "mutual_fund": "Mutual Funds",
    "fd": "Fixed Deposits",
    "lic": "LIC & Insurance",
    "other": "Other",
}

ALL_INVESTMENTS_HEADERS = [
    # Common
    "ID",
    "Family Member",
    "Category",
    "Name",
    "Symbol/Code",
    "Broker/Platform/Bank/Insurer",
    "Status",
    "Notes",
    "Created On",
    "Last Updated",
    # Stocks & ETFs
    "Quantity",
    "Average Buy Price",
    "Current Price",
    "Purchase Date",
    "Stock Invested Amount",
    "Stock Current Value",
    "Unrealised Profit/Loss",
    "Realised Profit/Loss",
    "Stock Return %",
    # Mutual Funds
    "Folio Number",
    "MF Total Invested",
    "MF Current Amount",
    "Units",
    "NAV",
    "SIP Status",
    "SIP Amount",
    "SIP Frequency",
    "SIP Date",
    "SIP Start Date",
    "SIP End Date",
    "SIP Stop Date",
    "MF Gain/Loss",
    "MF Return %",
    # Fixed Deposits
    "FD Number",
    "Principal",
    "Interest Rate %",
    "Tenure Years",
    "Tenure Months",
    "Tenure Days",
    "Start Date",
    "Maturity Date",
    "Compounding",
    "Calculation Method",
    "Maturity Amount",
    "Interest Earned",
    "Maturity Amount Manually Set (Yes/No)",
    "Days Left",
    "Senior Citizen/TDS Note",
    # LIC / Insurance
    "Policy Number",
    "Plan Name",
    "Policy Holder",
    "Sum Assured",
    "Premium Amount",
    "Premium Frequency",
    "Premium Due Months",
    "Commencement Date",
    "Maturity/Last Date",
    "Next Premium Due",
    "Premium Paid So Far",
    "Premium Per Year",
    # Other
    "Other Current Value",
    "Expiry/Maturity Date",
    # Calculated for all
    "Total Invested",
    "Current Value",
    "Profit/Loss",
    "Return %",
    "XIRR",
]


def sanitize_filename_part(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", (name or "Member").strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "Member"


def build_export_filename(member_name: str, ext: str, now_ist: Optional[datetime] = None) -> str:
    dt = now_ist or datetime.now(IST)
    safe_member = sanitize_filename_part(member_name)
    return f"InvestTrack_{safe_member}_{dt.strftime('%Y-%m-%d')}.{ext}"


def mask_id_number(value: Optional[str], mask: bool = True) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    if not mask:
        return s
    if len(s) <= 4:
        return "XXXX"
    return f"XXXX{s[-4:]}"


def _to_date(val: Any) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    try:
        return date.fromisoformat(str(val)[:10])
    except Exception:
        return None


def _lic_due_months(freq: Optional[str], start_d: Optional[date]) -> str:
    if not freq or freq not in FREQUENCY_MONTHS or not start_d:
        return ""
    step = FREQUENCY_MONTHS[freq]
    if step <= 0:
        return "Single"
    months = []
    seen = set()
    cur = start_d.month
    for _ in range(12 // max(1, step)):
        m = ((cur - 1) % 12) + 1
        if m in seen:
            break
        seen.add(m)
        months.append(date(2000, m, 1).strftime("%b"))
        cur += step
    return ", ".join(months)


def _lic_premium_per_year(amount: Optional[float], freq: Optional[str]) -> Optional[float]:
    if amount is None:
        return None
    mult = {
        "monthly": 12,
        "quarterly": 4,
        "half-yearly": 2,
        "yearly": 1,
        "single": 1,
    }.get(freq or "", 1)
    return round(float(amount) * mult, 2)


def _zipcrypto_encrypt_bytes(raw_bytes: bytes, password: str) -> bytes:
    """Pure-Python PKZIP traditional encryption (ZipCrypto) for a single-entry or multi-entry buffer."""
    key0 = 0x12345678
    key1 = 0x23456789
    key2 = 0x34567890
    crc_table = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (0xEDB88320 ^ (c >> 1)) if (c & 1) else (c >> 1)
        crc_table.append(c)

    def crc32_byte(crc: int, b: int) -> int:
        return ((crc >> 8) ^ crc_table[(crc ^ b) & 0xFF]) & 0xFFFFFFFF

    def update_keys(b: int) -> None:
        nonlocal key0, key1, key2
        key0 = crc32_byte(key0, b)
        key1 = (key1 + (key0 & 0xFF)) & 0xFFFFFFFF
        key1 = ((key1 * 134775813) + 1) & 0xFFFFFFFF
        key2 = crc32_byte(key2, (key1 >> 24) & 0xFF)

    def magic_byte() -> int:
        t = (key2 | 2) & 0xFFFF
        return ((t * (t ^ 1)) >> 8) & 0xFF

    for ch in password.encode("utf-8"):
        update_keys(ch)

    crc = zlib.crc32(raw_bytes) & 0xFFFFFFFF
    header = bytearray(os.urandom(11))
    header.append((crc >> 24) & 0xFF)

    out = bytearray()
    for b in header:
        c = b ^ magic_byte()
        update_keys(b)
        out.append(c)
    for b in raw_bytes:
        c = b ^ magic_byte()
        update_keys(b)
        out.append(c)
    return bytes(out)


def build_user_export_password(
    username: str,
    date_of_birth: str | date,
    secret_word: Optional[str] = None,
) -> str:
    """Build deterministic file password: normalized username + optional secret word + DDMMYYYY."""
    norm_user = "".join((username or "").strip().lower().split())
    if not norm_user:
        raise ValueError("Username is required to build file password.")
    if isinstance(date_of_birth, datetime):
        dob_d = date_of_birth.date()
    elif isinstance(date_of_birth, date):
        dob_d = date_of_birth
    else:
        dob_d = date.fromisoformat(str(date_of_birth).strip()[:10])
    ddmmyyyy = dob_d.strftime("%d%m%Y")
    norm_secret = "".join((secret_word or "").strip().split())
    return f"{norm_user}{norm_secret}{ddmmyyyy}"


def encrypt_excel_bytes(xlsx_bytes: bytes, password: str) -> bytes:
    """Encrypt an .xlsx workbook with Office-compatible AES encryption via msoffcrypto-tool."""
    import msoffcrypto

    in_buf = io.BytesIO(xlsx_bytes)
    out_buf = io.BytesIO()
    office_file = msoffcrypto.OfficeFile(in_buf)
    office_file.encrypt(password, out_buf)
    return out_buf.getvalue()


def build_encrypted_zip(entries: dict[str, bytes], password: Optional[str] = None) -> bytes:
    """Build a ZIP archive in memory; if password is given, encrypt every entry with AES-256 via pyzipper."""
    if not password:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name, content in entries.items():
                zf.writestr(name, content)
        return buf.getvalue()

    import pyzipper

    buf = io.BytesIO()
    with pyzipper.AESZipFile(
        buf,
        "w",
        compression=pyzipper.ZIP_DEFLATED,
        encryption=pyzipper.WZ_AES,
    ) as zf:
        zf.setpassword(password.encode("utf-8"))
        zf.setencryption(pyzipper.WZ_AES, nbits=256)
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def collect_export_dataset(
    profiles_with_data: list[tuple[Any, list[Any], list[Any]]],
    *,
    category: str = "all",
    include_closed: bool = True,
    mask_numbers: bool = True,
    as_of_date: Optional[date] = None,
    include_insurance_in_invested: bool = False,
) -> dict[str, Any]:
    """Prepare normalized rows, summary metrics, transactions, and alerts for export."""
    ref_date = as_of_date or datetime.now(IST).date()
    all_investments: list[Any] = []
    investment_rows: list[dict[str, Any]] = []
    tx_rows: list[dict[str, Any]] = []
    alert_rows: list[dict[str, Any]] = []
    member_summaries: list[dict[str, Any]] = []

    for prof, prof_invs, prof_alert_states in profiles_with_data:
        prof_name = getattr(prof, "name", "Self")
        prof_rel = getattr(prof, "relationship", "Self")
        filtered_invs = []
        for inv in prof_invs:
            if category != "all" and getattr(inv, "asset_type", None) != category:
                continue
            txs = getattr(inv, "transactions", []) or []
            metrics = calculate_investment_metrics(inv, txs, as_of_date=ref_date)
            eff_status = getattr(inv, "status", "active") or "active"
            if inv.asset_type == "stock_etf":
                eff_status = (
                    "closed"
                    if metrics.units_held <= 0 and (len(txs) > 0 or eff_status == "closed")
                    else "active"
                )
            elif eff_status != "closed" and inv.maturity_date and inv.maturity_date <= ref_date:
                eff_status = "matured"

            if not include_closed and eff_status in ("closed", "matured"):
                continue

            filtered_invs.append((inv, metrics, eff_status, txs))
            all_investments.append(inv)

            mat_date = getattr(inv, "maturity_date", None)
            days_left = (mat_date - ref_date).days if mat_date else None
            prem_paid = (
                metrics.total_invested
                if inv.asset_type == "lic"
                else sum(
                    float(getattr(t, "amount", 0) or 0)
                    for t in txs
                    if getattr(t, "type", None) == "premium"
                )
            )
            is_stock = inv.asset_type == "stock_etf"
            is_mf = inv.asset_type == "mutual_fund"
            is_fd = inv.asset_type == "fd"
            is_lic = inv.asset_type == "lic"
            is_other = inv.asset_type == "other"

            row = {
                "ID": getattr(inv, "id", ""),
                "Family Member": prof_name,
                "Category": ASSET_TYPE_LABELS.get(inv.asset_type, inv.asset_type),
                "asset_type": inv.asset_type,
                "Name": inv.name,
                "Symbol/Code": inv.symbol or "",
                "Broker/Platform/Bank/Insurer": inv.platform or "",
                "Status": (
                    "Sold"
                    if is_stock and eff_status == "closed"
                    else "Holding"
                    if is_stock
                    else eff_status.capitalize()
                ),
                "Notes": inv.notes or "",
                "Created On": _to_date(getattr(inv, "created_at", None)),
                "Last Updated": _to_date(getattr(inv, "updated_at", None)),
                # Stocks & ETFs
                "Quantity": metrics.units_held if is_stock else None,
                "Average Buy Price": metrics.average_buy_price if is_stock else None,
                "Current Price": inv.current_price if is_stock else None,
                "Purchase Date": _to_date(inv.start_date) if is_stock else None,
                "Stock Invested Amount": metrics.total_invested if is_stock else None,
                "Stock Current Value": metrics.current_value if is_stock else None,
                "Unrealised Profit/Loss": metrics.unrealised_pnl if is_stock else None,
                "Realised Profit/Loss": metrics.realised_pnl if is_stock else None,
                "Stock Return %": (metrics.return_pct / 100.0) if is_stock else None,
                # Mutual Funds
                "Folio Number": mask_id_number(getattr(inv, "folio_number", None), mask_numbers)
                if is_mf
                else None,
                "MF Total Invested": metrics.total_invested if is_mf else None,
                "MF Current Amount": metrics.current_value if is_mf else None,
                "Units": (
                    getattr(inv, "units_held_manual", None) or metrics.units_held or None
                )
                if is_mf
                else None,
                "NAV": inv.current_price if is_mf else None,
                "SIP Status": getattr(inv, "sip_status", None) if is_mf else None,
                "SIP Amount": getattr(inv, "sip_amount", None) if is_mf else None,
                "SIP Frequency": getattr(inv, "sip_frequency", None) if is_mf else None,
                "SIP Date": getattr(inv, "sip_day", None) if is_mf else None,
                "SIP Start Date": _to_date(getattr(inv, "sip_start_date", None)) if is_mf else None,
                "SIP End Date": _to_date(getattr(inv, "sip_end_date", None)) if is_mf else None,
                "SIP Stop Date": _to_date(getattr(inv, "sip_stop_date", None)) if is_mf else None,
                "MF Gain/Loss": metrics.total_pnl if is_mf else None,
                "MF Return %": (metrics.return_pct / 100.0) if is_mf else None,
                # Fixed Deposits
                "FD Number": mask_id_number(getattr(inv, "fd_number", None), mask_numbers)
                if is_fd
                else None,
                "Principal": getattr(inv, "principal_amount", None) if is_fd else None,
                "Interest Rate %": (float(inv.interest_rate) / 100.0)
                if is_fd and inv.interest_rate is not None
                else None,
                "Tenure Years": getattr(inv, "tenure_years", None) if is_fd else None,
                "Tenure Months": getattr(inv, "tenure_months", None) if is_fd else None,
                "Tenure Days": getattr(inv, "tenure_days", None) if is_fd else None,
                "Start Date": _to_date(inv.start_date) if is_fd else None,
                "Maturity Date": _to_date(inv.maturity_date) if is_fd else None,
                "Compounding": getattr(inv, "compounding_frequency", None) if is_fd else None,
                "Calculation Method": getattr(inv, "fd_calc_method", None) if is_fd else None,
                "Maturity Amount": (
                    metrics.fd_maturity_amount
                    if metrics.fd_maturity_amount is not None
                    else getattr(inv, "maturity_amount", None)
                )
                if is_fd
                else None,
                "Interest Earned": metrics.fd_interest_earned if is_fd else None,
                "Maturity Amount Manually Set (Yes/No)": (
                    "Yes" if getattr(inv, "maturity_amount_is_manual", False) else "No"
                )
                if is_fd
                else None,
                "Days Left": days_left if is_fd else None,
                "Senior Citizen/TDS Note": getattr(inv, "tds_note", None) if is_fd else None,
                # LIC / Insurance
                "Policy Number": mask_id_number(inv.policy_number, mask_numbers) if is_lic else None,
                "Plan Name": inv.name if is_lic else None,
                "Policy Holder": prof_name if is_lic else None,
                "Sum Assured": inv.sum_assured if is_lic else None,
                "Premium Amount": inv.premium_amount if is_lic else None,
                "Premium Frequency": inv.premium_frequency if is_lic else None,
                "Premium Due Months": _lic_due_months(inv.premium_frequency, _to_date(inv.start_date))
                if is_lic
                else None,
                "Commencement Date": _to_date(inv.start_date) if is_lic else None,
                "Maturity/Last Date": _to_date(inv.maturity_date) if is_lic else None,
                "Next Premium Due": _to_date(metrics.next_premium_due) if is_lic else None,
                "Premium Paid So Far": round(prem_paid, 2) if is_lic else None,
                "Premium Per Year": _lic_premium_per_year(inv.premium_amount, inv.premium_frequency)
                if is_lic
                else None,
                # Other
                "Other Current Value": metrics.current_value if is_other else None,
                "Expiry/Maturity Date": _to_date(inv.maturity_date) if is_other else None,
                # Calculated for all
                "Total Invested": metrics.total_invested,
                "Current Value": metrics.current_value,
                "Profit/Loss": metrics.total_pnl,
                "Return %": (metrics.return_pct / 100.0) if metrics.return_pct is not None else None,
                "XIRR": (metrics.xirr / 100.0) if metrics.xirr is not None else None,
            }
            investment_rows.append(row)

            for tx in txs:
                tx_rows.append(
                    {
                        "Date": _to_date(tx.date),
                        "Family Member": prof_name,
                        "Investment Name": inv.name,
                        "Category": ASSET_TYPE_LABELS.get(inv.asset_type, inv.asset_type),
                        "Type": tx.type,
                        "Quantity": tx.quantity,
                        "Price": tx.price,
                        "Amount": tx.amount,
                        "Fees": tx.fees,
                        "Notes": tx.notes or "",
                    }
                )

        # Alerts for this profile's filtered investments
        state_map = {
            (getattr(st, "investment_id", None), getattr(st, "alert_type", None)): st
            for st in prof_alert_states
        }
        prof_inv_objs = [x[0] for x in filtered_invs]
        active_alerts = compute_alerts(prof_inv_objs, alert_states=(), as_of_date=ref_date)
        for a in active_alerts:
            st = state_map.get((a["investment_id"], a["alert_type"]))
            a_status = "active"
            if st and getattr(st, "dismissed_at", None) is not None:
                a_status = "hidden"
            elif st and getattr(st, "snoozed_until", None) is not None and st.snoozed_until > ref_date:
                a_status = "snoozed"
            alert_rows.append(
                {
                    "Investment Name": a["investment_name"],
                    "Alert Type": ALERT_TYPE_LABELS.get(a["alert_type"], a["alert_type"]),
                    "Due or Maturity Date": _to_date(a["date"]),
                    "Days Left": a["days_delta"],
                    "Status": a_status,
                }
            )

        prof_summary = calculate_portfolio_summary(
            prof_inv_objs,
            as_of_date=ref_date,
            include_insurance_in_invested=include_insurance_in_invested,
        )
        member_summaries.append(
            {
                "name": prof_name,
                "relationship": prof_rel,
                "count": len(prof_inv_objs),
                **prof_summary["summary"],
            }
        )

    tx_rows.sort(key=lambda r: r["Date"] or date.min, reverse=True)
    portfolio_summary = calculate_portfolio_summary(
        all_investments,
        as_of_date=ref_date,
        include_insurance_in_invested=include_insurance_in_invested,
    )

    return {
        "summary": portfolio_summary["summary"],
        "allocation": portfolio_summary["allocation"],
        "investment_rows": investment_rows,
        "tx_rows": tx_rows,
        "alert_rows": alert_rows,
        "member_summaries": member_summaries,
        "generated_at_ist": datetime.now(IST),
    }


def _category_columns(cat_key: str) -> list[str]:
    common_head = ["ID", "Family Member", "Name", "Symbol/Code", "Broker/Platform/Bank/Insurer", "Status"]
    common_tail = ["Total Invested", "Current Value", "Profit/Loss", "Return %", "XIRR", "Notes"]
    if cat_key == "stock_etf":
        return common_head + [
            "Quantity", "Average Buy Price", "Current Price", "Purchase Date",
            "Unrealised Profit/Loss", "Realised Profit/Loss",
        ] + common_tail[2:]
    if cat_key == "mutual_fund":
        return [
            "ID", "Family Member", "Name", "Symbol/Code", "Broker/Platform/Bank/Insurer",
            "Folio Number", "MF Total Invested", "MF Current Amount", "Units", "NAV",
            "SIP Status", "SIP Amount", "SIP Frequency", "SIP Date",
            "SIP Start Date", "SIP End Date", "SIP Stop Date",
            "Profit/Loss", "Return %", "XIRR", "Notes",
        ]
    if cat_key == "fd":
        return [
            "ID", "Family Member", "Name", "Broker/Platform/Bank/Insurer", "FD Number",
            "Principal", "Interest Rate %", "Tenure Years", "Tenure Months", "Tenure Days",
            "Start Date", "Maturity Date", "Compounding", "Calculation Method",
            "Maturity Amount", "Interest Earned", "Maturity Amount Manually Set (Yes/No)",
            "Days Left", "Senior Citizen/TDS Note", "Status", "Notes",
        ]
    if cat_key == "lic":
        return [
            "ID", "Family Member", "Policy Number", "Plan Name", "Policy Holder",
            "Broker/Platform/Bank/Insurer", "Sum Assured", "Premium Amount",
            "Premium Frequency", "Premium Due Months", "Commencement Date",
            "Maturity/Last Date", "Next Premium Due", "Premium Paid So Far",
            "Premium Per Year", "Current Value", "Status", "Notes",
        ]
    return [
        "ID", "Family Member", "Name", "Broker/Platform/Bank/Insurer",
        "Total Invested", "Current Value", "Expiry/Maturity Date",
        "Profit/Loss", "Return %", "XIRR", "Status", "Notes",
    ]


_CURRENCY_COLS = {
    "Average Buy Price", "Current Price", "Stock Invested Amount", "Stock Current Value",
    "Unrealised Profit/Loss", "Realised Profit/Loss", "MF Total Invested", "MF Current Amount",
    "NAV", "SIP Amount", "MF Gain/Loss", "Principal", "Maturity Amount", "Interest Earned",
    "Sum Assured", "Premium Amount", "Premium Paid So Far", "Premium Per Year",
    "Other Current Value", "Total Invested", "Current Value", "Profit/Loss",
    "Price", "Amount", "Fees",
}
_PCT_COLS = {"Stock Return %", "MF Return %", "Interest Rate %", "Return %", "XIRR"}
_PNL_COLS = {"Profit/Loss", "Unrealised Profit/Loss", "Realised Profit/Loss", "MF Gain/Loss", "Stock Return %", "MF Return %", "Return %", "XIRR"}
_TEXT_COLS = {"ID", "Policy Number", "Folio Number", "FD Number", "Symbol/Code"}


def build_excel_bytes(
    dataset: dict[str, Any],
    *,
    member_label: str,
    include_investments: bool = True,
    include_transactions: bool = True,
    include_alerts: bool = True,
    include_summary: bool = True,
    skipped_locked: Optional[list[str]] = None,
    file_password: Optional[str] = None,
    filename_for_zip: str = "InvestTrack_Export.xlsx",
) -> bytes:
    """Build a styled multi-sheet Excel workbook using openpyxl write-only mode for low RAM."""
    import openpyxl
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook(write_only=True)
    now_ist: datetime = dataset["generated_at_ist"]
    summary = dataset["summary"]
    allocation = dataset["allocation"]
    inv_rows = dataset["investment_rows"]

    def make_header_row(ws, headers: list[str], color_hex: str) -> list[WriteOnlyCell]:
        fill = PatternFill(start_color=color_hex, end_color=color_hex, fill_type="solid")
        font = Font(bold=True, color="FFFFFF", size=11)
        cells = []
        for h in headers:
            c = WriteOnlyCell(ws, value=h)
            c.fill = fill
            c.font = font
            c.alignment = Alignment(vertical="center")
            cells.append(c)
        return cells

    def set_col_widths(ws, headers: list[str], rows_count: int):
        ws.freeze_panes = "A2"
        if rows_count > 0:
            ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{rows_count + 1}"
        for idx, h in enumerate(headers, start=1):
            width = max(14, min(38, len(str(h)) + 6))
            if "Date" in h:
                width = 15
            elif h == "Notes":
                width = 34
            ws.column_dimensions[get_column_letter(idx)].width = width

    def styled_cell(ws, col_name: str, val: Any) -> WriteOnlyCell:
        if val is None or val == "":
            return WriteOnlyCell(ws, value=None)
        c = WriteOnlyCell(ws, value=val)
        if col_name in _TEXT_COLS:
            c.value = str(val)
            c.number_format = "@"
        elif isinstance(val, date) and not isinstance(val, datetime):
            c.number_format = DATE_FORMAT
        elif col_name in _CURRENCY_COLS and isinstance(val, (int, float)):
            c.number_format = INR_FORMAT
        elif col_name in _PCT_COLS and isinstance(val, (int, float)):
            c.number_format = PCT_FORMAT
        if col_name in _PNL_COLS and isinstance(val, (int, float)):
            if val > 0:
                c.font = Font(color="16A34A", bold=(col_name == "Profit/Loss"))
            elif val < 0:
                c.font = Font(color="DC2626", bold=(col_name == "Profit/Loss"))
        return c

    # 1. Summary
    if include_summary:
        ws_sum = wb.create_sheet("Summary")
        ws_sum.column_dimensions["A"].width = 30
        ws_sum.column_dimensions["B"].width = 22
        ws_sum.column_dimensions["C"].width = 16
        ws_sum.column_dimensions["D"].width = 14
        ws_sum.append(make_header_row(ws_sum, ["Portfolio Summary", "Value", "Return %", "Count"], CATEGORY_HEADER_COLORS["summary"]))
        ws_sum.append(["Family Member(s)", member_label])
        ws_sum.append(["Downloaded At (IST)", now_ist.strftime("%d-%b-%Y %I:%M %p IST")])
        if skipped_locked:
            ws_sum.append(["Skipped Locked Profiles", ", ".join(skipped_locked)])
        ws_sum.append([
            "Total Invested",
            styled_cell(ws_sum, "Total Invested", summary["total_invested"]),
        ])
        ws_sum.append([
            "Current Value",
            styled_cell(ws_sum, "Current Value", summary["current_value"]),
        ])
        ws_sum.append([
            "Total Profit / Loss",
            styled_cell(ws_sum, "Profit/Loss", summary["total_pnl"]),
            styled_cell(ws_sum, "Return %", summary["return_pct"] / 100.0),
        ])
        ws_sum.append([
            "Portfolio XIRR",
            styled_cell(ws_sum, "XIRR", (summary["xirr"] / 100.0) if summary.get("xirr") is not None else None),
        ])
        ws_sum.append([
            "Active SIPs Monthly Total",
            styled_cell(ws_sum, "SIP Amount", summary.get("active_sips_monthly_total", 0)),
            None,
            summary.get("active_sips_count", 0),
        ])
        ws_sum.append([])
        ws_sum.append(make_header_row(ws_sum, ["Category", "Current Value", "Allocation %", "Investments"], CATEGORY_HEADER_COLORS["summary"]))
        cat_counts: dict[str, int] = {}
        for r in inv_rows:
            cat_counts[r["asset_type"]] = cat_counts.get(r["asset_type"], 0) + 1
        for al in allocation:
            ws_sum.append([
                al["label"],
                styled_cell(ws_sum, "Current Value", al["current_value"]),
                styled_cell(ws_sum, "Return %", al["percentage"] / 100.0),
                cat_counts.get(al["asset_type"], 0),
            ])
        if len(dataset["member_summaries"]) > 1:
            ws_sum.append([])
            ws_sum.append(make_header_row(ws_sum, ["Family Member", "Invested", "Current Value", "Profit/Loss", "Return %", "Count"], CATEGORY_HEADER_COLORS["summary"]))
            for ms in dataset["member_summaries"]:
                ws_sum.append([
                    f"{ms['name']} ({ms['relationship']})",
                    styled_cell(ws_sum, "Total Invested", ms["total_invested"]),
                    styled_cell(ws_sum, "Current Value", ms["current_value"]),
                    styled_cell(ws_sum, "Profit/Loss", ms["total_pnl"]),
                    styled_cell(ws_sum, "Return %", ms["return_pct"] / 100.0),
                    ms["count"],
                ])

    # 2. All Investments + 3. Per-Category Sheets
    if include_investments:
        ws_all = wb.create_sheet("All Investments")
        set_col_widths(ws_all, ALL_INVESTMENTS_HEADERS, len(inv_rows))
        ws_all.append(make_header_row(ws_all, ALL_INVESTMENTS_HEADERS, CATEGORY_HEADER_COLORS["all"]))
        for r in inv_rows:
            ws_all.append([styled_cell(ws_all, col, r.get(col)) for col in ALL_INVESTMENTS_HEADERS])

        for cat_key, sheet_title in CATEGORY_SHEET_NAMES.items():
            cat_rows = [r for r in inv_rows if r["asset_type"] == cat_key]
            cols = _category_columns(cat_key)
            ws_cat = wb.create_sheet(sheet_title)
            set_col_widths(ws_cat, cols, len(cat_rows))
            ws_cat.append(make_header_row(ws_cat, cols, CATEGORY_HEADER_COLORS[cat_key]))
            for r in cat_rows:
                ws_cat.append([styled_cell(ws_cat, col, r.get(col)) for col in cols])

    # 4. Transactions
    if include_transactions:
        tx_cols = ["Date", "Family Member", "Investment Name", "Category", "Type", "Quantity", "Price", "Amount", "Fees", "Notes"]
        tx_rows = dataset["tx_rows"]
        ws_tx = wb.create_sheet("Transactions")
        set_col_widths(ws_tx, tx_cols, len(tx_rows))
        ws_tx.append(make_header_row(ws_tx, tx_cols, CATEGORY_HEADER_COLORS["transactions"]))
        for r in tx_rows:
            ws_tx.append([styled_cell(ws_tx, col, r.get(col)) for col in tx_cols])

    # 5. Alerts
    if include_alerts:
        al_cols = ["Investment Name", "Alert Type", "Due or Maturity Date", "Days Left", "Status"]
        al_rows = dataset["alert_rows"]
        ws_al = wb.create_sheet("Alerts")
        set_col_widths(ws_al, al_cols, len(al_rows))
        ws_al.append(make_header_row(ws_al, al_cols, CATEGORY_HEADER_COLORS["alerts"]))
        for r in al_rows:
            ws_al.append([styled_cell(ws_al, col, r.get(col)) for col in al_cols])

    # 6. About this file
    ws_about = wb.create_sheet("About this file")
    ws_about.column_dimensions["A"].width = 28
    ws_about.column_dimensions["B"].width = 85
    ws_about.append(make_header_row(ws_about, ["Item", "Details"], CATEGORY_HEADER_COLORS["about"]))
    ws_about.append(["App Name", "InvestTrack"])
    ws_about.append(["Download Date (IST)", now_ist.strftime("%d-%b-%Y %I:%M %p IST")])
    ws_about.append(["Summary", "Portfolio totals, allocation by category, active SIPs, and family member breakdown."])
    ws_about.append(["All Investments", "Every investment with all category fields combined into one table."])
    ws_about.append(["Category Sheets", "Separate sheets for Stocks & ETFs, Mutual Funds, Fixed Deposits, LIC & Insurance, and Other."])
    ws_about.append(["Transactions", "Complete log of all buys, sells, SIPs, deposits, premiums, interest, and maturities."])
    ws_about.append(["Alerts", "Upcoming/expired maturities and LIC premiums with their current status."])
    ws_about.append([
        "Important Note",
        "Maturity amounts and returns are calculated by the app and may differ slightly from your bank or insurer. Please double-check them.",
    ])

    buf = io.BytesIO()
    wb.save(buf)
    xlsx_bytes = buf.getvalue()
    if file_password:
        return encrypt_excel_bytes(xlsx_bytes, file_password)
    return xlsx_bytes


def _csv_val(val: Any, col: str) -> str:
    if val is None:
        return ""
    if isinstance(val, date) and not isinstance(val, datetime):
        return val.strftime("%d-%b-%Y")
    if col in _PCT_COLS and isinstance(val, (int, float)):
        return f"{round(val * 100, 2)}%"
    return str(val)


def _dicts_to_csv_bom(headers: list[str], rows: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for r in rows:
        writer.writerow([_csv_val(r.get(h), h) for h in headers])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def build_csv_zip_bytes(
    dataset: dict[str, Any],
    *,
    member_label: str,
    include_investments: bool = True,
    include_transactions: bool = True,
    include_alerts: bool = True,
    include_summary: bool = True,
    file_password: Optional[str] = None,
) -> bytes:
    entries: dict[str, bytes] = {}
    now_ist: datetime = dataset["generated_at_ist"]
    summary = dataset["summary"]
    inv_rows = dataset["investment_rows"]

    if include_summary:
        s_buf = io.StringIO()
        w = csv.writer(s_buf)
        w.writerow(["Metric", "Value"])
        w.writerow(["Family Member(s)", member_label])
        w.writerow(["Downloaded At (IST)", now_ist.strftime("%d-%b-%Y %I:%M %p IST")])
        w.writerow(["Total Invested (INR)", summary["total_invested"]])
        w.writerow(["Current Value (INR)", summary["current_value"]])
        w.writerow(["Profit/Loss (INR)", summary["total_pnl"]])
        w.writerow(["Return %", f"{summary['return_pct']}%"])
        w.writerow(["XIRR %", f"{summary['xirr']}%" if summary.get("xirr") is not None else "—"])
        entries["Summary.csv"] = ("\ufeff" + s_buf.getvalue()).encode("utf-8")

    if include_investments:
        entries["All_Investments.csv"] = _dicts_to_csv_bom(ALL_INVESTMENTS_HEADERS, inv_rows)
        for cat_key, sheet_title in CATEGORY_SHEET_NAMES.items():
            cat_rows = [r for r in inv_rows if r["asset_type"] == cat_key]
            safe_name = sanitize_filename_part(sheet_title) + ".csv"
            entries[safe_name] = _dicts_to_csv_bom(_category_columns(cat_key), cat_rows)

    if include_transactions:
        tx_cols = ["Date", "Family Member", "Investment Name", "Category", "Type", "Quantity", "Price", "Amount", "Fees", "Notes"]
        entries["Transactions.csv"] = _dicts_to_csv_bom(tx_cols, dataset["tx_rows"])

    if include_alerts:
        al_cols = ["Investment Name", "Alert Type", "Due or Maturity Date", "Days Left", "Status"]
        entries["Alerts.csv"] = _dicts_to_csv_bom(al_cols, dataset["alert_rows"])

    a_buf = io.StringIO()
    aw = csv.writer(a_buf)
    aw.writerow(["Item", "Details"])
    aw.writerow(["App Name", "InvestTrack"])
    aw.writerow(["Download Date (IST)", now_ist.strftime("%d-%b-%Y %I:%M %p IST")])
    aw.writerow(["Note", "Maturity amounts and returns are calculated by the app and may differ slightly from your bank or insurer. Please double-check them."])
    entries["About_this_file.csv"] = ("\ufeff" + a_buf.getvalue()).encode("utf-8")

    return build_encrypted_zip(entries, password=file_password)


def _fmt_inr_plain(val: Any) -> str:
    if val is None:
        return "—"
    return f"Rs {float(val):,.2f}"


def build_pdf_summary_bytes(
    dataset: dict[str, Any],
    *,
    member_label: str,
    file_password: Optional[str] = None,
) -> bytes:
    """Lightweight 1-3 page PDF report generated via PyMuPDF, encrypted with AES-256 via pypdf."""
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)  # A4
    y = 48

    def new_page_if_needed(needed: int = 24):
        nonlocal page, y
        if y + needed > 790:
            page.insert_text(
                (40, 815),
                "Maturity amounts and returns are calculated by the app and may differ slightly from your bank or insurer. Please double-check them.",
                fontsize=7.5,
                color=(0.45, 0.45, 0.45),
            )
            page = doc.new_page(width=595, height=842)
            y = 48

    now_ist: datetime = dataset["generated_at_ist"]
    summary = dataset["summary"]
    page.insert_text((40, y), "InvestTrack - Portfolio Summary Report", fontsize=16, color=(0.15, 0.18, 0.35))
    y += 20
    page.insert_text(
        (40, y),
        f"Member: {member_label}   |   Downloaded: {now_ist.strftime('%d-%b-%Y %I:%M %p IST')}",
        fontsize=9.5,
        color=(0.35, 0.38, 0.45),
    )
    y += 24

    page.insert_text((40, y), "Portfolio Totals", fontsize=12, color=(0.1, 0.1, 0.1))
    y += 16
    totals_lines = [
        f"Total Invested: {_fmt_inr_plain(summary['total_invested'])}   |   Current Value: {_fmt_inr_plain(summary['current_value'])}",
        f"Total P&L: {_fmt_inr_plain(summary['total_pnl'])} ({summary['return_pct']}%)   |   XIRR: {str(summary['xirr']) + '%' if summary.get('xirr') is not None else '—'}",
    ]
    for line in totals_lines:
        page.insert_text((40, y), line, fontsize=9.5)
        y += 14
    y += 10

    page.insert_text((40, y), "Allocation by Category", fontsize=12, color=(0.1, 0.1, 0.1))
    y += 16
    for al in dataset["allocation"]:
        new_page_if_needed(16)
        page.insert_text((48, y), f"- {al['label']}: {_fmt_inr_plain(al['current_value'])} ({al['percentage']}%)", fontsize=9.5)
        y += 14
    y += 12

    for cat_key, title in CATEGORY_SHEET_NAMES.items():
        cat_rows = [r for r in dataset["investment_rows"] if r["asset_type"] == cat_key]
        if not cat_rows:
            continue
        new_page_if_needed(36)
        page.insert_text((40, y), f"{title} ({len(cat_rows)})", fontsize=11.5, color=(0.2, 0.25, 0.55))
        y += 15
        for r in cat_rows[:40]:
            new_page_if_needed(16)
            line = f"{str(r['Name'])[:34]:<34}  Inv: {_fmt_inr_plain(r['Total Invested']):>14}  Val: {_fmt_inr_plain(r['Current Value']):>14}  Status: {r['Status']}"
            page.insert_text((44, y), line, fontsize=8.5)
            y += 13
        y += 8

    page.insert_text(
        (40, 815),
        "Maturity amounts and returns are calculated by the app and may differ slightly from your bank or insurer. Please double-check them.",
        fontsize=7.5,
        color=(0.45, 0.45, 0.45),
    )
    pdf_bytes = doc.tobytes()
    doc.close()
    if file_password:
        import secrets
        from pypdf import PdfReader, PdfWriter

        reader = PdfReader(io.BytesIO(pdf_bytes))
        writer = PdfWriter()
        writer.append(reader)
        writer.encrypt(
            user_password=file_password,
            owner_password=secrets.token_urlsafe(16),
            algorithm="AES-256",
            permissions_flag=0,
        )
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()
    return pdf_bytes
