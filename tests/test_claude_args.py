import pytest

from autoswitcher.claude_args import relaunch_flags, split


def test_prompt_is_the_first_positional_after_option_values():
    assert split(["--model", "opus", "fix the bug"]) == (["--model", "opus"], "fix the bug", False)
    assert split(["--model=opus", "hi"]) == (["--model=opus"], "hi", False)


def test_variadic_option_swallows_following_words_like_commander():
    assert split(["--add-dir", "a", "b", "--verbose", "hi"]) == (["--add-dir", "a", "b", "--verbose"], "hi", False)
    assert split(["--add-dir", "a", "b"]) == (["--add-dir", "a", "b"], None, False)


def test_optional_value_is_taken_only_when_it_is_not_a_flag():
    assert split(["-r", "abc", "hi"]) == (["-r", "abc"], "hi", False)
    assert split(["--resume", "--verbose"]) == (["--resume", "--verbose"], None, False)


def test_print_mode_and_subcommands_pass_through_unsupervised():
    assert split(["-p", "hi"])[2] is True
    assert split(["--model", "x", "mcp", "list"])[2] is True
    assert split(["--verbose", "explain mcp"])[2] is False


def test_relaunch_drops_every_session_picker_and_keeps_the_rest():
    flags, _, _ = split(["-c", "--resume", "abc", "--session-id", "u", "--fork-session", "--from-pr", "12", "--resume=x", "--model", "opus", "--add-dir", "d"])
    assert relaunch_flags(flags) == ["--model", "opus", "--add-dir", "d"]
    assert relaunch_flags(["--from-pr", "--verbose"]) == ["--verbose"]


@pytest.mark.parametrize("flag", ["-v", "--version", "-h", "--help"])
def test_version_and_help_are_not_supervised(flag):
    assert split(["--allow-dangerously-skip-permissions", flag])[2] is True
