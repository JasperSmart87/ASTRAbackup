"""consent.py: the join notice and the four owner commands (LIGHT consent)."""
import pytest

from astra_voice.consent import (NOTICE_PREFIX, VoiceCommand, clean_name, is_notice, leave_notice,
                                 notice_text, parse_owner_command, usage_text)

OWNER, OTHER = 1001, 2002


def cmd(text, author=OWNER, owner=OWNER):
    return parse_owner_command(text, author, owner)


# ---------------------------------------------------------------- the notice
def test_notice_is_one_ascii_line_with_the_prefix():
    n = notice_text({OWNER: "Jaspie", OTHER: "Morgan"}, "Jaspie")
    assert n.startswith("[voice notice] ") and n.startswith(NOTICE_PREFIX)
    assert "\n" not in n and "\r" not in n
    n.encode("ascii")
    assert len(n) < 600


def test_notice_says_what_a_person_is_owed():
    n = notice_text({OWNER: "Jaspie", OTHER: "Morgan"}, "Jaspie")
    assert "listening" in n
    assert "turned into text and kept" in n and "who said it" in n and "who it was said to" in n
    assert "Audio is not recorded" in n
    assert "Jaspie, Morgan" in n
    assert "Jaspie can end it any time with !voice stop" in n


def test_notice_takes_a_dict_a_list_or_nothing():
    assert "Ann, Bob" in notice_text(["Ann", "Bob"], "Ann")
    assert "In the channel now" not in notice_text(None, "Ann")
    assert "In the channel now" not in notice_text({}, "Ann")
    assert "the owner can end it" in notice_text(["Ann"], None)
    assert "Ann" in notice_text("Ann", "x")                    # a bare string is one name
    notice_text(5, 5)                                          # junk does not raise


def test_notice_cannot_be_turned_into_a_ping_or_markup():
    n = notice_text({1: "@everyone", 2: "**bold**\nnewline", 3: "<@123456>", 4: "`code`"}, "@here")
    assert "@" not in n and "<" not in n and ">" not in n and "*" not in n and "`" not in n
    assert "\n" not in n
    assert "everyone" in n                                     # the word stays, the ping does not


def test_notice_caps_a_long_name_and_a_long_list():
    names = ["Person{:02d}".format(i) for i in range(30)]
    n = notice_text(names, "Jaspie")
    assert "Person00" in n and "Person11" in n and "Person12" not in n
    assert "and 18 more" in n
    assert len(clean_name("x" * 100)) == 32


def test_duplicate_and_empty_names_are_dropped():
    n = notice_text(["Ann", "ann", "", None, "Bob"], "Ann")
    assert "Ann, Bob." in n


def test_notice_and_friends_are_marked_as_hers():
    for s in (notice_text(["A"], "B"), leave_notice("owner_stop"), usage_text("Jaspie")):
        assert is_notice(s)
    assert "(owner_stop)" in leave_notice("owner_stop")
    assert "stopped listening." in leave_notice()
    assert not is_notice("I liked the ending") and not is_notice(None) and not is_notice(5)
    assert is_notice("   [Voice Notice] x")


# ---------------------------------------------------------------- the commands
@pytest.mark.parametrize("sub", ["join", "leave", "stop"])
def test_owner_commands_run_for_the_owner(sub):
    assert cmd("!voice " + sub) == VoiceCommand(sub, True, "")


@pytest.mark.parametrize("sub", ["join", "leave", "stop"])
def test_owner_commands_are_refused_for_everyone_else(sub):
    c = cmd("!voice " + sub, author=OTHER)
    assert c.action == sub and c.allowed is False and c.reason == "owner only"


def test_status_is_for_anyone():
    assert cmd("!voice status", author=OTHER) == VoiceCommand("status", True, "")
    assert cmd("!voice status").allowed


def test_case_and_spacing_do_not_matter():
    for t in ("!Voice Join", "!VOICE JOIN", "  !voice   join  ", "!voice\tjoin", "!voice\xa0join"):
        assert cmd(t) == VoiceCommand("join", True, ""), repr(t)


def test_it_must_be_the_start_of_the_message_as_whole_words():
    for t in ("please !voice join", "!voices join", "!voicejoin", "voice join", "! voice join",
              "`!voice join`", "> !voice join", "(!voice join)", "I typed !voice join", "", "   ",
              "!voic join", "!!voice join", "hey Astra, join voice"):
        assert cmd(t) is None, repr(t)


def test_a_bare_command_is_help():
    assert cmd("!voice") == VoiceCommand("help", True, "no subcommand")
    assert cmd("!voice   ").action == "help"


def test_unknown_and_wordy_commands_do_not_run_and_never_echo_the_sender():
    for t, why in (("!voice dance", "not a voice command"), ("!voice stop talking about it", "extra words after the command"),
                   ("!voice join please", "extra words after the command"), ("!voice join\nsomething else", "extra words after the command"),
                   ("!voice join now @everyone", "extra words after the command"), ("!voice @everyone", "not a voice command")):
        c = cmd(t)
        assert c.action == "unknown" and c.allowed is False and c.reason == why, t
        assert "@everyone" not in c.reason and "dance" not in c.reason


def test_the_owner_check_fails_closed():
    for owner in (None, "", 0, "0", "None", "  "):
        assert cmd("!voice join", author=OWNER, owner=owner).allowed is False, repr(owner)
        assert cmd("!voice join", author=None, owner=OWNER).allowed is False
        # status needs no owner
        assert cmd("!voice status", author=OTHER, owner=owner).allowed is True


def test_ids_compare_as_text_so_an_int_and_a_string_are_the_same_account():
    assert cmd("!voice join", author="1001", owner=1001).allowed
    assert cmd("!voice join", author=1001, owner="1001").allowed
    assert cmd("!voice join", author=" 1001 ", owner=1001).allowed
    assert not cmd("!voice join", author="10011", owner=1001).allowed


def test_non_text_is_not_a_command():
    for t in (None, 5, b"!voice join", ["!voice join"], object()):
        assert parse_owner_command(t, OWNER, OWNER) is None


def test_a_notice_she_posts_is_never_read_as_a_command():
    # her own join notice contains "!voice stop"; it must not parse as one
    assert parse_owner_command(notice_text(["A"], "B"), OWNER, OWNER) is None
    assert parse_owner_command(usage_text("B"), OWNER, OWNER) is None


def test_module_source_is_ascii_and_lf():
    import astra_voice.consent as m
    with open(m.__file__, "rb") as fh:
        data = fh.read()
    data.decode("ascii")
    assert b"\r" not in data
