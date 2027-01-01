"""Swappable word lists (D3): extend or replace each of the ten, scoped per Redactor."""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
from pathlib import Path

import pytest

from vicary import config, gazetteer, lists, name_candidates
from vicary.eval.conformance import PRIMITIVE_LIST_QUESTIONS, PRIMITIVE_LIST_REFUSALS
from vicary.local_classifier import StudentIdentity
from vicary.redaction import Redactor, build_redactor_if_enabled, render_adlib

JANE = StudentIdentity(first_name="Jane", last_name="Smith", school_name="Lincoln High")
WORK = "I loved Crimson Zorblax so much."


def _redactor(settings=None) -> Redactor:
    redactor = build_redactor_if_enabled("guard-native", identity=JANE, lists=settings)
    assert redactor is not None
    return redactor


def _inbound(text: str, settings=None) -> str:
    return _redactor(settings).redact_inbound(text).text


@pytest.fixture(autouse=True)
def _no_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(config.LISTS_ENV_VAR, raising=False)


def test_the_twelve_names_are_the_approved_ones() -> None:
    # Literal on purpose: primitives.json is generated from lists.NAMES.
    assert set(lists.NAMES) == {
        "given_names", "honorifics", "works", "notable_people", "literary", "places",
        "demonyms", "settlements", "stop_words_never_capitalised",
        "stop_words_sometimes_capitalised", "words_beside_a_name", "words_before_a_landmark",
    }


def test_no_setting_is_the_bundled_lists() -> None:
    assert lists.resolve(None) is None
    assert lists.resolve({}) is None
    assert _redactor().word_lists is None


def test_every_conformance_case_but_the_no_ops_moves_the_output() -> None:
    # The no-ops: nothing set, an empty extension, an extension already bundled.
    unmoved = [i for i, (text, settings) in enumerate(PRIMITIVE_LIST_QUESTIONS)
               if _inbound(text, settings) == _inbound(text)]
    assert unmoved == [0, 1, len(PRIMITIVE_LIST_QUESTIONS) - 1]
    named = {name for _, settings in PRIMITIVE_LIST_QUESTIONS for name in settings}
    assert named == set(lists.NAMES)


def test_every_conformance_case_matches_the_shared_list_byte_for_byte() -> None:
    path = Path(__file__).resolve().parents[2] / "conformance" / "primitives.json"
    spec = json.loads(path.read_text(encoding="utf-8"))["swappable_lists"]
    assert spec["identity"] == {"first_name": JANE.first_name, "last_name": JANE.last_name,
                                "school_name": JANE.school_name}
    assert len(spec["cases"]) == len(PRIMITIVE_LIST_QUESTIONS)
    for case in spec["cases"]:
        result = _redactor(case["lists"]).redact_inbound(case["text"])
        got = (result.text, dict(result.restore_map))
        assert got == (case["masked"], case["restore_map"]), case


def test_a_swapped_honorific_list_decides_what_trim_keeps() -> None:
    from vicary.name_candidates import _trim

    # "Mrs." is a stop word kept only as an honorific; "My" is a stop word that isn't one.
    assert _trim(["Mrs.", "Okonkwo"]) == [["Mrs.", "Okonkwo"]]
    assert _trim(["My", "Okonkwo"]) == [["Okonkwo"]]
    with lists.use(lists.resolve({"honorifics": {"replace": []}})):
        assert _trim(["Mrs.", "Okonkwo"]) == [["Okonkwo"]]
    with lists.use(lists.resolve({"honorifics": ["My"]})):
        assert _trim(["My", "Okonkwo"]) == [["My", "Okonkwo"]]


def test_title_heads_and_prefixes_rederive_from_swapped_works() -> None:
    title = "Zorblax Quentaro Odyssey"
    assert "zorblax" not in gazetteer.load().title_heads
    assert "harry" in gazetteer.load().title_heads
    with lists.use(lists.resolve({"works": [title]})):
        swapped = gazetteer.load()
        assert "zorblax" in swapped.title_heads and "harry" in swapped.title_heads
        assert swapped.is_title_prefix("zorblax quentaro")
    with lists.use(lists.resolve({"works": {"replace": [title]}})):
        swapped = gazetteer.load()
        assert swapped.title_heads == {"zorblax"}
        assert swapped.title_prefixes >= {"zorblax", "zorblax quentaro"}
        assert not swapped.is_title_prefix("harry potter")
    assert "zorblax" not in gazetteer.load().title_heads


