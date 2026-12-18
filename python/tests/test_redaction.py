"""Unit tests for the config-gated redaction seam.

All tests use a faked Guardrails client — no live AWS calls.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from vicary.config import DEPLOY_ENV_VAR
from vicary.redaction import (
    GUARDRAIL_ID_ENV_VAR,
    GUARDRAIL_VERSION_ENV_VAR,
    MODE_GUARD_BEDROCK,
    MODE_GUARD_NATIVE,
    MODE_GUARDRAIL,
    MODE_LOCAL,
    MODE_OFF,
    MODE_STUB,
    REDACTION_ENV_VAR,
    Redactor,
    build_redactor_if_enabled,
    guardrail_version,
    redaction_enabled,
    redaction_mode,
)


def unnumber(text: str) -> str:
    """Strip placeholder indices, so a test asserts the KIND it actually means.

    ``{NAME_1}`` -> ``{NAME}``. Numbering identifies *which* entity; almost every
    test here is about *what* the entity was typed as, and hardcoding an index
    would make each one break whenever an unrelated span is added earlier in the
    document. The tests that are genuinely about numbering assert on the raw
    output instead.
    """
    from vicary.eval.fixture import placeholder_kind

    return re.sub(r"\{[A-Za-z_0-9]*\}", lambda m: placeholder_kind(m.group(0)), text)


class FakeGuardrailsClient:
    """Stand-in for ``boto3.client('bedrock-runtime')``.

    Replaces any substring in ``replacements`` with its mapped placeholder and
    reports ``GUARDRAIL_INTERVENED`` when it changed the text. Records calls so
    tests can assert on identifier/version/source wiring.

    **``anonymize_on`` mirrors a real Bedrock behaviour and defaults to matching
    it.** ``ANONYMIZE`` masks only when ``source="OUTPUT"``; on ``INPUT`` the
    service returns ``action=NONE`` with an empty ``outputs`` list and bills
    nothing, so the caller silently receives the ORIGINAL text. This fake used to
    mask on either source, which let ``test_inbound_masks_pii`` pass green for as
    long as ``redact_inbound`` was calling ``source="INPUT"`` and redacting
    exactly 0 of 75 known PII spans in production (verified 2026-08-04 against a
    live Guardrail; see ``vicary.eval.recall``). A fake that cannot reproduce
    the production failure is a green light with a comment on it.
    """

    def __init__(self, replacements: dict[str, str] | None = None, *,
                 anonymize_on: str = "OUTPUT") -> None:
        self.replacements = replacements or {}
        self.anonymize_on = anonymize_on
        self.calls: list[dict[str, Any]] = []

    def apply_guardrail(
        self,
        *,
        guardrailIdentifier: str,
        guardrailVersion: str,
        source: str,
        content: list[dict[str, Any]],
    ) -> dict[str, Any]:
        text = content[0]["text"]["text"]
        self.calls.append(
            {
                "id": guardrailIdentifier,
                "version": guardrailVersion,
                "source": source,
                "text": text,
            }
        )
        if source != self.anonymize_on:
            # What Bedrock really returns: policy evaluated, nothing masked,
            # nothing billed, no output to fall back from.
            return {"action": "NONE", "outputs": []}
        masked = text
        for needle, repl in self.replacements.items():
            masked = masked.replace(needle, repl)
        action = "GUARDRAIL_INTERVENED" if masked != text else "NONE"
        return {"action": action, "outputs": [{"text": masked}]}


# ---------------------------------------------------------------------------
# Config resolution — configurable-default principle.
# ---------------------------------------------------------------------------


def test_redaction_default_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(REDACTION_ENV_VAR, raising=False)
    assert redaction_enabled() is False


def test_redaction_env_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(REDACTION_ENV_VAR, "true")
    assert redaction_enabled() is True


def test_redaction_kwarg_overrides_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(REDACTION_ENV_VAR, "true")
    assert redaction_enabled(False) is False
    monkeypatch.setenv(REDACTION_ENV_VAR, "false")
    assert redaction_enabled(True) is True


@pytest.mark.parametrize(
    ("env_value", "expected"),
    [
        (None, MODE_OFF),
        ("", MODE_OFF),
        ("0", MODE_OFF),
        ("off", MODE_OFF),
        ("false", MODE_OFF),
        ("garbage", MODE_OFF),  # unrecognized → fail-safe off
        ("stub", MODE_STUB),
        ("simulate", MODE_STUB),
        # The generic "on" spellings now mean the free local classifier —
        # the production default since 2026-08-04. Bedrock is opt-in by name.
        ("1", MODE_GUARD_NATIVE),
        ("on", MODE_GUARD_NATIVE),
        ("guard-native", MODE_GUARD_NATIVE),
        ("local", MODE_GUARD_NATIVE),
        ("classifier", MODE_GUARD_NATIVE),
        ("guard-bedrock", MODE_GUARD_BEDROCK),
        ("guardrail", MODE_GUARD_BEDROCK),
        ("bedrock", MODE_GUARD_BEDROCK),
        ("aws", MODE_GUARD_BEDROCK),
    ],
)
def test_redaction_mode_from_env(
    monkeypatch: pytest.MonkeyPatch, env_value: str | None, expected: str
) -> None:
    if env_value is None:
        monkeypatch.delenv(REDACTION_ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(REDACTION_ENV_VAR, env_value)
    assert redaction_mode() == expected


def test_canonical_mode_names_and_old_constants() -> None:
    assert MODE_GUARD_NATIVE == "guard-native"
    assert MODE_GUARD_BEDROCK == "guard-bedrock"
    assert MODE_LOCAL == MODE_GUARD_NATIVE
    assert MODE_GUARDRAIL == MODE_GUARD_BEDROCK


@pytest.mark.parametrize(
    "old_name", ["1", "true", "yes", "on", "local", "classifier", "LOCAL", " Local "]
)
def test_every_old_native_name_still_resolves(
    monkeypatch: pytest.MonkeyPatch, old_name: str
) -> None:
    monkeypatch.setenv(REDACTION_ENV_VAR, old_name)
    assert redaction_mode() == "guard-native"
    assert redaction_mode(old_name) == "guard-native"


@pytest.mark.parametrize("old_name", ["guardrail", "bedrock", "aws", "Guardrail"])
def test_every_old_bedrock_name_still_resolves(
    monkeypatch: pytest.MonkeyPatch, old_name: str
) -> None:
    monkeypatch.setenv(REDACTION_ENV_VAR, old_name)
    assert redaction_mode() == "guard-bedrock"
    assert redaction_mode(old_name) == "guard-bedrock"


def test_old_and_new_mode_names_build_the_same_redactor() -> None:
    from vicary.redaction import build_redactor_if_enabled

    text = "My name is Jane Quill and my email is jane@example.com."
    new = build_redactor_if_enabled("guard-native", identity=None)
    old = build_redactor_if_enabled("local", identity=None)
    assert new is not None and old is not None
    assert new.redact_inbound(text) == old.redact_inbound(text)


def test_adlib_error_names_the_new_mode() -> None:
    from vicary.redaction import build_redactor_if_enabled

    with pytest.raises(ValueError, match="guard-native"):
        build_redactor_if_enabled("stub", render="adlib")


def test_redaction_mode_kwarg_overrides_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(REDACTION_ENV_VAR, "guard-bedrock")
    assert redaction_mode(False) == MODE_OFF
    assert redaction_mode("stub") == MODE_STUB
    assert redaction_mode(True) == MODE_GUARD_NATIVE
    assert redaction_mode("guard-bedrock") == MODE_GUARD_BEDROCK


def test_guardrail_version_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(GUARDRAIL_VERSION_ENV_VAR, raising=False)
    assert guardrail_version() == "DRAFT"


def test_guardrail_version_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(GUARDRAIL_VERSION_ENV_VAR, "3")
    assert guardrail_version() == "3"


# ---------------------------------------------------------------------------
# Builder gating + fail-closed.
# ---------------------------------------------------------------------------


def test_builder_returns_none_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(REDACTION_ENV_VAR, raising=False)
    assert build_redactor_if_enabled() is None


def test_builder_fails_closed_without_guardrail_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only GUARDRAIL mode needs a Guardrail; it still fails closed."""
    monkeypatch.setenv(REDACTION_ENV_VAR, "guard-bedrock")
    monkeypatch.delenv(GUARDRAIL_ID_ENV_VAR, raising=False)
    with pytest.raises(ValueError, match="no Bedrock Guardrail"):
        build_redactor_if_enabled()


