"""The redaction seam: one object a host pipeline calls on the way in and out.

This is the module a consuming application imports. It is a *config-gated seam*:
with nothing configured it does nothing, and the host runs byte-for-byte as it
did before it was wired in. When enabled, student text is scrubbed before it is
sent to any model provider, and generated text is scrubbed again on the way back
out — so a name a model echoes never reaches a caller.

Four modes
----------
  * ``off``       — inert. The default with nothing configured.
  * ``guard-native`` — the offline detector in :mod:`vicary.local_classifier`:
                    regex for structured identifiers, plus name candidates
                    (:mod:`vicary.name_candidates`) filtered against the offline
                    notability gazetteer (:mod:`vicary.gazetteer`). Free, no
                    network, no cloud resource. **This is the recommended
                    production mode** and the one the eval gates measure.
  * ``stub``      — a deterministic regex-only redactor that masks structured
                    identifiers (EMAIL, PHONE, SSN, card, IP) and nothing else.
                    Its purpose is to exercise the whole code path — masking →
                    threading masked text through the host's stages → outbound
                    scrub → cost folding — without spend or a cloud dependency.
                    It cannot mask names, so it is a wiring test, never a
                    privacy control.
  * ``guard-bedrock`` — an **AWS Bedrock Guardrail** ``ApplyGuardrail`` pass, via
                    managed entity detection with the ``ANONYMIZE`` action.
                    Requires ``vicary[bedrock]``, a provisioned Guardrail
                    (:mod:`vicary.bedrock.guardrail`), and it is billed. It ships
                    mainly as the external comparison arm the eval scores
                    ``guard-native`` against — a library whose only benchmark is itself
                    has no benchmark.

Resolution order (the configurable-default principle)
-----------------------------------------------------
Four layers, most-specific wins:

  1. **Call-site argument** — whatever the host passes down to
     :func:`build_redactor_if_enabled`: ``True`` →
     ``guard-native``, ``False`` → ``off``, or the mode string directly. Overrides the environment.
  2. **Environment** — ``VICARY_REDACTION``: ``stub``/``simulate`` → stub;
     ``1/true/yes/on/guard-native/local/classifier`` → guard-native;
     ``guard-bedrock``/``guardrail``/``bedrock``/``aws`` → guard-bedrock;
     ``0/false/no/off`` → off. An explicit ``off`` here beats the
     per-environment default below, on purpose: a default that could override
     what an operator typed is undebuggable.
  3. **Deployment environment** — with the var unset, a
     ``VICARY_DEPLOY_ENV``/``ENVIRONMENT`` naming production resolves to
     ``guard-native``. Everything else, unset included, stays ``off``. See
     :func:`vicary.config.deployment_is_production` for why that direction is
     the safe one.
  4. **Code default** — ``off``. A no-config install changes nothing.

Every name read here is declared in :mod:`vicary.config`, which also accepts the
legacy ``GRADER_*`` spellings at lower precedence.

A note on cost, for hosts that fold redaction into a cost model
---------------------------------------------------------------
Redaction **changes downstream token counts**: masking ``Jane Quincy-Adams`` to
a placeholder shrinks (or, for verbose placeholders, grows) the prompt the
downstream model sees, so a host billing provider-reported tokens is already
correct. What a host must add is the redactor's *own* cost, which is zero in
``guard-native`` and ``stub`` mode and non-zero in ``guard-bedrock`` mode.

``ApplyGuardrail`` bills per "text unit" of 1000 characters **rounded up, per
call**, which makes the call *count* the cost driver rather than the character
count. Measured over a 523-essay capture whose final stage emitted 7.26
free-text fields per essay totalling 2,186 characters: one call per field bills
7.260 units against 2.790 for a single joined call — a 2.6x overcharge for
identical text. :meth:`Redactor.redact_outbound_batch` is the fix and the
outbound path uses it; keep any new outbound field inside that one call rather
than adding a second one.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from vicary import _re as re
from vicary import _whitespace as _ws
from vicary import categories as detector_categories
from vicary import config
from vicary import lists as word_lists
from vicary.adlib import invent
from vicary.fame import DEFAULT_FULL_NAME_MIN_SITELINKS, check_full_name_min_sitelinks
from vicary.local_classifier import LocalNameClassifier, StudentIdentity
from vicary.name_candidates import (
    DEFAULT_LITERARY_CUE_WINDOW,
    DEFAULT_PLACE_OF_BIRTH_KEEP,
    CandidateSource,
    GivenNameOracle,
    NotabilityOracle,
    NotabilityTierOracle,
    SettlementOracle,
    TitleOracle,
    check_literary_cue_window,
    check_place_of_birth_keep,
    established_name_tokens,
    find_candidates,
)
from vicary.placeholders import placeholder_kind
from vicary.sources import DEFAULT_SOURCE_ASSOCIATIONS, DEFAULT_SOURCE_RULE, SourceAllowlist

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Config resolution (configurable-default principle).
# ---------------------------------------------------------------------------

#: Re-exported from :mod:`vicary.config`, which owns every name this library
#: reads and the legacy-spelling fallback for each. Kept as module attributes
#: because they are the natural handle for a test that wants to set one.
REDACTION_ENV_VAR: str = config.REDACTION_ENV_VAR
GUARDRAIL_ID_ENV_VAR: str = config.GUARDRAIL_ID_ENV_VAR
GUARDRAIL_VERSION_ENV_VAR: str = config.GUARDRAIL_VERSION_ENV_VAR

# Default version when a Guardrail ID is configured but no version is given.
# "DRAFT" is the working version every Bedrock Guardrail has; operators pin a
# published numeric version ("1", "2", …) for prod.
_DEFAULT_GUARDRAIL_VERSION: str = "DRAFT"


# Redaction modes.
MODE_OFF: str = "off"
MODE_STUB: str = "stub"
MODE_GUARD_BEDROCK: str = "guard-bedrock"
#: Old name of :data:`MODE_GUARD_BEDROCK`, kept for importers.
MODE_GUARDRAIL: str = MODE_GUARD_BEDROCK
#: Local regex + interpolated-identity classifier. Free, offline, and the
#: production default since 2026-08-04 (see src/vicary/local_classifier.py).
MODE_GUARD_NATIVE: str = "guard-native"
#: Old name of :data:`MODE_GUARD_NATIVE`, kept for importers.
MODE_LOCAL: str = MODE_GUARD_NATIVE

_STUB_ALIASES = {"stub", "simulate", "sim"}
# Old names stay in the alias sets so any env set today redacts identically.
_GUARDRAIL_ALIASES = {"guard-bedrock", "guardrail", "bedrock", "aws"}
_LOCAL_ALIASES = {"1", "true", "yes", "on", "guard-native", "local", "classifier"}
_OFF_ALIASES = {"", "0", "false", "no", "off"}


def redaction_mode(kwarg_value: bool | str | None = None) -> str:
    """Resolve the redaction mode. See the module docstring for the full ladder.

    Returns ``MODE_OFF`` / ``MODE_STUB`` / ``MODE_GUARD_NATIVE`` /
    ``MODE_GUARD_BEDROCK``.

      1. Explicit ``kwarg_value`` — the host's call-site override: ``True`` →
         guard-native, ``False`` → off, or a mode string.
      2. ``VICARY_REDACTION`` (legacy ``GRADER_PII_REDACTION``).
      3. A production deployment environment → guard-native.
      4. Code default: **off**.

    An unrecognized non-empty value logs a warning and falls back to
    guard-native in production and to ``off`` elsewhere. A typo must not turn
    redaction off where student text flows, and guard-native is in-process and
    free, so the fallback never starts a billed cloud call nobody asked for.
    """
    if kwarg_value is not None:
        if isinstance(kwarg_value, bool):
            return MODE_GUARD_NATIVE if kwarg_value else MODE_OFF
        raw = kwarg_value.strip().lower()
    else:
        raw = config.get(REDACTION_ENV_VAR).lower()
    if raw in _STUB_ALIASES:
        return MODE_STUB
    if raw in _GUARDRAIL_ALIASES:
        return MODE_GUARD_BEDROCK
    if raw in _LOCAL_ALIASES:
        return MODE_GUARD_NATIVE
    if raw in _OFF_ALIASES and raw != "":
        # An EXPLICIT off wins over the environment default. Someone who typed
        # `VICARY_REDACTION=0` in production means it, and a per-env default that
        # overrode an explicit setting would be undebuggable.
        return MODE_OFF
    if raw == "":
        return MODE_GUARD_NATIVE if deployment_is_production() else MODE_OFF
    # Unrecognized: fail closed in production (guard-native, $0), off elsewhere.
    fallback = MODE_GUARD_NATIVE if deployment_is_production() else MODE_OFF
    logger.warning(
        "unrecognized %s value %r; falling back to %s", REDACTION_ENV_VAR, raw, fallback
    )
    return fallback


# Deployment-environment resolution lives in :mod:`vicary.config` — including
# which names mean production, which a host extends with
# ``config.add_production_alias()`` rather than by patching a literal here.
deployment_environment = config.deployment_environment
deployment_is_production = config.deployment_is_production


def redaction_enabled(kwarg_value: bool | str | None = None) -> bool:
    """Whether redaction runs at all (any mode other than ``off``).

    Thin back-compat wrapper over :func:`redaction_mode`.
    """
    return redaction_mode(kwarg_value) != MODE_OFF


# How hard ``guard-native`` mode looks for names nobody told it about.
#
#: Structured entities plus the student's own interpolated name and school, and
#: nothing else. **This finds 0% of third-party names** — a classmate, a
#: teacher, a neighbour — because it has no way to tell one from a public figure
#: without a lookup. It is the honest floor, not a safe setting.
NAMES_IDENTITY: str = "identity"
#: Adds candidate generation filtered by the bundled offline gazetteer: public
#: figures, places, published works and fictional characters are KEPT, everything
#: else name-shaped is redacted.
NAMES_GAZETTEER: str = "gazetteer"
#: Adds the case-insensitive route, the only one that reaches a writer who does
#: not capitalise. Also enables a precision filter on the capitalised route, so
#: it is not purely additive — see the measurement in the package README.
NAMES_LOWERCASE: str = "gazetteer-lowercase"

_NAMES_IDENTITY_ALIASES = {"identity", "off", "none", "0", "false", "no"}
_NAMES_GAZETTEER_ALIASES = {"gazetteer", "on", "1", "true", "yes", "names"}
_NAMES_LOWERCASE_ALIASES = {
    "gazetteer-lowercase", "lowercase", "gazetteer_lowercase", "full",
}

#: Code default for :func:`name_detection`.
#:
#: **``gazetteer-lowercase``, set 2026-08-06**, from a three-way comparison run
#: through :func:`build_redactor_if_enabled` itself — not through a redactor a
#: harness assembled. Inbound: 25 first-in-file-order ASAP set-8 essays at
#: fixture 2026-08-05.6 (:mod:`vicary.eval.recall`, ``--modes path-*``).
#: Outbound: 14 real generated responses / 121 shown-to-the-reader fields
#: (:mod:`vicary.eval.overfire`), rate per response.
#:
#: ===========================  ==========  ==========  ====================
#: axis                          identity    gazetteer   gazetteer-lowercase
#: ===========================  ==========  ==========  ====================
#: held-out third-party recall       0.0%       90.5%                 100.0%
#: KEEP precision                  100.0%       93.5%                 100.0%
#: over-fire, inbound prose           0.00        3.36                   1.20
#: over-fire, outbound response       0.00        1.21                   0.57
#: leaks over 25 essays                 45           4                      2
#: latency p95                      0.7 ms      3.2 ms                 4.4 ms
#: ===========================  ==========  ==========  ====================
#:
#: ``gazetteer-lowercase`` is not a trade-off against ``gazetteer`` — it wins on
#: every axis except 1.2 ms. Passing the given-name oracle does two things, and
#: only one of them is the case-insensitive route: it also gates a precision
#: filter that drops a candidate whose only evidence is a sentence-initial
#: capital. Without it, outbound text loses the first word of its own imperative
#: sentences (``Double``-check, ``Push`` this further, ``Reread`` the opening —
#: 12 of that arm's 17 outbound over-fires).
#:
#: **The outbound row reverses if you score the wrong field set**, which is why
#: the harness makes the field list explicit. Over the explanatory field alone
#: the two levels run 6 spans to 8 — ``gazetteer`` ahead. Add the imperative
#: suggestion field, which the same host redacts in the same call, and it goes
#: 17 to 8 the other way. The imperatives are the entire effect.
#:
#: ``identity``'s clean over-fire columns are not a virtue. It finds **none** of
#: the third-party names — the classmate, the teacher, the neighbour — because
#: it has no lookup to tell one from a public figure, and it is the level every
#: deployment silently ran until this dial existed.
#:
#: Two things this measurement did NOT settle, both recorded rather than
#: smoothed over. The residual outbound over-fire is 0.25 spans/essay of
#: student-visible feedback (``line makes``, ``tone toward``) plus two
#: keep-destroyed spans the gazetteer should have caught (``Narciso``,
#: ``Cuban``); and the inbound over-fire figure is a FLOOR, because ASAP replaced
#: every proper noun with a placeholder before we ever saw it.
DEFAULT_NAME_DETECTION: str = NAMES_LOWERCASE


def name_detection(kwarg_value: str | None = None) -> str:
    """Resolve how hard ``guard-native`` mode looks for names. Three levels.

    Returns :data:`NAMES_IDENTITY`, :data:`NAMES_GAZETTEER` or
    :data:`NAMES_LOWERCASE`.

      1. Explicit ``kwarg_value`` — the host's call-site override.
      2. ``VICARY_NAME_DETECTION``.
      3. Code default: :data:`DEFAULT_NAME_DETECTION`.

    An unrecognized non-empty value resolves to the **default**, not to
    ``identity``. That is the opposite of :func:`redaction_mode`'s fail-safe, and
    deliberately so: there, a typo makes the host behave as it did before
    redaction existed, which is a recoverable non-event. Here, silently dropping
    to ``identity`` would leave redaction *on* and reporting spans while finding
    none of the names a reader would call PII — a failure that looks exactly like
    success from every log line and metric.
    """
    raw = (kwarg_value or config.get(config.NAME_DETECTION_ENV_VAR)).strip().lower()
    if raw in _NAMES_IDENTITY_ALIASES and raw != "":
        return NAMES_IDENTITY
    if raw in _NAMES_GAZETTEER_ALIASES:
        return NAMES_GAZETTEER
    if raw in _NAMES_LOWERCASE_ALIASES:
        return NAMES_LOWERCASE
    if raw:
        logger.warning(
            "%s=%r is not a recognized level (%s); using the default %r.",
            config.NAME_DETECTION_ENV_VAR, raw,
            "/".join((NAMES_IDENTITY, NAMES_GAZETTEER, NAMES_LOWERCASE)),
            DEFAULT_NAME_DETECTION,
        )
    return DEFAULT_NAME_DETECTION


def name_detection_outbound(
    kwarg_value: str | None = None, *, inbound: str | None = None
) -> str:
    """Resolve the OUTBOUND detection level. Defaults to whatever inbound is.

    Same three levels and the same fail-to-the-default rule as
    :func:`name_detection`; the only difference is the fallback. Unset, outbound
    inherits inbound, so adding this dial changes nothing until somebody sets it.

    It exists because the two directions are not the same decision. Inbound, an
    over-redaction costs a placeholder in text a model already reads as
    ``@PERSON1`` — the ASAP training distribution is *entirely* placeholders — so
    recall is what to buy. Outbound, the same over-redaction is a hole in
    feedback a student reads, and the residual is real: 0.57 spans per response
    of student-visible text at the current default. One setting served both, so
    tightening the direction that needs it meant loosening the one that does not.
    """
    raw = (kwarg_value or config.get(config.NAME_DETECTION_OUTBOUND_ENV_VAR)).strip()
    if not raw:
        return inbound if inbound is not None else name_detection()
    return name_detection(raw)


# How a redacted name is written back. A third dial, orthogonal to the other two:
# it changes what stands in a span, never which spans there are.
#
#: ``{NAME_1}`` — the default, and the only rendering before adlib existed.
RENDER_PLACEHOLDER: str = "placeholder"
#: An invented name, consistent per person within the document, so the text
#: reads as prose. See :mod:`vicary.adlib`. Inbound only, ``guard-native`` mode only.
RENDER_ADLIB: str = "adlib"
#: Code default for :func:`render_mode`: placeholders, as every release shipped.
DEFAULT_RENDER: str = RENDER_PLACEHOLDER

_RENDER_ALIASES = {
    RENDER_PLACEHOLDER: {"placeholder", "placeholders", "default"},
    RENDER_ADLIB: {"adlib", "invented", "names"},
}


def render_mode(kwarg_value: str | None = None) -> str:
    """Resolve how redacted names are rendered: placeholder or adlib.

    Call-site argument, then ``VICARY_RENDER``, then :data:`DEFAULT_RENDER`. An
    unrecognised value falls back to the default with a warning, like
    :func:`name_detection` — placeholders are the conservative direction, since
    adlib output carries no marker that anything was redacted.
    """
    raw = (kwarg_value or config.get(config.RENDER_ENV_VAR)).strip().lower()
    if not raw:
        return DEFAULT_RENDER
    for mode, aliases in _RENDER_ALIASES.items():
        if raw in aliases:
            return mode
    logger.warning(
        "Unrecognised %s value %r; rendering %r.",
        config.RENDER_ENV_VAR, raw, DEFAULT_RENDER,
    )
    return DEFAULT_RENDER


def resolve_adlib_seed(kwarg_value: int | str | None = None) -> str:
    """The adlib seed: call-site argument, then ``VICARY_ADLIB_SEED``, then ``0``."""
    if kwarg_value is not None and str(kwarg_value).strip():
        return str(kwarg_value).strip()
    return config.get(config.ADLIB_SEED_ENV_VAR) or "0"


def guardrail_identifier() -> str | None:
    """Configured Bedrock Guardrail ID from env, or ``None`` if unset."""
    return config.get(GUARDRAIL_ID_ENV_VAR) or None


def guardrail_version() -> str:
    """Configured Guardrail version from env, defaulting to ``DRAFT``."""
    return config.get(GUARDRAIL_VERSION_ENV_VAR) or _DEFAULT_GUARDRAIL_VERSION


# ---------------------------------------------------------------------------
# Guardrails client seam — a Protocol so tests inject a fake (no live AWS).
# ---------------------------------------------------------------------------


class GuardrailsClient(Protocol):
    """Minimal surface the redactor needs from a Bedrock Guardrails client.

    Mirrors ``boto3.client("bedrock-runtime").apply_guardrail`` — the one call
    we make. Declaring it as a Protocol lets unit tests pass a fake that returns
    canned ``apply_guardrail`` payloads without touching AWS.
    """

    def apply_guardrail(
        self,
        *,
        guardrailIdentifier: str,
        guardrailVersion: str,
        source: str,
        content: list[dict[str, Any]],
    ) -> dict[str, Any]:
        ...


def _default_client() -> GuardrailsClient:
    """Build the real Bedrock runtime client lazily.

    Imported inside the function so boto3 is only needed when ``guard-bedrock`` mode
    is actually used — keeps the default path free of an AWS dependency at import
    time and keeps unit tests fully offline. Install ``vicary[bedrock]`` to get
    it.
    """
    import boto3

    # Region comes from configuration, NOT a literal, and there is deliberately
    # no fallback region here. A hardcoded one made every guard-bedrock call
    # raise ``ValidationException: The guardrail identifier or version provided
    # in the request does not exist`` against a Guardrail that lived in another
    # region — a cross-region lookup, reported as if the resource were missing.
    # A library cannot know which region a caller's Guardrail is in, so an unset
    # region resolves through boto3's own chain and raises ``NoRegionError``,
    # which says what is wrong.
    return boto3.client(
        "bedrock-runtime",
        region_name=config.get(config.GUARDRAIL_REGION_ENV_VAR) or None,
    )


# ---------------------------------------------------------------------------
# Offline stub client — the non-prod testing seam (mode ``stub``).
# ---------------------------------------------------------------------------

# Structured-PII patterns the stub can mask deterministically without a model.
# Ordered: the most specific / longest-digit patterns first so a card number
# is not partially consumed as a phone number. Placeholders mirror the Bedrock
# Guardrail entity-type tokens (``{NAME}`` etc.) so downstream text looks the
# same shape it will in prod. NAME/ADDRESS/AGE are intentionally absent — they
# need the model, and the stub never claims to cover them (see module docstring).
_STUB_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("{EMAIL}", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    (
        "{US_SOCIAL_SECURITY_NUMBER}",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    ),
    (
        "{CREDIT_DEBIT_CARD_NUMBER}",
        re.compile(r"\b(?:\d[ -]?){13,16}\b"),
    ),
    (
        "{PHONE}",
        re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"),
    ),
    ("{IP_ADDRESS}", re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")),
)


class _StubGuardrailsClient:
    """A zero-cost, offline stand-in for the Bedrock Guardrails client.

    Implements the same ``apply_guardrail`` surface but masks structured PII
    with local regex — no AWS call, no spend, no Guardrail resource required.
    Deterministic (regex-only) so dev runs and tests are reproducible. Returns
    ``GUARDRAIL_INTERVENED`` iff it changed the text, mirroring the real client.
    """

    def apply_guardrail(
        self,
        *,
        guardrailIdentifier: str,
        guardrailVersion: str,
        source: str,
        content: list[dict[str, Any]],
    ) -> dict[str, Any]:
        text = content[0]["text"]["text"]
        masked = text
        for placeholder, pattern in _STUB_PATTERNS:
            masked = pattern.sub(placeholder, masked)
        action = "GUARDRAIL_INTERVENED" if masked != text else "NONE"
        return {"action": action, "outputs": [{"text": masked}]}


# ---------------------------------------------------------------------------
# Redactor.
# ---------------------------------------------------------------------------


#: Separator for the batched outbound pass. Chosen to be something a writing-coach
#: model will not emit and a PII policy will not touch: no words, no digits, no
#: name-shaped or address-shaped substrings for an entity detector to bite on, and
#: distinctive enough that a stray single character cannot fake it. A round-trip
#: check runs anyway — see :meth:`Redactor.redact_outbound_batch` — because a
#: separator that "should" survive is exactly the kind of assumption that silently
#: mis-aligns feedback fields.
BATCH_SEPARATOR: str = "\n␞␞␞\n"


#: A placeholder token as it appears in masked text, e.g. ``{NAME_1}``.
_PLACEHOLDER = re.compile(r"\{[A-Z_]+(?:_\d+)?\}")


@dataclass(frozen=True)
class RedactionSpan:
    """One replacement, located in both the original and the masked text.

    ``orig_start:orig_end`` is what was removed; ``new_start:new_end`` is the
    placeholder that stands in its place. The two widths differ — that
    difference is the whole reason this type exists.
    """

    orig_start: int
    orig_end: int
    new_start: int
    new_end: int

    @property
    def delta(self) -> int:
        """How much this replacement moved everything after it."""
        return (self.new_end - self.new_start) - (self.orig_end - self.orig_start)


def derive_spans(
    masked: str, restore_map: Mapping[str, str]
) -> tuple[RedactionSpan, ...]:
    """The span map, derived from the masked text and the restore map alone.

    **Nothing in the masker needs to record anything for this to work**, which
    is the point. ``LocalNameClassifier.mask`` is a dozen regex passes over a
    string that each pass mutates, so a span recorded inside pass 3 is in pass
    3's intermediate coordinates and would have to be composed forward through
    every later pass. Instrumenting that is where a span map looks expensive.

    It is unnecessary. The finished masked text still *contains* every
    placeholder, so each replacement's new span is simply where its placeholder
    sits; and ``restore_map`` gives the original text, so its original width is
    a ``len()``. Replacement preserves order, so one left-to-right walk
    accumulating the running delta recovers the original offsets exactly.

    Verified by round-trip on the NWP AWC corpus: on all **43 of 43** essays
    where redaction intervened, the derived map reconstructs the original text
    byte-for-byte (:meth:`RedactionResult.original`).

    Returns an empty tuple when ``restore_map`` is empty or does not cover a
    placeholder present in the text. A partial map is refused rather than
    returned, because a translation function that is right for some offsets and
    silently wrong for others is worse than one that declines: the caller can
    handle "no map" (do not highlight) and cannot detect "wrong offset".
    """
    if not restore_map:
        return ()
    spans: list[RedactionSpan] = []
    delta = 0
    for match in _PLACEHOLDER.finditer(masked):
        original = restore_map.get(match.group(0))
        if original is None:
            return ()
        orig_start = match.start() - delta
        spans.append(RedactionSpan(
            orig_start=orig_start,
            orig_end=orig_start + len(original),
            new_start=match.start(),
            new_end=match.end(),
        ))
        delta += spans[-1].delta
    return tuple(spans)


def to_original(offset: int, spans: Sequence[RedactionSpan]) -> int:
    """A redacted-text offset in original coordinates.

    An offset that lands INSIDE a placeholder maps to the start of the span it
    replaced: the placeholder's interior has no counterpart in the original, so
    any position within it is the same position in original terms.
    """
    result = offset
    for span in spans:
        if offset < span.new_start:
            break
        if offset < span.new_end:
            return span.orig_start
        result = span.orig_end + (offset - span.new_end)
    return result


def to_redacted(offset: int, spans: Sequence[RedactionSpan]) -> int:
    """An original-text offset in redacted coordinates.

    An offset inside a replaced span maps to the start of its placeholder, for
    the mirror-image reason.
    """
    result = offset
    for span in spans:
        if offset < span.orig_start:
            break
        if offset < span.orig_end:
            return span.new_start
        result = span.new_end + (offset - span.orig_end)
    return result


@dataclass
class RedactionResult:
    """Outcome of one ``apply_guardrail`` pass.

    Attributes:
        text: The (possibly) masked text to use downstream. Equal to the input
            when the Guardrail made no changes.
        intervened: True when the Guardrail masked or blocked anything.
        char_units: Billed text-unit count (ceil(len/1000)) for this call —
            surfaced so the cost wiring can attribute Guardrail spend per the
            module docstring's WIRING NOTE.
    """

    text: str
    intervened: bool
    char_units: int
    #: ``{placeholder: original}`` for this document, when the pass can produce
    #: one (guard-native mode with numbering on). Empty otherwise, and an empty map is
    #: not a claim that nothing was masked — see :meth:`spans`.
    restore_map: Mapping[str, str] = field(default_factory=dict)
    #: :data:`RENDER_PLACEHOLDER` or :data:`RENDER_ADLIB` — how names were written.
    render: str = RENDER_PLACEHOLDER
    #: ``{original name span: invented stand-in}`` under adlib rendering, empty
    #: otherwise. The de-identification key: kept out of ``repr`` and never
    #: logged. Under adlib, :attr:`restore_map` holds the inverse,
    #: ``{stand-in: original}``, so a host can put names back the same way it
    #: restores placeholders.
    adlib_map: Mapping[str, str] = field(default_factory=dict, repr=False)
    #: Adlib text has no placeholders to locate, so its spans are recorded at
    #: render time rather than derived. Paired with the original of each.
    adlib_spans: tuple[tuple[RedactionSpan, str], ...] = field(
        default=(), repr=False)
    #: ``{invented token: original token}`` under adlib: each name token and
    #: school/org/place/street stem, so a lone "Quincy" in a model reply
    #: restores to "Maria". Pass it to :func:`vicary.adlib.restore_adlib` with
    #: :attr:`restore_map`. Part of the key, so out of ``repr`` too.
    adlib_tokens: Mapping[str, str] = field(default_factory=dict, repr=False)

    def spans(self) -> tuple[RedactionSpan, ...]:
        """Where every replacement sits, in BOTH coordinate systems.

        Empty when :attr:`restore_map` is, which is the honest answer: without
        a map from placeholder back to original text there is no way to know
        how wide the replaced span was, so no offset can be translated.
        """
        if self.adlib_spans:
            return tuple(span for span, _ in self.adlib_spans)
        return derive_spans(self.text, self.restore_map)

    def to_original(self, offset: int) -> int:
        """Translate a redacted-text offset into original coordinates."""
        return to_original(offset, self.spans())

    def to_redacted(self, offset: int) -> int:
        """Translate an original-text offset into redacted coordinates."""
        return to_redacted(offset, self.spans())

    def original(self) -> str:
        """Reconstruct the pre-redaction text.

        Exact where a span map exists: verified byte-for-byte against the
        original on all 43 of 43 intervened essays in the NWP AWC corpus.
        Callers hold the original anyway in most flows; this exists so a
        round-trip is testable and so `restore` has a total-document form.
        """
        out, prev = [], 0
        pairs = self.adlib_spans or tuple(
            (span, self.restore_map[self.text[span.new_start:span.new_end]])
            for span in self.spans()
        )
        for span, original in pairs:
            out.append(self.text[prev:span.new_start])
            out.append(original)
            prev = span.new_end
        out.append(self.text[prev:])
        return "".join(out)


@dataclass(frozen=True)
class OutboundBatch:
    """One outbound batch pass: the masked fields, the bill, and the way back.

    Unpacks as the ``(texts, char_units, batched)`` triple this method returned
    before ``restore_maps`` existed, so every caller written against the old
    signature keeps working unchanged. That compatibility is deliberate and is
    why this is not simply a four-tuple: the library has three ports and an
    unknown number of hosts, and a silent arity change would fail at the call
    site rather than at the import.

    ``restore_maps`` is positionally aligned with the input ``texts`` — one map
    per field, empty for a field that was empty or that nothing was masked in.
    """

    texts: list[str]
    char_units: int
    batched: bool
    restore_maps: tuple[Mapping[str, str], ...] = ()

    def __iter__(self) -> Iterator[Any]:
        """The historical three-tuple, and only those three.

        Yielding four would break `a, b, c = ...`, which is the whole point of
        the compatibility. A caller that wants the maps reads the attribute.
        """
        return iter((self.texts, self.char_units, self.batched))


def _with_word_lists(method):
    """Run a public Redactor call against that Redactor's word lists."""
    @functools.wraps(method)
    def scoped(self, *args, **kwargs):
        with word_lists.use(self.word_lists):
            return method(self, *args, **kwargs)
    return scoped


