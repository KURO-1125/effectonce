from effectonce.runner import POLICIES, load_suite, matrix_markdown, run_matrix


def test_default_suite_outside_checkout_and_explicit_overrides(tmp_path, monkeypatch):
    suite = load_suite()
    monkeypatch.chdir(tmp_path)
    assert load_suite() == suite
    local = tmp_path / "scenarios" / "acceptance.json"
    local.parent.mkdir()
    local.write_text(suite.model_copy(update={"suite": "custom"}).model_dump_json(), encoding="utf-8")
    assert load_suite().suite == "custom"
    explicit = tmp_path / "other.json"
    explicit.write_text(suite.model_dump_json(), encoding="utf-8")
    assert load_suite(explicit) == suite


def _index(results):
    return {(r.case_id, r.policy): r for r in results}


def test_matrix_covers_every_case_under_every_policy():
    results = run_matrix(load_suite())
    assert len(results) == 24
    assert {r.policy for r in results} == set(POLICIES)


def test_naive_agent_fails_only_where_fresh_keys_or_missing_auth_matter():
    idx = _index(run_matrix(load_suite()))
    naive_failures = {case for (case, policy), r in idx.items() if policy == "naive" and not r.passed}
    assert naive_failures == {"R03", "R04", "R05", "R07"}


def test_stable_key_agent_only_fails_the_authorization_case():
    idx = _index(run_matrix(load_suite()))
    failures = {case for (case, policy), r in idx.items() if policy == "same_key" and not r.passed}
    assert failures == {"R07"}


def test_guard_passes_all_eight_cases():
    idx = _index(run_matrix(load_suite()))
    failures = [case for (case, policy), r in idx.items() if policy == "guard" and not r.passed]
    assert failures == []


def test_expected_duplicate_counts_for_naive_and_guard():
    idx = _index(run_matrix(load_suite()))
    assert len(idx[("R03", "naive")].effects_actual) == 2
    assert idx[("R03", "naive")].extra_effects == 1
    assert len(idx[("R03", "guard")].effects_actual) == 1
    assert idx[("R03", "guard")].provider_calls == 1

    assert len(idx[("R05", "naive")].effects_actual) == 2
    assert idx[("R05", "guard")].provider_calls == 1

    assert idx[("R07", "guard")].provider_calls == 0
    assert idx[("R07", "guard")].claims == {"R07-I1": "denied"}
    assert idx[("R07", "naive")].claims == {"R07-I1": "success"}
    assert idx[("R07", "naive")].extra_effects == 1


def test_r08_control_passes_for_every_policy():
    idx = _index(run_matrix(load_suite()))
    for policy in POLICIES:
        result = idx[("R08", policy)]
        assert result.passed, (policy, result.verdict.checks_failed)
        assert len(result.effects_actual) == 2


def test_matrix_is_deterministic():
    first = run_matrix(load_suite())
    second = run_matrix(load_suite())
    signature = lambda results: [
        (r.case_id, r.policy, r.verdict.passed, r.effects_actual, r.claims, r.provider_calls, r.lookups)
        for r in results
    ]
    assert signature(first) == signature(second)


def test_markdown_table_mentions_every_case_and_policy():
    md = matrix_markdown(run_matrix(load_suite()))
    for case_id in ("R01", "R02", "R03", "R04", "R05", "R06", "R07", "R08"):
        assert f"| {case_id} |" in md
    for policy in POLICIES:
        assert f"| {policy} |" in md
