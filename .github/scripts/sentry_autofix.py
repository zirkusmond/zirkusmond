#!/usr/bin/env python3
"""Sentry -> Mistral Vibe -> pull request. Used by .github/workflows/sentry-autofix.yml.

  pick     choose one Sentry issue and write its sanitised event to .autofix/
  check    validate the agent's verdict and patch, write .autofix/result.json
  publish  turn result.json into a pull request or a private Sentry comment

The repository is public, so logs are too: never print event data, verdict text or API responses.
Standard library only.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

ORG = "zirkusmond"
PROJECTS = ("python-django", "zm-tanstackstart-react")
# State lives in Sentry: a comment starting with this marks an issue as processed.
MARKER = "[autofix]"
MAX_PER_DAY = 10
MAX_FRAMES = 30
MAX_PATCH_LINES = 400
MAX_PATCH_BYTES = 100_000  # must fit in an environment variable (128 KB) once encoded

WORK = Path(".autofix")
EVENT_FILE = WORK / "event.json"
FILES_FILE = WORK / "files.txt"
VERDICT_FILE = WORK / "verdict.json"
RESULT_FILE = WORK / "result.json"

VERDICTS = ("fixable", "external", "needs_human")

ALLOWED_PATHS = re.compile(r"^(backend/|frontend/(src|messages|e2e)/)")
FORBIDDEN_PATHS = re.compile(
    r"^backend/config/settings/"
    r"|(^|/)(pyproject\.toml|uv\.lock|package\.json|pnpm-[^/]*|requirements[^/]*\.txt)$"
    r"|(^|/)\.[^/]+"
    r"|(^|/)([^/]+\.config\.[^/]+|ruff\.toml|conftest\.py)$"
    r"|^frontend/src/routeTree\.gen\.ts$"
)
# Payments, access control and personal data. A public pull request here could advertise a
# vulnerability before the fix is deployed, so these are only ever reported privately in Sentry.
SENSITIVE_PATHS = re.compile(
    r"(^|/)(reservations|newsletter)/"
    r"|(^|/)config/[^/]+\.py$"
    r"|^frontend/src/lib/api\.ts$"
    r"|(^|/)(reserve|qr-scanner)/"
    r"|(^|/)(payments?|reserve|qr-?scanner|guest-?list)[^/]*\.(ts|tsx|py)$"
    r"|guest-list|GuestList"
    r"|(^|/)api\.\$\.tsx$"
    r"|(^|/)[^/]*(auth|login|permission|middleware|cookieConsent)[^/]*\.(ts|tsx|py)$"
)


# --- text ---------------------------------------------------------------------------------------

SCRUB_RULES = [
    (re.compile(r"Failing row contains \(.*", re.S), "Failing row contains ([redacted])"),
    (re.compile(r"\)=\([^)]*\)"), ")=([redacted])"),
    (re.compile(r"[\w.+%-]+@[\w-]+(\.[\w-]+)+"), "[email]"),
    (re.compile(r"(https?://[^\s?#'\"]+)[?#][^\s'\"]*"), r"\1"),
    (re.compile(r"\b[0-9a-f]{8}-?([0-9a-f]{4}-?){3}[0-9a-f]{12}\b", re.I), "[id]"),
    (re.compile(r"\beyJ[\w-]+(\.[\w-]+)*"), "[token]"),
    (
        re.compile(r"\b[a-z]{2,6}_(test_|live_)?(?=[A-Za-z]*\d)[A-Za-z0-9]{8,}(_secret_\w+)?"),
        "[id]",
    ),
    (re.compile(r"\b(\d{1,3}\.){3}\d{1,3}\b"), "[ip]"),
    (re.compile(r"(?<![\w:])([0-9a-f]{1,4}:){3,7}(:?[0-9a-f]{1,4})?(?![\w:])", re.I), "[ip]"),
    (re.compile(r"\b(?=[A-Za-z]*\d)[A-Za-z0-9]{24,}\b"), "[token]"),
    (re.compile(r"(?<![\w.])\+?\d[\d /()-]{6,}\d(?![\w.])"), "[number]"),
]


def scrub(value: object, limit: int = 1000) -> str:
    """Remove personal data and credentials that can be recognised by pattern."""
    text = str(value or "")
    for pattern, replacement in SCRUB_RULES:
        text = pattern.sub(replacement, text)
    return text[:limit]


def clean(value: object, limit: int = 2000) -> str:
    """Scrub model-written text and defuse links, mentions, issue references and HTML."""
    text = scrub(value, limit)
    text = re.sub(r"(https?://|www\.)\S+", "[link removed]", text)
    text = re.sub(r"[@#](?=\w)", lambda m: m.group() + "\u200b", text)
    return text.replace("<", "&lt;").replace("![", "[").strip()


# --- Sentry -------------------------------------------------------------------------------------


class Sentry:
    def __init__(self, base_url: str, token: str):
        self.root = f"{base_url.rstrip('/')}/api/0/organizations/{ORG}"
        self.token = token

    def request(self, path: str, params: dict | None = None, body: dict | None = None):
        url = self.root + path
        if params:
            url += "?" + urllib.parse.urlencode(params, doseq=True)
        request = urllib.request.Request(
            url,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    def search(self, query: str) -> list[dict]:
        params = {"project": PROJECTS, "query": query, "sort": "new", "limit": 100}
        return self.request("/issues/", {**params, "statsPeriod": "14d"})

    def issue(self, issue_id: str) -> dict:
        return self.request(f"/issues/{issue_id}/")

    def latest_event(self, issue_id: str) -> dict:
        return self.request(f"/issues/{issue_id}/events/latest/")

    def comment(self, issue_id: str, text: str) -> None:
        self.request(f"/issues/{issue_id}/notes/", body={"text": f"{MARKER} {text}"})


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def activity_times(issue: dict) -> tuple[list[datetime], list[datetime]]:
    """When the issue was processed by us, and when it regressed."""
    processed, regressed = [], []
    for item in issue.get("activity") or []:
        if item["type"] == "note" and (item.get("data") or {}).get("text", "").startswith(MARKER):
            processed.append(parse_time(item["dateCreated"]))
        elif item["type"] == "set_regression":
            regressed.append(parse_time(item["dateCreated"]))
    return processed, regressed


def needs_processing(issue: dict) -> bool:
    processed, regressed = activity_times(issue)
    if not processed:
        return True
    return bool(regressed) and max(regressed) > max(processed)


def is_candidate(issue: dict) -> bool:
    return (
        issue.get("level") in ("error", "fatal")
        and issue.get("issueCategory", "error") == "error"
        and (issue.get("project") or {}).get("slug") in PROJECTS
    )


def branch_prefix(short_id: str) -> str:
    return "autofix/" + re.sub(r"[^a-z0-9-]+", "-", short_id.lower()) + "-run"


def pick_issue(sentry: Sentry, open_branches: list[str], now: datetime) -> dict | None:
    """The next issue to analyse, or None if there is nothing to do or the daily cap is reached."""
    found = {}
    for query in ("is:unresolved firstSeen:-3d", "is:unresolved is:regressed"):
        for issue in sentry.search(query):
            if is_candidate(issue):
                found[issue["id"]] = issue

    todo, recent = [], 0
    for summary in found.values():
        # Issues without comments cannot have been processed; skip the extra request.
        issue = sentry.issue(summary["id"]) if summary.get("numComments", 1) else summary
        processed, _ = activity_times(issue)
        recent += sum(time > now - timedelta(days=1) for time in processed)
        has_open_pr = any(b.startswith(branch_prefix(issue["shortId"])) for b in open_branches)
        if needs_processing(issue) and not has_open_pr:
            todo.append(issue)

    if recent >= MAX_PER_DAY:
        print(f"Daily cap reached ({recent} analyses in 24h)")
        return None
    print(f"{len(found)} recent issues, {len(todo)} to process")
    return todo[0] if todo else None


def sanitise_event(issue: dict, event: dict) -> dict:
    """Build the agent's input from an allowlist. Everything not named here is dropped."""
    exceptions, message = [], ""
    for entry in event.get("entries") or []:
        data = entry.get("data") or {}
        if entry.get("type") == "message":
            message = scrub(data.get("formatted") or data.get("message"))
        if entry.get("type") != "exception":
            continue
        for value in data.get("values") or []:
            frames = (value.get("stacktrace") or {}).get("frames") or []
            exceptions.append(
                {
                    "type": scrub(value.get("type"), 100),
                    "message": scrub(value.get("value")),
                    "frames": [
                        {
                            "file": scrub(frame.get("filename"), 300),
                            "function": scrub(frame.get("function"), 200),
                            "line": frame.get("lineNo"),
                            "in_app": bool(frame.get("inApp")),
                            "code": [
                                f"{line[0]}: {scrub(line[1], 300)}"
                                for line in frame.get("context") or []
                            ],
                        }
                        for frame in frames[-MAX_FRAMES:]
                    ],
                }
            )
    tags = {tag.get("key"): tag.get("value") for tag in event.get("tags") or []}
    kept_tags = ("transaction", "browser", "runtime", "os", "handled", "mechanism")
    return {
        "project": issue["project"]["slug"],
        "title": scrub(issue.get("title"), 300),
        "culprit": scrub(issue.get("culprit"), 300),
        "message": message,
        "times_seen": issue.get("count"),
        "first_seen": issue.get("firstSeen"),
        "last_seen": issue.get("lastSeen"),
        "tags": {key: scrub(tags[key], 200) for key in kept_tags if tags.get(key)},
        "exceptions": exceptions,
    }


