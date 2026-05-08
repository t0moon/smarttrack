from __future__ import annotations

from typing import Any, TypedDict

from .models import TemplateSpec


class TrackingGenState(TypedDict, total=False):
    requirement_doc_path: str
    requirement_image_paths: list[str]
    historical_tracking_path: str
    output_dir: str
    selected_template: str
    rules_dir: str
    rules_file: str
    auto_confirm_rules: bool
    rules_confirmed: bool

    requirement_text: str
    requirement_image_hints: list[str]
    requirement_image_insights: list[str]
    historical_rows: list[dict[str, Any]]
    template_spec: TemplateSpec
    template_library: dict[str, Any]
    generated_rows: list[dict[str, Any]]
    validation_errors: list[str]
    export_path: str
    event_doc_path: str