def test_builder_returns_redactor_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(REDACTION_ENV_VAR, "guard-bedrock")
    monkeypatch.setenv(GUARDRAIL_ID_ENV_VAR, "gr-test-123")
    redactor = build_redactor_if_enabled(client=FakeGuardrailsClient())
    assert isinstance(redactor, Redactor)
    assert redactor.guardrail_id == "gr-test-123"


def test_local_mode_needs_no_guardrail_and_bills_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The point of the default: no resource, no AWS call, no spend."""
    monkeypatch.setenv(REDACTION_ENV_VAR, "guard-native")
    monkeypatch.delenv(GUARDRAIL_ID_ENV_VAR, raising=False)

    redactor = build_redactor_if_enabled()

    assert isinstance(redactor, Redactor)
    assert redactor.local
    result = redactor.redact_inbound("call (330) 555-0148 now")
    # Numbered, because masking has to be reversible; the assertion is about the
    # TYPE, so the index is stripped. See PlaceholderMinter.
    assert "{PHONE}" in unnumber(result.text)
    assert "{PHONE_1}" in result.text, "the shipped default must number"
    assert result.char_units == 0
    assert result.intervened


def test_local_mode_masks_the_supplied_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vicary.local_classifier import StudentIdentity

    monkeypatch.setenv(REDACTION_ENV_VAR, "guard-native")
    redactor = build_redactor_if_enabled(
        identity=StudentIdentity(first_name="Marguerite",
                                 last_name="Delacroix-Whitfield")
    )
    assert redactor is not None
    out = redactor.redact_inbound("Marguerite Delacroix-Whitfield wrote it.").text
    assert "Marguerite" not in out


# ---------------------------------------------------------------------------
# Redaction behavior — inbound / outbound, with a fake client.
# ---------------------------------------------------------------------------


def _redactor(client: FakeGuardrailsClient, version: str = "DRAFT") -> Redactor:
    return Redactor(guardrail_id="gr-x", version=version, client=client)


def test_inbound_masks_pii() -> None:
    client = FakeGuardrailsClient({"Jane Doe": "{NAME}"})
    result = _redactor(client).redact_inbound("Essay by Jane Doe about dogs.")
    assert result.text == "Essay by {NAME} about dogs."
    assert result.intervened is True
    # OUTPUT, on the INBOUND pass, deliberately: ANONYMIZE is OUTPUT-only, and
    # `source` is a mode selector on ApplyGuardrail rather than a statement about
    # which leg of our pipeline is calling.
    assert client.calls[0]["source"] == "OUTPUT"
    assert client.calls[0]["id"] == "gr-x"
    assert client.calls[0]["version"] == "DRAFT"


def test_guardrail_refuses_INPUT_rather_than_leak() -> None:
    """The production failure, now refused. ``ANONYMIZE`` is OUTPUT-only, so a
    call that asks for ``INPUT`` would mask nothing, bill nothing, and hand back
    the raw essay — indistinguishable from clean text at the call site.
    Measured live: 0 of 75 injected spans redacted on INPUT, 73 of 75 on OUTPUT;
    re-measured 2026-12-16 on l1eydgxinngu: NONE, 0 policy units.
    """
    essay = "Essay by Jane Doe about dogs."
    client = FakeGuardrailsClient({"Jane Doe": "{NAME}"})

    with pytest.raises(ValueError, match="source='OUTPUT'"):
        _redactor(client)._apply(essay, source="INPUT")
    assert client.calls == [], "refused before any billed call"

    # And the shipped call does mask it, on the same fake and the same text.
    assert _redactor(FakeGuardrailsClient({"Jane Doe": "{NAME}"})).redact_inbound(
        essay).text == "Essay by {NAME} about dogs."


def test_no_pii_passes_through_unchanged() -> None:
    client = FakeGuardrailsClient({"Jane Doe": "{NAME}"})
    result = _redactor(client).redact_inbound("An essay about the water cycle.")
    assert result.text == "An essay about the water cycle."
    assert result.intervened is False


def test_outbound_uses_output_source() -> None:
    client = FakeGuardrailsClient({"jane@x.com": "{EMAIL}"})
    result = _redactor(client).redact_outbound("Reach me at jane@x.com.")
    assert result.text == "Reach me at {EMAIL}."
    assert client.calls[0]["source"] == "OUTPUT"


def test_empty_text_skips_client_call() -> None:
    client = FakeGuardrailsClient()
    result = _redactor(client).redact_inbound("")
    assert result.text == ""
    assert result.char_units == 0
    assert client.calls == []


def test_char_units_ceil_per_1000() -> None:
    client = FakeGuardrailsClient()
    result = _redactor(client).redact_inbound("x" * 1500)
    assert result.char_units == 2  # ceil(1500/1000)


def test_version_threaded_through(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(GUARDRAIL_VERSION_ENV_VAR, "7")
    monkeypatch.setenv(GUARDRAIL_ID_ENV_VAR, "gr-y")
    client = FakeGuardrailsClient()
    redactor = Redactor(client=client)  # picks up env id + version
    redactor.redact_inbound("hello world")
    assert client.calls[0]["version"] == "7"
    assert client.calls[0]["id"] == "gr-y"


# ---------------------------------------------------------------------------
# Stub mode — offline, zero-cost testing seam (mode ``stub``).
# ---------------------------------------------------------------------------


def test_stub_builder_needs_no_guardrail_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stub mode must not require a Guardrail ID (it never calls AWS)."""
    monkeypatch.setenv(REDACTION_ENV_VAR, "stub")
    monkeypatch.delenv(GUARDRAIL_ID_ENV_VAR, raising=False)
    redactor = build_redactor_if_enabled()
    assert isinstance(redactor, Redactor)
    assert redactor.simulate is True