# --- verdict and patch --------------------------------------------------------------------------


def git(*args: str, **kwargs) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True, **kwargs
    ).stdout


def load_verdict(path: Path) -> dict | None:
    """The agent's verdict, or None if it is missing or malformed."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or raw.get("verdict") not in VERDICTS:
        return None
    if not isinstance(raw.get("summary"), str) or not raw["summary"].strip():
        return None
    texts = ("summary", "title", "root_cause", "fix_description")
    verdict = {key: raw[key] if isinstance(raw.get(key), str) else "" for key in texts}
    verdict["verdict"] = raw["verdict"]
    # Anything but an explicit `false` counts as sensitive.
    verdict["sensitive"] = raw.get("security_sensitive") is not False
    if verdict["verdict"] == "fixable" and not all(verdict[key].strip() for key in texts):
        return None
    return verdict


def staged_changes(cwd: str = ".") -> list[dict]:
    """Staged files with their new mode and number of changed lines (None for binaries)."""
    options = ("diff", "--cached", "--no-renames", "-z")
    raw = git(*options, "--raw", cwd=cwd).split("\0")
    modes = {path: info.split()[1] for info, path in zip(raw[::2], raw[1::2], strict=False)}
    changes = []
    for row in filter(None, git(*options, "--numstat", cwd=cwd).split("\0")):
        added, deleted, path = row.split("\t", 2)
        lines = None if added == "-" else int(added) + int(deleted)
        changes.append({"path": path, "mode": modes[path], "lines": lines})
    return changes


def patch_problem(changes: list[dict]) -> str | None:
    """Why a patch must not be published, or None if it is acceptable."""
    if not changes:
        return "the agent did not change any files"
    for change in changes:
        path = change["path"]
        if not ALLOWED_PATHS.match(path) or FORBIDDEN_PATHS.search(path):
            return "it changes files outside the allowed folders"
        if change["mode"] not in ("100644", "000000"):
            return "it adds a symlink or an executable file"
        if change["lines"] is None:
            return "it contains a binary file"
    if sum(change["lines"] for change in changes) > MAX_PATCH_LINES:
        return f"it changes more than {MAX_PATCH_LINES} lines"
    return None


def is_sensitive(changes: list[dict], event: dict) -> bool:
    files = [change["path"] for change in changes]
    for exception in event.get("exceptions") or []:
        files += [frame["file"] for frame in exception["frames"] if frame["in_app"]]
    return any(SENSITIVE_PATHS.search(file) for file in files)


def build_result(verdict: dict | None, changes: list[dict], event: dict) -> dict:
    """Decide what gets published: `pr`, `comment` or `failed`."""
    if verdict is None:
        return {"action": "failed"}
    result = {**verdict, "action": "comment", "note": ""}
    types = [e["type"] for e in event.get("exceptions") or []]
    valid_type = types and re.fullmatch(r"[A-Za-z_][\w.]{0,79}", types[-1])
    result["exception_type"] = types[-1] if valid_type else "Error"
    if verdict["verdict"] != "fixable":
        return result
    if problem := patch_problem(changes):
        result["note"] = f"The proposed fix was rejected because {problem}."
    elif verdict["sensitive"] or is_sensitive(changes, event):
        result["note"] = (
            "No public pull request was opened because this may be security-sensitive "
            "(payments, access or personal data). Please fix it by hand."
        )
    else:
        result["action"] = "pr"
    return result


# --- publishing ---------------------------------------------------------------------------------

HEADINGS = {
    "fixable": "Our bug, fixable in code.",
    "external": "Not caused by our code.",
    "needs_human": "Needs a human.",
}


def comment_text(result: dict) -> str:
    if result["action"] == "failed":
        return "The analysis failed or ran out of time. Start the workflow by hand to retry."
    parts = [HEADINGS[result["verdict"]], clean(result["summary"]), result["note"]]
    if result["verdict"] == "fixable":
        parts.append(f"Root cause: {clean(result['root_cause'])}")
        parts.append(f"Suggested fix: {clean(result['fix_description'])}")
    return "\n\n".join(filter(None, parts))


def gh(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(
        ["gh", *args], check=True, capture_output=True, text=True, input=stdin
    ).stdout.strip()


def publish_pr(result: dict, short_id: str, sentry_url: str, run_id: str, links: list[str]) -> None:
    """Push the branch, open the issue and PR. Appends to `links` as things get created."""
    subprocess.run(
        ["git", "apply", "--index", "-"], input=result["patch"], text=True, check=True,
        capture_output=True,
    )  # fmt: skip
    # Never trust the previous job's check alone: that job ran the agent.
    if patch_problem(staged_changes()):
        raise RuntimeError("patch rejected")

    title = " ".join(clean(result["title"], 100).split())
    details = (
        f"**Error:** `{result['exception_type']}` ([{short_id}]({sentry_url}), private)\n\n"
        f"**Root cause**\n\n{clean(result['root_cause'])}\n\n"
    )
    branch = branch_prefix(short_id) + run_id
    git("config", "user.name", "github-actions[bot]")
    git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    git("switch", "-c", branch)
    git("commit", "-m", f"fix: {title}")
    git("push", "origin", branch)
    links.append(f"Branch: {branch}")

    gh("label", "create", "sentry", "--color", "6c5fc7", "--force",
       "--description", "Opened by the Sentry autofix workflow")  # fmt: skip
    issue_url = gh("issue", "create", "--title", title, "--label", "sentry",
                   "--body-file", "-", stdin=details)  # fmt: skip
    links.append(f"Issue: {issue_url}")

    body = (
        f"Fixes #{issue_url.rsplit('/', 1)[-1]}\n\n{details}"
        f"**Fix**\n\n{clean(result['fix_description'])}\n\n"
        "---\nWritten by an AI agent that could not run the tests. Review it carefully: the error "
        "report it is based on can come from anyone.\n"
    )
    pr_url = gh("pr", "create", "--base", "main", "--head", branch, "--title", f"fix: {title}",
                "--label", "sentry", "--body-file", "-", stdin=body)  # fmt: skip
    links.append(f"Pull request: {pr_url}")
    # Pushes made with the workflow token do not start other workflows, so start CI explicitly.
    gh("workflow", "run", "tests.yml", "--ref", branch)


# --- commands -----------------------------------------------------------------------------------


def set_output(**values: str) -> None:
    with open(os.environ["GITHUB_OUTPUT"], "a") as file:
        for key, value in values.items():
            file.write(f"{key}={value}\n")


def sentry_from_env() -> Sentry:
    url, token = os.environ.get("SENTRY_API_URL"), os.environ.get("SENTRY_AUTOFIX_TOKEN")
    if not url or not token:
        sys.exit("SENTRY_API_URL (variable) and SENTRY_AUTOFIX_TOKEN (secret) must be set")
    return Sentry(url, token)


def cmd_pick() -> None:
    sentry = sentry_from_env()
    requested = os.environ.get("ISSUE_ID", "").strip()
    if requested:
        if not re.fullmatch(r"\d{1,20}", requested):
            sys.exit("issue_id must be the numeric ID from the Sentry issue URL")
        issue = sentry.issue(requested)
        if not is_candidate(issue):
            sys.exit("This is not an error issue of a Zirkusmond project")
    else:
        pulls = json.loads(
            gh(
                "pr",
                "list",
                "--state",
                "open",
                "--limit",
                "200",
                "--json",
                "headRefName,isCrossRepository",
            )  # fmt: skip
        )
        branches = [pr["headRefName"] for pr in pulls if not pr["isCrossRepository"]]
        issue = pick_issue(sentry, branches, datetime.now(UTC))
    if issue is None:
        return

    event = sanitise_event(issue, sentry.latest_event(issue["id"]))
    WORK.mkdir(exist_ok=True)
    EVENT_FILE.write_text(json.dumps(event, indent=2, ensure_ascii=False))
    FILES_FILE.write_text(git("ls-files"))
    set_output(issue_id=issue["id"])
    print("Picked one issue")


def cmd_check() -> None:
    """Runs twice: before formatting (nothing unchecked may reach the formatters) and after."""
    event = json.loads(EVENT_FILE.read_text())
    git("add", "--all", "--", ".", f":!{WORK}")
    changes = staged_changes()
    result = build_result(load_verdict(VERDICT_FILE), changes, event)
    if result["action"] == "pr":
        result["patch"] = git("diff", "--cached", "--binary", "--no-renames")
        if len(result["patch"].encode()) > MAX_PATCH_BYTES:
            result.update(action="comment", note="The proposed fix was rejected: too large.")
            del result["patch"]
    RESULT_FILE.write_text(json.dumps(result))
    set_output(action=result["action"])
    lines = sum(change["lines"] or 0 for change in changes)
    print(
        f"Verdict: {result.get('verdict', 'none')}, action: {result['action']}, "
        f"{len(changes)} files, {lines} lines"
    )


def cmd_publish() -> None:
    sentry = sentry_from_env()
    issue_id = os.environ["ISSUE_ID"]
    try:
        result = json.loads(RESULT_FILE.read_text())
    except (OSError, ValueError):
        result = {"action": "failed"}

    links: list[str] = []
    error = None
    if result["action"] == "pr":
        issue = sentry.issue(issue_id)
        try:
            publish_pr(
                result, issue["shortId"], issue["permalink"], os.environ["GITHUB_RUN_ID"], links
            )
        except (subprocess.CalledProcessError, RuntimeError) as exc:
            error = exc
            links.append("Publishing did not finish, see the GitHub Actions run.")
    # Always leave the marker, otherwise the next run analyses the same issue again.
    if result["action"] == "pr":
        result["note"] = "\n".join(links)
    sentry.comment(issue_id, comment_text(result))
    print(f"Action: {result['action']}, commented in Sentry")
    if error:
        command = error.cmd[:3] if isinstance(error, subprocess.CalledProcessError) else error
        sys.exit(f"Publishing failed at: {command}")


def main() -> None:
    commands = {"pick": cmd_pick, "check": cmd_check, "publish": cmd_publish}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=commands)
    try:
        commands[parser.parse_args().command]()
    except urllib.error.HTTPError as exc:
        sys.exit(f"Sentry API returned HTTP {exc.code}")


if __name__ == "__main__":
    main()