class Redactor:
    """Filters/redacts PII through a Bedrock Guardrail in both directions.

    Construct once per pipeline run and reuse for the inbound (student text)
    and outbound (generated feedback) passes. The ``source`` argument to
    ``ApplyGuardrail`` distinguishes the two: ``"INPUT"`` for student text
    headed to a provider, ``"OUTPUT"`` for model-generated text headed back to
    a caller.
    """

    def __init__(
        self,
        *,
        guardrail_id: str | None = None,
        version: str | None = None,
        client: GuardrailsClient | None = None,
        simulate: bool = False,
        local: bool = False,
        identity: StudentIdentity | None = None,
        local_candidates: bool = False,
        notable: NotabilityOracle | None = None,
        topical: frozenset[str] = frozenset(),
        given_name: GivenNameOracle | None = None,
        given_name_corroboration: GivenNameOracle | None = None,
        title: TitleOracle | None = None,
        title_prefix: TitleOracle | None = None,
        settlement: SettlementOracle | None = None,
        corroborate: bool = True,
        notability_tier: NotabilityTierOracle | None = None,
        number_placeholders: bool = True,
        headings_are_orthographic: bool = True,
        relation_refusal: bool = True,
        title_relation_refusal: bool = True,
        literary_cue_window: int | None = DEFAULT_LITERARY_CUE_WINDOW,
        sources: Iterable[str] | SourceAllowlist = (),
        source_rule: str | None = None,
        source_associations: Iterable[str] | None = None,
        source_association_settings: Mapping[str, Mapping[str, object]] | None = None,
        candidate_source: CandidateSource | None = None,
        outbound_oracles: dict | None = None,
        carry_notable_keeps: bool = True,
        categories: Mapping[str, str] | str | None = None,
        lists: Mapping[str, Any] | None = None,
        render: str = RENDER_PLACEHOLDER,
        adlib_seed: int | str = 0,
        adlib_peers: bool = False,
        place_of_birth_keep: str = DEFAULT_PLACE_OF_BIRTH_KEEP,
        full_name_min_sitelinks: int = DEFAULT_FULL_NAME_MIN_SITELINKS,
    ) -> None:
        place_of_birth_keep = check_place_of_birth_keep(place_of_birth_keep)
        if not local and place_of_birth_keep != DEFAULT_PLACE_OF_BIRTH_KEEP:
            raise ValueError(
                "place_of_birth_keep applies to guard-native redaction only; "
                f"{'stub' if simulate else 'guard-bedrock'} does not read it"
            )
        full_name_min_sitelinks = check_full_name_min_sitelinks(full_name_min_sitelinks)
        if not local and full_name_min_sitelinks != DEFAULT_FULL_NAME_MIN_SITELINKS:
            raise ValueError(
                "full_name_min_sitelinks applies to guard-native redaction only; "
                f"{'stub' if simulate else 'guard-bedrock'} does not read it"
            )
        if render not in (RENDER_PLACEHOLDER, RENDER_ADLIB):
            raise ValueError(f"render must be {RENDER_PLACEHOLDER!r} or "
                             f"{RENDER_ADLIB!r}, not {render!r}")
        if render == RENDER_ADLIB and not (local and number_placeholders):
            # Adlib renders over the restore map, and only the local classifier
            # with numbering on produces one. Without it there is nothing to say
            # which placeholder was which person — fail at construction rather
            # than ship placeholders under a setting that promised prose.
            raise ValueError(
                "adlib rendering needs guard-native mode (formerly local) "
                "with numbered placeholders"
            )
        #: Entity type -> on/skip/keep, from the call site, VICARY_CATEGORIES or
        #: the defaults (every type on).
        self.detector_modes = detector_categories.resolve(categories)
        if not local and not detector_categories.all_on(self.detector_modes):
            # The Guardrail anonymises every entity it is configured for on AWS's
            # side and returns only the masked text, so there is nothing to put a
            # switched-off category back from. It is a benchmark arm; refuse
            # rather than mask what the host asked to keep.
            masks = ("stub masks a fixed set of patterns" if simulate
                     else "guard-bedrock masks every entity")
            raise ValueError(
                f"detector categories apply to guard-native redaction only; {masks}"
            )
        #: Swapped word lists, from the call site, VICARY_LISTS or ``None`` (the
        #: bundled lists); in force for every public call on this Redactor.
        self.word_lists = word_lists.resolve(lists)
        if not local and self.word_lists is not None:
            raise ValueError(
                "word lists apply to guard-native redaction only; "
                f"{'stub' if simulate else 'guard-bedrock'} does not read them"
            )
        if not local and candidate_source is not None:
            raise ValueError(
                "a candidate source applies to guard-native redaction only; "
                f"{'stub' if simulate else 'guard-bedrock'} does not read one"
            )
        #: Inbound only. Outbound text is a model's reply, already written over
        #: whatever stood in the inbound text; inventing a second set of names
        #: for it would give one person two aliases.
        self.render = render
        self.adlib_seed = adlib_seed
        self.adlib_peers = adlib_peers
        self.simulate = simulate
        self.local = local
        self.identity = identity
        self.carry_notable_keeps = carry_notable_keeps
        #: What the assignment's sources vouch for; ``.terms`` is the explicit list.
        # In every mode, once: a fractional window warns here and is a whole number below.
        literary_cue_window = check_literary_cue_window(literary_cue_window)
        if isinstance(sources, SourceAllowlist):
            if (source_rule, source_associations, source_association_settings) != (None,) * 3:
                raise ValueError(
                    "a prebuilt SourceAllowlist already holds its rule, associations and "
                    "settings; pass them to SourceAllowlist, not to Redactor"
                )
            self.source_allowlist = sources
        else:
            self.source_allowlist = SourceAllowlist(
                sources,
                DEFAULT_SOURCE_RULE if source_rule is None else source_rule,
                DEFAULT_SOURCE_ASSOCIATIONS if source_associations is None else source_associations,
                source_association_settings,
            )
        #: The essay ``redact_inbound`` last read, and the bare tokens of the notable
        #: full names it kept, worked out from it on the first outbound pass that
        #: needs them, so an inbound-only caller never pays for them.
        self._keeps_essay: str | None = None
        self._keeps: frozenset[str] = frozenset()
        # ``local_candidates`` turns on third-party name detection. Off by
        # default: without a notability oracle it masks every public figure a
        # student writes about, which is a visible product defect outbound.
        self._classifier = (
            LocalNameClassifier(
                identity,
                candidates=local_candidates,
                notable=notable,
                topical=topical,
                given_name=given_name,
                given_name_corroboration=given_name_corroboration,
                title=title,
                title_prefix=title_prefix,
                settlement=settlement,
                corroborate=corroborate,
                notability_tier=notability_tier,
                number_placeholders=number_placeholders,
                headings_are_orthographic=headings_are_orthographic,
                relation_refusal=relation_refusal,
                title_relation_refusal=title_relation_refusal,
                literary_cue_window=literary_cue_window,
                sources=self.source_allowlist,
                detector_modes=self.detector_modes,
                candidate_source=candidate_source,
                place_of_birth_keep=place_of_birth_keep,
                full_name_min_sitelinks=full_name_min_sitelinks,
            )
            if local
            else None
        )
        # A second classifier for the outbound pass, when the host asked for a
        # different level there. Absent, outbound runs the inbound one and the
        # two directions are the same object — which is what shipped, and what
        # keeps this dial inert until it is set.
        self._outbound_classifier = (
            LocalNameClassifier(
                identity,
                # `identity` level supplies no oracles, and generation without
                # an oracle is the recall-maximal arm that masks every public
                # figure. So the level decides generation too, exactly as it
                # does inbound — hardcoding True here made "outbound=identity"
                # mask MORE than gazetteer-lowercase, which is the opposite of
                # what the name says.
                candidates=bool(outbound_oracles.get("local_candidates")),
                topical=topical,
                corroborate=corroborate,
                number_placeholders=number_placeholders,
                headings_are_orthographic=headings_are_orthographic,
                relation_refusal=relation_refusal,
                title_relation_refusal=title_relation_refusal,
                literary_cue_window=literary_cue_window,
                sources=self.source_allowlist,
                detector_modes=self.detector_modes,
                candidate_source=candidate_source,
                place_of_birth_keep=place_of_birth_keep,
                full_name_min_sitelinks=full_name_min_sitelinks,
                **{k: v for k, v in outbound_oracles.items()
                   if k != "local_candidates"},
            )
            if local and outbound_oracles is not None
            else None
        )
        if local:
            # No Guardrail resource, no AWS client, no spend. The classifier
            # does the masking in-process; _apply short-circuits to it.
            self.guardrail_id = "local-classifier"
            self._client: GuardrailsClient | None = None
            self.guardrail_version = version or "n/a"
            return
        if simulate:
            # Stub mode: no real Guardrail needed and nothing is billed. Use the
            # offline masker unless a test injects its own client.
            self.guardrail_id = guardrail_id or guardrail_identifier() or "stub-local"
            self._client = client or _StubGuardrailsClient()
        else:
            resolved_id = guardrail_id or guardrail_identifier()
            if not resolved_id:
                # Fail closed: enabling guard-bedrock redaction with no Guardrail
                # configured would otherwise either crash mid-flight or (worse)
                # silently no-op and ship student PII unredacted. Raise at
                # construction so the misconfiguration surfaces before any call.
                raise ValueError(
                    "guard-bedrock redaction is enabled but no Bedrock "
                    f"Guardrail is configured. Set {GUARDRAIL_ID_ENV_VAR} (and "
                    f"optionally {GUARDRAIL_VERSION_ENV_VAR}) or pass "
                    "guardrail_id=. This code creates no Guardrail resource; see "
                    "vicary.bedrock.guardrail to provision one."
                )
            self.guardrail_id = resolved_id
            self._client = client  # lazily built on first use when None
        self.guardrail_version = version or guardrail_version()

    def _ensure_client(self) -> GuardrailsClient:
        if self._client is None:
            self._client = _default_client()
        return self._client

    def _apply(self, text: str, *, source: str,
               outbound: bool = False) -> RedactionResult:
        if not text:
            return RedactionResult(text=text, intervened=False, char_units=0)
        # `source` cannot carry the direction: BOTH passes call ApplyGuardrail
        # with source="OUTPUT", because ANONYMIZE only masks there. So the leg of
        # OUR pipeline that is calling has to be passed separately, and used to
        # be unrepresented entirely.
        classifier = (self._outbound_classifier if outbound
                      and self._outbound_classifier is not None
                      else self._classifier)
        if classifier is not None:
            # guard-native mode: in-process, no network hop, zero billed units.
            result = classifier.mask(
                text, self._carried_keeps if outbound else frozenset()
            )
            if result.intervened:
                logger.info(
                    "Local PII classifier masked %d span(s) on %s.",
                    result.n_masked,
                    source,
                )
            return RedactionResult(
                text=result.text, intervened=result.intervened, char_units=0,
                # Already computed by the classifier for its own `restore`, and
                # dropped here until now. That drop was the whole reason a host
                # could not translate an offset between the two coordinate
                # systems: the information existed and did not cross the public
                # boundary. The Guardrail path below has no equivalent — Bedrock
                # returns masked text and no map — so it leaves this empty and
                # `spans()` correctly reports that it cannot place anything.
                restore_map=result.restore_map,
            )
        if source != "OUTPUT":
            # ApplyGuardrail skips ANONYMIZE on INPUT: NONE, 0 units, raw text back.
            raise ValueError(
                f"guard-bedrock masks only with source='OUTPUT'; source={source!r} would return "
                "the text unmasked and report it clean. Pass source='OUTPUT' (the pipeline "
                "leg goes in `outbound`)."
            )
        client = self._ensure_client()
        response = client.apply_guardrail(
            guardrailIdentifier=self.guardrail_id,
            guardrailVersion=self.guardrail_version,
            source=source,
            content=[{"text": {"text": text}}],
        )
        masked = _extract_masked_text(response, fallback=text)
        action = response.get("action")
        intervened = action == "GUARDRAIL_INTERVENED"
        # Stub mode does the masking locally and pays nothing, so it bills zero
        # text-units — the cost fold-in (orchestrator) skips the line item and
        # dev ``cost_total_usd`` stays truthful (MUST #6). guard-bedrock mode bills
        # ceil(len/1000) units, matching what ``ApplyGuardrail`` charges.
        char_units = 0 if self.simulate else (len(text) + 999) // 1000
        if intervened:
            logger.info(
                "PII guardrail intervened on %s (%d char-units).",
                source,
                char_units,
            )
        return RedactionResult(
            text=masked, intervened=intervened, char_units=char_units
        )

    @_with_word_lists
    def redact_inbound(self, text: str) -> RedactionResult:
        """Scrub PII from student text before it is sent to a provider.

        **Calls with ``source="OUTPUT"`` even though this is the inbound pass,
        and that is not a typo.** ``ANONYMIZE`` masks only on ``OUTPUT``. On
        ``source="INPUT"`` Bedrock evaluates the policy and then does nothing:
        measured over 25 injected set-8 essays (75 known PII spans), INPUT
        returned ``action=NONE``, ``outputs=[]``, **0 billed units and 0 of 75
        spans redacted**, while the identical text and Guardrail on OUTPUT
        redacted **73 of 75 (97.3%)**. ``guardrailCoverage`` reported 207/207
        characters guarded in both cases, so nothing about the response
        distinguishes "clean text" from "silently unredacted" — and
        :func:`_extract_masked_text` falls back to the unmasked input on an empty
        ``outputs``, so the pipeline saw the raw essay and read it as scrubbed.
        For the inbound direction Bedrock's only INPUT-side action is ``BLOCK``,
        which for a scoring pipeline means the student gets nothing back at all.

        ``source`` is just a mode selector on ``ApplyGuardrail`` — the API has no
        notion of which leg of *our* pipeline is calling — so asking for the
        OUTPUT behaviour on inbound text is the supported way to get masking.

        Harness: ``python -m vicary.eval.recall``. Re-run it if this line
        changes; a 0% detector is invisible from every other vantage point.
        """
        if self.carry_notable_keeps and self._classifier is not None:
            self._keeps_essay = text
            self._keeps = frozenset()
        result = self._apply(text, source="OUTPUT")
        if self.render == RENDER_ADLIB:
            return render_adlib(result, text, seed=self.adlib_seed,
                                identity=self.identity, peers=self.adlib_peers,
                                lists={} if self.word_lists is None else self.word_lists)
        return result

    @property
    def _carried_keeps(self) -> frozenset[str]:
        """What the outbound pass keeps from the last inbound essay, computed once."""
        if self._keeps_essay is not None:
            self._keeps = self.carried_keeps(self._keeps_essay)
            self._keeps_essay = None
        return self._keeps

    @_with_word_lists
    def carried_keeps(self, composition: str) -> frozenset[str]:
        """Bare tokens the outbound pass may keep, given what this essay named.

        **The defect this closes.** Stage-5 feedback about a memoir by Narciso
        Rodriguez reads "introducing who Narciso is". The essay writes the full
        name, the gazetteer keeps it, and the feedback writes only the first
        name — which is in the ``given`` tier, a *redact* signal, so a student
        reads "introducing who {NAME} is" about the author they just wrote about.
        Measured on 14 real Stage-5 responses, this was 2 of the 3 remaining
        over-fires at the shipped level.

        No lookup can fix it. The ``given`` tier is *built* from the first tokens
        of the full tier, so every entry in it heads some notable full name and a
        blanket "given names that head a notable name keep" rule empties the tier.
        Narciso Rodriguez is far below the short tier's 100-sitelink floor, so no
        threshold reaches him either. The evidence has to be per-document, and
        the document that has it is the *essay*, not the feedback.

        **Why this is safe, and the condition it depends on.** Outbound text is
        generated from the inbound-redacted composition, so a name the inbound
        pass masked never reached the model and cannot come back in its output.
        The only "Narciso" that can appear in feedback about this essay is one
        the inbound pass kept. That makes carrying a *first* name sound here
        where :func:`surname_forms` rightly refuses to carry one inbound.

        Two subtractions, because the argument above has two holes:

        * **The student's own name.** Identity masking is exact-match, not
          gazetteer-driven, so a student named Narciso is masked inbound without
          ever entering the notable set — and would then be un-masked outbound by
          a token carried from the designer. Identity tokens are removed.
        * **A second, private full name sharing the token.** A document naming
          both Narciso Rodriguez and a cousin Narciso Delgado establishes the
          token in two roles at once; the feedback's bare "Narciso" is then
          genuinely ambiguous, so it keeps neither.

        The second subtraction counts only **multi-token** non-notable
        candidates, and getting that wrong is what made the first version of this
        measure exactly zero. Scored over every candidate, the essay's own bare
        "Narciso" — not notable on its own, which is the entire premise — was
        read as evidence of a private person and cancelled the keep it was meant
        to license. A bare mention is the *symptom*; only a competing full name
        is *evidence*.

        Strictly, neither subtraction is load-bearing given the paragraph above —
        a private name is masked inbound and so cannot be echoed at all. They are
        kept because they are nearly free and they still hold if a host ever
        calls the legs out of order.

        Returns an empty set when the redactor has no notability oracle — there
        is nothing to establish from — which is what keeps this inert for a host
        running the identity-only level.
        """
        classifier = self._classifier
        if classifier is None or classifier.notable is None:
            return frozenset()
        established = established_name_tokens(
            composition,
            classifier.notable,
            classifier.topical,
            tier=classifier.notability_tier,
        )
        if not established:
            return frozenset()
        private = {
            token
            for candidate in find_candidates(composition)
            if len(_ws.split(candidate.text)) > 1
            and not classifier.notable(candidate.text)
            for token in _ws.split(candidate.text.lower())
        }
        identity = self.identity
        if identity is not None:
            for value in (identity.first_name, identity.last_name,
                          *identity.extra_names):
                if value:
                    private.update(_ws.split(value.lower()))
        return frozenset(established - private)

    @_with_word_lists
    def redact_outbound(self, text: str) -> RedactionResult:
        """Scrub PII a model may have echoed before returning it to a caller."""
        return self._apply(text, source="OUTPUT", outbound=True)

    @_with_word_lists
    def redact_outbound_batch(self, texts: Sequence[str]) -> OutboundBatch:
        """Scrub several fields in ONE ``ApplyGuardrail`` call.

        Returns an :class:`OutboundBatch`, which unpacks as the historical
        ``(masked_texts, char_units, batched)`` triple and additionally carries
        ``restore_maps`` — one per input field, positionally aligned with
        ``texts``.

        **The per-field maps are why a caller can show a reader their own
        prose.** Without them this method masked irreversibly: the joined pass
        produces one map over the joined text, and a caller holding only the
        masked strings cannot tell which placeholder belongs to which field, nor
        what any of them stood for. A host that wants to put the words back had
        to fall back to per-field calls and pay the billing this method exists
        to avoid, so the cheap path was also the lossy one. Splitting the joined
        map by placeholder occurrence costs nothing and removes that trade.

        Numbering is the JOINED document's, not each field's, so the same entity
        carries the same placeholder across fields — which is the property that
        lets a reader match a name in one field to the same name in another.
        A caller must therefore not assume a field's map starts at ``{NAME_1}``.

        **Why this exists — it is a pure billing fix, measured.** ``ApplyGuardrail``
        bills ``ceil(len/1000)`` text units, so **every short field rounds up to a
        full 1000-char unit**. Measured over the 523-essay set-8 capture, Stage 5
        emits **7.26 free-text fields per essay totalling 2,186 chars**: billed
        per field that is 7.260 units, billed as one joined call it is 2.790 —
        **$0.001093 → $0.000646 per essay, $1,968 → $1,163/yr at 1.8M essays**, for
        identical text in and identical text out. Nothing about detection quality
        changes; the Guardrail sees the same characters either way.

        **Where it can go wrong, and what happens then.** The join/split round trip
        is the risk: masking changes lengths, so offsets cannot be trusted, and the
        split relies on :data:`BATCH_SEPARATOR` surviving the pass intact. If the
        response does not split back into exactly ``len(texts)`` parts, this method
        **falls back to per-field calls and says so** (``batched=False``) rather
        than returning a mis-aligned list — a suggestion pasted into the wrong
        glow is a worse outcome than paying $805/yr. The fallback costs the extra
        units for that essay only.
        """
        if not texts:
            return OutboundBatch([], 0, True, ())
        empty_maps: list[Mapping[str, str]] = [{} for _ in texts]
        nonempty = [i for i, t in enumerate(texts) if t]
        if not nonempty:
            return OutboundBatch(list(texts), 0, True, tuple(empty_maps))
        if len(nonempty) == 1:
            only = self._apply(texts[nonempty[0]], source="OUTPUT")
            out = list(texts)
            out[nonempty[0]] = only.text
            maps = list(empty_maps)
            maps[nonempty[0]] = only.restore_map
            return OutboundBatch(out, only.char_units, True, tuple(maps))

        joined = BATCH_SEPARATOR.join(texts[i] for i in nonempty)
        result = self._apply(joined, source="OUTPUT")
        parts = result.text.split(BATCH_SEPARATOR)
        if len(parts) != len(nonempty):
            logger.warning(
                "PII outbound batch did not round-trip (%d fields in, %d parts "
                "back); falling back to per-field calls for this essay. The "
                "separator was altered by the Guardrail or present in the "
                "feedback text.",
                len(nonempty), len(parts),
            )
            out = list(texts)
            maps = list(empty_maps)
            units = result.char_units      # the batch call was already billed
            for i in nonempty:
                single = self._apply(texts[i], source="OUTPUT")
                out[i] = single.text
                maps[i] = single.restore_map
                units += single.char_units
            # Per-field numbering on this path, because each field was its own
            # pass. Cross-field placeholder identity is a property of the joined
            # call and does not survive the fallback — which is stated rather
            # than papered over, since a caller correlating names across fields
            # would otherwise be silently wrong on the essays that fell back.
            return OutboundBatch(out, units, False, tuple(maps))

        out = list(texts)
        maps = list(empty_maps)
        for i, part in zip(nonempty, parts, strict=True):  # equal by the guard above
            out[i] = part
            # Split by occurrence rather than by re-deriving: the placeholders
            # are unique strings over the joined document, so a field's map is
            # exactly the entries whose placeholder survived into that field.
            # Re-running detection per field would renumber, and renumbering is
            # the one thing this must not do.
            maps[i] = {
                placeholder: original
                for placeholder, original in result.restore_map.items()
                if placeholder in part
            }
        return OutboundBatch(out, result.char_units, True, tuple(maps))