def test_stub_masks_structured_pii_offline() -> None:
    """The stub masks regex-able entities with no injected client (fully offline)."""
    redactor = Redactor(simulate=True)
    result = redactor.redact_inbound(
        "Email jane@example.com, SSN 123-45-6789, IP 10.0.0.1."
    )
    assert "{EMAIL}" in result.text
    assert "{US_SOCIAL_SECURITY_NUMBER}" in result.text
    assert "{IP_ADDRESS}" in result.text
    assert "jane@example.com" not in result.text
    assert result.intervened is True


def test_stub_bills_zero_char_units() -> None:
    """Stub pays nothing → char_units is 0 so no phantom cost is folded in."""
    redactor = Redactor(simulate=True)
    result = redactor.redact_inbound("Contact jane@example.com " + "x" * 3000)
    assert result.intervened is True
    assert result.char_units == 0


def test_stub_no_pii_passes_through() -> None:
    redactor = Redactor(simulate=True)
    result = redactor.redact_inbound("An essay about the water cycle.")
    assert result.text == "An essay about the water cycle."
    assert result.intervened is False


# ---------------------------------------------------------------------------
# Batched outbound pass — a billing fix, not a behaviour change.
# ---------------------------------------------------------------------------


def test_outbound_batch_is_one_call_for_every_field() -> None:
    """The whole point: `ApplyGuardrail` bills ceil(len/1000), so N short fields
    cost N units billed separately and ~1 billed together. Measured on the 523
    capture: 7.260 units per-field vs 2.790 batched."""
    from vicary.redaction import Redactor

    client = FakeGuardrailsClient({"Jane": "{NAME}"})
    r = Redactor(guardrail_id="gr-1", client=client)

    texts = ["about Jane here", "second field", "third field", "fourth field"]
    masked, units, batched = r.redact_outbound_batch(texts)

    assert len(client.calls) == 1, "one call, or the saving does not exist"
    assert batched is True
    assert masked == ["about {NAME} here", "second field", "third field",
                      "fourth field"], "positional alignment is the contract"
    assert units == 1, "58 chars of joined text is one billed unit"


