"""The release workflow publishes only after every check, with no stored credential."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
RELEASE_TEXT = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
RELEASE = yaml.safe_load(RELEASE_TEXT)
JOBS = RELEASE["jobs"]
PUBLISH_ACTION = "pypa/gh-action-pypi-publish"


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
    assert '"$TAG"' in step["run"] and "--rehearsal" in step["run"]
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