#: Kinds whose trailing bare apostrophe is a possessive adlib must re-form.
_ADLIB_POSSESSIVE_KINDS = frozenset({"NAME", "PERSON", "SCHOOL", "ORGANIZATION",
                                     "LOCATION"})


def render_adlib(
    result: RedactionResult,
    original: str,
    *,
    seed: int | str = 0,
    identity: StudentIdentity | None = None,
    peers: bool = False,
    lists: Mapping[str, Any] | word_lists.ListSet | None = None,
) -> RedactionResult:
    """Rewrite a placeholder result with invented values in place of every placeholder.

    Covers exactly the spans ``result`` covers — it is a rendering of them, so
    recall and over-firing are the placeholder mode's. Every kind is rendered:
    names, schools, orgs and places from the vendored pools; SSNs, cards,
    phones, IPs and ZIPs as standard obviously-fake plugs; emails, handles and
    URLs through the name map; addresses, ages and dates of birth by their own
    rules; anything else as a shape-preserving scramble. See
    :mod:`vicary.adlib` for the rules.

    ``original`` is the text ``result`` was redacted from: every word in it is
    off-limits as an invented token, and it keys the draw together with
    ``seed``. ``identity``'s words are off-limits too.

    ``lists`` is read as :class:`Redactor`'s is (unset: the set a caller's
    ``lists.use`` put in scope, else ``VICARY_LISTS``, else the bundled lists): a
    swapped stop word is never invented, and a swapped given
    name or notable person decides what an invented one may be.

    Raises :class:`ValueError` when ``result`` carries placeholders its restore
    map cannot place — an unnumbered or Guardrail result.
    """
    spans = list(derive_spans(result.text, result.restore_map))
    if not spans:
        if _PLACEHOLDER.search(result.text):
            raise ValueError("adlib needs a numbered restore map to render over")
        return RedactionResult(text=result.text, intervened=result.intervened,
                               char_units=result.char_units,
                               restore_map=dict(result.restore_map),
                               render=RENDER_ADLIB)
    tokens = [result.text[span.new_start:span.new_end] for span in spans]
    kinded = [(placeholder_kind(token), result.restore_map[token])
              for token in tokens]
    # A bare possessive apostrophe the detector left outside a name-like span
    # ("{NAME_3}' cat") joins the span, so "James'" reads "Quincy's" and
    # "Smiths'" can take the plural of Smith's stand-in.
    for i, span in enumerate(spans):
        after = result.text[span.new_end:span.new_end + 2]
        if (kinded[i][0] in _ADLIB_POSSESSIVE_KINDS and after[:1] in ("'", "’")
                and not after[1:2].isalpha()
                and original[span.orig_end:span.orig_end + 1] == after[:1]):
            spans[i] = RedactionSpan(span.orig_start, span.orig_end + 1,
                                     span.new_start, span.new_end + 1)
            kinded[i] = (kinded[i][0], kinded[i][1] + after[:1])
    from vicary import gazetteer
    from vicary.name_candidates import _STOP_WORDS
    identity_values: tuple[str, ...] = ()
    if identity is not None:
        identity_values = tuple(v for v in (identity.first_name, identity.last_name,
                                            identity.school_name, *identity.extra_names)
                                if v)
    in_scope = word_lists.active() if lists is None else None
    swapped = in_scope if in_scope is not None else word_lists.resolve(lists)
    with word_lists.use(swapped):
        invented = invent(
            kinded, document=original, seed=seed,
            stop_words=_STOP_WORDS if swapped is None else swapped.stop_words,
            given_name=gazetteer.is_common_given_name, notable=gazetteer.is_notable,
            identity=identity_values, peers=peers,
        )
    out: list[str] = []
    rendered: list[tuple[RedactionSpan, str]] = []
    restore: dict[str, str] = {}
    adlib_map: dict[str, str] = {}
    prev = 0
    for span, (_, source), stand_in in zip(spans, kinded, invented.stand_ins,
                                           strict=True):
        out.append(result.text[prev:span.new_start])
        new_start = sum(map(len, out))
        out.append(stand_in)
        rendered.append((RedactionSpan(span.orig_start, span.orig_end,
                                       new_start, new_start + len(stand_in)),
                         source))
        # First original wins if two spans render alike ("McDonald" and
        # "Mcdonald" both read "Okafor"); `original()` is exact regardless,
        # because it reads the per-span originals.
        restore.setdefault(stand_in, source)
        adlib_map.setdefault(source, stand_in)
        prev = span.new_end
    out.append(result.text[prev:])
    return RedactionResult(
        text="".join(out), intervened=result.intervened,
        char_units=result.char_units, restore_map=restore, render=RENDER_ADLIB,
        adlib_map=adlib_map, adlib_spans=tuple(rendered),
        adlib_tokens=dict(invented.tokens),
    )


