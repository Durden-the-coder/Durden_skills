#!/usr/bin/env python
"""Lightweight pure-stdlib DOI/citation verifier for NSFC novelty checks.

Supports JSONL source_cards verification and single-DOI checks against:
- Crossref REST API
- Europe PMC REST API (with retraction / erratum / correction flagging)
- OpenAlex REST API

Zero third-party dependencies. Use --offline in formal confidential peer-review mode.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


USER_AGENT = "NSFCReviewWorkflow/1.0.0 (citation-verifier; stdlib)"

RETRACTION_KEYWORDS = (
    "retracted publication",
    "retraction of publication",
    "retraction notice",
    "expression of concern",
)
ERRATUM_KEYWORDS = (
    "published erratum",
    "correction",
    "corrigendum",
    "erratum",
)
VALID_VERDICTS = {
    "supported",
    "partially_supported",
    "conflicted",
    "saturated",
    "unverifiable",
}
DOI_RE = re.compile(r"(10\.\d{4,9}/[^\s\"'<>]+)", re.I)


def safe_print(text: str, stream: Any = None) -> None:
    target = stream if stream is not None else sys.stdout
    try:
        print(text, file=target)
    except UnicodeEncodeError:
        enc = getattr(target, "encoding", None) or "ascii"
        print(text.encode(enc, errors="replace").decode(enc, errors="replace"), file=target)


def normalize_doi(raw: str | None) -> str:
    if not raw:
        return ""
    text = raw.strip()
    text = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", text, flags=re.I)
    text = re.sub(r"^doi:\s*", "", text, flags=re.I)
    match = DOI_RE.search(text)
    if not match:
        return ""
    return match.group(1).rstrip(".,;)").lower()


def strip_html(raw: str | None) -> str:
    if not raw:
        return ""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw)).split())


def http_get_json(url: str, timeout: int = 15) -> tuple[int | None, dict[str, Any], str]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
            return status, payload, ""
    except urllib.error.HTTPError as exc:
        return exc.code, {}, f"HTTPError {exc.code}"
    except Exception as exc:
        return None, {}, f"{type(exc).__name__}: {exc}"


def check_crossref(doi: str, timeout: int = 15) -> dict[str, Any]:
    url = f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='')}"
    status, payload, error = http_get_json(url, timeout=timeout)
    msg = payload.get("message", {}) if isinstance(payload, dict) else {}
    titles = msg.get("title") or []
    title = strip_html(titles[0]) if titles else ""
    year = None
    for date_key in ("published-online", "published-print", "issued", "created"):
        parts = (msg.get(date_key) or {}).get("date-parts") or []
        if parts and parts[0]:
            year = parts[0][0]
            break
    return {
        "status": status,
        "error": error,
        "matched": status == 200 and bool(title),
        "title": title,
        "year": year,
        "venue": strip_html((msg.get("container-title") or [""])[0]),
        "type": msg.get("type") or "",
    }


def check_europe_pmc(doi: str, timeout: int = 15) -> dict[str, Any]:
    params = urllib.parse.urlencode(
        {"query": f'DOI:"{doi}"', "format": "json", "resultType": "core", "pageSize": 5}
    )
    url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?{params}"
    status, payload, error = http_get_json(url, timeout=timeout)
    results = ((payload.get("resultList") or {}).get("result") or []) if isinstance(payload, dict) else []
    item = results[0] if results else {}
    pub_types = [str(x) for x in ((item.get("pubTypeList") or {}).get("pubType") or [])]
    corrections = (item.get("commentCorrectionList") or {}).get("commentCorrection") or []

    retracted = False
    erratum = False
    flags: list[str] = []
    for pt in pub_types:
        pt_l = pt.lower()
        if any(k in pt_l for k in RETRACTION_KEYWORDS):
            retracted = True
            flags.append(f"pubType:{pt}")
        elif any(k in pt_l for k in ERRATUM_KEYWORDS):
            erratum = True
            flags.append(f"pubType:{pt}")
    for corr in corrections:
        c_type = str(corr.get("type") or "")
        c_l = c_type.lower()
        if "retract" in c_l or "expression of concern" in c_l:
            retracted = True
            flags.append(f"correction:{c_type}")
        elif "erratum" in c_l or "corrigendum" in c_l or "correction" in c_l:
            erratum = True
            flags.append(f"correction:{c_type}")

    return {
        "status": status,
        "error": error,
        "matched": bool(item),
        "pmid": item.get("pmid") or "",
        "pmcid": item.get("pmcid") or "",
        "title": strip_html(item.get("title")),
        "year": item.get("pubYear") or None,
        "publication_types": pub_types,
        "retracted": retracted,
        "erratum": erratum,
        "integrity_flags": sorted(set(flags)),
    }


def check_openalex(doi: str, timeout: int = 15) -> dict[str, Any]:
    encoded = urllib.parse.quote(doi, safe="/")
    url = f"https://api.openalex.org/works/https://doi.org/{encoded}"
    status, payload, error = http_get_json(url, timeout=timeout)
    matched = status == 200 and isinstance(payload, dict) and bool(payload.get("id"))
    return {
        "status": status,
        "error": error,
        "matched": matched,
        "openalex_id": payload.get("id") or "" if matched else "",
        "title": strip_html(payload.get("title")) if matched else "",
        "year": payload.get("publication_year") if matched else None,
        "is_retracted": bool(payload.get("is_retracted")) if matched else False,
        "cited_by_count": payload.get("cited_by_count") if matched else None,
    }


def verify_card(card: dict[str, Any], offline: bool = False, timeout: int = 15) -> dict[str, Any]:
    out = dict(card)
    doi = normalize_doi(card.get("doi") or card.get("url"))
    out["normalized_doi"] = doi
    issues: list[str] = []

    if not str(card.get("claim_id", "")).strip():
        issues.append("missing_claim_id")
    if not str(card.get("title", "")).strip():
        issues.append("missing_title")
    verdict = str(card.get("verdict", "")).strip()
    if verdict and verdict not in VALID_VERDICTS:
        issues.append(f"invalid_verdict:{verdict}")

    if offline:
        out["verification_status"] = "offline_schema_only" if not issues else "schema_invalid"
        out["retracted_or_erratum"] = False
        out["integrity_flags"] = []
        out["verification_issues"] = issues
        return out

    if not doi:
        out["verification_status"] = "unverified_no_doi"
        out["retracted_or_erratum"] = False
        out["integrity_flags"] = []
        out["verification_issues"] = issues + ["missing_or_invalid_doi"]
        return out

    cr = check_crossref(doi, timeout=timeout)
    epmc = check_europe_pmc(doi, timeout=timeout)
    oa = check_openalex(doi, timeout=timeout)

    matched_sources: list[str] = []
    if cr.get("matched"):
        matched_sources.append("crossref")
    if epmc.get("matched"):
        matched_sources.append("europe_pmc")
    if oa.get("matched"):
        matched_sources.append("openalex")

    flags = list(epmc.get("integrity_flags", []))
    is_retracted = bool(epmc.get("retracted")) or bool(oa.get("is_retracted"))
    if oa.get("is_retracted") and "openalex:is_retracted" not in flags:
        flags.append("openalex:is_retracted")
    is_erratum = bool(epmc.get("erratum"))

    if is_retracted:
        v_status = "retracted_flagged"
    elif is_erratum:
        v_status = "erratum_flagged"
    elif matched_sources:
        v_status = "verified"
    else:
        v_status = "unverified"

    out["verification_status"] = v_status
    out["matched_sources"] = matched_sources
    out["retracted_or_erratum"] = is_retracted or is_erratum
    out["integrity_flags"] = flags
    out["verification_issues"] = issues
    out["external_metadata"] = {
        "crossref": cr,
        "europe_pmc": epmc,
        "openalex": oa,
    }
    return out


def verify_jsonl(input_path: Path, output_path: Path, offline: bool = False, timeout: int = 15) -> dict[str, int]:
    summary = {
        "total": 0,
        "verified": 0,
        "retracted_or_erratum": 0,
        "unverified": 0,
        "offline_schema_only": 0,
        "schema_invalid": 0,
    }
    enriched: list[str] = []
    for line_no, raw in enumerate(input_path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        stripped = raw.strip()
        if not stripped:
            continue
        summary["total"] += 1
        try:
            card = json.loads(stripped)
            if not isinstance(card, dict):
                raise ValueError("JSONL row must be an object")
        except Exception as exc:
            summary["schema_invalid"] += 1
            enriched.append(
                json.dumps(
                    {
                        "line": line_no,
                        "verification_status": "schema_invalid",
                        "verification_issues": [f"json_parse_error:{exc}"],
                        "retracted_or_erratum": False,
                    },
                    ensure_ascii=False,
                )
            )
            continue

        result = verify_card(card, offline=offline, timeout=timeout)
        status = result["verification_status"]
        if status == "verified":
            summary["verified"] += 1
        elif status in {"retracted_flagged", "erratum_flagged"}:
            summary["retracted_or_erratum"] += 1
        elif status == "offline_schema_only":
            summary["offline_schema_only"] += 1
        elif status == "schema_invalid":
            summary["schema_invalid"] += 1
        else:
            summary["unverified"] += 1
        enriched.append(json.dumps(result, ensure_ascii=False))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(enriched) + ("\n" if enriched else ""), encoding="utf-8", newline="\n")
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify source_cards.jsonl citations (pure stdlib).")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--input", default=None, help="Input source_cards.jsonl path.")
    group.add_argument("--doi", default=None, help="Single DOI to inspect.")
    parser.add_argument("--out", default=None, help="Output verified_source_cards.jsonl path.")
    parser.add_argument("--offline", action="store_true", help="Schema validation only (no network requests).")
    parser.add_argument("--timeout", type=int, default=15, help="HTTP timeout per request in seconds.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.doi:
        res = verify_card({"claim_id": "cli", "title": args.doi, "doi": args.doi}, offline=args.offline, timeout=args.timeout)
        safe_print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["verification_status"] in {"verified", "offline_schema_only"} else 1

    in_path = Path(args.input).expanduser().resolve()
    if not in_path.exists():
        safe_print(f"Input file not found: {in_path}", stream=sys.stderr)
        return 2
    out_path = Path(args.out).expanduser().resolve() if args.out else in_path.with_name("verified_source_cards.jsonl")
    summary = verify_jsonl(in_path, out_path, offline=args.offline, timeout=args.timeout)
    safe_print(json.dumps({"out": str(out_path), **summary}, ensure_ascii=False, indent=2))
    return 0 if summary["schema_invalid"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
