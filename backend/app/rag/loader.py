"""FAQ and mock inspection fee document loader using LangChain Document objects."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

try:
    from langchain_core.documents import Document

    LANGCHAIN_DOCUMENT_AVAILABLE = True
except ImportError:  # pragma: no cover - fallback only when langchain-core is not yet installed
    LANGCHAIN_DOCUMENT_AVAILABLE = False

    @dataclass
    class Document:  # type: ignore[no-redef]
        page_content: str
        metadata: dict[str, Any] = field(default_factory=dict)


_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)
_SECTION_HEADING_RE = re.compile(r"^##\s+(.+)$", re.MULTILINE)


def _parse_frontmatter(raw_text: str) -> tuple[dict[str, str], str]:
    """Parse minimal YAML-style key:value frontmatter without requiring PyYAML."""
    normalized = raw_text.replace("\r\n", "\n").lstrip("\ufeff")
    match = _FRONTMATTER_RE.match(normalized)
    if not match:
        return {}, normalized.strip()

    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        meta[key.strip()] = value.strip().strip('"').strip("'")
    return meta, match.group(2).strip()


def _infer_section_category(heading: str, default_category: str) -> str:
    low = heading.lower()
    if any(k in low for k in ("reschedul", "रीशेड्यूल", "समय बदल")):
        return "rescheduling"
    if any(k in low for k in ("cancel", "रद्द", "कैंसल")):
        return "cancellation"
    if any(k in low for k in ("inspection", "fee", "cost", "kharcha", "paisa", "जांच", "शुल्क")):
        return "pricing_inspection"
    if any(k in low for k in ("hour", "timing", "समय", "slot")):
        return "service_hours"
    if any(k in low for k in ("appliance", "उपकरण")):
        return "appliances"
    if any(k in low for k in ("arrival", "prep", "आगमन", "तैयारी")):
        return "arrival_prep"
    if any(k in low for k in ("zone", "coverage", "क्षेत्र")):
        return "service_coverage"
    if any(k in low for k in ("safety", "badboo", "smoke", "spark", "सुरक्षा")):
        return "safety"
    if any(k in low for k in ("waiting", "do-not-call", "वेटिंग", "कॉल न")):
        return "waiting_list"
    if any(k in low for k in ("warranty", "re-visit", "वारंटी")):
        return "warranty"
    return default_category


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:36] or "section"


def _load_markdown_file(path: Path) -> list[Document]:
    raw_text = path.read_text(encoding="utf-8")
    meta, body = _parse_frontmatter(raw_text)

    base_doc_id = meta.get("doc_id") or path.stem
    base_title = meta.get("title") or path.stem.replace("_", " ").title()
    base_category = meta.get("category") or "general"
    language = meta.get("language") or "en"

    matches = list(_SECTION_HEADING_RE.finditer(body))
    # Split comprehensive multi-topic guides (>= 4 H2 sections) for sharper retrieval precision.
    if len(matches) >= 4:
        docs: list[Document] = []
        for idx, match in enumerate(matches):
            heading = match.group(1).strip()
            start = match.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
            section_body = body[start:end].strip()
            if not section_body:
                continue
            section_category = _infer_section_category(heading, base_category)
            section_content = f"## {heading}\n\n{section_body}"
            section_doc_id = f"{base_doc_id}-{idx + 1:02d}-{_slugify(heading)}"
            docs.append(
                Document(
                    page_content=section_content,
                    metadata={
                        "doc_id": section_doc_id,
                        "title": f"{base_title} — {heading}",
                        "category": section_category,
                        "language": language,
                        "source_file": path.name,
                    },
                )
            )
        if docs:
            return docs

    return [
        Document(
            page_content=body,
            metadata={
                "doc_id": base_doc_id,
                "title": base_title,
                "category": base_category,
                "language": language,
                "source_file": path.name,
            },
        )
    ]


def _format_json_record(record: dict[str, Any]) -> str:
    if isinstance(record.get("content"), str) and record["content"].strip():
        return record["content"].strip()

    lines: list[str] = []
    title = record.get("title")
    if title:
        lines.append(f"# {title}")
    if record.get("disclaimer"):
        lines.append(str(record["disclaimer"]))
    if record.get("inspection_fee_inr") is not None:
        waived_text = "waived" if record.get("inspection_fee_waived") else "NOT waived"
        lines.append(
            f"Inspection & Diagnosis Fee: INR {record['inspection_fee_inr']} (Rs {record['inspection_fee_inr']}, {waived_text})."
        )
    if record.get("final_repair_cost_policy"):
        lines.append(f"Final repair cost policy: {record['final_repair_cost_policy']}.")
    if record.get("human_quote_required"):
        lines.append("Final repair cost requires physical technician diagnosis and human specialist quote.")

    entries = record.get("entries")
    if isinstance(entries, list):
        lines.append("")
        lines.append("## Fee & Policy Entries")
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            item = entry.get("item", "Policy item")
            fee = entry.get("fee_inr")
            if fee is None:
                fee_str = "UNKNOWN prior to physical diagnosis (human quote required)"
            else:
                fee_str = f"INR {fee}"
            notes = entry.get("notes", "")
            appliances = entry.get("appliances")
            app_str = f" Appliances: {', '.join(appliances)}." if isinstance(appliances, list) and appliances else ""
            lines.append(f"- {item}: {fee_str}.{app_str} {notes}".strip())

    return "\n".join(lines).strip()


def _load_json_file(path: Path) -> list[Document]:
    data = json.loads(path.read_text(encoding="utf-8"))
    records = data if isinstance(data, list) else [data]
    docs: list[Document] = []
    for idx, record in enumerate(records):
        if not isinstance(record, dict):
            continue
        doc_id = str(record.get("doc_id") or (path.stem if len(records) == 1 else f"{path.stem}-{idx + 1}"))
        title = str(record.get("title") or path.stem.replace("_", " ").title())
        category = str(record.get("category") or "general")
        language = str(record.get("language") or "en")
        content = _format_json_record(record)
        if not content:
            continue
        docs.append(
            Document(
                page_content=content,
                metadata={
                    "doc_id": doc_id,
                    "title": title,
                    "category": category,
                    "language": language,
                    "source_file": path.name,
                },
            )
        )
    return docs


def load_faq_documents(faq_dir: str | Path | None = None) -> list[Document]:
    """Load all Markdown and JSON FAQ documents from settings.faq_dir as LangChain Documents."""
    target_dir = Path(faq_dir) if faq_dir is not None else Path(get_settings().faq_dir)
    if not target_dir.exists() or not target_dir.is_dir():
        raise FileNotFoundError(f"FAQ directory not found: {target_dir}")

    documents: list[Document] = []
    for path in sorted(target_dir.iterdir()):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix == ".md":
            documents.extend(_load_markdown_file(path))
        elif suffix == ".json":
            documents.extend(_load_json_file(path))

    logger.info(
        "Loaded %d FAQ document(s) from %s (langchain_document=%s)",
        len(documents),
        target_dir,
        LANGCHAIN_DOCUMENT_AVAILABLE,
    )
    return documents