def test_extend_keeps_a_work_and_replace_drops_the_bundled_one() -> None:
    assert _inbound(WORK) == "I loved {NAME_1} so much."
    assert _inbound(WORK, {"works": ["Crimson Zorblax"]}) == WORK
    potter = "Harry Potter taught me about friendship."
    assert _inbound(potter) == potter
    assert _inbound(potter, {"works": {"replace": []}}) == "{NAME_1} taught me about friendship."
    assert _inbound(potter, {"works": {"replace": ["Crimson Zorblax"]}}) != potter


def test_replacing_given_names_drops_the_corroboration_increment_too() -> None:
    # "aadam" is in the corroboration increment only, so only the swap can drop it.
    bundled = gazetteer.load()
    assert "aadam" in bundled.given_corroboration and "aadam" not in bundled.given
    assert gazetteer.vouches_for_a_given_name_in_corroboration("aadam")
    with lists.use(lists.resolve({"given_names": ["zorblax"]})):
        assert gazetteer.vouches_for_a_given_name_in_corroboration("aadam")
    with lists.use(lists.resolve({"given_names": {"replace": ["zorblax"]}})):
        assert gazetteer.is_common_given_name("zorblax")
        assert not gazetteer.is_common_given_name("terrence")
        assert not gazetteer.vouches_for_a_given_name_in_corroboration("aadam")


@pytest.mark.parametrize("settings", PRIMITIVE_LIST_REFUSALS)
def test_a_setting_that_could_never_match_is_refused(settings) -> None:
    with pytest.raises(ValueError):
        lists.resolve(settings)
    with pytest.raises(ValueError):
        build_redactor_if_enabled("guard-native", identity=JANE, lists=settings)


def test_identical_settings_share_one_compiled_set() -> None:
    a = lists.resolve({"works": ["Crimson Zorblax", "Blue Quentaro"]})
    b = lists.resolve({"works": ["blue quentaro", "Crimson Zorblax", "Crimson Zorblax"]})
    assert a is b
    assert a is not lists.resolve({"works": {"replace": ["Crimson Zorblax", "Blue Quentaro"]}})


def test_scope_is_the_redactor_never_the_process() -> None:
    swapped = _redactor({"works": ["Crimson Zorblax"]})
    plain = _redactor()
    assert swapped.redact_inbound(WORK).text == WORK
    assert plain.redact_inbound(WORK).text != WORK
    # Nothing leaks past the call: module lookups read the bundled lists again.
    assert lists.active() is None
    assert not gazetteer.is_title("Crimson Zorblax")
    assert swapped.redact_inbound(WORK).text == WORK


