"""Weekly maintenance probe for Gemini model availability, Python EOL, and next-minor wheel readiness."""

from __future__ import annotations

import argparse
import json
import os
from datetime import date, datetime
from typing import Any, Dict, List, Optional

import requests

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODELS_JSON_PATH = os.path.join(REPO_ROOT, "backend", "data", "models.json")
ALERT_LABEL = "maintenance-alert"


def check_gemini_models(api_key: str) -> List[str]:
    """Lists available Gemini models and flags any configured IDs that are missing."""
    with open(MODELS_JSON_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    configured = manifest.get("models", {})
    if not api_key:
        return ["GEMINI_API_KEY secret is not configured; skipped live Gemini model availability check."]

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    available: set[str] = set()
    for m in client.models.list():
        raw_name = str(getattr(m, "name", "") or "")
        short_name = raw_name.split("/")[-1].strip()
        if short_name:
            available.add(short_name)

    findings: List[str] = []
    for role, model_id in configured.items():
        if model_id not in available:
            findings.append(f"Model `{model_id}` (role `{role}`) was NOT returned by `client.models.list()`.")

    # Also run a minimal 1-token live probe on active text models so "listed but retired/404" changes are caught
    for role in ("text_primary", "text_fallback"):
        model_id = str(configured.get(role) or "").strip()
        if not model_id or model_id not in available:
            continue
        try:
            client.models.generate_content(
                model=model_id,
                contents="OK",
                config=types.GenerateContentConfig(max_output_tokens=4),
            )
        except Exception as exc:
            err_lower = str(exc).lower()
            status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
            is_retired = status_code == 404 or any(
                tok in err_lower
                for tok in ("404", "not_found", "model_not_found", "no longer available", "deprecated")
            )
            if is_retired:
                findings.append(f"Live probe failed for `{model_id}` (role `{role}`): {str(exc)[:160]}")
            else:
                print(f"[MaintenanceProbe] Ignoring transient non-retirement error for {model_id}: {str(exc)[:160]}")

    return findings


def check_python_eol(pinned_cycle: str = "3.11", warn_days: int = 180) -> List[str]:
    """Checks endoflife.date for the pinned Python minor EOL date."""
    findings: List[str] = []
    try:
        resp = requests.get("https://endoflife.date/api/python.json", timeout=10)
        resp.raise_for_status()
        cycles = resp.json()
        entry = next((c for c in cycles if str(c.get("cycle")) == pinned_cycle), None)
        if not entry:
            findings.append(f"Python cycle `{pinned_cycle}` not found in endoflife.date response.")
            return findings
        eol_raw = entry.get("eol")
        if isinstance(eol_raw, str):
            eol_date = datetime.strptime(eol_raw, "%Y-%m-%d").date()
            days_left = (eol_date - date.today()).days
            if days_left <= warn_days:
                findings.append(
                    f"Pinned Python `{pinned_cycle}` reaches EOL on `{eol_raw}` ({days_left} days remaining)."
                )
    except Exception as exc:
        findings.append(f"Failed to query endoflife.date for Python `{pinned_cycle}`: {exc}")
    return findings


def _ensure_label(session: requests.Session, api_base: str) -> None:
    resp = session.get(f"{api_base}/labels/{ALERT_LABEL}", timeout=10)
    if resp.status_code == 404:
        session.post(
            f"{api_base}/labels",
            json={"name": ALERT_LABEL, "color": "d93f0b", "description": "Automated dependency/model/runtime alert"},
            timeout=10,
        )


def upsert_alert_issue(repo: str, token: str, title: str, body: str) -> Optional[str]:
    """Creates or updates a single deduplicated GitHub issue with label `maintenance-alert`."""
    if not repo or not token:
        return None
    session = requests.Session()
    session.headers.update(
        {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "TTRPG-GM-Assistant-Monitor",
        }
    )
    api_base = f"https://api.github.com/repos/{repo}"
    _ensure_label(session, api_base)

    existing_resp = session.get(
        f"{api_base}/issues",
        params={"state": "open", "labels": ALERT_LABEL, "per_page": 10},
        timeout=10,
    )
    existing_resp.raise_for_status()
    issues = existing_resp.json()
    if isinstance(issues, list) and issues:
        issue_num = issues[0]["number"]
        session.patch(f"{api_base}/issues/{issue_num}", json={"title": title, "body": body}, timeout=10).raise_for_status()
        return issues[0].get("html_url")

    created = session.post(
        f"{api_base}/issues",
        json={"title": title, "body": body, "labels": [ALERT_LABEL]},
        timeout=10,
    )
    created.raise_for_status()
    return created.json().get("html_url")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Gemini model and Python EOL alerts.")
    parser.add_argument("--pinned-python", default=os.getenv("PINNED_PYTHON_CYCLE", "3.11"))
    parser.add_argument("--next-python-status", default=os.getenv("NEXT_PYTHON_STATUS", "unknown"))
    args = parser.parse_args()

    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    model_findings = check_gemini_models(api_key)
    eol_findings = check_python_eol(args.pinned_python)

    real_alerts: List[str] = []
    # Only treat missing GEMINI_API_KEY as informational in logs unless live models failed
    if api_key and model_findings:
        real_alerts.extend(model_findings)
    real_alerts.extend(eol_findings)

    print("Model check findings:", model_findings or ["All configured models available"])
    print("Python EOL findings:", eol_findings or [f"Python {args.pinned_python} >180 days from EOL"])
    print("Next Python wheel dry-run status:", args.next_python_status)

    if real_alerts:
        bullet_lines = "\n".join(f"- {item}" for item in real_alerts)
        body = (
            f"### Automated Maintenance Alert ({date.today().isoformat()})\n\n"
            f"{bullet_lines}\n\n"
            f"- **Next Python (`3.12`) dry-run wheel check:** `{args.next_python_status}`\n"
            f"- **Model registry file:** `backend/data/models.json`\n"
        )
        repo = (os.getenv("GITHUB_REPOSITORY") or "").strip()
        token = (os.getenv("GITHUB_TOKEN") or "").strip()
        issue_url = upsert_alert_issue(
            repo,
            token,
            "[Maintenance Alert] Gemini model or Python runtime action needed",
            body,
        )
        print("Upserted maintenance issue:", issue_url or "(no GITHUB_TOKEN configured)")
    else:
        print("No actionable maintenance alerts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
