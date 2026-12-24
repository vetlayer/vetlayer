from vetlayer.rules import NOT_RUN, RULE_TOTAL, RULES, rule_number


def test_the_two_registries_together_are_r1_to_r14_each_once():
    ids = [r.id for r in RULES] + [r.id for r in NOT_RUN]
    assert sorted(ids, key=rule_number) == [f"R{n}" for n in range(1, 15)]
    assert RULE_TOTAL == 14


def test_the_rules_not_run_are_in_id_order_with_fixed_text():
    assert [(r.id, r.title, r.needs) for r in NOT_RUN] == [
        (
            "R8",
            "Errors are instructions",
            "recorded sessions, to read the error results tools return",
        ),
        (
            "R10",
            "The agent can never do more than the person behind it",
            "the server's auth configuration and recorded sessions",
        ),
        ("R12", "Cap tool calls per session", "recorded sessions, to count the calls in each"),
        (
            "R13",
            "A playbook ships only if the plain-text version works",
            "a playbook and recorded sessions to run it against",
        ),
        ("R14", "Bound every result", "recorded sessions, to measure result sizes"),
    ]
