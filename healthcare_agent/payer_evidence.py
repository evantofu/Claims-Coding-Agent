"""
healthcare_agent/payer_evidence.py

Makes payer evidence from the rules server explicit so the agent cannot
invent policy references.

GetPayerRequirements (Claims-Rules-MCP) returns plain text. When it has a
payer_evidence entry for the payer it prints a block like:

    --- PAYER EVIDENCE (rules/cms_rules.json → cpt_codes.G2211.payer_evidence.medicare) ---
    Coverage: covered
    Note: "..."
    References:
      - CMS CY2024 PFS Final Rule

When it does not, it prints:

    No payer_evidence entry for "Aetna" on CPT 99396. ... Payer coverage was not checked.

The after-tool callback below parses that text and attaches a
``payer_evidence_check`` object to the tool response with an explicit
``status`` (RETURNED / NOT_RETURNED) and the verbatim references. The agent
instruction tells the model to quote only those references.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)

PAYER_REQUIREMENTS_TOOL = "GetPayerRequirements"

RETURNED = "RETURNED"
NOT_RETURNED = "NOT_RETURNED"

NOT_RETURNED_TEXT = "No payer evidence returned by rules server; payer coverage not verified."

_EVIDENCE_HEADER = re.compile(
    r"^--- PAYER EVIDENCE \(rules/cms_rules\.json → cpt_codes\.(?P<cpt>[^.\s]+)"
    r"\.payer_evidence\.(?P<key>[^)]+)\) ---\s*$",
    re.MULTILINE,
)
_NO_EVIDENCE = re.compile(r"No payer_evidence entry for", re.IGNORECASE)
_PDF_SECTION = "--- PAYER POLICY PDF EXCERPTS (vectordb) ---"
_CITATION_LINE = re.compile(r"^\s*Citation:\s*(?P<cit>.+?)\s*$", re.MULTILINE)


def _response_text(tool_response: Any) -> str:
    """Join the text parts of an MCP CallToolResult (as dumped by ADK)."""
    if isinstance(tool_response, str):
        return tool_response
    if not isinstance(tool_response, dict):
        return ""
    parts = []
    for item in tool_response.get("content") or []:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            parts.append(item["text"])
    if not parts and isinstance(tool_response.get("result"), str):
        parts.append(tool_response["result"])
    return "\n".join(parts)


def _section(text: str, start: int) -> list[str]:
    """Lines after *start* up to the next blank line or '---' header."""
    lines = []
    for line in text[start:].splitlines()[1:]:
        if not line.strip() or line.startswith("---"):
            break
        lines.append(line)
    return lines


def parse_payer_evidence(tool_response: Any, cpt_code: Optional[str] = None) -> dict:
    """
    Classify a GetPayerRequirements response.

    Returns a dict with:
      status          RETURNED | NOT_RETURNED
      reason          why evidence is missing (NOT_RETURNED only)
      payer_key       payer_evidence key the server matched (RETURNED only)
      coverage, note  verbatim from the server (RETURNED only)
      references      verbatim reference strings; [] when NOT_RETURNED
      pdf_citations   citations of vector-DB policy excerpts, if any
      quote_rule      instruction text the model sees alongside the result
    """
    text = _response_text(tool_response)
    is_error = isinstance(tool_response, dict) and bool(tool_response.get("isError"))

    pdf_citations: list[str] = []
    pdf_idx = text.find(_PDF_SECTION)
    if pdf_idx != -1:
        pdf_citations = [m.group("cit") for m in _CITATION_LINE.finditer(text, pdf_idx)]

    result: dict[str, Any] = {
        "cpt_code": cpt_code,
        "status": NOT_RETURNED,
        "references": [],
        "pdf_citations": pdf_citations,
    }

    header = _EVIDENCE_HEADER.search(text)
    if is_error:
        result["reason"] = "rules server returned an error"
    elif header:
        body = _section(text, header.start())
        refs: list[str] = []
        coverage = note = None
        in_refs = False
        for line in body:
            stripped = line.strip()
            if stripped.startswith("Coverage:"):
                coverage = stripped.split(":", 1)[1].strip()
            elif stripped.startswith("Note:"):
                note = stripped.split(":", 1)[1].strip().strip('"')
            elif stripped == "References:":
                in_refs = True
            elif in_refs and stripped.startswith("- "):
                refs.append(stripped[2:].strip())
        result.update(
            status=RETURNED,
            payer_key=header.group("key"),
            coverage=coverage,
            note=note,
            references=[r for r in refs if r],
        )
    elif _NO_EVIDENCE.search(text):
        result["reason"] = "rules server has no payer_evidence entry for this payer and code"
    else:
        result["reason"] = "response did not contain a payer evidence section"

    if result["status"] == RETURNED and result["references"]:
        result["quote_rule"] = (
            "Quote ONLY the strings in `references` (and `pdf_citations`) verbatim "
            "as policy references for this code. Do not add any other reference."
        )
    elif result["status"] == RETURNED:
        result["quote_rule"] = (
            "Payer evidence was returned without references. Report the coverage "
            "status only and write 'Ref: none returned'. Do not invent a reference."
        )
    else:
        result["quote_rule"] = (
            f"Write exactly: '{NOT_RETURNED_TEXT}' for this code. Do not cite any "
            "payer policy, manual section, PDF page or rule for it."
        )
    return result


def annotate_payer_evidence(tool, args: dict, tool_context, tool_response) -> Optional[dict]:
    """
    ADK after_tool_callback. For GetPayerRequirements, attach
    ``payer_evidence_check`` to the response; leave every other tool alone.
    """
    if getattr(tool, "name", None) != PAYER_REQUIREMENTS_TOOL:
        return None

    cpt = (args or {}).get("cptCode")
    check = parse_payer_evidence(tool_response, cpt_code=cpt)

    try:
        state = tool_context.state
        by_cpt = dict(state.get("payer_evidence_by_cpt") or {})
        by_cpt[str(cpt)] = check
        state["payer_evidence_by_cpt"] = by_cpt
    except Exception:  # state is best-effort bookkeeping only
        pass

    logger.info(
        "payer_evidence_check cpt=%s status=%s references=%d pdf_citations=%d",
        cpt, check["status"], len(check["references"]), len(check["pdf_citations"]),
    )

    if isinstance(tool_response, dict):
        return {**tool_response, "payer_evidence_check": check}
    return {"result": tool_response, "payer_evidence_check": check}