def test_per_field_billing_is_what_the_batch_replaces() -> None:
    """The counterfactual, so the saving is asserted rather than asserted-about."""
    from vicary.redaction import Redactor

    texts = ["a" * 300, "b" * 300, "c" * 300, "d" * 300]

    per_field = Redactor(guardrail_id="gr-1", client=FakeGuardrailsClient())
    per_field_units = sum(
        per_field.redact_outbound(t).char_units for t in texts)

    batched = Redactor(guardrail_id="gr-1", client=FakeGuardrailsClient())
    _, batch_units, _ = batched.redact_outbound_batch(texts)

    assert per_field_units == 4, "four rounded-up units for 1,200 chars"
    assert batch_units == 2, "1,209 joined chars is two units"
    assert batch_units < per_field_units


def test_a_separator_collision_falls_back_rather_than_misaligning() -> None:
    """A suggestion pasted onto the wrong glow is worse than paying for the
    extra units, so a failed round trip must degrade to per-field."""
    from vicary.redaction import BATCH_SEPARATOR, Redactor

    # A Guardrail that eats the separator — the exact failure the guard exists for.
    client = FakeGuardrailsClient({BATCH_SEPARATOR: " "})
    r = Redactor(guardrail_id="gr-1", client=client)

    masked, units, batched = r.redact_outbound_batch(["first", "second", "third"])

    assert batched is False, "the round-trip check must catch this"
    assert masked == ["first", "second", "third"], "still correctly aligned"
    assert len(client.calls) == 4, "the failed batch plus one call per field"
    assert units == 4, "the wasted batch call is billed, and counted honestly"


