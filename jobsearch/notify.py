"""Saved details of each new matching job (the notification payload). The results page and reports are
written from the saved jobs; nothing is sent anywhere."""
from __future__ import annotations

import json


def _j(row, k, default=None):
    v = row[k]
    if v is None:
        return default
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return v


def build_payload(row) -> dict:
    rules = {r["rule"]: r for r in _j(row, "rules", [])}
    ver = _j(row, "verification", {}) or {}
    fit = _j(row, "fit", {}) or {}
    loc = rules.get("location", {})
    cert = rules.get("certifications", {})
    sal = rules.get("salary", {})
    post_hire = [{"names": p.get("names"), "deadline": p.get("deadline") or "deadline not stated"} for p in cert.get("data", {}).get("post_hire", [])]
    return {
        "job_id": row["id"],
        "employer": row["employer"], "title": row["title"], "track": row["track"], "family": row["family"],
        "salary": sal.get("reason"), "salary_evidence": [e["excerpt"] for e in sal.get("evidence", [])][:2],
        "remote_eligibility": loc.get("reason"), "location_label": row["location_text"],
        "travel": (loc.get("data") or {}).get("travel") or [],
        "timezone": (loc.get("data") or {}).get("timezone") or [],
        "posting_date": row["published_date"],
        "apply_url": ver.get("apply_url") or row["apply_url"],
        "apply_route": ver.get("apply_route"),
        "link_not_checked": (ver.get("detail") or "").startswith("Listed in the Himalayas job feed"),
        "fit_summary": fit.get("summary"),
        "fit_strong": [f"{s['skill']} — {s['profile_evidence']}" for s in fit.get("strong", [])[:5]],
        "cert_filter": cert.get("reason"),
        "custom_rules": [f"{k[6:]}: {v.get('reason')}" for k, v in rules.items() if k.startswith("rule: ")],
        "post_hire_certifications": post_hire,
        "gaps": [g["skill"] + (" (required)" if g.get("required") else "") for g in fit.get("gaps", [])][:6],
        "mandatory_unsupported": fit.get("mandatory_unsupported", [])[:6],
        "verified_at": row["last_verified"],
        "repost_note": row["repost_note"],
        "first_seen": row["first_seen"],
    }