def test_threads_do_not_see_each_others_lists() -> None:
    swapped = _redactor({"works": ["Crimson Zorblax"]})
    plain = _redactor()
    barrier = threading.Barrier(2)
    out: dict[str, list[str]] = {"swapped": [], "plain": []}

    def run(name: str, redactor: Redactor) -> None:
        barrier.wait()
        for _ in range(50):
            out[name].append(redactor.redact_inbound(WORK).text)

    threads = [threading.Thread(target=run, args=("swapped", swapped)),
               threading.Thread(target=run, args=("plain", plain))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert set(out["swapped"]) == {WORK}
    assert set(out["plain"]) == {"I loved {NAME_1} so much."}


def test_outbound_and_batch_and_carried_keeps_read_the_lists() -> None:
    swapped = _redactor({"works": ["Crimson Zorblax"]})
    assert swapped.redact_outbound(WORK).text == WORK
    masked, _, _ = swapped.redact_outbound_batch([WORK, "Hi."])
    assert masked[0] == WORK
    essay = "Crimson Zorblax Quentaro wrote it. Quentaro was right."
    with_people = _redactor({"notable_people": ["Crimson Zorblax Quentaro"]})
    assert "quentaro" in {t.lower() for t in with_people.carried_keeps(essay)}
    assert "quentaro" not in {t.lower() for t in _redactor().carried_keeps(essay)}


def test_adlib_never_invents_a_swapped_stop_word(monkeypatch: pytest.MonkeyPatch) -> None:
    import vicary.redaction as redaction

    seen: list[frozenset[str]] = []
    real = redaction.invent

    def spy(*args, **kwargs):
        seen.append(kwargs["stop_words"])
        return real(*args, **kwargs)

    monkeypatch.setattr(redaction, "invent", spy)
    redactor = build_redactor_if_enabled("guard-native", identity=JANE, render="adlib",
                                         lists={"stop_words_never_capitalised": ["zorblax"]})
    assert redactor is not None
    redactor.redact_inbound("My friend Okafor came over.")
    assert seen and "zorblax" in seen[0]


def _stand_in(rendered: str) -> str:
    match = re.fullmatch(r"My friend (.+) came over\.", rendered)
    assert match is not None, rendered
    return match.group(1)


def test_render_adlib_on_its_own_reads_its_lists_option_then_the_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = "My friend Okafor came over."
    placeholders = _redactor().redact_inbound(text)
    bundled = render_adlib(placeholders, text).text
    # Make the bundled stand-in a stop word: any reader of the swap must pick another.
    swap = {"stop_words_never_capitalised": [_stand_in(bundled).lower()]}
    assert render_adlib(placeholders, text, lists=swap).text != bundled
    assert render_adlib(placeholders, text, lists=lists.resolve(swap)).text != bundled
    settings = tmp_path / "lists.json"
    settings.write_text(json.dumps(swap), encoding="utf-8")
    monkeypatch.setenv(config.LISTS_ENV_VAR, str(settings))
    assert render_adlib(placeholders, text).text != bundled
    # lists={} beats the variable, called on its own or through a redactor.
    assert render_adlib(placeholders, text, lists={}).text == bundled
    opted_out = build_redactor_if_enabled("guard-native", identity=JANE, render="adlib", lists={})
    assert opted_out is not None
    assert opted_out.redact_inbound(text).text == bundled


def test_a_redactor_built_without_the_variable_stays_bundled_when_it_is_set_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = "My friend Okafor came over."
    built = build_redactor_if_enabled("guard-native", identity=JANE, render="adlib")
    assert built is not None
    bundled = built.redact_inbound(text).text
    settings = tmp_path / "lists.json"
    settings.write_text(json.dumps(
        {"stop_words_never_capitalised": [_stand_in(bundled).lower()]}), encoding="utf-8")
    monkeypatch.setenv(config.LISTS_ENV_VAR, str(settings))
    # The variable is read at construction; its adlib render must not pick it up afterwards.
    assert built.redact_inbound(text).text == bundled
    late = build_redactor_if_enabled("guard-native", identity=JANE, render="adlib")
    assert late is not None
    assert late.redact_inbound(text).text != bundled


def test_swapped_given_names_and_notable_people_decide_the_stand_in() -> None:
    # A lone name the given-name tier lacks is a surname; listed, it draws a given name.
    lone = "My friend Okafor came over."
    placeholders = _redactor().redact_inbound(lone)
    bundled = render_adlib(placeholders, lone).text
    assert render_adlib(placeholders, lone, lists={"given_names": ["okafor"]}).text != bundled
    # A stand-in pair the notable list names is re-drawn.
    pair = "My friend Maria Okafor came over."
    placeholders = _redactor().redact_inbound(pair)
    bundled = render_adlib(placeholders, pair).text
    notable = {"notable_people": [_stand_in(bundled)]}
    assert render_adlib(placeholders, pair, lists=notable).text != bundled


def test_render_adlib_with_lists_unset_reads_the_callers_use_scope() -> None:
    pair = "My friend Maria Okafor came over."
    placeholders = _redactor().redact_inbound(pair)
    bundled = render_adlib(placeholders, pair).text
    with lists.use(lists.resolve({"notable_people": [_stand_in(bundled)]})):
        assert render_adlib(placeholders, pair).text != bundled
        assert render_adlib(placeholders, pair, lists={}).text == bundled


def test_render_adlib_restores_the_list_scope_when_invent_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vicary.redaction as redaction

    text = "My friend Okafor came over."
    placeholders = _redactor().redact_inbound(text)

    def boom(*args, **kwargs):
        raise RuntimeError("invent failed")

    monkeypatch.setattr(redaction, "invent", boom)
    outer = lists.resolve({"given_names": ["okafor"]})
    with lists.use(outer):
        with pytest.raises(RuntimeError, match="invent failed"):
            render_adlib(placeholders, text, lists={"stop_words_never_capitalised": ["zorblax"]})
        assert lists.active() is outer
    with pytest.raises(RuntimeError, match="invent failed"):
        render_adlib(placeholders, text, lists={"given_names": ["okafor"]})
    assert lists.active() is None


def test_a_path_extends_and_replace_takes_a_path(tmp_path: Path) -> None:
    works = tmp_path / "works.txt"
    works.write_text("# a class's reading list\n\nCrimson Zorblax\n", encoding="utf-8")
    assert _inbound(WORK, {"works": works}) == WORK
    assert _inbound(WORK, {"works": str(works)}) == WORK
    potter = "Harry Potter taught me about friendship."
    assert _inbound(potter, {"works": {"replace": works}}) == "{NAME_1} taught me about friendship."
    with pytest.raises(ValueError, match="cannot read"):
        lists.resolve({"works": tmp_path / "missing.txt"})


def test_entries_sort_by_code_point_so_an_astral_letter_follows_a_fullwidth_one() -> None:
    # The TS port once sorted by UTF-16 code unit; the canonical key must match across ports.
    assert lists.parse({"stop_words_never_capitalised": ["\U0001D433", "\uFF5A"]}) == (
        ("stop_words_never_capitalised", "extend", ("\uFF5A", "\U0001D433")),
    )


def test_comment_lines_are_skipped_not_read_as_entries(tmp_path: Path) -> None:
    # Read as an entry, "# Harry Potter" would fold to "harry potter".
    works = tmp_path / "works.txt"
    works.write_text("# Harry Potter\n#\n\nCrimson Zorblax\n", encoding="utf-8")
    assert lists.parse({"works": works}) == (("works", "extend", ("crimson zorblax",)),)


def test_env_names_a_json_file_and_the_call_site_wins(tmp_path: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "works.txt").write_text("Crimson Zorblax\n", encoding="utf-8")
    settings = tmp_path / "lists.json"
    # A relative path inside the file resolves beside it, not against the cwd.
    settings.write_text(json.dumps({"works": "works.txt"}), encoding="utf-8")
    monkeypatch.setenv(config.LISTS_ENV_VAR, str(settings))
    assert _inbound(WORK) == WORK
    assert _inbound(WORK, {"literary": ["Zorblax"]}) != WORK
    monkeypatch.setenv(config.LISTS_ENV_VAR, str(tmp_path / "absent.json"))
    with pytest.raises(ValueError, match=config.LISTS_ENV_VAR):
        _redactor()


def test_env_path_relative_follows_the_cwd_and_a_symlink_reads_beside_the_link(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, work in (("a", "Crimson Zorblax"), ("b", "Azure Quuxlebox")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "works.txt").write_text(f"{work}\n", encoding="utf-8")
        settings = json.dumps({"works": "works.txt"})
        (tmp_path / name / "lists.json").write_text(settings, encoding="utf-8")
        # Same sizes and mtimes in both dirs, so only the path can tell them apart.
        for file in (tmp_path / name).iterdir():
            os.utime(file, (1_700_000_000, 1_700_000_000))
    crimson = lists.resolve({"works": ["Crimson Zorblax"]}).key
    azure = lists.resolve({"works": ["Azure Quuxlebox"]}).key
    # A relative variable is read against the cwd at each call, never a memo of the first one.
    monkeypatch.setenv(config.LISTS_ENV_VAR, "lists.json")
    monkeypatch.chdir(tmp_path / "a")
    assert lists.resolve().key == crimson
    monkeypatch.chdir(tmp_path / "b")
    assert lists.resolve().key == azure
    # A symlinked JSON names its list files beside the link, as in Ruby and TypeScript.
    (tmp_path / "link").mkdir()
    (tmp_path / "link" / "works.txt").write_text("Azure Quuxlebox\n", encoding="utf-8")
    (tmp_path / "link" / "lists.json").symlink_to(tmp_path / "a" / "lists.json")
    monkeypatch.setenv(config.LISTS_ENV_VAR, str(tmp_path / "link" / "lists.json"))
    assert lists.resolve().key == azure


def test_the_env_memo_skips_an_unchanged_stamp_and_sees_an_edited_list_file_it_names(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = tmp_path / "lists.json"
    (tmp_path / "works.txt").write_text("Crimson Zorblax\n", encoding="utf-8")
    file.write_text(json.dumps({"works": "works.txt"}), encoding="utf-8")
    os.utime(file, (1_700_000_000, 1_700_000_000))
    monkeypatch.setenv(config.LISTS_ENV_VAR, str(file))
    first = lists.resolve()
    # Same size and mtime: the memo answers without reading, so the missing file is never opened.
    file.write_text(json.dumps({"works": "works.zzz"}), encoding="utf-8")
    os.utime(file, (1_700_000_000, 1_700_000_000))
    assert lists.resolve() is first
    file.write_text(json.dumps({"works": "works.txt"}), encoding="utf-8")
    os.utime(file, (1_700_000_000, 1_700_000_000))
    (tmp_path / "works.txt").write_text("Crimson Zorblax\nZorblax Prime Two\n", encoding="utf-8")
    assert lists.resolve() is not first
    assert _inbound("I loved Zorblax Prime Two.") == "I loved Zorblax Prime Two."


def test_an_edit_that_lands_while_the_env_file_is_being_read_is_seen_on_the_next_call(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = tmp_path / "lists.json"
    file.write_text(json.dumps({"works": ["Crimson Zorblax"]}), encoding="utf-8")
    os.utime(file, (1_700_000_000, 1_700_000_000))
    monkeypatch.setenv(config.LISTS_ENV_VAR, str(file))
    decode = lists._decode
    pending = [True]

    def rewrite_after_reading(raw: bytes) -> str:
        # The file is rewritten just after its old content is read, before resolve returns.
        if pending[0]:
            pending[0] = False
            file.write_text(json.dumps({"works": ["Zorblax Prime Two"]}), encoding="utf-8")
            os.utime(file, (1_700_000_100, 1_700_000_100))
        return decode(raw)

    monkeypatch.setattr(lists, "_decode", rewrite_after_reading)
    first = lists.resolve()
    assert not pending[0]
    assert lists.resolve() is not first
    assert lists.resolve().key == lists.resolve({"works": ["Zorblax Prime Two"]}).key


def test_guard_bedrock_and_stub_refuse_swapped_lists() -> None:
    with pytest.raises(ValueError, match="guard-native"):
        Redactor(simulate=True, lists={"works": ["Crimson Zorblax"]})
    assert Redactor(simulate=True, lists={}).word_lists is None


def _env_lists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = tmp_path / "lists.json"
    settings.write_text(json.dumps({"works": ["Crimson Zorblax"]}), encoding="utf-8")
    monkeypatch.setenv(config.LISTS_ENV_VAR, str(settings))


def test_vicary_lists_set_process_wide_refuses_stub_and_guard_bedrock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Ruling 12-18: the variable counts as lists set, as D2's categories do.
    _env_lists(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="stub does not read them"):
        Redactor(simulate=True)
    with pytest.raises(ValueError, match="guard-bedrock does not read them"):
        Redactor()
    # lists={} is the call site's way out.
    assert Redactor(simulate=True, lists={}).word_lists is None


def test_empty_lists_at_the_call_site_beat_the_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env_lists(tmp_path, monkeypatch)
    assert _inbound(WORK) == WORK
    assert _inbound(WORK, {}) == "I loved {NAME_1} so much."


def test_use_nests_and_restores_the_outer_set() -> None:
    outer = lists.resolve({"works": ["Crimson Zorblax"]})
    inner = lists.resolve({"works": ["Blue Quentaro"]})
    with lists.use(outer):
        with lists.use(inner):
            assert lists.active() is inner
            with lists.use(None):
                assert lists.active() is None
            assert lists.active() is inner
        assert lists.active() is outer
    assert lists.active() is None


def test_asyncio_tasks_do_not_see_each_others_lists() -> None:
    swapped = lists.resolve({"works": ["Crimson Zorblax"]})

    async def read(list_set, entered: asyncio.Event, other: asyncio.Event) -> object:
        with lists.use(list_set):
            entered.set()
            await other.wait()  # both tasks are inside use() at once
            return lists.active()

    async def main() -> tuple[object, object]:
        a, b = asyncio.Event(), asyncio.Event()
        return tuple(await asyncio.gather(read(swapped, a, b), read(None, b, a)))

    assert asyncio.run(main()) == (swapped, None)
    assert lists.active() is None


def test_an_empty_honorific_list_still_finds_names() -> None:
    swapped = lists.resolve({"honorifics": {"replace": []}})
    assert swapped is not None
    assert swapped.candidate_re.pattern != name_candidates._CANDIDATE_RE.pattern
    assert _inbound("I asked Dr. Okafor for help.", {"honorifics": {"replace": []}}) \
        == "I asked Dr. {NAME_1} for help."


@pytest.mark.parametrize("entry", ["hon", "Hon.", "HON", " hon. "])
def test_an_honorific_keys_capitalised_whatever_its_case_or_stop(entry: str) -> None:
    assert lists.resolve({"honorifics": {"replace": [entry]}}).honorifics == ("Hon",)
    masked = _inbound("I asked Hon. Okafor and then hon Okafor left.", {"honorifics": [entry]})
    assert re.match(r"I asked \{NAME_\d\} and then hon \{NAME_\d\} left\.$", masked), masked


def test_a_list_file_saved_with_a_bom_reads_as_without(tmp_path: Path) -> None:
    plain, bom = tmp_path / "plain.txt", tmp_path / "bom.txt"
    plain.write_text("# reading list\nCrimson Zorblax\n", encoding="utf-8")
    bom.write_text("# reading list\nCrimson Zorblax\n", encoding="utf-8-sig")
    assert lists.parse({"works": str(bom)}) == lists.parse({"works": str(plain)})
    honorifics = tmp_path / "titles.txt"
    honorifics.write_text("Hon\n", encoding="utf-8-sig")
    assert lists.resolve({"honorifics": {"replace": str(honorifics)}}).honorifics == ("Hon",)


def test_the_cache_keeps_only_the_most_recent_settings() -> None:
    first = lists.resolve({"works": ["Zorblax Prime 0"]})
    for n in range(1, lists.CACHE_LIMIT + 1):
        lists.resolve({"works": [f"Zorblax Prime {n}"]})
    assert len(lists._cache) <= lists.CACHE_LIMIT
    assert lists.resolve({"works": ["Zorblax Prime 0"]}) is not first


def test_a_mixed_case_honorific_keeps_its_case() -> None:
    assert lists.resolve({"honorifics": {"replace": ["PhD"]}}).honorifics == ("PhD",)
    redacted = _inbound("I asked PhD. Okafor today.", {"honorifics": ["PhD"]})
    assert redacted == "I asked {NAME_1} today."


def _numeric_settings() -> dict[str, list[dict[str, object]]]:
    path = Path(__file__).resolve().parents[2] / "conformance" / "primitives.json"
    return json.loads(path.read_text(encoding="utf-8"))["numeric_settings"]


def test_each_numeric_option_rounds_warns_and_refuses_what_the_shared_list_says(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from vicary.name_candidates import check_literary_cue_window, mask_candidates
    from vicary.sources import check_association_settings

    def proximity(value: object) -> object:
        settings = check_association_settings({"social": {"proximity": value}})[0]
        return settings["social"]["proximity"]

    spec = _numeric_settings()
    pairs = (
        (spec["proximity"], proximity),
        (spec["literary_cue_window"], check_literary_cue_window),
    )
    for rows, check in pairs:
        for row in rows:
            caplog.clear()
            if row["accepted"]:
                with caplog.at_level("WARNING"):
                    assert check(row["value"]) == row["rounded"], row
                assert bool(caplog.records) == row["warns"], row
            else:
                with pytest.raises(ValueError):
                    check(row["value"])
    for row in spec["literary_cue_window"]:
        if row["accepted"]:
            mask_candidates("Thor left.", literary_cue_window=row["value"])  # type: ignore[arg-type]
    # Not JSON, so pinned here.
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError):
            mask_candidates("Thor left.", literary_cue_window=bad)
        with pytest.raises(ValueError):
            proximity(bad)
    # Half rounds away from zero, and the warning names the option and both values.
    caplog.clear()
    with caplog.at_level("WARNING"):
        assert check_literary_cue_window(2.5) == 3
    assert "literary_cue_window is not a whole number (2.5); using 3" in caplog.text


def test_the_gazetteer_fold_matches_the_shared_list() -> None:
    from vicary import gazetteer

    path = Path(__file__).resolve().parents[2] / "conformance" / "primitives.json"
    for name, key in json.loads(path.read_text(encoding="utf-8"))["gazetteer_normalize"]:
        assert gazetteer.normalize(name) == key, name


def test_invalid_utf8_names_the_variable_the_file_and_the_byte(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = Path(__file__).resolve().parents[2] / "conformance" / "primitives.json"
    rows = json.loads(path.read_text(encoding="utf-8"))["swappable_lists"]["utf8_files"]
    assert any(row["bad_byte"] is None for row in rows) and any(row["bad_byte"] for row in rows)
    for row in rows:
        raw = bytes.fromhex(row["hex"])
        if row["bad_byte"] is None:
            assert lists._decode(raw) == raw.decode("utf-8-sig")
            continue
        with pytest.raises(ValueError, match=f"invalid UTF-8 at byte {row['bad_byte']}$"):
            lists._decode(raw)
    works = tmp_path / "works.txt"
    works.write_bytes(b"\xef\xbb\xbfCrimson Zorblax\n\xff\n")
    said = rf"list works: cannot read word list {works}: invalid UTF-8 at byte 19$"
    with pytest.raises(ValueError, match=said):
        lists.resolve({"works": works})
    settings = tmp_path / "lists.json"
    settings.write_text(json.dumps({"works": "works.txt"}), encoding="utf-8")
    monkeypatch.setenv(config.LISTS_ENV_VAR, str(settings))
    env = f"{config.LISTS_ENV_VAR}={settings}"
    with pytest.raises(ValueError, match=rf"^{env}: list works: .*byte 19$"):
        lists.resolve()
    settings.write_bytes(b'{"works": ["\xff"]}')
    with pytest.raises(ValueError, match=rf"^{env}: invalid UTF-8 at byte 12$"):
        lists.resolve()


def test_one_sets_build_does_not_stall_another_sets_resolve(monkeypatch) -> None:
    """A slow first build of one list set leaves every other set's lookup free.

    Each set builds under its own lock, as Ruby's do; under the module lock a ~7 MB
    gazetteer copy held up every ``resolve`` and ``_compiled`` in the process.
    """
    slow = lists._compiled(lists.parse({"works": ["slow zorblax"]}))
    assert slow is not None
    started, release = threading.Event(), threading.Event()

    def build(_self):
        started.set()
        release.wait(5)
        return "built"

    monkeypatch.setattr(lists.ListSet, "_build_gazetteer", build)
    builder = threading.Thread(target=lambda: slow.gazetteer)
    builder.start()
    try:
        assert started.wait(5)
        done = threading.Event()
        other = threading.Thread(target=lambda: (
            lists._compiled(lists.parse({"works": ["fast zorblax"]})), done.set()))
        other.start()
        assert done.wait(2), "another set's _compiled waited on this set's build"
        other.join(5)
    finally:
        release.set()
        builder.join(5)
    assert slow.gazetteer == "built"
