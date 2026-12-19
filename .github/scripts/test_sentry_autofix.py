import json
import subprocess
from datetime import UTC, datetime

import pytest
import sentry_autofix as sa

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def note(when, text="[autofix] done"):
    return {"type": "note", "dateCreated": when, "data": {"text": text}}


def regression(when):
    return {"type": "set_regression", "dateCreated": when, "data": {}}


def make_issue(id="1", activity=(), **extra):
    return {
        "id": id,
        "shortId": f"PYTHON-DJANGO-{id}",
        "level": "error",
        "issueCategory": "error",
        "project": {"slug": "python-django"},
        "numComments": len(activity),
        "activity": list(activity),
        **extra,
    }


class FakeSentry:
    def __init__(self, issues):
        self.issues = {issue["id"]: issue for issue in issues}
        self.comments = []

    def search(self, query):
        return list(self.issues.values()) if "firstSeen" in query else []

    def issue(self, issue_id):
        return self.issues[issue_id]

    def comment(self, issue_id, text):
        self.comments.append((issue_id, text))


def pick(*issues, branches=()):
    return sa.pick_issue(FakeSentry(issues), list(branches), NOW)


# --- picking


def test_picks_new_issue():
    assert pick(make_issue())["id"] == "1"


def test_skips_processed_issue():
    assert pick(make_issue(activity=[note("2026-12-18T10:00:00Z")])) is None


def test_human_comment_does_not_count_as_processed():
    assert pick(make_issue(activity=[note("2026-12-18T10:00:00Z", "looking into it")]))


@pytest.mark.parametrize(
    ("regressed", "expected"), [("2026-12-18T11:00:00Z", True), ("2026-12-18T09:00:00Z", False)]
)
def test_regression_only_counts_after_last_analysis(regressed, expected):
    issue = make_issue(activity=[note("2026-12-18T10:00:00Z"), regression(regressed)])
    assert (pick(issue) is not None) is expected


@pytest.mark.parametrize(
    "extra",
    [{"level": "warning"}, {"issueCategory": "feedback"}, {"project": {"slug": "other"}}],
)
def test_skips_irrelevant_issues(extra):
    assert pick(make_issue(**extra)) is None


def test_skips_issue_with_open_pr():
    assert pick(make_issue(), branches=["autofix/python-django-1-run99"]) is None
    # PYTHON-DJANGO-1 must not be confused with PYTHON-DJANGO-12
    assert pick(make_issue(), branches=["autofix/python-django-12-run99"]) is not None


def test_daily_cap():
    def done(when):
        return [make_issue(str(i), [note(when)]) for i in range(2, 2 + sa.MAX_PER_DAY)]

    assert pick(make_issue(), *done("2026-12-18T01:00:00Z")) is None
    assert pick(make_issue(), *done("2026-12-16T01:00:00Z")) is not None


def test_sentry_comment_uses_notes_endpoint(monkeypatch):
    requests = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self, *_):
            return b"{}"

    def fake_urlopen(request, timeout):
        requests.append(request)
        return Response()

    monkeypatch.setattr(sa.urllib.request, "urlopen", fake_urlopen)
    sa.Sentry("https://sentry.example", "token").comment("123", "done")

    assert requests[0].full_url == (
        "https://sentry.example/api/0/organizations/zirkusmond/issues/123/notes/"
    )
    assert json.loads(requests[0].data) == {"text": "[autofix] done"}


# --- sanitising


def test_event_keeps_only_allowlisted_data():
    event = {
        "user": {"email": "user-secret", "ip_address": "9.9.9.9"},
        "contexts": {"x": "context-secret"},
        "tags": [{"key": "browser", "value": "Firefox"}, {"key": "user", "value": "tag-secret"}],
        "entries": [
            {"type": "request", "data": {"cookies": "cookie-secret", "data": "body-secret"}},
            {"type": "breadcrumbs", "data": {"values": ["crumb-secret"]}},
            {
                "type": "exception",
                "data": {
                    "values": [
                        {
                            "type": "IntegrityError",
                            "value": "Key (email)=(anna@example.com) already exists",
                            "stacktrace": {
                                "frames": [
                                    {
                                        "filename": "shows/views.py",
                                        "function": "get",
                                        "lineNo": 7,
                                        "inApp": True,
                                        "context": [[7, "    return show.price"]],
                                        "vars": {"name": "var-secret"},
                                    }
                                ]
                            },
                        }
                    ]
                },
            },
        ],
    }
    result = sa.sanitise_event(make_issue(title="IntegrityError", count="3"), event)
    text = json.dumps(result)
    assert "secret" not in text and "anna" not in text and "9.9.9.9" not in text
    assert result["tags"] == {"browser": "Firefox"}
    frame = result["exceptions"][0]["frames"][0]
    assert (frame["file"], frame["line"]) == ("shows/views.py", 7)
    assert frame["code"] == ["7:     return show.price"]


