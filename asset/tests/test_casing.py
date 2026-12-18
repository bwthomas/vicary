"""The casing measure behind ``common_lower_case_words``."""

from __future__ import annotations

from vicary_build import casing, lexicon


def test_a_contraction_is_one_word_so_dont_never_counts_as_don() -> None:
    lower, capital = casing.count(["I don't know. We met Don at noon and Don said hi."])
    assert lower["don't"] == 1 and lower["don"] == 0
    assert capital["don"] == 2


def test_only_a_mid_sentence_capital_counts() -> None:
    lower, capital = casing.count(['Laughter helps. "Tears came," she said: Hope won.'])
    assert capital == {}
    assert lower["she"] == 1


def test_a_lucky_zero_on_a_handful_of_uses_is_not_membership() -> None:
    assert not casing.is_member(4, 0, named=False)
    assert casing.is_member(12, 0, named=False)


def test_a_name_tier_word_needs_lower_case_to_truly_dominate() -> None:
    # Persuade + CLEAR counts of record (lower, mid-sentence capital).
    assert casing.is_member(35838, 30, named=True)       # will
    assert casing.is_member(1431, 6, named=True)         # hope
    assert not casing.is_member(138, 191, named=True)    # don
    assert not casing.is_member(17, 224, named=True)     # bob
    assert not casing.is_member(85, 4, named=True)       # faith: 4.5% capital
    assert casing.is_member(85, 4, named=False)          # ...which a plain word may carry


def test_the_shipped_list_answers_the_named_words() -> None:
    members = lexicon.load(lexicon.COMMON_LOWER_CASE)
    for word in ("will", "hope", "laughter", "tears", "instinct"):
        assert word in members
    for word in ("don", "bob", "iv", "gatsby", "horus"):
        assert word not in members
