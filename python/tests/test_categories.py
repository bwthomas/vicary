"""Detector categories (D2): every type on by default; skip, keep and the refusals."""

from __future__ import annotations

import pytest

from vicary import categories, config
from vicary.local_classifier import LocalNameClassifier, StudentIdentity
from vicary.placeholders import PLACEHOLDER_KINDS
from vicary.redaction import Redactor, build_redactor_if_enabled

JANE = StudentIdentity(first_name="Jane", last_name="Smith", school_name="Lincoln High")


def _mask(text: str, settings: dict[str, str], *, names: bool = False) -> str:
    modes = categories.resolve(settings)
    return LocalNameClassifier(JANE, candidates=names, detector_modes=modes).mask(text).text


def test_every_placeholder_kind_is_in_exactly_one_category() -> None:
    listed = [kind for kinds in categories.CATEGORIES.values() for kind in kinds]
    assert len(listed) == len(set(listed))
    assert set(listed) == set(PLACEHOLDER_KINDS)


def test_the_category_table_is_the_approved_one() -> None:
    # Literal on purpose: primitives.json is generated from this table, so the
    # ports cannot catch a Python slip; only the spec written out can.
    assert {k: set(v) for k, v in categories.CATEGORIES.items()} == {
        "people": {"NAME", "PERSON"},
        "contact": {"EMAIL", "PHONE"},
        "online": {"URL", "USERNAME", "IP_ADDRESS", "MAC_ADDRESS"},
        "location": {"ADDRESS", "ZIP_CODE", "LOCATION"},
        "identity": {"AGE", "DATE_OF_BIRTH", "US_SOCIAL_SECURITY_NUMBER",
                     "US_PASSPORT_NUMBER", "DRIVER_ID", "LICENSE_PLATE", "STUDENT_ID"},
        "finance": {"CREDIT_DEBIT_CARD_NUMBER", "CREDIT_DEBIT_CARD_CVV",
                    "CREDIT_DEBIT_CARD_EXPIRY", "US_BANK_ACCOUNT_NUMBER",
                    "US_BANK_ROUTING_NUMBER", "PIN",
                    "INTERNATIONAL_BANK_ACCOUNT_NUMBER"},
        "credentials": {"PASSWORD", "AWS_ACCESS_KEY", "AWS_SECRET_KEY"},
        "affiliation": {"ORGANIZATION", "SCHOOL"},
        "vehicle": {"VEHICLE_IDENTIFICATION_NUMBER"},
    }


def test_the_outbound_classifier_gets_the_modes_too() -> None:
    r = build_redactor_if_enabled(
        "guard-native", identity=JANE, names="identity", names_outbound="gazetteer",
        categories="contact=keep",
    )
    assert r is not None and r._outbound_classifier is not None
    assert "jane.smith@example.com" in r.redact_outbound("Email jane.smith@example.com today.").text


def test_default_is_every_type_on_and_matches_no_setting() -> None:
    modes = categories.resolve({})
    assert categories.all_on(modes)
    text = "Jane at jane@example.com, 555-123-4567, Lincoln High, age 14 years old."
    # Pinned, not just equal: both sides share one path, so equality alone proves little.
    golden = "{NAME_1} at {EMAIL_1}, {PHONE_1}, {SCHOOL_1}, age {AGE_1} years old."
    assert LocalNameClassifier(JANE).mask(text).text == golden
    assert _mask(text, {}) == golden


def test_type_overrides_its_category() -> None:
    modes = categories.resolve({"contact": "skip", "EMAIL": "keep"})
    assert modes["EMAIL"] == "keep"
    assert modes["PHONE"] == "skip"
    assert modes["URL"] == "on"


def test_skip_lets_another_pass_mask_the_text() -> None:
    # The email detector never ran, so the identity patterns reach its local part
    # (surname before given name: the claim order the patterns run in).
    assert _mask("Write to jane.smith@example.com today.", {"contact": "skip"}) == (
        "Write to {NAME_2}.{NAME_1}@example.com today."
    )


def test_keep_leaves_the_span_whole_and_unminted() -> None:
    result = LocalNameClassifier(
        JANE, detector_modes=categories.resolve({"contact": "keep"})
    ).mask("Write to jane.smith@example.com, Jane.")
    assert result.text == "Write to jane.smith@example.com, {NAME_1}."
    assert result.n_masked == 1
    assert "jane.smith@example.com" not in result.restore_map.values()


