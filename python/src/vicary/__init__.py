"""vicary — scrub personal names out of student compositions, offline.

The problem is narrower and harder than "detect PII". Structured identifiers —
email, phone, SSN, card numbers — are a solved regex exercise. Names are not,
because in English prose a classmate and a public figure are the same object: two
capitalised words.

    My cousin Terrence Okonkwo came over            -> redact
    My inspiration, Vincent van Gogh, painted ...   -> keep

No syntactic feature separates those, so the separation is a lookup: a bundled
offline gazetteer of public figures, places, published works and fictional
characters, consulted by candidate *shape*, combined with same-document evidence
about how the writer uses each name. No model, no network, no cloud resource, no
per-request cost.

Typical use, from a host pipeline::

    from vicary import StudentIdentity, build_redactor_if_enabled

    redactor = build_redactor_if_enabled(identity=StudentIdentity(...))
    if redactor:
        result = redactor.redact_inbound(essay_text)
        ...                                   # score result.text
        feedback = redactor.redact_outbound(feedback)

``build_redactor_if_enabled`` returns ``None`` when redaction is configured off,
which is the default, so wiring it in changes nothing until it is turned on. See
:mod:`vicary.redaction` for the modes and :mod:`vicary.config` for every
environment variable this library reads.

Redaction is reversible: a result carries a ``restore_map`` from placeholder back
to the original span, so a host that needs to show a student their own words can
put them back.

What a host must NOT show is a placeholder it did not restore. Before text reaches
a reader, :func:`assert_no_placeholders` raises if any survives — vicary's own
grammar or the shapes a model writes when it paraphrases one — and
:func:`scrub_placeholders` removes them. See :mod:`vicary.placeholders`.

Subpackages, none of which the runtime path imports:

* :mod:`vicary.eval`    — the measurement corpus, fixture, and scoring harness.
* :mod:`vicary.bedrock` — the optional AWS Bedrock Guardrail arm, which exists
  mainly so the offline detector has an external baseline to be scored against.

Rebuilding the gazetteer is deliberately NOT here. It is the repository's build
mechanism, shared by all three front doors and owned by none of them, so
``pip install vicary`` carries the asset and not the SPARQL client that made it.
"""

from vicary._version import __version__
from vicary.adlib import AdlibPoolExhausted, restore_adlib
from vicary.local_classifier import (
    LocalNameClassifier,
    LocalRedactionResult,
    StudentIdentity,
)
from vicary.placeholders import (
    GENERIC_STAND_INS,
    OTHER_KIND,
    PLACEHOLDER_KINDS,
    PLACEHOLDER_LIKE,
    PlaceholderLeakError,
    PlaceholderMatch,
    ScrubResult,
    assert_no_placeholders,
    find_placeholders,
    has_placeholders,
    placeholder_kind,
    scrub_placeholders,
)
from vicary.redaction import (
    DEFAULT_NAME_DETECTION,
    DEFAULT_RENDER,
    MODE_GUARD_BEDROCK,
    MODE_GUARD_NATIVE,
    MODE_GUARDRAIL,
    MODE_LOCAL,
    MODE_OFF,
    MODE_STUB,
    NAMES_GAZETTEER,
    NAMES_IDENTITY,
    NAMES_LOWERCASE,
    RENDER_ADLIB,
    RENDER_PLACEHOLDER,
    OutboundBatch,
    RedactionResult,
    RedactionSpan,
    Redactor,
    build_redactor_if_enabled,
    derive_spans,
    name_detection,
    redaction_enabled,
    redaction_mode,
    render_adlib,
    render_mode,
    resolve_adlib_seed,
    to_original,
    to_redacted,
)

__all__ = [
    "AdlibPoolExhausted",
    "DEFAULT_NAME_DETECTION",
    "DEFAULT_RENDER",
    "RENDER_ADLIB",
    "RENDER_PLACEHOLDER",
    "render_adlib",
    "restore_adlib",
    "render_mode",
    "resolve_adlib_seed",
    "GENERIC_STAND_INS",
    "LocalNameClassifier",
    "LocalRedactionResult",
    "MODE_GUARD_BEDROCK",
    "MODE_GUARD_NATIVE",
    "MODE_GUARDRAIL",
    "MODE_LOCAL",
    "MODE_OFF",
    "MODE_STUB",
    "NAMES_GAZETTEER",
    "NAMES_IDENTITY",
    "NAMES_LOWERCASE",
    "OTHER_KIND",
    "OutboundBatch",
    "PLACEHOLDER_KINDS",
    "PLACEHOLDER_LIKE",
    "PlaceholderLeakError",
    "PlaceholderMatch",
    "RedactionResult",
    "RedactionSpan",
    "Redactor",
    "ScrubResult",
    "StudentIdentity",
    "__version__",
    "assert_no_placeholders",
    "build_redactor_if_enabled",
    "find_placeholders",
    "has_placeholders",
    "name_detection",
    "placeholder_kind",
    "redaction_enabled",
    "derive_spans",
    "redaction_mode",
    "scrub_placeholders",
    "to_original",
    "to_redacted",
]