@pytest.mark.parametrize(
    "secret",
    [
        "anna.b+x@example.co.uk",
        "192.168.1.20",
        "2001:db8:0:0:0:0:0:1",
        "0b8e5c1e-7a58-4d0e-9a55-1c2d3e4f5a6b",
        "pi_3OabcDEF12345678",
        "sk_live_51Habc123DEF456",
        "eyJhbGciOi.eyJzdWIi.abc_def",
        "+49 170 1234567",
    ],
)
def test_scrub_removes(secret):
    assert secret not in sa.scrub(f"failed for {secret} today")


@pytest.mark.parametrize(
    "code",
    [
        "base_ticket_price = self.show.min_ticket_price",
        "NoneType has no attribute is_open_for_reservation",
        "at 12:30:45 in line 1234",
        "sentry-sdk 2.69.0",
    ],
)
def test_scrub_keeps_ordinary_code(code):
    assert sa.scrub(code) == code


def test_clean_defuses_markdown():
    text = sa.clean("ping @admin, closes #12, see https://evil.example/x <img src=x>")
    assert "@admin" not in text and "#12" not in text
    assert "evil.example" not in text and "<" not in text


# --- verdict and patch

GOOD = {
    "verdict": "fixable",
    "security_sensitive": False,
    "summary": "s",
    "title": "t",
    "root_cause": "r",
    "fix_description": "f",
}
EVENT = {"exceptions": [{"type": "TypeError", "frames": [{"file": "shows/a.py", "in_app": True}]}]}


def change(path="backend/shows/models.py", mode="100644", lines=5):
    return {"path": path, "mode": mode, "lines": lines}


def verdict(tmp_path, data):
    path = tmp_path / "verdict.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data))
    return sa.load_verdict(path)


@pytest.mark.parametrize(
    "data",
    ["", "not json", "[]", {**GOOD, "verdict": "maybe"}, {**GOOD, "summary": " "},
     {**GOOD, "title": None}],
)  # fmt: skip
def test_malformed_verdict_fails(tmp_path, data):
    assert verdict(tmp_path, data) is None
    assert sa.build_result(None, [change()], EVENT) == {"action": "failed"}


def test_missing_verdict_fails(tmp_path):
    assert sa.load_verdict(tmp_path / "nope.json") is None


def test_good_fix_becomes_pr(tmp_path):
    result = sa.build_result(verdict(tmp_path, GOOD), [change()], EVENT)
    assert (result["action"], result["exception_type"]) == ("pr", "TypeError")


@pytest.mark.parametrize("flag", [True, "false", None])
def test_sensitive_unless_explicitly_false(tmp_path, flag):
    data = verdict(tmp_path, {**GOOD, "security_sensitive": flag})
    assert sa.build_result(data, [change()], EVENT)["action"] == "comment"


@pytest.mark.parametrize("kind", ["external", "needs_human"])
def test_other_verdicts_become_comments(tmp_path, kind):
    data = verdict(tmp_path, {"verdict": kind, "summary": "Stripe was down"})
    result = sa.build_result(data, [], EVENT)
    assert result["action"] == "comment"
    assert "Stripe was down" in sa.comment_text(result)


@pytest.mark.parametrize(
    "path",
    [
        "backend/reservations/payments/views.py",
        "backend/reservations/models.py",
        "backend/newsletter/views.py",
        "backend/config/urls.py",
        "backend/stats/middleware.py",
        "frontend/src/lib/payments.ts",
        "frontend/src/lib/api.ts",
        "frontend/src/routes/payment.success.tsx",
        "frontend/src/routes/api.$.tsx",
        "frontend/src/routes/qr-scanner.tsx",
        "frontend/src/routes/shows_.$showId_.stats_.guest-list.tsx",
        "frontend/src/components/zirkusmond/show/GuestListForm.tsx",
        "frontend/src/components/zirkusmond/reserve/validateForm.ts",
    ],
)
def test_sensitive_paths_stay_private(tmp_path, path):
    assert sa.patch_problem([change(path)]) is None
    result = sa.build_result(verdict(tmp_path, GOOD), [change(path)], EVENT)
    assert result["action"] == "comment"
    assert "Suggested fix" in sa.comment_text(result)


