"""The release workflow publishes only after every check, with no stored credential."""

import os
import re
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
RELEASE_TEXT = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
RELEASE = yaml.safe_load(RELEASE_TEXT)
JOBS = RELEASE["jobs"]
CI_JOBS = yaml.safe_load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))["jobs"]
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())
VERSION = PYPROJECT["project"]["version"]
PARALLEL_TESTS = "uv run pytest -n 4 --dist worksteal"
PUBLISH_ACTION = "pypa/gh-action-pypi-publish"


CI_LIMITS = {"secrets": 15, "test": 30}
RELEASE_LIMITS = {"tag": 5, "test": 30, "build": 10, "smoke": 10, "publish": 10}


@pytest.mark.parametrize(
    ("jobs", "limits"), [(CI_JOBS, CI_LIMITS), (JOBS, RELEASE_LIMITS)], ids=["ci", "release"]
)
def test_every_job_stops_after_its_limit_of_minutes(jobs, limits):
    assert {name: job.get("timeout-minutes") for name, job in jobs.items()} == limits


def test_the_triggers_are_a_published_release_and_a_manual_run():
    # YAML reads the key `on` as the boolean True.
    assert RELEASE[True] == {"release": {"types": ["published"]}, "workflow_dispatch": None}


def test_the_top_level_permissions_are_read_only():
    assert RELEASE["permissions"] == {"contents": "read"}


def test_only_the_publish_job_may_request_an_identity_token():
    for name, job in JOBS.items():
        permissions = job.get("permissions", {})
        if name == "publish":
            assert permissions == {"id-token": "write"}
        else:
            assert "id-token" not in permissions, name
        assert permissions != "write-all" and "write-all" not in RELEASE_TEXT
        assert permissions.get("contents") != "write" if isinstance(permissions, dict) else True


def test_the_jobs_are_the_five_in_order():
    assert list(JOBS) == ["tag", "test", "build", "smoke", "publish"]


def test_publish_is_gated_and_uses_trusted_publishing_without_inputs():
    publish = JOBS["publish"]
    assert publish["environment"] == "pypi"
    assert publish["if"] == "github.event_name == 'release'"
    uses = [s["uses"] for s in publish["steps"] if "uses" in s]
    assert not any(u.startswith("actions/checkout") for u in uses)
    (step,) = [s for s in publish["steps"] if s.get("uses", "").startswith(PUBLISH_ACTION)]
    assert "with" not in step
    assert publish["steps"][-1] is step


def _reaches(job: str, target: str) -> bool:
    needs = JOBS[job].get("needs", [])
    needs = [needs] if isinstance(needs, str) else needs
    return target in needs or any(_reaches(n, target) for n in needs)


def test_every_job_after_the_tag_check_waits_for_it():
    for name in JOBS:
        if name != "tag":
            assert _reaches(name, "tag"), name


def test_the_chain_is_tag_test_build_smoke_publish():
    assert JOBS["test"]["needs"] == "tag" or JOBS["test"]["needs"] == ["tag"]
    for later, earlier in [("build", "test"), ("smoke", "build"), ("publish", "smoke")]:
        needs = JOBS[later]["needs"]
        assert needs == earlier or needs == [earlier], later


def test_the_tag_arrives_through_env_and_the_rehearsal_publishes_nothing():
    (step,) = [s for s in JOBS["tag"]["steps"] if "check_release_tag" in s.get("run", "")]
    assert step["env"]["TAG"] == "${{ github.event.release.tag_name }}"
    assert step["env"]["EVENT_NAME"] == "${{ github.event_name }}"
    assert '--tag "$TAG"' in step["run"] and "--rehearsal" in step["run"]
    assert "workflow_dispatch" in step["run"]


def test_the_build_uploads_dist_and_fails_when_it_is_empty():
    (step,) = [s for s in JOBS["build"]["steps"] if "upload-artifact" in s.get("uses", "")]
    assert step["with"]["name"] == "dist" and step["with"]["path"] == "dist/"
    assert step["with"]["if-no-files-found"] == "error"


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.y*ml")), ids=lambda p: p.name)
def test_every_action_is_pinned_by_commit_with_a_version_comment(path):
    refs = re.findall(r"^\s*-?\s*uses:\s*(.*\S)\s*$", path.read_text(), re.M)
    assert refs
    for ref in refs:
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40} # v[0-9][0-9.]*", ref), ref


def test_the_release_actions_are_the_expected_commits():
    refs = set(re.findall(r"uses:\s*(\S+@[0-9a-f]{40} # v[\d.]+)", RELEASE_TEXT))
    assert refs == {
        "actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4.4.0",
        "astral-sh/setup-uv@d4b2f3b6ecc6e67c4457f6d3e41ec42d3d0fcb86 # v5.4.2",
        "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2",
        "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2",
        "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086 # v1.14.3",
    }


def test_no_credential_is_named_anywhere():
    lowered = RELEASE_TEXT.lower()
    for word in ("secrets.", "password", "twine", "pypi_"):
        assert word not in lowered, word
    assert "token:" not in lowered.replace("id-token:", "")


