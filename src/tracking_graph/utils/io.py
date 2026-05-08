from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd


def read_text(path: str) -> str:
    p = Path(path)
    if not p.exists():
        return ""
    return p.read_text(encoding="utf-8")


def load_table(path: str, prefer_sheet_contains: list[str] | None = None) -> pd.DataFrame:
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix in {".xlsx", ".xls"}:
        if prefer_sheet_contains:
            preferred_df = _load_excel_smart(path=p, prefer_sheet_contains=prefer_sheet_contains)
            if preferred_df is not None and not preferred_df.empty:
                return preferred_df

        df = pd.read_excel(p)
        if not _all_columns_unnamed(df.columns):
            return df
        smart_df = _load_excel_smart(path=p, prefer_sheet_contains=None)
        if smart_df is not None and not smart_df.empty:
            return smart_df
        return df
    if suffix in {".csv", ".txt"}:
        return pd.read_csv(p)
    raise ValueError(f"Unsupported table format: {p.suffix}")


def write_table(rows: list[dict[str, Any]], column_order: list[str], out_path: str) -> None:
    df = pd.DataFrame(rows, columns=column_order)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix.lower() in {".xlsx", ".xls"}:
        df.to_excel(out, index=False)
    else:
        df.to_csv(out, index=False, encoding="utf-8-sig")


def _all_columns_unnamed(columns: Any) -> bool:
    names = [str(c).strip() for c in columns]
    return all((not name) or name.startswith("Unnamed:") for name in names)


def _load_excel_smart(path: Path, prefer_sheet_contains: list[str] | None) -> pd.DataFrame | None:
    keywords = [
        "event",
        "name",
        "page",
        "module",
        "platform",
        "\u4e8b\u4ef6",
        "\u5c5e\u6027",
        "\u53c2\u6570",
        "\u5b57\u6bb5",
        "\u57cb\u70b9",
        "\u63cf\u8ff0",
    ]
    xls = pd.ExcelFile(path)
    best_score = -1.0
    best_df: pd.DataFrame | None = None

    preferred_sheets: list[str] = []
    if prefer_sheet_contains:
        lowered = [k.lower() for k in prefer_sheet_contains]
        preferred_sheets = [s for s in xls.sheet_names if any(k in s.lower() for k in lowered)]

    sheet_candidates = preferred_sheets if preferred_sheets else list(xls.sheet_names)

    for sheet_name in sheet_candidates:
        raw = pd.read_excel(path, sheet_name=sheet_name, header=None, dtype=str).fillna("")
        if raw.empty:
            continue
        header_idx, header_score = _detect_header_row(raw, keywords)
        if header_idx is None:
            continue

        headers = _normalize_headers(raw.iloc[header_idx].tolist())
        body = raw.iloc[header_idx + 1 :].copy()
        body.columns = headers
        body = body.dropna(how="all")
        body = body.loc[:, [c for c in body.columns if str(c).strip()]]
        body = body.loc[:, [c for c in body.columns if body[c].astype(str).str.strip().ne("").any()]]
        body = body.reset_index(drop=True)
        if body.empty:
            continue

        row_score = min(len(body), 30) / 10.0
        score = header_score + row_score
        if score > best_score:
            best_score = score
            best_df = body

    return best_df


def _detect_header_row(raw: pd.DataFrame, keywords: list[str]) -> tuple[int | None, float]:
    max_rows = min(len(raw), 40)
    best_idx: int | None = None
    best_score = -1.0

    for i in range(max_rows):
        row = [str(v).strip() for v in raw.iloc[i].tolist()]
        non_empty = [v for v in row if v]
        if len(non_empty) < 3:
            continue
        unique_ratio = len(set(non_empty)) / len(non_empty)
        if unique_ratio < 0.5:
            continue

        keyword_hits = 0
        for cell in non_empty:
            cell_lower = cell.lower()
            if any(kw in cell_lower for kw in keywords):
                keyword_hits += 1

        following = raw.iloc[i + 1 : i + 6].fillna("")
        following_non_empty = (following.astype(str).apply(lambda s: s.str.strip().ne("")).sum().sum()) if not following.empty else 0
        score = len(non_empty) + (keyword_hits * 2.5) + min(following_non_empty / 10.0, 3.0)
        if score > best_score:
            best_score = score
            best_idx = i

    return best_idx, best_score


def _normalize_headers(headers: list[Any]) -> list[str]:
    normalized: list[str] = []
    seen: dict[str, int] = {}
    for idx, h in enumerate(headers):
        name = str(h).strip()
        if not name:
            name = f"col_{idx + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        normalized.append(name)
    return normalized