def test_empty_fields_cost_nothing_and_keep_their_slot() -> None:
    from vicary.redaction import Redactor

    client = FakeGuardrailsClient()
    r = Redactor(guardrail_id="gr-1", client=client)
    masked, units, batched = r.redact_outbound_batch(["", "", ""])
    assert (masked, units, batched) == (["", "", ""], 0, True)
    assert client.calls == []


def test_a_single_nonempty_field_needs_no_separator_at_all() -> None:
    from vicary.redaction import Redactor

    client = FakeGuardrailsClient({"Jane": "{NAME}"})
    r = Redactor(guardrail_id="gr-1", client=client)
    masked, units, batched = r.redact_outbound_batch(["", "hi Jane", ""])
    assert masked == ["", "hi {NAME}", ""]
    assert (units, batched) == (1, True)
    assert len(client.calls) == 1
    assert "␞" not in client.calls[0]["text"], (
        "a lone field must not be wrapped in separators it does not need")


def test_the_batch_runs_as_OUTPUT_not_INPUT() -> None:
    from vicary.redaction import Redactor

    client = FakeGuardrailsClient()
    Redactor(guardrail_id="gr-1", client=client).redact_outbound_batch(
        ["one", "two"])
    assert client.calls[0]["source"] == "OUTPUT"