def _extract_masked_text(response: dict[str, Any], *, fallback: str) -> str:
    """Pull the masked text out of an ``apply_guardrail`` response.

    The response carries an ``outputs`` list of ``{"text": "..."}`` items; when
    the Guardrail anonymizes PII the masked text appears there. When the
    Guardrail made no changes ``outputs`` may be empty — fall back to the input.
    """
    outputs = response.get("outputs") or []
    parts = [o.get("text", "") for o in outputs if isinstance(o, dict)]
    joined = "".join(p for p in parts if p)
    return joined or fallback


def _gazetteer_oracles(level: str) -> dict:
    """Keyword arguments that wire the bundled gazetteer into ``guard-native`` mode.

    Imported lazily: a host running at :data:`NAMES_IDENTITY` never touches the
    2.1 MB asset, and a host that is not redacting at all never imports the
    gazetteer module. At the other two levels the first lookup pays the
    decompression; call :func:`vicary.gazetteer.load` at container init to move
    that off the first request.
    """
    if level == NAMES_IDENTITY:
        return {}
    from vicary.gazetteer import (
        is_common_given_name,
        is_notable,
        is_settlement,
        is_title,
        is_title_prefix,
        notability,
        vouches_for_a_given_name_in_corroboration,
    )

    return {
        # Generation and the oracle are ONE decision, not two. Generation alone
        # masks every public figure a student writes about; the oracle alone has
        # nothing to judge. There is no supported way to ask for half of this.
        "local_candidates": True,
        "notable": is_notable,
        "notability_tier": notability,
        "title": is_title,
        "title_prefix": is_title_prefix,
        # Wired at BOTH gazetteer levels, unlike `given_name` below. This one
        # decides a placeholder's type, not a verdict, so it has nothing to do
        # with which candidate routes are on.
        "settlement": is_settlement,
        # The one difference between the two gazetteer levels.
        "given_name": (
            is_common_given_name if level == NAMES_LOWERCASE else None
        ),
        # Paired with it deliberately. The corroboration floor is inert without
        # `given_name` — every rule that could read it is gated on an oracle
        # being supplied — so wiring it at the `gazetteer` level too would be a
        # dial that looks set and does nothing, which is worse than an absent
        # one.
        "given_name_corroboration": (
            vouches_for_a_given_name_in_corroboration
            if level == NAMES_LOWERCASE else None
        ),
    }