def test_a_kept_span_round_trips_inbound_and_outbound() -> None:
    # The kept email shifts no offset, so every span and the restore must still
    # point at the original text past it.
    r = build_redactor_if_enabled(
        "guard-native", identity=JANE, names="gazetteer", names_outbound="gazetteer",
        categories="contact=keep",
    )
    assert r is not None
    text = "Write to jane.smith@example.com now; Maria Lopez came with Jane."
    for result in (r.redact_inbound(text), r.redact_outbound(text)):
        assert result.text == "Write to jane.smith@example.com now; {NAME_2} came with {NAME_1}."
        restored = result.text
        for placeholder in sorted(result.restore_map, key=len, reverse=True):
            restored = restored.replace(placeholder, result.restore_map[placeholder])
        assert restored == text
        assert [text[s.orig_start:s.orig_end] for s in result.spans()] == ["Maria Lopez", "Jane"]
        new = [result.text[s.new_start:s.new_end] for s in result.spans()]
        assert new == ["{NAME_2}", "{NAME_1}"]


def test_keep_exempts_the_span_from_the_name_pass() -> None:
    # Without the exemption the name pass reads "Google" inside a kept URL.
    text = "See www.Google.com for it. Maria Lopez helped."
    out = _mask(text, {"online": "keep"}, names=True)
    assert "www.Google.com" in out
    assert "Maria Lopez" not in out


def test_names_after_a_kept_span_land_at_the_right_offset() -> None:
    text = "Mail jane.smith@example.com now; Maria Lopez and Carlos Ruiz came."
    out = _mask(text, {"contact": "keep"}, names=True)
    assert "jane.smith@example.com now; {NAME_" in out
    assert out.endswith(" came.")
    assert "Maria" not in out and "Carlos" not in out


def test_a_skipped_kind_drops_out_before_the_widest_wins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Generation can emit a span inside another (see the TEENAGE GIRL case). A
    # skipped organisation never ran, so the name inside it is the widest left;
    # a kept one still wins the overlap and is then left as written.
    from vicary import name_candidates as nc
    text = "Maria Lopez Industries hired me."
    monkeypatch.setattr(nc, "find_candidates", lambda *a, **k: [
        nc.Candidate("Maria Lopez Industries", 0, 22, "ORGANIZATION"),
        nc.Candidate("Maria Lopez", 0, 11, "NAME"),
    ])
    nobody = StudentIdentity()

    def run(settings: dict[str, str]) -> str:
        return LocalNameClassifier(
            nobody, candidates=True, detector_modes=categories.resolve(settings)
        ).mask(text).text

    assert run({}) == "{ORGANIZATION_1} hired me."
    assert run({"affiliation": "skip"}) == "{NAME_1} Industries hired me."
    assert run({"ORGANIZATION": "keep"}) == text


def test_people_skip_turns_the_name_pass_off() -> None:
    text = "Maria Lopez and Jane met."
    assert _mask(text, {"people": "skip", "location": "skip", "affiliation": "skip"},
                 names=True) == text


def test_redactor_reads_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(config.CATEGORIES_ENV_VAR, "contact=keep")
    r = Redactor(local=True, identity=JANE)
    assert r.redact_inbound("jane@example.com").text == "jane@example.com"


def test_call_site_beats_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(config.CATEGORIES_ENV_VAR, "contact=keep")
    r = Redactor(local=True, identity=JANE, categories={})
    assert r.redact_inbound("jane@example.com").text == "{EMAIL_1}"


@pytest.mark.parametrize("settings", [
    {"contct": "skip"}, {"contact": "off"}, {"email": "keep"}, "contact",
])
def test_a_bad_setting_is_refused(settings: object) -> None:
    with pytest.raises(ValueError):
        Redactor(local=True, categories=settings)  # type: ignore[arg-type]


def test_guard_bedrock_refuses_a_switched_off_category() -> None:
    with pytest.raises(ValueError, match="guard-native"):
        Redactor(client=object(), categories={"contact": "skip"})  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="guard-native"):
        build_redactor_if_enabled("stub", categories="people=keep")


def test_guard_bedrock_accepts_the_default() -> None:
    assert Redactor(client=object(), guardrail_id="g", categories={"contact": "on"}) is not None  # type: ignore[arg-type]


def test_a_mapping_with_skip_is_accepted_and_values_ignore_case() -> None:
    r = Redactor(local=True, identity=JANE, categories={"contact": "SKIP"})
    assert r.redact_inbound("bob@example.com").text == "bob@example.com"