def test_no_run_line_interpolates_an_expression():
    for name, job in JOBS.items():
        for step in job["steps"]:
            for line in step.get("run", "").splitlines():
                assert "${{" not in line, f"{name}: {line}"


def test_the_workflow_opens_with_a_comment_saying_what_it_does():
    first = RELEASE_TEXT.splitlines()[0]
    assert first.startswith("#")
    assert "publishes nothing" in RELEASE_TEXT.split("\nname:")[0]


def _steps(job: str) -> list[dict]:
    return JOBS[job]["steps"]


def _runs(job: str) -> list[str]:
    return [s["run"] for s in _steps(job) if "run" in s]


def _downloads_dist_before(job: str, index: int) -> bool:
    for step in _steps(job)[:index]:
        if step.get("uses", "").startswith("actions/download-artifact"):
            return step["with"] == {"name": "dist", "path": "dist/"}
    return False


def test_no_job_or_step_may_fail_without_stopping_the_run():
    assert "continue-on-error" not in RELEASE_TEXT
    for name, job in JOBS.items():
        assert "continue-on-error" not in job, name
        assert all("continue-on-error" not in step for step in job["steps"]), name


def test_only_the_publish_job_has_a_condition():
    assert [name for name, job in JOBS.items() if "if" in job] == ["publish"]
    assert all("if" not in step for job in JOBS.values() for step in job["steps"])


def test_the_test_job_runs_what_ci_runs():
    assert _runs("test") == [s["run"] for s in CI_JOBS["test"]["steps"] if "run" in s]
    assert len(_runs("test")) == 1


def test_the_tests_run_in_parallel_with_the_command_the_contributing_page_shows():
    (run,) = _runs("test")
    command = run.split(" && ")[-1]
    assert command == PARALLEL_TESTS
    assert f"`{PARALLEL_TESTS}`" in (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")


def test_pytest_without_options_stays_serial():
    pytest_options = PYPROJECT["tool"]["pytest"]["ini_options"]
    assert "addopts" not in pytest_options


def test_a_test_that_hangs_shows_its_stack_long_before_the_job_is_stopped():
    seconds = PYPROJECT["tool"]["pytest"]["ini_options"]["faulthandler_timeout"]
    assert seconds == 600
    assert seconds <= min(CI_LIMITS["test"], RELEASE_LIMITS["test"]) * 60 / 2


def test_the_build_job_runs_exactly_uv_build():
    assert _runs("build") == ["uv build"]


def test_the_smoke_job_downloads_dist_then_runs_exactly_the_smoke_script():
    assert _runs("smoke") == ["python3 scripts/smoke_wheel.py dist/*.whl"]
    index = [i for i, s in enumerate(_steps("smoke")) if "run" in s][0]
    assert _downloads_dist_before("smoke", index)


def test_the_publish_job_downloads_dist_and_runs_nothing_itself():
    assert _runs("publish") == []
    assert _downloads_dist_before("publish", len(_steps("publish")))
    assert not any(s.get("uses", "").startswith("actions/checkout") for s in _steps("publish"))


TAG_RUN = """
if [ "$EVENT_NAME" = "workflow_dispatch" ]; then
  python3 scripts/check_release_tag.py --rehearsal
else
  python3 scripts/check_release_tag.py --tag "$TAG"
fi
"""


def test_the_tag_job_runs_exactly_the_expected_script():
    assert [r.strip() for r in _runs("tag")] == [TAG_RUN.strip()]


def test_no_run_line_can_swallow_a_failure():
    for name in JOBS:
        for run in _runs(name):
            assert "||" not in run and "set +e" not in run, name
            assert not re.search(r";\s*true\b", run), name


def _run_tag_step(event: str, tag: str | None) -> subprocess.CompletedProcess:
    (run,) = _runs("tag")
    env = {"PATH": os.environ["PATH"], "EVENT_NAME": event}
    if tag is not None:
        env["TAG"] = tag
    return subprocess.run(["bash", "-c", run], cwd=ROOT, env=env, capture_output=True, text=True)


def test_a_release_named_rehearsal_does_not_pass_the_tag_job():
    assert _run_tag_step("release", "--rehearsal").returncode != 0


@pytest.mark.parametrize("tag", ["--tag", "", "-v" + VERSION, "v0.0.0", None])
def test_a_release_with_any_other_tag_does_not_pass_the_tag_job(tag):
    assert _run_tag_step("release", tag).returncode != 0


def test_a_release_with_the_matching_tag_passes_the_tag_job():
    assert _run_tag_step("release", f"v{VERSION}").returncode == 0


@pytest.mark.parametrize("tag", [None, "", "--rehearsal", "nonsense"])
def test_a_manual_run_prints_the_rehearsal_line_whatever_the_tag(tag):
    result = _run_tag_step("workflow_dispatch", tag)
    assert result.returncode == 0
    assert result.stdout.startswith("rehearsal:")
