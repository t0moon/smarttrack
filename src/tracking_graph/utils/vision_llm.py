from __future__ import annotations

import base64
import json
import mimetypes
import os
from pathlib import Path


def describe_requirement_images(image_paths: list[str], requirement_text: str) -> list[str]:
    if not image_paths:
        return []

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return [f"[skip] missing OPENAI_API_KEY for image understanding: {Path(p).name}" for p in image_paths]

    model = os.getenv("OPENAI_VISION_MODEL", "gpt-5.5")
    base_url = os.getenv("OPENAI_BASE_URL", "").strip()

    try:
        from openai import OpenAI
    except Exception:
        return ["[skip] openai package is not installed"]

    if base_url:
        client = OpenAI(api_key=api_key, base_url=base_url)
    else:
        client = OpenAI(api_key=api_key)
    insights: list[str] = []
    prompt = _build_prompt(requirement_text)

    for image_path in image_paths:
        p = Path(image_path)
        if not p.exists():
            insights.append(f"[skip] image not found: {p}")
            continue
        try:
            data_url = _to_data_url(p)
            resp = client.responses.create(
                model=model,
                input=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": prompt},
                            {"type": "input_image", "image_url": data_url},
                        ],
                    }
                ],
            )
            text = (resp.output_text or "").strip()
            if text:
                insights.append(f"[{p.name}] {text}")
            else:
                insights.append(f"[{p.name}] no useful insight returned")
        except Exception as exc:
            insights.append(f"[skip] failed to parse {p.name}: {exc}")
    return insights


def extract_event_candidates_from_text(requirement_text: str, max_events: int = 50) -> list[str]:
    text = requirement_text.strip()
    if not text:
        return []

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return []

    model = os.getenv("OPENAI_VISION_MODEL", "gpt-5.5")
    base_url = os.getenv("OPENAI_BASE_URL", "").strip()
    try:
        from openai import OpenAI
    except Exception:
        return []

    if base_url:
        client = OpenAI(api_key=api_key, base_url=base_url)
    else:
        client = OpenAI(api_key=api_key)

    prompt = (
        "Extract analytics event candidates from the requirement text.\n"
        "Return only JSON, no markdown.\n"
        "Format: {\"events\": [\"event_name_1\", \"event_name_2\"]}\n"
        "Rules:\n"
        "- event names must be english snake_case\n"
        "- keep unique and meaningful names\n"
        f"- max {max_events} events\n"
    )
    try:
        resp = client.responses.create(
            model=model,
            input=[
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": prompt + "\n\nRequirement:\n" + text[:12000]},
                    ],
                }
            ],
        )
        raw = (resp.output_text or "").strip()
        data = json.loads(raw)
        events = data.get("events", []) if isinstance(data, dict) else []
        if not isinstance(events, list):
            return []
        normalized: list[str] = []
        seen = set()
        for item in events:
            s = str(item).strip().lower()
            if not s:
                continue
            s = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in s)
            while "__" in s:
                s = s.replace("__", "_")
            s = s.strip("_")
            if not s:
                continue
            if s[0].isdigit():
                s = "event_" + s
            if s not in seen:
                seen.add(s)
                normalized.append(s)
        return normalized[:max_events]
    except Exception:
        return []


def _build_prompt(requirement_text: str) -> str:
    return (
        "You are analyzing requirement screenshots for tracking instrumentation.\n"
        "Extract only information useful for event tracking design.\n"
        "Return concise bullet points in this format:\n"
        "- page/module: ...\n"
        "- event candidates: ...\n"
        "- key params: ...\n"
        "- constraints: ...\n"
        "If not visible, say 'unknown'.\n\n"
        f"Requirement text context:\n{requirement_text[:4000]}"
    )


def _to_data_url(path: Path) -> str:
    raw = path.read_bytes()
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}"