def test_a_repeated_key_is_refused() -> None:
    with pytest.raises(ValueError, match="contact"):
        Redactor(local=True, categories="contact=skip,contact=keep")


def test_a_parse_error_names_where_the_string_came_from(monkeypatch: pytest.MonkeyPatch) -> None:
    for bad in ("contact=skip,contact=keep", "contact"):
        with pytest.raises(ValueError, match=r"^categories ") as e:
            Redactor(local=True, categories=bad)
        assert config.CATEGORIES_ENV_VAR not in str(e.value)
        monkeypatch.setenv(config.CATEGORIES_ENV_VAR, bad)
        with pytest.raises(ValueError, match=rf"^{config.CATEGORIES_ENV_VAR} "):
            Redactor(local=True)


@pytest.mark.parametrize("modes", [{"EMIAL": "skip"}, {"EMAIL": "of"}])
def test_the_classifier_refuses_a_bad_resolved_mode(modes: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        LocalNameClassifier(JANE, detector_modes=modes)


@pytest.mark.parametrize("settings", [["contact=skip"], 7])
def test_a_non_mapping_is_refused(settings: object) -> None:
    with pytest.raises(ValueError):
        Redactor(local=True, categories=settings)  # type: ignore[arg-type]


def test_an_unknown_name_lists_the_valid_categories_and_types() -> None:
    with pytest.raises(ValueError) as e:
        Redactor(local=True, categories="contct=skip")
    assert "vehicle" in str(e.value) and "INTERNATIONAL_BANK_ACCOUNT_NUMBER" in str(e.value)


@pytest.mark.parametrize("mode", ["skip", "keep"])
def test_location_alone_leaves_place_names_to_the_name_pass(mode: str) -> None:
    text = "We toured Springfield."
    # people stays on, so the name pass still masks the place as a name.
    assert _mask(text, {}, names=True) == "We toured {NAME_1}."
    assert _mask(text, {"location": mode}, names=True) == "We toured {NAME_1}."


def test_iban_and_vin_follow_their_type_and_category() -> None:
    iban, vin = "GB82WEST12345698765432", "1M8GDM9AXKP042788"
    text = f"Pay {iban}, car {vin}."
    i, v = "{INTERNATIONAL_BANK_ACCOUNT_NUMBER_1}", "{VEHICLE_IDENTIFICATION_NUMBER_1}"
    assert _mask(text, {}) == f"Pay {i}, car {v}."
    assert _mask(text, {"finance": "skip"}) == f"Pay {iban}, car {v}."
    assert _mask(text, {"vehicle": "keep"}) == f"Pay {i}, car {vin}."
    assert _mask(text, {"vehicle": "skip", "INTERNATIONAL_BANK_ACCOUNT_NUMBER": "keep"}) == text


def test_the_guardrail_masks_the_checksum_types_guard_native_does() -> None:
    from vicary.bedrock.guardrail import PII_ENTITIES, sensitive_information_policy
    sent = {e["type"] for e in sensitive_information_policy()["piiEntitiesConfig"]}
    assert sent == set(PII_ENTITIES)
    checksum = {"INTERNATIONAL_BANK_ACCOUNT_NUMBER", "VEHICLE_IDENTIFICATION_NUMBER"}
    assert checksum <= set(PII_ENTITIES)
    assert set(PII_ENTITIES) <= set(PLACEHOLDER_KINDS)


def test_a_failed_checksum_is_not_masked() -> None:
    text = "Pay GB83WEST12345698765432, car 1M8GDM9A1KP042788."
    assert _mask(text, {}) == text


def test_stub_refusal_names_stub_and_guard_bedrock_names_itself() -> None:
    with pytest.raises(ValueError, match="stub") as e:
        build_redactor_if_enabled("stub", categories="people=keep")
    assert "guard-bedrock" not in str(e.value)
    with pytest.raises(ValueError, match="guard-bedrock"):
        build_redactor_if_enabled("guard-bedrock", client=object(), categories="people=keep")


@pytest.mark.parametrize("kwargs", [
    {"lists": {"works": ["Crimson Zorblax"]}},
    {"candidate_source": lambda text: []},
])
def test_the_sibling_refusals_name_the_mode_asked_for(kwargs: dict) -> None:
    with pytest.raises(ValueError, match="stub") as e:
        build_redactor_if_enabled("stub", **kwargs)
    assert "guard-bedrock" not in str(e.value)
