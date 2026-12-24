"""The rule that refuses a reply repeating a secret: `repeats` and `header_secrets`."""

import json

import pytest

from vetlayer.echo import RUN, header_pieces, header_secrets, is_credential_header, repeats

# Built at run time from harmless pieces; no two 12-character runs of it are equal.
LONG = "q8Zr3vKx" + "m2Wc7NdJ" + "t5Bh9YpL" + "g4Fs6TeA" + "u1Vo0XiQ"
AWKWARD = 'ab"cd\\ef' + 'gh"ij\\kl' + "mn7"


def test_the_run_length_is_twelve():
    assert RUN == 12
    assert len(LONG) == 40


def test_an_empty_secret_matches_nothing():
    assert repeats("", "anything") is False
    assert repeats("") is False


def test_a_short_secret_matches_when_whole():
    assert repeats("abc123", "xx abc123 yy") is True
    assert repeats("abc123", "xx abc12 yy") is False
    assert repeats("a" * RUN, "b" + "a" * RUN) is True
    assert repeats("a" * RUN, "a" * (RUN - 1)) is False


def test_a_longer_secret_matches_on_any_twelve_run():
    secret = LONG[:13]
    assert repeats(secret, secret[1:]) is True
    assert repeats(secret, secret[:12]) is True
    assert repeats(secret, secret[2:]) is False


def test_a_middle_run_matches_and_eleven_do_not():
    assert repeats(LONG, "x " + LONG[14:26] + " y") is True
    assert repeats(LONG, "x " + LONG[14:25] + " y") is False
    assert repeats(LONG, LONG[:12]) is True
    assert repeats(LONG, LONG[-12:]) is True
    assert repeats(LONG, LONG[:11] + " " + LONG[-11:]) is False


def test_the_json_escaped_form_is_matched_whole_and_in_runs():
    escaped = json.dumps(AWKWARD)[1:-1]
    assert escaped != AWKWARD
    assert repeats(AWKWARD, f'{{"d": "{escaped}"}}') is True
    assert repeats(AWKWARD, escaped[3:15]) is True
    assert repeats(AWKWARD, escaped[3:14]) is False
    assert repeats('a"b\\c', json.dumps('a"b\\c')) is True


def test_a_match_is_exact_and_case_sensitive():
    assert repeats(LONG, LONG.swapcase()) is False
    assert repeats("abc123", "ABC123") is False


def test_any_one_of_several_texts_is_enough():
    assert repeats(LONG, "nothing", "also nothing", LONG[5:17]) is True
    assert repeats(LONG, "nothing", "also nothing") is False
    assert repeats(LONG) is False


def test_header_secrets_of_a_bare_value_and_a_scheme():
    assert header_secrets("abc123") == ["abc123"]
    assert header_secrets("Bearer abc123") == ["Bearer abc123", "abc123"]
    assert header_secrets("Basic dXNlcjpwYXNz") == ["Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"]
    assert header_secrets("Sentry-Bearer tok") == ["Sentry-Bearer tok", "tok"]
    assert header_secrets("Token tok") == ["Token tok", "tok"]


def test_header_secrets_edge_cases():
    assert header_secrets("") == []
    assert header_secrets("Bearer") == ["Bearer"]
    assert header_secrets("Bearer  abc123") == ["Bearer  abc123", "abc123"]
    # A first word with a digit is not a scheme name, so it is a secret too.
    assert header_secrets("v2 abc123") == ["v2 abc123", "v2", "abc123"]
    assert header_secrets("abc def") == ["abc def", "def"]
    assert header_secrets("x1 x1") == ["x1 x1", "x1"]
    assert header_secrets("Bearer Bearer") == ["Bearer Bearer", "Bearer"]


@pytest.mark.parametrize(
    "name",
    [
        "Authorization",
        "authorization",
        "AUTHORIZATION",
        "Proxy-Authorization",
        "pRoXy-AuThOrIzAtIoN",
        "Cookie",
        "COOKIE",
        "X-API-Key",
        "x-auth-mode",
        "Csrf-Token",
        "Client-Secret",
        "X-Password-Hint",
        "Authentication",
    ],
)
def test_these_header_names_are_always_checked(name):
    assert is_credential_header(name) is True


@pytest.mark.parametrize(
    "name", ["X-Api-Version", "Accept-Language", "User-Agent", "X-Request-Id", "X-Trace"]
)
def test_these_header_names_are_checked_by_value_length(name):
    assert is_credential_header(name) is False


def test_a_credential_header_checks_every_piece_short_ones_whole():
    assert header_pieces("Authorization", "Bearer abc") == ["Bearer abc", "abc"]
    assert header_pieces("X-API-Key", "k1") == ["k1"]
    assert header_pieces("Cookie", "a=1") == ["a=1"]
    assert header_pieces("Cookie", "") == []


def test_another_header_is_checked_only_from_twelve_characters_and_only_long_pieces():
    assert header_pieces("X-Api-Version", "2") == []
    assert header_pieces("X-Trace", "a" * (RUN - 1)) == []
    assert header_pieces("X-Trace", "a" * RUN) == ["a" * RUN]
    assert header_pieces("X-Trace", "short abcdefghijklmnop") == [
        "short abcdefghijklmnop",
        "abcdefghijklmnop",
    ]
    assert header_pieces("X-Trace", "abcdefghijkl mn") == ["abcdefghijkl mn"]
