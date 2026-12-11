from autoswitcher.domain import Policy, Stay, SwitchTo, Usage, Window, decide, parse_rate_limits, pick_initial

NOW = 1_000_000


def usage(five=None, seven=None, resets_in=3600):
    w = lambda p: Window(p, NOW + resets_in) if p is not None else None  # noqa: E731
    return Usage(observed_at=NOW, source="statusline", five_hour=w(five), seven_day=w(seven))


def test_parse_rate_limits_reads_official_statusline_shape():
    raw = {"rate_limits": {"five_hour": {"used_percentage": 92.5, "resets_at": NOW + 60}, "seven_day": {"used_percentage": 40, "resets_at": NOW + 600}}}
    u = parse_rate_limits(raw, NOW)
    assert u.five_hour == Window(92.5, NOW + 60)
    assert u.seven_day == Window(40.0, NOW + 600)


def test_parse_rate_limits_absent_for_api_key_sessions():
    assert parse_rate_limits({"model": {"id": "x"}}, NOW) is None
    assert parse_rate_limits({"rate_limits": {}}, NOW) is None


def test_window_is_empty_after_its_reset():
    u = usage(five=99, resets_in=10)
    assert u.used_at(NOW)["five_hour"] == 99
    assert u.used_at(NOW + 10)["five_hour"] == 0


def test_stays_under_thresholds():
    d = decide("a", ["a", "b"], {"a": usage(five=50, seven=50)}, Policy(), NOW)
    assert isinstance(d, Stay)


def test_switches_to_account_with_most_headroom_when_over_five_hour_line():
    d = decide("a", ["a", "b", "c"], {"a": usage(five=91), "b": usage(five=60), "c": usage(five=10, seven=20)}, Policy(), NOW)
    assert d == SwitchTo("c", d.reason)
    assert "five_hour 91%" in d.reason


def test_seven_day_line_also_triggers():
    d = decide("a", ["a", "b"], {"a": usage(five=10, seven=96)}, Policy(), NOW)
    assert isinstance(d, SwitchTo) and d.account == "b"


def test_never_moves_to_an_account_that_is_over_or_unavailable():
    data = {"a": usage(five=95), "b": usage(five=95), "c": usage(five=0)}
    assert isinstance(decide("a", ["a", "b", "c"], data, Policy(), NOW, unavailable=frozenset({"c"})), Stay)


def test_forced_reason_leaves_even_under_thresholds():
    d = decide("a", ["a", "b"], {"a": usage(five=10)}, Policy(), NOW, forced_reason="a: rate_limit")
    assert d == SwitchTo("b", "a: rate_limit")


def test_reset_window_makes_account_a_candidate_again():
    data = {"a": usage(five=95), "b": usage(five=99, resets_in=-1)}
    assert decide("a", ["a", "b"], data, Policy(), NOW) == SwitchTo("b", "a: five_hour 95% >= 90%")


def test_pick_initial_prefers_headroom_and_skips_unavailable():
    data = {"a": usage(five=80), "b": usage(five=20)}
    assert pick_initial(["a", "b", "c"], data, Policy(), NOW, unavailable=frozenset({"c"})) == "b"
    assert pick_initial(["a"], {}, Policy(), NOW, unavailable=frozenset({"a"})) is None
