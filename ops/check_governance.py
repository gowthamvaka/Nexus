"""Read GitHub governance evidence. Exit nonzero for missing or unknown controls."""

import argparse
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

CHECKS = {"nexus-quality", "nexus-dependency-review"}


def branch_findings(rules):
    by_type = {rule["type"]: rule.get("parameters", {}) for rule in rules}
    missing = [
        kind
        for kind in (
            "deletion",
            "non_fast_forward",
            "pull_request",
            "required_status_checks",
        )
        if kind not in by_type
    ]
    if "pull_request" in by_type:
        review = by_type["pull_request"]
        if review.get("required_approving_review_count", 0) < 1 or not review.get(
            "required_review_thread_resolution"
        ):
            missing.append("review approvals and thread resolution")
    checks = by_type.get("required_status_checks", {})
    contexts = {item["context"] for item in checks.get("required_status_checks", [])}
    missing.extend("check " + name for name in sorted(CHECKS - contexts))
    if not checks.get("strict_required_status_checks_policy"):
        missing.append("strict status checks")
    return missing


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", required=True, help="GitHub owner/repository")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", args.repository):
        parser.error("invalid repository")
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Nexus-governance-audit",
    }
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    base = "https://api.github.com/repos/" + args.repository

    def get(path):
        try:
            with urlopen(Request(base + path, headers=headers), timeout=20) as response:
                return json.load(response)
        except (HTTPError, URLError, TimeoutError, ValueError) as error:
            raise RuntimeError(
                f"GitHub evidence unavailable for {path}: {getattr(error, 'code', type(error).__name__)}"
            ) from None

    findings = []
    try:
        repo = get("")
        branch = quote(repo["default_branch"], safe="")
        head = get("/commits/" + branch)["sha"]
        rules = get("/rules/branches/" + branch)
        findings.extend(branch_findings(rules))
        checks = get("/commits/" + head + "/check-runs?per_page=100")["check_runs"]
        for name in sorted(CHECKS):
            matching = [c for c in checks if c["name"] == name]
            latest = max(matching, key=lambda c: c["id"], default={})
            if (
                latest.get("conclusion") != "success"
                or latest.get("status") != "completed"
            ):
                findings.append("successful current-head check " + name)
        rulesets = get("/rulesets?includes_parents=true&per_page=100")
        tag_rules = []
        for item in rulesets:
            if item.get("target") == "tag" and item.get("enforcement") == "active":
                detail = get("/rulesets/" + str(item["id"]))
                refs = (
                    detail.get("conditions", {}).get("ref_name", {}).get("include", [])
                )
                kinds = {r["type"] for r in detail.get("rules", [])}
                if "refs/tags/v*" in refs and {"update", "deletion"} <= kinds:
                    tag_rules.append(item["id"])
        if not tag_rules:
            findings.append("active release tag protection")
        environments = get("/environments")["environments"]
        for name in ("staging", "production"):
            env = next((e for e in environments if e["name"] == name), None)
            if not env:
                findings.append("environment " + name)
            elif name == "production":
                detail = get("/environments/" + name)
                if not any(
                    r.get("type") == "required_reviewers"
                    for r in detail.get("protection_rules", [])
                ):
                    findings.append("production reviewer protection")
        print(
            json.dumps(
                {"repository": args.repository, "head": head, "findings": findings},
                indent=2,
            )
        )
    except RuntimeError as error:
        findings.append(str(error))
        print(json.dumps({"findings": findings}, indent=2))
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