def build_redactor_if_enabled(
    kwarg_value: bool | str | None = None,
    *,
    client: GuardrailsClient | None = None,
    identity: StudentIdentity | None = None,
    names: str | None = None,
    names_outbound: str | None = None,
    render: str | None = None,
    adlib_seed: int | str | None = None,
    adlib_peers: bool = False,
    literary_cue_window: int | None = DEFAULT_LITERARY_CUE_WINDOW,
    sources: Iterable[str] | SourceAllowlist = (),
    source_rule: str | None = None,
    source_associations: Iterable[str] | None = None,
    source_association_settings: Mapping[str, Mapping[str, object]] | None = None,
    categories: Mapping[str, str] | str | None = None,
    lists: Mapping[str, Any] | None = None,
    candidate_source: CandidateSource | None = None,
    place_of_birth_keep: str = DEFAULT_PLACE_OF_BIRTH_KEEP,
    full_name_min_sitelinks: int = DEFAULT_FULL_NAME_MIN_SITELINKS,
) -> Redactor | None:
    """Return a :class:`Redactor` for the resolved mode, or ``None`` (off).

    The single entry point a host calls. ``None`` means the seam is inert and
    the caller proceeds unchanged.

    * ``guard-native`` (the production default) — the in-process offline classifier.
      Free, no network hop. ``identity`` supplies the writer's own name and
      school; without it the classifier still masks every structured entity,
      just not the names.
    * ``stub`` — the older offline masker, kept for the dev seam.
    * ``guard-bedrock`` — the real billed Bedrock pass. Raises when enabled without
      a configured Guardrail ID: fail closed rather than ship PII.

    ``literary_cue_window`` is how many words may separate a bare literary name
    ("Thor") from the genre word that keeps it; ``None`` accepts one anywhere.

    ``sources`` are the texts the assignment gave the student. Names they use are kept
    in ``guard-native`` mode. ``source_rule`` is ``strict`` (default), which still masks
    a name the essay ties to the writer, or ``every``. ``source_associations`` turns on
    more ways strict ties a name to the writer, by type (``familial``, ``social``,
    ``academic``, ``professional``, ``organizational``, ``setting``); all are off by
    default. ``source_association_settings`` replaces any type's ``terms``, ``cue``,
    ``proximity`` or ``ignore``, or the shared ``interaction`` cues; whatever it leaves
    out keeps its default. See :mod:`vicary.sources`.

    ``names`` selects how hard ``guard-native`` mode looks for names it was not handed
    — see :func:`name_detection`. It is a second dial rather than a fourth mode
    because it is orthogonal to *where* redaction runs, and because the two
    questions had been silently answered together: this function used to build
    the identity-only classifier unconditionally, so every deployment that
    turned redaction "on" got a detector with **0% recall on third-party names**
    and no signal anywhere that it had.

    ``render`` (``VICARY_RENDER``) picks how the inbound pass writes a redacted
    name — ``placeholder`` (default) or ``adlib`` — and ``adlib_seed``
    (``VICARY_ADLIB_SEED``) seeds the invented names. See :func:`render_mode`.
    Adlib applies to ``guard-native`` mode only; any other mode raises when asked for it.
    ``adlib_peers`` (default False) lets a literary-tier masked name draw a peer
    stand-in instead of a given name; see :mod:`vicary.adlib`.

    ``categories`` (``VICARY_CATEGORIES``) sets each detector category or entity
    type ``on``, ``skip`` or ``keep`` — see :mod:`vicary.categories`. Every type is
    on by default; any other setting needs ``guard-native`` mode and raises
    elsewhere.

    ``lists`` (``VICARY_LISTS``, a path to a JSON file) extends or replaces any of
    the twelve bundled word lists for this Redactor — see :mod:`vicary.lists`. Like
    ``categories``, it needs ``guard-native`` mode.

    ``candidate_source`` lets a host's own detector contribute name, place or
    organisation spans that then face guard-native's filters — see
    :data:`vicary.name_candidates.CandidateSource`, which states its offset unit, the
    text it sees, its per-pass cost and how a bad span fails. It needs ``guard-native`` mode;
    with redaction off it is ignored, like adlib, so a host can wire it always.

    ``place_of_birth_keep`` is how far up the hierarchy a first-person birth or origin
    cue keeps a place: ``state`` (default: first-level divisions and countries),
    ``country`` or ``none``; counties, cities and towns always mask. It is read case
    insensitively and checked in every mode; any value but the default needs
    ``guard-native`` mode and raises elsewhere.

    ``full_name_min_sitelinks`` is the fame dial: a ``full_name``-tier notable keeps
    only when its human has at least that many Wikidata sitelinks (10, 20, 50, 100
    or 200). 10, the default, is the tier as shipped; any other value needs
    ``guard-native`` mode and raises elsewhere.
    """
    mode = redaction_mode(kwarg_value)
    rendering = render_mode(render)
    seed = resolve_adlib_seed(adlib_seed)
    place_of_birth_keep = check_place_of_birth_keep(place_of_birth_keep)
    if place_of_birth_keep != DEFAULT_PLACE_OF_BIRTH_KEEP and mode not in (
            MODE_GUARD_NATIVE, MODE_OFF):
        raise ValueError(
            f"place_of_birth_keep {place_of_birth_keep!r} needs guard-native mode, not {mode!r}")
    full_name_min_sitelinks = check_full_name_min_sitelinks(full_name_min_sitelinks)
    if full_name_min_sitelinks != DEFAULT_FULL_NAME_MIN_SITELINKS and mode not in (
            MODE_GUARD_NATIVE, MODE_OFF):
        raise ValueError(
            f"full_name_min_sitelinks {full_name_min_sitelinks} needs guard-native mode, "
            f"not {mode!r}")
    if candidate_source is not None and mode not in (MODE_GUARD_NATIVE, MODE_OFF):
        raise ValueError(f"a candidate source needs guard-native mode, not {mode!r}")
    if rendering == RENDER_ADLIB and mode not in (MODE_GUARD_NATIVE, MODE_OFF):
        raise ValueError(
            f"adlib rendering needs guard-native mode (formerly local), not {mode!r}")
    if mode == MODE_OFF:
        return None
    if mode == MODE_GUARD_NATIVE:
        level = name_detection(names)
        outbound = name_detection_outbound(names_outbound, inbound=level)
        return Redactor(
            local=True, identity=identity, **_gazetteer_oracles(level),
            # None, not an equal dict: identical levels must share ONE classifier
            # rather than build two that behave the same. Two objects that agree
            # today are two objects that can stop agreeing, and the outbound
            # number would move with nothing in the config to explain it.
            outbound_oracles=(_gazetteer_oracles(outbound)
                              if outbound != level else None),
            render=rendering, adlib_seed=seed, adlib_peers=adlib_peers,
            literary_cue_window=literary_cue_window,
            sources=sources, source_rule=source_rule, source_associations=source_associations,
            source_association_settings=source_association_settings,
            categories=categories, lists=lists, candidate_source=candidate_source,
            place_of_birth_keep=place_of_birth_keep,
            full_name_min_sitelinks=full_name_min_sitelinks,
        )
    if mode == MODE_STUB:
        return Redactor(client=client, simulate=True, categories=categories, lists=lists)
    return Redactor(client=client, categories=categories, lists=lists)
