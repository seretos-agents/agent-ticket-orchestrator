"""
Both copies of the bug issue form (#129).

The ticket-creation validator (lib-python-projects `_validate_text_field`,
not importable here) treats a text field whose stripped content equals the
form's stripped placeholder as unfilled. A placeholder that is itself a valid
answer ("none") therefore makes the valid answer unusable. The validator rule
is restated below as `is_unfilled`. The live `create_ticket` call is not
proven by this package (no network/MCP in tests).
"""

import pathlib
import re

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
FORMS = [
    REPO_ROOT / "templates" / "ISSUE_TEMPLATE" / "bug.yml",
    REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "bug.yml",
]
TRIVIAL_ANSWERS = ["", "none", "None", "n/a", "N/A", "-", "no", "nothing", "Premises: none"]


def is_unfilled(content, placeholder):
    """The validator's rule: content equal to the placeholder is unfilled."""
    return content.strip() == placeholder.strip()


def attrs_of(path, label):
    form = yaml.safe_load(path.read_text(encoding="utf-8"))
    for item in form["body"]:
        attrs = item.get("attributes", {})
        if attrs.get("label") == label:
            return attrs
    raise AssertionError(f"{label!r} not found in {path}")


def mentions_answer(placeholder, answer):
    """True when `answer` is the placeholder or a whole-word part of it.

    Punctuation-only answers ("", "-") only match by whole-string equality:
    as a substring they would hit the "--" in a legitimate placeholder.
    """
    answer = answer.strip()
    if not re.search(r"\w", answer):
        return placeholder.strip() == answer
    pattern = r"(?<!\w)" + re.escape(answer) + r"(?!\w)"
    return bool(re.search(pattern, placeholder, re.IGNORECASE))


def valid_answers_from_description(attrs, label):
    """Valid answers the form's own description tells the author to write."""
    desc = " ".join(attrs["description"].split())
    answers = [m for m in re.findall(r'write "([^"]+)"', desc)]
    prefix = re.search(r'"(\w+:)" line', desc)
    if prefix:
        answers.append(f"{prefix.group(1)} none")
    assert answers, f"{label!r} description names no valid answer: {desc!r}"
    return answers


@pytest.mark.parametrize("path", FORMS, ids=lambda p: p.parent.parent.name)
@pytest.mark.parametrize("label", ["Prior attempts", "Suggested fix"])
def test_bug_form_placeholder_is_not_a_valid_answer(path, label):
    attrs = attrs_of(path, label)
    placeholder = attrs.get("placeholder", "")
    assert placeholder.strip()
    # Valid answers named by the form's own description must count as filled.
    for answer in valid_answers_from_description(attrs, label):
        assert not is_unfilled(answer, placeholder), (answer, placeholder)
    # Any trivially valid answer must count as filled, in any case.
    for answer in TRIVIAL_ANSWERS:
        assert not is_unfilled(answer, placeholder), (answer, placeholder)
        assert placeholder.strip().lower() != answer.strip().lower()
    # The placeholder is not a valid answer in disguise either: it must not
    # contain any valid answer as a whole word/phrase ("none <x>" fails).
    answers = valid_answers_from_description(attrs, label) + TRIVIAL_ANSWERS
    for answer in filter(str.strip, answers):
        assert not mentions_answer(placeholder, answer), (answer, placeholder)


@pytest.mark.parametrize("path", FORMS, ids=lambda p: p.parent.parent.name)
def test_prior_attempts_placeholder_text_counts_as_unfilled(path):
    # Guards copy drift only (the real discriminator is the test above):
    # each copy's placeholder must equal the other copy's, so the validator
    # sees the same text whichever copy a project ships.
    other = FORMS[1] if path == FORMS[0] else FORMS[0]
    for label in ("Prior attempts", "Suggested fix"):
        shipped = attrs_of(other, label)["placeholder"]
        assert is_unfilled(attrs_of(path, label)["placeholder"], shipped)


def test_both_bug_form_copies_share_placeholders():
    for label in ("Prior attempts", "Suggested fix"):
        assert attrs_of(FORMS[0], label)["placeholder"] == attrs_of(FORMS[1], label)["placeholder"]