# ---------------------------------------------------------------------------
# Per-environment default (Blake, 2026-08-04): off in dev, on in prod.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["prod", "production", "live", "PROD"])
def test_production_turns_redaction_on_with_no_flag(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    from vicary.redaction import MODE_GUARD_NATIVE, redaction_mode

    monkeypatch.delenv(REDACTION_ENV_VAR, raising=False)
    monkeypatch.delenv(DEPLOY_ENV_VAR, raising=False)
    monkeypatch.delenv("GRADER_ENV", raising=False)
    monkeypatch.setenv("ENVIRONMENT", value)
    assert redaction_mode() == MODE_GUARD_NATIVE


@pytest.mark.parametrize("value", ["dev", "staging", "preview", "test", ""])
def test_every_non_production_environment_stays_off(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    from vicary.redaction import MODE_OFF, redaction_mode

    monkeypatch.delenv(REDACTION_ENV_VAR, raising=False)
    monkeypatch.delenv(DEPLOY_ENV_VAR, raising=False)
    monkeypatch.delenv("GRADER_ENV", raising=False)
    monkeypatch.setenv("ENVIRONMENT", value)
    assert redaction_mode() == MODE_OFF


def test_an_unset_environment_stays_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Production is a positive assertion. Inferring it from a missing variable
    would turn a config gap into a hard ValueError at construction."""
    from vicary.redaction import MODE_OFF, redaction_mode

    monkeypatch.delenv(REDACTION_ENV_VAR, raising=False)
    monkeypatch.delenv(DEPLOY_ENV_VAR, raising=False)
    monkeypatch.delenv("GRADER_ENV", raising=False)
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    assert redaction_mode() == MODE_OFF


def test_an_explicit_off_beats_the_production_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vicary.redaction import MODE_OFF, redaction_mode

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv(REDACTION_ENV_VAR, "off")
    assert redaction_mode() == MODE_OFF


def test_stub_mode_still_wins_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """So a prod-shaped integration run can exercise the path without billing."""
    from vicary.redaction import MODE_STUB, redaction_mode

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv(REDACTION_ENV_VAR, "stub")
    assert redaction_mode() == MODE_STUB


def test_the_librarys_own_deploy_var_beats_the_host_convention(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vicary.redaction import MODE_GUARD_NATIVE, redaction_mode

    monkeypatch.delenv(REDACTION_ENV_VAR, raising=False)
    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.setenv(DEPLOY_ENV_VAR, "production")
    assert redaction_mode() == MODE_GUARD_NATIVE


def test_an_inscrutable_flag_falls_back_to_guard_native_in_production(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # A typo must not switch redaction off where student text flows; guard-native is $0.
    from vicary.redaction import MODE_GUARD_NATIVE, redaction_mode

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv(REDACTION_ENV_VAR, "banana")
    with caplog.at_level("WARNING", logger="vicary.redaction"):
        assert redaction_mode() == MODE_GUARD_NATIVE
    assert any(
        r.levelname == "WARNING" and "banana" in r.getMessage() and "guard-native" in r.getMessage()
        for r in caplog.records
    )


def test_an_inscrutable_kwarg_falls_back_to_guard_native_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vicary.redaction import MODE_GUARD_NATIVE, redaction_mode

    monkeypatch.setenv("ENVIRONMENT", "production")
    assert redaction_mode("guard_native") == MODE_GUARD_NATIVE


def test_an_inscrutable_flag_is_off_with_a_warning_outside_production(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from vicary.redaction import MODE_OFF, redaction_mode

    monkeypatch.delenv(DEPLOY_ENV_VAR, raising=False)
    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.setenv(REDACTION_ENV_VAR, "banana")
    with caplog.at_level("WARNING", logger="vicary.redaction"):
        assert redaction_mode() == MODE_OFF
    assert any(r.levelname == "WARNING" and "banana" in r.getMessage() for r in caplog.records)


# ---------------------------------------------------------------------------
# Detection level — how hard `local` mode looks for names nobody supplied.
# ---------------------------------------------------------------------------

NAME_DETECTION_ENV_VAR = "VICARY_NAME_DETECTION"


def test_the_default_level_finds_third_party_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The regression that matters, stated as the behaviour rather than a flag.

    A host that wires redaction in and configures nothing must detect a name it
    was never handed. For most of this library's life it did not: the entry
    point built an identity-only classifier and there was no argument that could
    make it do otherwise, so "redaction is on" meant 0% recall on the only class
    of name that cannot be interpolated from an account record.
    """
    from vicary import StudentIdentity, build_redactor_if_enabled

    monkeypatch.delenv(NAME_DETECTION_ENV_VAR, raising=False)
    redactor = build_redactor_if_enabled(
        True, identity=StudentIdentity(first_name="Ada", last_name="Byron")
    )
    assert redactor is not None
    masked = redactor.redact_inbound(
        "My cousin Terrence Okonkwo helped me study for the test."
    )
    assert "Terrence" not in masked.text
    assert "Okonkwo" not in masked.text
    assert masked.intervened


def test_the_default_level_still_keeps_a_public_figure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The other half. Recall bought by masking everyone is not recall."""
    from vicary import StudentIdentity, build_redactor_if_enabled

    monkeypatch.delenv(NAME_DETECTION_ENV_VAR, raising=False)
    redactor = build_redactor_if_enabled(
        True, identity=StudentIdentity(first_name="Ada", last_name="Byron")
    )
    assert redactor is not None
    masked = redactor.redact_inbound(
        "Vincent van Gogh painted the piece I wrote about."
    )
    assert "Vincent van Gogh" in masked.text


def test_a_corroborated_surname_keeps_no_uncued_literary_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """"Abraham Lincoln" corroborates bare "Lincoln"; that must not keep a bare
    "Thor" no cue vouches for, so ``candidates_to_mask`` falls through the
    uncued-literary check to the corroboration one and still masks it."""
    from vicary import StudentIdentity, build_redactor_if_enabled

    monkeypatch.delenv(NAME_DETECTION_ENV_VAR, raising=False)
    redactor = build_redactor_if_enabled(
        True, identity=StudentIdentity(first_name="Ada", last_name="Byron")
    )
    assert redactor is not None
    text = "Abraham Lincoln gave a speech, and Lincoln won. Then Thor and I walked home."
    masked = redactor.redact_inbound(text).text
    assert "and Lincoln won" in masked
    assert "Thor" not in masked
    cued = text.replace("Then", "The myth says")
    assert "Thor" in redactor.redact_inbound(cued).text


def test_a_classmate_named_for_a_figure_leaks_only_the_known_names() -> None:
    """138 classmates named for gods, heroes and characters, in a sentence with no
    cue. The six that still show are pinned so a seventh, or a fix, is a visible diff."""
    from vicary import build_redactor_if_enabled
    from vicary.eval.conformance import (
        PRIMITIVE_CLASSMATE_FRAME,
        PRIMITIVE_CLASSMATE_NAMES,
    )

    redactor = build_redactor_if_enabled("guard-native", names="gazetteer-lowercase")
    assert redactor is not None
    assert len(PRIMITIVE_CLASSMATE_NAMES) == 138
    leaks = [
        name for name in PRIMITIVE_CLASSMATE_NAMES
        if name in redactor.redact_inbound(
            PRIMITIVE_CLASSMATE_FRAME.replace("{name}", name)).text
    ]
    # Literal on purpose: primitives.json is generated from this pipeline.
    assert leaks == ["Mars", "Mercury", "Set", "Bes", "Pele", "Virgil"]


def test_identity_level_is_reachable_for_a_host_that_wants_the_old_behaviour(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vicary import StudentIdentity, build_redactor_if_enabled

    monkeypatch.setenv(NAME_DETECTION_ENV_VAR, "identity")
    redactor = build_redactor_if_enabled(
        True, identity=StudentIdentity(first_name="Ada", last_name="Byron")
    )
    assert redactor is not None
    masked = redactor.redact_inbound("My cousin Terrence Okonkwo helped me.")
    assert "Terrence Okonkwo" in masked.text


def test_the_call_site_beats_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vicary.redaction import NAMES_IDENTITY, name_detection

    monkeypatch.setenv(NAME_DETECTION_ENV_VAR, "gazetteer-lowercase")
    assert name_detection("identity") == NAMES_IDENTITY


def test_an_unrecognized_level_falls_back_to_the_default_not_to_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deliberately the opposite of `redaction_mode`'s fail-safe, and why.

    A typo'd redaction mode leaves the host as it was before redaction existed —
    a non-event. A typo'd level would leave redaction *on*, emitting spans and
    metrics, while finding none of the names it exists to find. That failure is
    invisible from every log line, so it must not be the one a typo selects.
    """
    from vicary.redaction import DEFAULT_NAME_DETECTION, name_detection

    monkeypatch.setenv(NAME_DETECTION_ENV_VAR, "aggressive")
    assert name_detection() == DEFAULT_NAME_DETECTION


def test_the_identity_level_loads_no_gazetteer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The one thing the cheapest level should still buy: no 2.1 MB decompress."""
    from vicary.redaction import NAMES_IDENTITY, _gazetteer_oracles

    assert _gazetteer_oracles(NAMES_IDENTITY) == {}


def test_only_the_lowercase_level_passes_the_given_name_oracle() -> None:
    """Pins the arguments that separate the two gazetteer levels.

    The first does two things — adds the case-insensitive route AND gates a
    precision filter on the capitalised route — which is why the arms differ in
    over-firing by more than the route alone explains. The second is the
    corroboration floor, which travels WITH it rather than separately: it is
    read only by rules that are themselves gated on `given_name`, so wiring it
    at the bare level would be a dial that looks set and does nothing.
    """
    from vicary.redaction import (
        NAMES_GAZETTEER,
        NAMES_LOWERCASE,
        _gazetteer_oracles,
    )

    paired = ("given_name", "given_name_corroboration")
    bare = _gazetteer_oracles(NAMES_GAZETTEER)
    full = _gazetteer_oracles(NAMES_LOWERCASE)
    for key in paired:
        assert bare[key] is None
        assert full[key] is not None
    assert {k: v for k, v in bare.items() if k not in paired} == {
        k: v for k, v in full.items() if k not in paired
    }


def test_recall_arm_names_old_resolve_to_new() -> None:
    from vicary.eval.recall import canonical_arm

    assert canonical_arm("local") == "guard-native"
    assert canonical_arm("guardrail") == "guard-bedrock"
    assert canonical_arm("local-candidates") == "guard-native-candidates"
    assert canonical_arm("local-gazetteer") == "guard-native-gazetteer"
    assert canonical_arm("local-gazetteer-lowercase") == (
        "guard-native-gazetteer-lowercase")
    for name in ("guard-native", "guard-bedrock", "stub", "path-gazetteer"):
        assert canonical_arm(name) == name


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("María José Dueñas came.", "{NAME_1} came."),
        ("Inés Orta came.", "{NAME_1} came."),
        ("My sister Úrsula Galván is in college.", "My sister {NAME_1} is in college."),
    ],
)
def test_an_accented_name_is_masked_whole_not_cut_at_the_accent(text: str, masked: str) -> None:
    """Every word class was ``[A-Za-z]``, so "Dueñas" became "{NAME_1}ñas"."""
    redactor = build_redactor_if_enabled("guard-native", render="placeholder")
    assert redactor.redact_inbound(text).text == masked


def test_a_literary_cue_distance_is_counted_in_the_writers_words() -> None:
    """A placeholder can't move a name into or out of the cue window: the identity's
    three words stay three, and a phone's digits stay no words at all."""
    from vicary import StudentIdentity, build_redactor_if_enabled

    own = build_redactor_if_enabled(
        "guard-native", names="gazetteer-lowercase",
        identity=StudentIdentity(first_name="Marguerite", last_name="Delacroix-Whitfield"),
    )
    none = build_redactor_if_enabled("guard-native", names="gazetteer-lowercase")
    assert own is not None and none is not None
    run = lambda r, t: r.redact_inbound(t).text  # noqa: E731
    assert run(own, "The myth of Marguerite Delacroix-Whitfield and Thor.") == (
        "The myth of {NAME_1} and {NAME_2}.")
    assert run(none, "The myth said call 555 867 5309 or Thor.") == (
        "The myth said call {PHONE_1} or Thor.")
    # Inside the name pass the text was already the writer's.
    assert "Thor" not in run(none, "The myth said Terrence Okonkwo and Thor left.")
    assert "Thor" in run(none, "The myth of Terrence and Thor.")
