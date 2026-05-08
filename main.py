from __future__ import annotations

import argparse
from pathlib import Path

from dotenv import load_dotenv

from tracking_graph import build_graph


def main() -> None:
    load_dotenv()

    parser = argparse.ArgumentParser(description="Generate tracking file based on historical format.")
    parser.add_argument("--requirement-doc", required=True, help="Path to requirement text/markdown file.")
    parser.add_argument("--requirement-images", nargs="*", default=[], help="Paths to requirement images.")
    parser.add_argument("--history-file", required=True, help="Path to historical tracking csv/xlsx file.")
    parser.add_argument("--output-dir", default="outputs", help="Output directory.")
    parser.add_argument("--templates-dir", default="templates", help="Directory to store extracted rules/templates.")
    parser.add_argument("--auto-confirm-rules", action="store_true", help="Skip interactive rule confirmation.")
    parser.add_argument(
        "--template-name",
        default="auto",
        help="Template name from template_library.json (example: auto, kind:click, event:Program_Start).",
    )
    args = parser.parse_args()
    req_path = Path(args.requirement_doc)
    source_folder = req_path.parent.name if req_path.parent.name else "default"
    rules_dir = Path(args.templates_dir) / source_folder

    graph = build_graph()
    result = graph.invoke(
        {
            "requirement_doc_path": str(req_path),
            "requirement_image_paths": [str(Path(p)) for p in args.requirement_images],
            "historical_tracking_path": str(Path(args.history_file)),
            "output_dir": str(Path(args.output_dir)),
            "selected_template": args.template_name,
            "rules_dir": str(rules_dir),
            "auto_confirm_rules": bool(args.auto_confirm_rules),
        }
    )

    print(f"Generated file: {result.get('export_path')}")
    if result.get("rules_file"):
        print(f"Rules file: {result.get('rules_file')}")
    if result.get("event_doc_path"):
        print(f"Event doc: {result.get('event_doc_path')}")
    errors = result.get("validation_errors", [])
    if errors:
        print("Validation errors:")
        for err in errors:
            print(f"- {err}")
    else:
        print("Validation passed.")


if __name__ == "__main__":
    main()