def test_sensitive_stack_frame_stays_private(tmp_path):
    event = {
        "exceptions": [{"type": "E", "frames": [{"file": "reservations/views.py", "in_app": True}]}]
    }
    assert sa.build_result(verdict(tmp_path, GOOD), [change()], event)["action"] == "comment"


@pytest.mark.parametrize(
    "bad",
    [
        change(".github/workflows/tests.yml"),
        change("deploy/Dockerfile"),
        change("CLAUDE.md"),
        change("backend/config/settings/base.py"),
        change("backend/pyproject.toml"),
        change("backend/uv.lock"),
        change("backend/shows/conftest.py"),
        change("frontend/package.json"),
        change("frontend/vite.config.ts"),
        change("frontend/src/prettier.config.js"),
        change("frontend/src/.prettierrc"),
        change("frontend/src/.gitignore"),
        change(mode="120000"),
        change(mode="100755"),
        change(mode="160000"),
        change(lines=None),
        change(lines=sa.MAX_PATCH_LINES + 1),
    ],
)
def test_bad_patches_are_rejected(bad):
    assert sa.patch_problem([change(), bad])


def test_empty_patch_is_rejected():
    assert sa.patch_problem([])


# --- end to end with real git, fake gh and Sentry


@pytest.fixture
def repo(tmp_path, monkeypatch):
    def run(*args):
        subprocess.run(["git", *args], cwd=tmp_path / "repo", check=True, capture_output=True)

    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "origin")], check=True)
    (tmp_path / "repo/backend/shows").mkdir(parents=True)
    (tmp_path / "repo/backend/shows/models.py").write_text("price = None + 1\n")
    run("init", "-q", "-b", "main")
    run("config", "user.name", "t")
    run("config", "user.email", "t@example.com")
    run("add", ".")
    run("commit", "-qm", "init")
    run("remote", "add", "origin", str(tmp_path / "origin"))
    monkeypatch.chdir(tmp_path / "repo")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setenv("ISSUE_ID", "1")
    sa.WORK.mkdir()
    sa.EVENT_FILE.write_text(json.dumps(EVENT))
    return tmp_path


@pytest.fixture
def sentry(monkeypatch):
    fake = FakeSentry([make_issue(permalink="https://sentry.example/1")])
    monkeypatch.setattr(sa, "sentry_from_env", lambda: fake)
    return fake


def check_fix(capsys):
    sa.Path("backend/shows/models.py").write_text("price = 1\n")
    sa.Path("backend/shows/test_models.py").write_text("def test_x():\n    pass\n")
    sa.VERDICT_FILE.write_text(json.dumps({**GOOD, "summary": "private detail"}))
    sa.cmd_check()
    assert "private detail" not in capsys.readouterr().out
    subprocess.run(["git", "reset", "-q", "--hard"], check=True)


def test_fix_is_published(repo, sentry, monkeypatch, capsys):
    calls = []

    def fake_gh(*args, stdin=None):
        calls.append((args, stdin))
        return f"https://github.com/o/r/{args[0]}/7"

    monkeypatch.setattr(sa, "gh", fake_gh)
    check_fix(capsys)
    sa.cmd_publish()

    branch = "autofix/python-django-1-run42"
    files = subprocess.run(
        ["git", "--git-dir", str(repo / "origin"), "show", "--name-only", "--format=", branch],
        check=True, capture_output=True, text=True,
    ).stdout.split()  # fmt: skip
    assert files == ["backend/shows/models.py", "backend/shows/test_models.py"]
    assert [args[:2] for args, _ in calls] == [
        ("label", "create"), ("issue", "create"), ("pr", "create"), ("workflow", "run"),
    ]  # fmt: skip
    assert calls[2][1].startswith("Fixes #7\n")
    assert not any("private detail" in (stdin or "") for _, stdin in calls)
    assert "Pull request: https://github.com/o/r/pr/7" in sentry.comments[0][1]


def test_failed_publish_still_marks_issue(repo, sentry, monkeypatch, capsys):
    def broken_gh(*args, stdin=None):
        raise subprocess.CalledProcessError(1, ["gh", *args])

    monkeypatch.setattr(sa, "gh", broken_gh)
    check_fix(capsys)
    with pytest.raises(SystemExit):
        sa.cmd_publish()
    assert "did not finish" in sentry.comments[0][1]


def test_missing_result_marks_issue_as_failed(repo, sentry):
    sa.cmd_publish()
    assert "analysis failed" in sentry.comments[0][1]
