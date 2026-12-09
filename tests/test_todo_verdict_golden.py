"""
Characterisation (golden) tests for `scripts/run/todo-verdict.py` (#131).

Every stdout/exit-code literal below was captured by running the script as it
was BEFORE the parallel-run change (parallel/running/paths). They pin that
`parallel` absent or 1 with no `running` stays byte-identical. This is a
preservation guard, not a driving test: it passes before and after by design.
"""

import json
import pathlib
import subprocess
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "run" / "todo-verdict.py"

GOLDEN = {'split_incident': ({'todo': [{'id': 81}, {'id': 80, 'blocked_by': [81]}]},
                    'verdict: dispatch\n'
                    'next: #81\n'
                    'order: #81 #80\n'
                    'ticket: #81 runnable\n'
                    'ticket: #80 waiting on #81\n',
                    0),
 'external_open': ({'todo': [{'id': 80, 'blocked_by': [81]}]},
                   'verdict: none\n'
                   'next: \n'
                   'none: all-skipped\n'
                   'order: \n'
                   'ticket: #80 skipped: blocked by #81 (not closed)\n',
                   2),
 'external_closed': ({'todo': [{'id': 80, 'blocked_by': [81]}], 'closed': [81]},
                     'verdict: dispatch\nnext: #80\norder: #80\nticket: #80 runnable\n',
                     0),
 'empty': ({'todo': []}, 'verdict: none\nnext: \nnone: todo-empty\norder: \n', 2),
 'all_skipped': ({'todo': [{'id': 1, 'skip': 'prose lane not installed'}, {'id': 2, 'skip': 'x'}]},
                 'verdict: none\n'
                 'next: \n'
                 'none: all-skipped\n'
                 'order: \n'
                 'ticket: #1 skipped: prose lane not installed\n'
                 'ticket: #2 skipped: x\n',
                 2),
 'skip_beats_external': ({'todo': [{'id': 1, 'skip': 'r', 'blocked_by': [9]}]},
                         'verdict: none\n'
                         'next: \n'
                         'none: all-skipped\n'
                         'order: \n'
                         'ticket: #1 skipped: r\n',
                         2),
 'transitive_skip': ({'todo': [{'id': 1, 'skip': 'r'}, {'id': 2, 'blocked_by': [1, 3]}, {'id': 3}]},
                     'verdict: dispatch\n'
                     'next: #3\n'
                     'order: #3\n'
                     'ticket: #1 skipped: r\n'
                     'ticket: #2 skipped: blocker #1 skipped\n'
                     'ticket: #3 runnable\n',
                     0),
 'cycle': ({'todo': [{'id': 1, 'blocked_by': [2]},
                     {'id': 2, 'blocked_by': [1]},
                     {'id': 3},
                     {'id': 4, 'blocked_by': [1]}]},
           'verdict: dispatch\n'
           'next: #3\n'
           'order: #3 #1 #2 #4\n'
           'ticket: #1 cycle\n'
           'ticket: #2 cycle\n'
           'ticket: #3 runnable\n'
           'ticket: #4 cycle\n'
           'cycle: #1 -> #2 -> #1, processed in board order\n',
           0),
 'self_edge': ({'todo': [{'id': 1, 'blocked_by': [1]}]},
               'verdict: dispatch\n'
               'next: #1\n'
               'order: #1\n'
               'ticket: #1 cycle\n'
               'cycle: #1 -> #1, processed in board order\n',
               0),
 'cycle_only': ({'todo': [{'id': 5, 'blocked_by': [6]}, {'id': 6, 'blocked_by': [5]}]},
                'verdict: dispatch\n'
                'next: #5\n'
                'order: #5 #6\n'
                'ticket: #5 cycle\n'
                'ticket: #6 cycle\n'
                'cycle: #5 -> #6 -> #5, processed in board order\n',
                0),
 'topo_tiebreak': ({'todo': [{'id': 3}, {'id': 5, 'blocked_by': [8]}, {'id': 8}, {'id': 2}]},
                   'verdict: dispatch\n'
                   'next: #3\n'
                   'order: #3 #8 #5 #2\n'
                   'ticket: #3 runnable\n'
                   'ticket: #5 waiting on #8\n'
                   'ticket: #8 runnable\n'
                   'ticket: #2 runnable\n',
                   0),
 'no_edges': ({'todo': [{'id': 3}, {'id': 5}, {'id': 8}, {'id': 2}]},
              'verdict: dispatch\n'
              'next: #3\n'
              'order: #3 #5 #8 #2\n'
              'ticket: #3 runnable\n'
              'ticket: #5 runnable\n'
              'ticket: #8 runnable\n'
              'ticket: #2 runnable\n',
              0),
 'dup_id': ({'todo': [{'id': 1}, {'id': 1}]}, 'error: duplicate ticket id #1\n', 1),
 'string_id': ({'todo': [{'id': '1'}]}, "error: ticket id must be a positive int, got '1'\n", 1),
 'bad_blocked_by': ({'todo': [{'id': 1, 'blocked_by': 5}]},
                    'error: blocked_by for #1 must be a list\n',
                    1)}


def _run(payload):
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("variant", ["as-is", "parallel-1", "running-empty", "both"])
@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_output_is_byte_identical_to_pre_parallel_script(name, variant):
    payload, stdout, code = GOLDEN[name]
    payload = json.loads(json.dumps(payload))
    if variant in ("parallel-1", "both"):
        payload["parallel"] = 1
    if variant in ("running-empty", "both"):
        payload["running"] = []
    result = _run(payload)
    assert result.stdout == stdout, f"stdout={result.stdout!r} stderr={result.stderr!r}"
    assert result.returncode == code
