"""
Both copies of the bug issue form (#129).

The ticket-creation validator (in lib-python-projects, not importable here)
treats a text field whose content equals the form's placeholder as unfilled.
A placeholder that is itself a valid answer ("none") therefore makes the valid
answer unusable. The rule is restated here as the ticket states it.
"""

import pathlib

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
FORMS = [
    REPO_ROOT / "templates" / "ISSUE_TEMPLATE" / "bug.yml",
    REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "bug.yml",
]


def is_unfilled(content, placeholder):
    return content.strip() == placeholder.strip()


def placeholder_of(path, label):
    form = yaml.safe_load(path.read_text(encoding="utf-8"))
    for item in form["body"]:
        attrs = item.get("attributes", {})
        if attrs.get("label") == label:
            return attrs.get("placeholder", "")
    raise AssertionError(f"{label!r} not found in {path}")


@pytest.mark.parametrize("path", FORMS, ids=lambda p: p.parent.parent.name)
def test_bug_form_placeholders_are_not_valid_answers(path):
    prior = placeholder_of(path, "Prior attempts")
    fix = placeholder_of(path, "Suggested fix")
    assert prior and fix
    assert not is_unfilled("none", prior)
    assert not is_unfilled("Premises: none", fix)
    assert is_unfilled(prior, prior)
    assert is_unfilled(fix, fix)


def test_both_bug_form_copies_share_placeholders():
    for label in ("Prior attempts", "Suggested fix"):
        assert placeholder_of(FORMS[0], label) == placeholder_of(FORMS[1], label)
