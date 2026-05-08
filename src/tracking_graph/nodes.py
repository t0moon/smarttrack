from __future__ import annotations

from collections import Counter
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .models import ColumnRule, TemplateSpec
from .state import TrackingGenState
from .utils.io import load_table, read_text, write_table
from .utils.vision_llm import describe_requirement_images, extract_event_candidates_from_text


def parse_inputs(state: TrackingGenState) -> TrackingGenState:
    requirement_text_raw = read_text(state["requirement_doc_path"])
    image_paths = state.get("requirement_image_paths", [])
    image_hints = [f"[image uploaded] {Path(p).name}" for p in image_paths]

    image_insights = describe_requirement_images(image_paths=image_paths, requirement_text=requirement_text_raw)
    valid_insights = [x for x in image_insights if not str(x).strip().lower().startswith("[skip]")]

    if valid_insights:
        requirement_text = requirement_text_raw + "\n\n# Image Insights\n" + "\n".join(f"- {item}" for item in valid_insights)
    else:
        requirement_text = requirement_text_raw

    return {
        "requirement_text": requirement_text,
        "requirement_image_hints": image_hints,
        "requirement_image_insights": valid_insights,
    }


def analyze_historical_tracking(state: TrackingGenState) -> TrackingGenState:
    df = load_table(
        state["historical_tracking_path"],
        prefer_sheet_contains=["\u81ea\u5b9a\u4e49\u4e8b\u4ef6\u8868", "custom event", "event"],
    ).fillna("")

    column_rules: list[ColumnRule] = []
    for col in df.columns:
        values = [_clean_str(v) for v in df[col].tolist()]
        non_empty = [v for v in values if v]
        unique_values = list(dict.fromkeys(non_empty))

        inferred_type = "string"
        if non_empty and all(_is_int(v) for v in non_empty):
            inferred_type = "int"
        elif non_empty and all(_is_float(v) for v in non_empty):
            inferred_type = "float"

        enum_values = unique_values if 0 < len(unique_values) <= 10 else []
        samples = unique_values[:3]
        column_rules.append(
            ColumnRule(
                name=str(col),
                inferred_type=inferred_type,
                required=all(v != "" for v in values),
                enum_values=enum_values,
                samples=samples,
            )
        )

    spec = TemplateSpec(
        columns=column_rules,
        column_order=[c.name for c in column_rules],
        row_style_notes=[
            "Keep historical column order and event-block structure.",
            "Keep event naming style and property naming style from history.",
            "Allow new event names, but non-event fields should follow historical style.",
        ],
    )

    rules_dir = Path(state.get("rules_dir", "templates/default"))
    rules_dir.mkdir(parents=True, exist_ok=True)
    (rules_dir / "template_spec.json").write_text(spec.model_dump_json(indent=2, ensure_ascii=False), encoding="utf-8")

    historical_rows = df.to_dict(orient="records")
    profile = _build_historical_profile(historical_rows, spec.column_order)
    requirement_text = _clean_str(state.get("requirement_text", ""))
    sample_candidates = _extract_requirement_sample_candidates(requirement_text)
    template_library = _build_template_library(profile, sample_candidates)
    (rules_dir / "template_library.json").write_text(
        json.dumps(template_library, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    extracted_rules = _build_extracted_rules(
        profile=profile,
        history_file=state["historical_tracking_path"],
        selected_template=_clean_str(state.get("selected_template", "auto")) or "auto",
        sample_candidates=sample_candidates,
    )
    rules_file = rules_dir / "extracted_rules.json"
    rules_file.write_text(json.dumps(extracted_rules, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "historical_rows": historical_rows,
        "template_spec": spec,
        "template_library": template_library,
        "rules_file": str(rules_file),
        "rules_dir": str(rules_dir),
    }


def generate_new_tracking(state: TrackingGenState) -> TrackingGenState:
    template_spec = state["template_spec"]
    requirement_text = state.get("requirement_text", "")
    historical_rows = state.get("historical_rows", [])
    selected_template = _clean_str(state.get("selected_template", "auto")) or "auto"
    template_library = state.get("template_library", {})
    sample_candidates = _extract_requirement_sample_candidates(requirement_text)

    event_candidates = extract_event_candidates_from_text(requirement_text, max_events=100)
    if not event_candidates:
        event_candidates = _extract_events(requirement_text)
    if len(event_candidates) < 3:
        event_candidates = _merge_unique(event_candidates, _extract_events_by_keywords(requirement_text))
    event_candidates = [e for e in event_candidates if e and e not in {"skip", "unknown", "none", "null"}]
    if not event_candidates:
        event_candidates = ["new_feature_exposure", "new_feature_click"]

    profile = _build_historical_profile(historical_rows, template_spec.column_order)
    template_override = _resolve_template_selection(selected_template, template_library)

    rows: list[dict[str, Any]] = []
    for event_name in event_candidates:
        historical_block = _match_historical_event_block(event_name, profile)
        event_spec = _build_event_spec(
            event_name=event_name,
            requirement_text=requirement_text,
            profile=profile,
            template_override=template_override,
            historical_block=historical_block,
            sample_candidates=sample_candidates,
        )
        rows.extend(_materialize_event_block(event_spec, profile, template_spec.column_order))

    return {"generated_rows": rows}


def confirm_rules(state: TrackingGenState) -> TrackingGenState:
    rules_file = _clean_str(state.get("rules_file", ""))
    auto_confirm = bool(state.get("auto_confirm_rules", False))
    selected_template = _clean_str(state.get("selected_template", "auto")) or "auto"
    template_library = state.get("template_library", {})
    template_names = sorted((template_library.get("templates") or {}).keys()) if isinstance(template_library, dict) else []

    if auto_confirm:
        return {"rules_confirmed": True, "selected_template": selected_template}

    print("\n=== Rule Confirmation Required ===")
    print(f"Rules file: {rules_file or '(missing)'}")
    print(f"Current template: {selected_template}")
    if template_names:
        print("Available templates (preview):")
        for name in template_names[:20]:
            print(f"- {name}")
        if len(template_names) > 20:
            print(f"... ({len(template_names) - 20} more)")
    print("Please review and confirm historical template before generation.")

    if template_names:
        while True:
            chosen = input("Template to use (Enter keeps current): ").strip()
            if not chosen:
                break
            if chosen in template_names:
                selected_template = chosen
                break
            if chosen.startswith("kind:") or chosen.startswith("event:") or chosen == "auto":
                selected_template = chosen
                break
            print("Invalid template name. Use a listed name, or auto/kind:*/event:*.")

    while True:
        answer = input(f"Confirm template '{selected_template}' and continue? (yes/no): ").strip().lower()
        if answer in {"y", "yes"}:
            return {"rules_confirmed": True, "selected_template": selected_template}
        if answer in {"n", "no"}:
            raise RuntimeError("Rules not confirmed by user. Workflow stopped.")
        print("Please type 'yes' or 'no'.")


def validate_and_export(state: TrackingGenState) -> TrackingGenState:
    spec = state["template_spec"]
    rows = state.get("generated_rows", [])
    errors: list[str] = []

    for i, row in enumerate(rows, start=1):
        for col in spec.columns:
            value = row.get(col.name, "")
            if col.required and (value is None or _clean_str(value) == ""):
                errors.append(f"Row {i}: required column '{col.name}' is empty")
            if col.enum_values and (not _is_event_like_column(col.name)) and _clean_str(value) and _clean_str(value) not in col.enum_values:
                errors.append(f"Row {i}: column '{col.name}' value '{value}' not in historical enums {col.enum_values}")

    output_dir = Path(state["output_dir"])
    out_path = output_dir / "new_tracking_file.xlsx"
    try:
        write_table(rows=rows, column_order=spec.column_order, out_path=str(out_path))
    except PermissionError:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = output_dir / f"new_tracking_file_{ts}.xlsx"
        write_table(rows=rows, column_order=spec.column_order, out_path=str(out_path))

    return {"validation_errors": errors, "export_path": str(out_path)}


def export_event_document(state: TrackingGenState) -> TrackingGenState:
    output_dir = Path(state["output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)

    rows = state.get("generated_rows", [])
    template_name = _clean_str(state.get("selected_template", "auto")) or "auto"
    template_library = state.get("template_library", {})
    template_info = _resolve_template_selection(template_name, template_library)

    event_col = _find_col(list(rows[0].keys()) if rows else [], ["\u4e8b\u4ef6\u82f1\u6587\u53d8\u91cf\u540d", "event_name", "event"])
    prop_col = _find_col(list(rows[0].keys()) if rows else [], ["\u5c5e\u6027\u82f1\u6587\u53d8\u91cf\u540d", "property", "param"])
    prop_display_col = _find_col(list(rows[0].keys()) if rows else [], ["\u5c5e\u6027\u663e\u793a\u540d", "property_display"])
    dtype_col = _find_col(list(rows[0].keys()) if rows else [], ["\u6570\u636e\u7c7b\u578b", "type"])
    trigger_col = _find_col(list(rows[0].keys()) if rows else [], ["\u89e6\u53d1\u65f6\u673a", "trigger"])

    grouped = _group_rows_by_event(rows, event_col)

    lines: list[str] = []
    lines.append("# Tracking Event Document")
    lines.append("")
    lines.append(f"- Template: `{template_info.get('name', template_name)}`")
    lines.append(f"- Rule mode: `existing_event_append + new_event_direct`")
    lines.append(f"- Total events: `{len(grouped)}`")
    lines.append("")
    for event_name, event_rows in grouped.items():
        first = event_rows[0]
        lines.append(f"## {event_name}")
        trigger = _clean_str(first.get(trigger_col, ""))
        if trigger:
            lines.append(f"- Trigger: {trigger}")
        lines.append("- Properties:")
        props = []
        for r in event_rows:
            pn = _clean_str(r.get(prop_col, ""))
            if (not pn) or pn == "/":
                continue
            pd = _clean_str(r.get(prop_display_col, ""))
            dt = _clean_str(r.get(dtype_col, ""))
            props.append(f"  - `{pn}` ({dt}) {pd}".strip())
        if not props:
            lines.append("  - (none)")
        else:
            lines.extend(props)
        lines.append("")

    doc_path = output_dir / "tracking_event_doc.md"
    doc_path.write_text("\n".join(lines), encoding="utf-8")
    return {"event_doc_path": str(doc_path)}


def save_summary(state: TrackingGenState) -> TrackingGenState:
    output_dir = Path(state["output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "export_path": state.get("export_path", ""),
        "event_doc_path": state.get("event_doc_path", ""),
        "selected_template": state.get("selected_template", "auto"),
        "rules_dir": state.get("rules_dir", ""),
        "rules_file": state.get("rules_file", ""),
        "rules_confirmed": bool(state.get("rules_confirmed", False)),
        "validation_errors": state.get("validation_errors", []),
        "generated_rows": state.get("generated_rows", []),
    }
    (output_dir / "run_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return {}


def _build_historical_profile(historical_rows: list[dict[str, Any]], columns: list[str]) -> dict[str, Any]:
    event_col = _find_col(columns, ["\u4e8b\u4ef6\u82f1\u6587\u53d8\u91cf\u540d", "event_name", "event"])
    event_display_col = _find_col(columns, ["\u4e8b\u4ef6\u663e\u793a\u540d", "event_desc", "event_display"])
    prop_col = _find_col(columns, ["\u5c5e\u6027\u82f1\u6587\u53d8\u91cf\u540d", "property", "param"])
    prop_display_col = _find_col(columns, ["\u5c5e\u6027\u663e\u793a\u540d", "property_display"])
    dtype_col = _find_col(columns, ["\u6570\u636e\u7c7b\u578b", "type"])
    sample_col = _find_col(columns, ["\u5c5e\u6027\u503c\u793a\u4f8b\u6216\u8bf4\u660e", "example", "sample"])
    platform_col = _find_col(columns, ["\u5e94\u57cb\u70b9\u5e73\u53f0", "platform"])
    trigger_col = _find_col(columns, ["\u89e6\u53d1\u65f6\u673a", "trigger"])
    note_col = _find_col(columns, ["\u5907\u6ce8", "note", "remark"])

    blocks = _extract_historical_event_blocks(historical_rows, event_col, prop_col)
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for block in blocks:
        by_kind.setdefault(_infer_event_kind(str(block.get("event_name", ""))), []).append(block)

    block_templates: dict[str, list[dict[str, Any]]] = {}
    for kind, group in by_kind.items():
        block_templates[kind] = _pick_richest_block(group).get("rows", [{}])
    if blocks:
        block_templates["generic"] = _pick_richest_block(blocks).get("rows", [{}])
    else:
        block_templates["generic"] = [{}]

    normalized_rows = [{k: _clean_str(v) for k, v in r.items()} for r in historical_rows]
    notes_for_new = [r for r in normalized_rows if "\u65b0\u589e\u4e8b\u4ef6" in _clean_str(r.get(note_col, ""))]
    block_index: dict[str, dict[str, Any]] = {}
    for b in blocks:
        name = _clean_str(b.get("event_name", ""))
        if not name:
            continue
        block_index[name.lower()] = b
    return {
        "event_col": event_col,
        "event_display_col": event_display_col,
        "prop_col": prop_col,
        "prop_display_col": prop_display_col,
        "dtype_col": dtype_col,
        "sample_col": sample_col,
        "platform_col": platform_col,
        "trigger_col": trigger_col,
        "note_col": note_col,
        "default_platform": _most_common(normalized_rows, platform_col, "iOS, Android"),
        "default_note": _most_common(notes_for_new, note_col, "V1.0.0 \u65b0\u589e\u4e8b\u4ef6"),
        "block_templates": block_templates,
        "prop_templates": _collect_property_templates(blocks, prop_col, prop_display_col, dtype_col, sample_col),
        "historical_event_blocks": block_index,
    }


def _extract_historical_event_blocks(
    rows: list[dict[str, Any]], event_col: str, prop_col: str
) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw in rows:
        row = {k: _clean_str(v) for k, v in raw.items()}
        event_name = _clean_str(row.get(event_col, ""))
        prop_name = _clean_str(row.get(prop_col, ""))
        has_payload = any(_clean_str(v) for v in row.values())

        if event_name:
            if current:
                blocks.append(current)
            current = {"event_name": event_name, "rows": [row]}
            continue
        if (not current) or (not has_payload):
            continue
        if prop_name and prop_name != "/":
            current["rows"].append(row)
    if current:
        blocks.append(current)
    return blocks


def _collect_property_templates(
    blocks: list[dict[str, Any]], prop_col: str, prop_display_col: str, dtype_col: str, sample_col: str
) -> dict[str, list[dict[str, str]]]:
    out: dict[str, list[dict[str, str]]] = {}
    for block in blocks:
        kind = _infer_event_kind(str(block.get("event_name", "")))
        props: list[dict[str, str]] = []
        for row in block.get("rows", []):
            prop_name = _clean_str(row.get(prop_col, ""))
            if (not prop_name) or prop_name == "/":
                continue
            props.append(
                {
                    "name": prop_name,
                    "display": _clean_str(row.get(prop_display_col, "")),
                    "dtype": _clean_str(row.get(dtype_col, "")) or "STRING",
                    "sample": _clean_str(row.get(sample_col, "")),
                }
            )
        if props and kind not in out:
            out[kind] = props
    out.setdefault("generic", [{"name": "Click_Button", "display": "\u70b9\u51fb\u7684\u6309\u94ae", "dtype": "STRING", "sample": ""}])
    return out


def _pick_richest_block(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    if not blocks:
        return {"rows": [{}]}
    return max(blocks, key=lambda x: len(x.get("rows", [])))


def _build_event_spec(
    event_name: str,
    requirement_text: str,
    profile: dict[str, Any],
    template_override: dict[str, Any] | None,
    historical_block: dict[str, Any] | None,
    sample_candidates: dict[str, str],
) -> dict[str, Any]:
    normalized_name = _normalize_event_name(event_name)

    # Old event: keep historical block and append only truly new properties.
    if historical_block:
        historical_kind = _infer_event_kind(_clean_str(historical_block.get("event_name", normalized_name)))
        historical_props = _props_from_rows(
            rows=historical_block.get("rows", []),
            prop_col=profile.get("prop_col", ""),
            prop_display_col=profile.get("prop_display_col", ""),
            dtype_col=profile.get("dtype_col", ""),
            sample_col=profile.get("sample_col", ""),
        )
        extra_props = _derive_incremental_props(normalized_name, requirement_text, historical_props, sample_candidates)
        props = historical_props
        for p in extra_props:
            props = _merge_property(props, p)
        props = _rewrite_prop_samples(props, kind=historical_kind, event_name=normalized_name, sample_candidates=sample_candidates)
        return {
            "name": _clean_str(historical_block.get("event_name", normalized_name)),
            "display": _historical_or_default_display(historical_block, profile, normalized_name),
            "kind": historical_kind,
            "trigger": _historical_or_default_trigger(historical_block, profile, historical_kind),
            "note": _historical_or_default_note(historical_block, profile),
            "props": props[:8],
            "mode": "existing_event_append",
        }

    # New event: judge by template and requirement.
    kind = _infer_event_kind(normalized_name)
    if template_override and template_override.get("force_kind"):
        kind = str(template_override.get("force_kind"))

    if template_override and template_override.get("force_props"):
        props = [dict(p) for p in template_override.get("force_props", [])]
    else:
        prop_templates = profile.get("prop_templates", {})
        if kind == "click":
            props = [dict(p) for p in prop_templates.get("click", [])]
        elif kind == "select":
            props = []
        elif kind == "swipe":
            props = [{"name": "Swipe_Direction", "display": "滑动方向", "dtype": "STRING", "sample": "left/right"}]
        elif kind == "upload":
            props = [{"name": "Upload_Type", "display": "上传类型", "dtype": "STRING", "sample": "single_person_photo"}]
        else:
            props = [dict(p) for p in prop_templates.get(kind, [])]
        if not props:
            props = [dict(p) for p in prop_templates.get("generic", [])]

    if kind in {"show", "exposure", "start", "complete"}:
        props = []
    if ("prompt" in normalized_name.lower()) and ("Prompt" not in {p.get("name", "") for p in props}):
        props.append({"name": "Prompt", "display": "Prompt\u5185\u5bb9", "dtype": "STRING", "sample": "/"})
    if kind in {"click", "select", "upload"} and (("hairstyle" in normalized_name.lower()) or ("\u53d1\u578b" in requirement_text)):
        props = _merge_property(
            props,
            {
                "name": "Hair_Style",
                "display": "\u53d1\u578b\u9009\u9879",
                "dtype": "STRING",
                "sample": sample_candidates.get("Hair_Style", "bangs/long/short"),
            },
        )
    if kind in {"click", "select", "upload"} and (("makeup" in normalized_name.lower()) or ("\u5986\u5bb9" in requirement_text)):
        props = _merge_property(
            props,
            {
                "name": "Makeup_Style",
                "display": "\u5986\u5bb9\u9009\u9879",
                "dtype": "STRING",
                "sample": sample_candidates.get("Makeup_Style", "natural/soft_glam/full_glam"),
            },
        )
    props = _rewrite_prop_samples(props, kind=kind, event_name=normalized_name, sample_candidates=sample_candidates)

    return {
        "name": normalized_name,
        "display": _event_display_from_name(normalized_name),
        "kind": kind,
        "trigger": _trigger_from_event_name(normalized_name, kind, requirement_text),
        "note": profile.get("default_note", "V1.0.0 \u65b0\u589e\u4e8b\u4ef6"),
        "props": props[:8],
        "mode": "new_event_direct",
    }


def _materialize_event_block(
    event_spec: dict[str, Any], profile: dict[str, Any], column_order: list[str]
) -> list[dict[str, Any]]:
    kind = str(event_spec.get("kind", "generic"))
    template_kind = _template_kind_for(kind)
    templates = profile.get("block_templates", {}).get(template_kind) or profile.get("block_templates", {}).get("generic") or [{}]
    props = list(event_spec.get("props", []))
    row_count = max(1, len(props))

    event_col = profile["event_col"]
    event_display_col = profile["event_display_col"]
    prop_col = profile["prop_col"]
    prop_display_col = profile["prop_display_col"]
    dtype_col = profile["dtype_col"]
    sample_col = profile["sample_col"]
    platform_col = profile["platform_col"]
    trigger_col = profile["trigger_col"]
    note_col = profile["note_col"]

    out: list[dict[str, Any]] = []
    for i in range(row_count):
        base = templates[min(i, len(templates) - 1)] if templates else {}
        row = {col: _clean_str(base.get(col, "")) for col in column_order}

        if i == 0:
            row[event_col] = str(event_spec.get("name", ""))
            row[event_display_col] = str(event_spec.get("display", ""))
            row[platform_col] = _clean_str(profile.get("default_platform", "iOS, Android"))
            row[trigger_col] = str(event_spec.get("trigger", ""))
            row[note_col] = str(event_spec.get("note", ""))
        else:
            row[event_col] = ""
            row[event_display_col] = ""
            row[trigger_col] = ""
            row[note_col] = ""

        if i < len(props):
            p = props[i]
            row[prop_col] = p.get("name", "")
            row[prop_display_col] = p.get("display", "")
            row[dtype_col] = p.get("dtype", "STRING")
            row[sample_col] = p.get("sample", "") or "/"
        else:
            row[prop_col] = "/"
            row[prop_display_col] = "/"
            row[dtype_col] = "/"
            row[sample_col] = "/"

        out.append(row)
    return out


def _extract_events(text: str) -> list[str]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    events: list[str] = []
    cn_event = "\u4e8b\u4ef6"
    pattern = re.compile(rf"(?:{cn_event}|event)[:\s]+([a-zA-Z0-9_\-]+)", re.IGNORECASE)
    for line in lines:
        m = pattern.search(line)
        if m:
            events.append(m.group(1))
    if not events:
        for line in lines:
            if line.startswith("- ") or line.startswith("* "):
                token = line[2:].strip().split(" ")[0]
                token = re.sub(r"[^a-zA-Z0-9_\-]", "_", token).lower().strip("_")
                if token:
                    events.append(token)

    deduped: list[str] = []
    seen = set()
    for e in events:
        if e and e not in seen:
            seen.add(e)
            deduped.append(e)
    return deduped[:20]


def _extract_events_by_keywords(text: str) -> list[str]:
    t = text.lower()
    out: list[str] = []

    def add(*names: str) -> None:
        for name in names:
            if name not in out:
                out.append(name)

    if ("\u53d1\u578b" in text) or ("hairstyle" in t):
        add("hairstyle_module_exposure", "hairstyle_option_select")
    if ("\u5986\u5bb9" in text) or ("makeup" in t):
        add("makeup_module_exposure", "makeup_option_select")
    if ("upload" in t) or ("\u4e0a\u4f20" in text):
        add("single_person_photo_upload")
    if ("start processing" in t) or ("\u5f00\u59cb" in text):
        add("start_processing_click")
    if ("\u6ed1\u52a8" in text) or ("swipe" in t):
        add("module_card_swipe")
    if "prompt" in t:
        add("prompt_compose_start", "prompt_compose_complete")
    if "\u5355\u9009" in text:
        add("module_single_select_enforced")
    if "\u591a\u9009" in text:
        add("cross_module_multi_select")
    return out[:30]


def _merge_unique(primary: list[str], secondary: list[str]) -> list[str]:
    result: list[str] = []
    seen = set()
    for x in [*primary, *secondary]:
        if x and x not in seen:
            seen.add(x)
            result.append(x)
    return result


def _build_extracted_rules(
    profile: dict[str, Any],
    history_file: str,
    selected_template: str,
    sample_candidates: dict[str, str],
) -> dict[str, Any]:
    prop_templates = profile.get("prop_templates", {})
    template_prop_counts = {k: len(v) for k, v in prop_templates.items()}
    historical_events = list(profile.get("historical_event_blocks", {}).keys())
    event_col = profile.get("event_col", "")
    prop_col = profile.get("prop_col", "")
    dtype_col = profile.get("dtype_col", "")
    trigger_col = profile.get("trigger_col", "")
    note_col = profile.get("note_col", "")
    return {
        "history_file": history_file,
        "selected_template": selected_template,
        "core_columns": {
            "event_col": event_col,
            "property_col": prop_col,
            "dtype_col": dtype_col,
            "trigger_col": trigger_col,
            "note_col": note_col,
        },
        "defaults": {
            "platform": profile.get("default_platform", "iOS, Android"),
            "note": profile.get("default_note", "V1.0.0 新增事件"),
        },
        "template_property_counts": template_prop_counts,
        "historical_event_count": len(historical_events),
        "historical_event_samples": historical_events[:30],
        "rule_policy": {
            "existing_event": "append_new_properties_keep_history",
            "new_event": "direct_judgement_by_template_and_requirement",
        },
        "sample_candidates": sample_candidates,
    }


def _build_template_library(profile: dict[str, Any], sample_candidates: dict[str, str]) -> dict[str, Any]:
    templates: dict[str, Any] = {
        "auto": {"name": "auto", "description": "Use historical matching and auto judgement.", "mode": "auto"},
    }
    for kind in sorted(profile.get("block_templates", {}).keys()):
        if not kind:
            continue
        templates[f"kind:{kind}"] = {
            "name": f"kind:{kind}",
            "description": f"Force event kind template: {kind}",
            "force_kind": kind,
            "force_props": _rewrite_prop_samples(
                [dict(p) for p in profile.get("prop_templates", {}).get(kind, [])],
                kind=kind,
                event_name=f"kind_{kind}",
                sample_candidates=sample_candidates,
            ),
        }

    historical_blocks = profile.get("historical_event_blocks", {})
    for event_name in sorted(historical_blocks.keys()):
        b = historical_blocks[event_name]
        display = _historical_or_default_display(b, profile, event_name)
        props = _props_from_rows(
            rows=b.get("rows", []),
            prop_col=profile.get("prop_col", ""),
            prop_display_col=profile.get("prop_display_col", ""),
            dtype_col=profile.get("dtype_col", ""),
            sample_col=profile.get("sample_col", ""),
        )
        templates[f"event:{event_name}"] = {
            "name": f"event:{event_name}",
            "description": f"Reuse historical event template: {display or event_name}",
            "force_kind": _infer_event_kind(event_name),
            "force_props": _rewrite_prop_samples(
                props,
                kind=_infer_event_kind(event_name),
                event_name=event_name,
                sample_candidates=sample_candidates,
            ),
        }
    return {"templates": templates}


def _resolve_template_selection(selected_template: str, template_library: dict[str, Any]) -> dict[str, Any]:
    templates = template_library.get("templates", {}) if isinstance(template_library, dict) else {}
    if selected_template in templates:
        return templates[selected_template]
    if selected_template and selected_template.startswith("kind:"):
        kind = selected_template.split(":", 1)[1]
        return {"name": selected_template, "force_kind": kind}
    if selected_template and selected_template.startswith("event:"):
        return {"name": selected_template}
    return templates.get("auto", {"name": "auto"})


def _match_historical_event_block(event_name: str, profile: dict[str, Any]) -> dict[str, Any] | None:
    blocks = profile.get("historical_event_blocks", {})
    if not isinstance(blocks, dict):
        return None
    normalized = _normalize_event_name(event_name).lower()
    if normalized in blocks:
        return blocks.get(normalized)
    raw = _clean_str(event_name).lower()
    if raw in blocks:
        return blocks.get(raw)
    return None


def _props_from_rows(
    rows: list[dict[str, Any]], prop_col: str, prop_display_col: str, dtype_col: str, sample_col: str
) -> list[dict[str, str]]:
    props: list[dict[str, str]] = []
    for r in rows:
        pn = _clean_str(r.get(prop_col, ""))
        if (not pn) or pn == "/":
            continue
        props.append(
            {
                "name": pn,
                "display": _clean_str(r.get(prop_display_col, "")),
                "dtype": _clean_str(r.get(dtype_col, "")) or "STRING",
                "sample": _clean_str(r.get(sample_col, "")) or "/",
            }
        )
    return props


def _derive_incremental_props(
    event_name: str,
    requirement_text: str,
    existing_props: list[dict[str, str]],
    sample_candidates: dict[str, str],
) -> list[dict[str, str]]:
    existing_names = {_clean_str(p.get("name", "")) for p in existing_props}
    extra: list[dict[str, str]] = []
    if ("prompt" in event_name.lower()) and ("Prompt" not in existing_names):
        extra.append({"name": "Prompt", "display": "Prompt\u5185\u5bb9", "dtype": "STRING", "sample": "/"})
    if ("\u53d1\u578b" in requirement_text or "hairstyle" in event_name.lower()) and ("Hair_Style" not in existing_names):
        extra.append(
            {
                "name": "Hair_Style",
                "display": "\u53d1\u578b\u9009\u9879",
                "dtype": "STRING",
                "sample": sample_candidates.get("Hair_Style", "bangs/long/short"),
            }
        )
    if ("\u5986\u5bb9" in requirement_text or "makeup" in event_name.lower()) and ("Makeup_Style" not in existing_names):
        extra.append(
            {
                "name": "Makeup_Style",
                "display": "\u5986\u5bb9\u9009\u9879",
                "dtype": "STRING",
                "sample": sample_candidates.get("Makeup_Style", "natural/soft_glam/full_glam"),
            }
        )
    return extra


def _historical_or_default_display(block: dict[str, Any], profile: dict[str, Any], fallback_name: str) -> str:
    rows = block.get("rows", [])
    col = profile.get("event_display_col", "")
    if rows:
        v = _clean_str(rows[0].get(col, ""))
        if v:
            return v
    return _event_display_from_name(fallback_name)


def _historical_or_default_trigger(block: dict[str, Any], profile: dict[str, Any], kind: str) -> str:
    rows = block.get("rows", [])
    col = profile.get("trigger_col", "")
    if rows:
        v = _clean_str(rows[0].get(col, ""))
        if v:
            return v
    return _trigger_from_kind(kind)


def _historical_or_default_note(block: dict[str, Any], profile: dict[str, Any]) -> str:
    rows = block.get("rows", [])
    col = profile.get("note_col", "")
    if rows:
        v = _clean_str(rows[0].get(col, ""))
        if v:
            return v
    return _clean_str(profile.get("default_note", "V1.0.0 \u65b0\u589e\u4e8b\u4ef6"))


def _group_rows_by_event(rows: list[dict[str, Any]], event_col: str) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    current_event = ""
    for row in rows:
        ev = _clean_str(row.get(event_col, ""))
        if ev:
            current_event = ev
            grouped.setdefault(current_event, []).append(row)
        elif current_event:
            grouped.setdefault(current_event, []).append(row)
    return grouped


def _extract_requirement_sample_candidates(requirement_text: str) -> dict[str, str]:
    text = _clean_str(requirement_text).lower()
    out: dict[str, str] = {}

    hair_tokens = ["bangs", "long", "short", "wavy", "curly", "ponytail", "buzz"]
    makeup_tokens = ["natural", "soft glam", "full glam", "foxy", "clean"]
    hair_hits = [t for t in hair_tokens if t in text]
    makeup_hits = [t for t in makeup_tokens if t in text]

    if hair_hits:
        out["Hair_Style"] = "/".join(dict.fromkeys([h.replace(" ", "_") for h in hair_hits]))
    if makeup_hits:
        out["Makeup_Style"] = "/".join(dict.fromkeys([m.replace(" ", "_") for m in makeup_hits]))
    if "single-person photo" in text or "single person photo" in text or "单人照片" in requirement_text or "单人" in requirement_text:
        out["Upload_Type"] = "single_person_photo"
    if "left" in text and "right" in text:
        out["Swipe_Direction"] = "left/right"
    return out


def _rewrite_prop_samples(
    props: list[dict[str, str]],
    kind: str,
    event_name: str,
    sample_candidates: dict[str, str],
) -> list[dict[str, str]]:
    rewritten: list[dict[str, str]] = []
    for p in props:
        cur = dict(p)
        name = _clean_str(cur.get("name", ""))
        if name == "Click_Button":
            if kind != "click":
                cur["sample"] = "/"
            else:
                cur["sample"] = _event_specific_click_sample(event_name)
        elif name in sample_candidates and _clean_str(sample_candidates.get(name, "")):
            cur["sample"] = sample_candidates[name]
        elif name == "Prompt":
            cur["sample"] = "/"
        rewritten.append(cur)
    return rewritten


def _event_specific_click_sample(event_name: str) -> str:
    n = event_name.lower()
    if "start_processing" in n or ("start" in n and "click" in n):
        return "start_processing"
    if "option_select" in n:
        return "option_card"
    if "upload" in n:
        return "upload_button"
    if "swipe" in n:
        return "swipe_gesture"
    return "confirm/cancel"


def _is_int(val: str) -> bool:
    try:
        int(val)
        return True
    except ValueError:
        return False


def _is_float(val: str) -> bool:
    try:
        float(val)
        return True
    except ValueError:
        return False


def _is_event_like_column(col_name: str) -> bool:
    name = col_name.lower()
    return ("event" in name) or ("\u4e8b\u4ef6" in col_name)


def _clean_str(v: Any) -> str:
    return str(v).strip() if v is not None else ""


def _find_col(columns: list[str], keywords: list[str]) -> str:
    if not columns:
        return ""
    lowered = [c.lower() for c in columns]
    for kw in keywords:
        kw_l = kw.lower()
        for i, col_l in enumerate(lowered):
            if kw_l == col_l:
                return columns[i]
    for kw in keywords:
        kw_l = kw.lower()
        for i, col_l in enumerate(lowered):
            if kw_l in col_l:
                return columns[i]
    return columns[0]


def _most_common(rows: list[dict[str, Any]], col: str, default: str) -> str:
    values = [_clean_str(r.get(col, "")) for r in rows if _clean_str(r.get(col, ""))]
    if not values:
        return default
    return Counter(values).most_common(1)[0][0]


def _infer_event_kind(event_name: str) -> str:
    n = event_name.lower()
    if "click" in n:
        return "click"
    if "select" in n:
        return "select"
    if "show" in n:
        return "show"
    if "exposure" in n:
        return "exposure"
    if "start" in n:
        return "start"
    if "complete" in n:
        return "complete"
    if "upload" in n:
        return "upload"
    if "swipe" in n:
        return "swipe"
    return "generic"


def _normalize_event_name(event_name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", event_name).strip("_")
    if not cleaned:
        return "New_Event"
    parts = [p for p in cleaned.split("_") if p]
    normalized = "_".join(p[:1].upper() + p[1:] for p in parts)
    if normalized and normalized[0].isdigit():
        normalized = "Event_" + normalized
    return normalized


def _event_display_from_name(event_name: str) -> str:
    token_map = {
        "hairstyle": "\u53d1\u578b",
        "hair": "\u53d1\u578b",
        "makeup": "\u5986\u5bb9",
        "module": "\u6a21\u5757",
        "option": "\u9009\u9879",
        "select": "\u9009\u62e9",
        "click": "\u70b9\u51fb",
        "show": "\u5c55\u793a",
        "exposure": "\u5c55\u793a",
        "upload": "\u4e0a\u4f20",
        "single": "\u5355\u4eba",
        "person": "\u4eba\u50cf",
        "photo": "\u7167\u7247",
        "start": "\u5f00\u59cb",
        "processing": "\u5904\u7406",
        "process": "\u5904\u7406",
        "swipe": "\u6ed1\u52a8",
        "prompt": "Prompt",
        "compose": "\u62fc\u63a5",
        "complete": "\u5b8c\u6210",
        "cross": "\u8de8\u6a21\u5757",
        "multi": "\u591a\u9009",
        "enforced": "\u6821\u9a8c",
    }
    tokens = [t.lower() for t in event_name.split("_") if t]
    cn = [token_map[t] for t in tokens if t in token_map]
    if cn:
        return "_".join(cn[:4])
    return event_name


def _trigger_from_kind(kind: str) -> str:
    mapping = {
        "click": "\u70b9\u51fb\u65f6",
        "select": "\u9009\u62e9\u65f6",
        "show": "\u5c55\u793a\u65f6",
        "exposure": "\u66dd\u5149\u65f6",
        "start": "\u5f00\u59cb\u65f6",
        "complete": "\u5b8c\u6210\u65f6",
        "upload": "\u4e0a\u4f20\u65f6",
        "swipe": "\u6ed1\u52a8\u65f6",
        "generic": "",
    }
    return mapping.get(kind, "")


def _trigger_from_event_name(event_name: str, kind: str, requirement_text: str) -> str:
    lower = event_name.lower()
    exact = {
        "hairstyle_module_exposure": "\u8fdb\u5165\u53d1\u578b\u6a21\u5757\u5e76\u5b8c\u6210\u9996\u5c4f\u6e32\u67d3\u65f6",
        "hairstyle_option_select": "\u7528\u6237\u70b9\u51fb\u53d1\u578b\u5361\u7247\u5e76\u9009\u4e2d\u65f6",
        "makeup_module_exposure": "\u8fdb\u5165\u5986\u5bb9\u6a21\u5757\u5e76\u5b8c\u6210\u9996\u5c4f\u6e32\u67d3\u65f6",
        "makeup_option_select": "\u7528\u6237\u70b9\u51fb\u5986\u5bb9\u5361\u7247\u5e76\u9009\u4e2d\u65f6",
        "single_person_photo_upload": "\u7528\u6237\u4e0a\u4f20\u5355\u4eba\u7167\u7247\u6210\u529f\u540e",
        "start_processing_click": "\u7528\u6237\u70b9\u51fb Start Processing \u6309\u94ae\u65f6",
        "module_card_swipe": "\u7528\u6237\u5de6\u53f3\u6ed1\u52a8\u6a21\u677f\u5361\u7247\u65f6",
        "prompt_compose_start": "\u5f00\u59cb\u62fc\u63a5 Prompt \u53c2\u6570\u65f6",
        "prompt_compose_complete": "Prompt \u62fc\u63a5\u5b8c\u6210\u5e76\u63d0\u4ea4\u751f\u6210\u524d",
        "module_single_select_enforced": "\u540c\u6a21\u5757\u91cd\u590d\u9009\u62e9\u89e6\u53d1\u5355\u9009\u4e92\u65a5\u6821\u9a8c\u65f6",
        "cross_module_multi_select": "\u8de8\u6a21\u5757\u7ec4\u5408\u9009\u62e9\u53d8\u66f4\u5b8c\u6210\u65f6",
    }
    if lower in exact:
        return exact[lower]

    if "exposure" in lower:
        return "\u5f53\u9875\u9762\u6216\u6a21\u5757\u9996\u6b21\u5c55\u793a\u5b8c\u6210\u65f6"
    if "show" in lower:
        return "\u5f39\u7a97\u6216\u9875\u9762\u5c55\u793a\u5b8c\u6210\u65f6"
    if "select" in lower:
        return "\u7528\u6237\u9009\u4e2d\u9009\u9879\u5e76\u751f\u6548\u65f6"
    if "click" in lower:
        if "start" in lower and ("start processing" in requirement_text.lower()):
            return "\u7528\u6237\u70b9\u51fb Start Processing \u6309\u94ae\u65f6"
        return "\u7528\u6237\u70b9\u51fb\u4ea4\u4e92\u5143\u7d20\u65f6"
    if "upload" in lower:
        return "\u4e0a\u4f20\u884c\u4e3a\u6210\u529f\u843d\u5730\u540e"
    if "swipe" in lower:
        return "\u7528\u6237\u6ed1\u52a8\u5207\u6362\u5361\u7247\u65f6"
    if "prompt" in lower and "complete" in lower:
        return "Prompt \u62fc\u63a5\u5b8c\u6210\u5e76\u63d0\u4ea4\u751f\u6210\u524d"
    if "prompt" in lower and "start" in lower:
        return "\u5f00\u59cb\u62fc\u63a5 Prompt \u53c2\u6570\u65f6"
    return _trigger_from_kind(kind)


def _merge_property(props: list[dict[str, str]], one: dict[str, str]) -> list[dict[str, str]]:
    names = {_clean_str(p.get("name", "")) for p in props}
    if _clean_str(one.get("name", "")) not in names:
        return [*props, one]
    return props


def _template_kind_for(kind: str) -> str:
    if kind in {"select", "swipe"}:
        return "click"
    return kind
