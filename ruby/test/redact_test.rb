# frozen_string_literal: true

# The public entry point: identity interpolation, the two passes, arm selection,
# and the restore map.
#
# The counterpart of `typescript/test/redact.test.ts`, case for case, and this
# port had none. `redact.rb` was exercised by every other Ruby suite *through*
# `Vicary.redact` and by both parity probes, but nothing tested arm selection or
# the restore map directly.
#
# The conformance suite scores exactly one arm — `local-gazetteer-lowercase` — so
# nothing there distinguishes the other two levels from it, or from each other. A
# level that silently resolved to the wrong bundle would leave every frame
# matching and every log line reporting spans while the deployment found a
# different set of names than it was configured to.
#
# The declared gap this closes is recorded in `conformance/coverage.json`, and
# `tools/tests/test_coverage_parity.py` fails if its entry outlives it.

require "minitest/autorun"
require "set"

require "vicary"

class RedactTest < Minitest::Test
  Person = Struct.new(:first_name, :last_name, :school_name, keyword_init: true)

  IDENTITY = Person.new(first_name: "Marguerite", last_name: "Delacroix-Whitfield",
                        school_name: "Westfield High School").freeze

  # -------------------------------------------------------------------------
  # Resolving the level
  # -------------------------------------------------------------------------

  def test_each_levels_own_name_resolves_to_it
    assert_equal Vicary::NAMES_IDENTITY, Vicary.name_detection(Vicary::NAMES_IDENTITY)
    assert_equal Vicary::NAMES_GAZETTEER, Vicary.name_detection(Vicary::NAMES_GAZETTEER)
    assert_equal Vicary::NAMES_LOWERCASE, Vicary.name_detection(Vicary::NAMES_LOWERCASE)
  end

  def test_the_aliases_a_host_is_likely_to_write_resolve
    # A host configuring this from an env file writes "true", not
    # "gazetteer-lowercase". Matching the reference's alias sets rather than
    # demanding the canonical spelling.
    %w[off none 0 false no].each do |alias_|
      assert_equal Vicary::NAMES_IDENTITY, Vicary.name_detection(alias_), alias_
    end
    %w[on 1 true yes names].each do |alias_|
      assert_equal Vicary::NAMES_GAZETTEER, Vicary.name_detection(alias_), alias_
    end
    %w[lowercase full max gazetteer_lowercase].each do |alias_|
      assert_equal Vicary::NAMES_LOWERCASE, Vicary.name_detection(alias_), alias_
    end
    assert_equal Vicary::NAMES_GAZETTEER, Vicary.name_detection("  GaZeTTeer  ")
  end

  def test_an_unrecognized_value_falls_to_the_default_not_to_identity
    # The opposite of the redaction-mode dial's fail-safe, and deliberately so.
    # There, a typo makes the host behave as it did before redaction existed — a
    # recoverable non-event. Here, dropping silently to `identity` would leave
    # redaction ON and reporting spans while finding none of the names a reader
    # would call PII: a failure that looks exactly like success from every log
    # line and every metric.
    assert_equal Vicary::DEFAULT_NAME_DETECTION, Vicary.name_detection("gazeteer") # one 't'
    assert_equal Vicary::DEFAULT_NAME_DETECTION, Vicary.name_detection("yes please")
    assert_equal Vicary::NAMES_LOWERCASE, Vicary::DEFAULT_NAME_DETECTION
  end

  def test_an_empty_value_is_not_a_request_for_identity_only
    # "" is unset, not "off" — it has to reach the default. The alias set
    # contains several falsy-looking strings, so this is one guard away from
    # inverting.
    assert_equal Vicary::DEFAULT_NAME_DETECTION, Vicary.name_detection("")
    assert_equal Vicary::DEFAULT_NAME_DETECTION, Vicary.name_detection("   ")
  end

  # -------------------------------------------------------------------------
  # What a level wires in
  # -------------------------------------------------------------------------

  def test_the_identity_level_loads_no_gazetteer_and_generates_nothing
    oracles = Vicary.gazetteer_oracles(Vicary::NAMES_IDENTITY)
    assert_equal false, oracles[:candidates]
    assert_equal [:candidates], oracles.keys
  end

  def test_generation_and_the_oracle_are_one_decision_not_two
    # Generation alone masks every public figure a student writes about; the
    # oracle alone has nothing to judge. Neither level may supply half.
    [Vicary::NAMES_GAZETTEER, Vicary::NAMES_LOWERCASE].each do |level|
      oracles = Vicary.gazetteer_oracles(level)
      assert_equal true, oracles[:candidates], level
      %i[notable notability_tier title title_prefix].each do |key|
        assert oracles.key?(key), "#{level} should wire #{key}"
        refute_nil oracles[key], "#{level}'s #{key}"
      end
    end
  end

  def test_the_lowercase_route_is_the_only_difference_between_the_two_levels
    gazetteer = Vicary.gazetteer_oracles(Vicary::NAMES_GAZETTEER)
    lowercase = Vicary.gazetteer_oracles(Vicary::NAMES_LOWERCASE)
    refute gazetteer.key?(:given_name)
    assert lowercase.key?(:given_name)
    # The corroboration floor travels WITH the route rather than separately: it
    # is read only by a rule that is itself gated on `given_name`, so wiring it
    # at the bare level would be a dial that looks set and does nothing.
    refute gazetteer.key?(:given_name_corroboration)
    assert lowercase.key?(:given_name_corroboration)
    # The settlement oracle is wired at BOTH, unlike `given_name`: it decides a
    # placeholder's TYPE, not a verdict, so it has nothing to do with which
    # candidate routes are on. Presence rather than identity, because each call
    # builds fresh lambdas here — the TypeScript counterpart can compare the
    # function references and this port cannot.
    assert gazetteer.key?(:settlement)
    assert lowercase.key?(:settlement)
    assert_equal %i[given_name given_name_corroboration],
                 lowercase.keys - gazetteer.keys
  end

  # -------------------------------------------------------------------------
  # The levels, end to end
  # -------------------------------------------------------------------------

  def test_only_the_lowercase_level_reaches_a_student_who_writes_without_capitals
    # The arm's whole reason to exist. Capitalisation is the primary signal, so
    # a composition typed in lowercase is invisible to the level below.
    text = "then terrence okonkwo showed up and everything changed for me."
    assert_equal text, Vicary.redact(text, IDENTITY, names: Vicary::NAMES_IDENTITY)
    assert_equal text, Vicary.redact(text, IDENTITY, names: Vicary::NAMES_GAZETTEER)
    assert_equal "then {NAME_1} showed up and everything changed for me.",
                 Vicary.redact(text, IDENTITY, names: Vicary::NAMES_LOWERCASE)
  end

  def test_the_identity_level_still_masks_every_structured_entity
    # Turning name detection off is not turning redaction off. A caller who
    # picks `identity` for its precision still gets the syntax, which is the half
    # regex scored 100% on.
    assert_equal "Call me at {PHONE_1} or {EMAIL_1}.",
                 Vicary.redact("Call me at 555-123-4567 or rosa@example.org.",
                               IDENTITY, names: Vicary::NAMES_IDENTITY)
  end

  def test_a_keep_from_the_assignment_prompt_survives_the_detector
    # The prompt_context leg: exact, free, zero false positives. Left EMPTY when
    # the golden was generated, so no frame exercises it — this is the only thing
    # that does.
    text = "I wrote about Ngozi Adeyemi for class last spring."
    assert_match(/\{NAME_1\}/, Vicary.redact(text, IDENTITY))
    assert_equal text, Vicary.redact(text, IDENTITY, keep: Set.new(["Ngozi Adeyemi"]))
  end

  # -------------------------------------------------------------------------
  # Numbering, across both passes
  # -------------------------------------------------------------------------

  def test_one_minter_serves_both_passes_so_indices_never_collide
    # The defect numbering exists to remove: two minters would restart each
    # counter and hand {NAME_1} to the student and to a classmate both.
    masked, n_masked, restore_map = Vicary.redact_with_report(
      "Marguerite Delacroix-Whitfield and Terrence Okonkwo both stayed after class.",
      IDENTITY,
    )
    assert_equal "{NAME_1} and {NAME_2} both stayed after class.", masked
    assert_equal 2, n_masked
    assert_equal [["{NAME_1}", "Marguerite Delacroix-Whitfield"],
                  ["{NAME_2}", "Terrence Okonkwo"]],
                 restore_map.to_a
  end

  def test_the_unnumbered_arm_reproduces_the_older_output_and_is_not_restorable
    # Kept measurable rather than deleted, and this is the measurement: two
    # people collapse to one token, so no map keyed on it can put either back.
    # Unnumbered output round-tripped 36% of injected essays.
    text = "Marguerite Delacroix-Whitfield and Terrence Okonkwo stayed."
    masked, _n, restore_map = Vicary.redact_with_report(text, IDENTITY,
                                                       number_placeholders: false)
    assert_equal "{NAME} and {NAME} stayed.", masked
    refute_equal text, Vicary.restore(masked, restore_map)
  end

  def test_empty_text_is_returned_unchanged_with_an_empty_report
    masked, n_masked, restore_map = Vicary.redact_with_report("", IDENTITY)
    assert_equal "", masked
    assert_equal 0, n_masked
    assert_equal 0, restore_map.size
  end

  # -------------------------------------------------------------------------
  # The batched pass. Counterpart of `typescript/test/redact.test.ts`, case for
  # case, and of the Python reference's `redact_outbound_batch`, whose contract
  # `scripts/redaction_parity.rb` diffs these bytes against.
  # -------------------------------------------------------------------------

  def test_batch_numbers_across_fields_rather_than_within_them
    # The property the joined pass exists for: one entity, one placeholder, in
    # every field it appears in. Per-field passes would restart the counter and
    # hand `{NAME_1}` to two different people.
    texts = ["Terrence and Samantha both helped.", "Ask Terrence again."]
    masked, n, maps, batched = Vicary.redact_batch_with_report(texts, IDENTITY)

    assert batched
    assert_equal 3, n
    assert_equal "{NAME_1} and {NAME_2} both helped.", masked[0]
    assert_equal "Ask {NAME_1} again.", masked[1]
    assert_equal "Terrence", maps[0]["{NAME_1}"]
    assert_equal "Terrence", maps[1]["{NAME_1}"],
                 "the same person must carry the same placeholder in both fields"
  end

  def test_batch_returns_one_map_per_field_positionally
    texts = ["Terrence helped.", "", "Nothing to mask here."]
    masked, _n, maps, _batched = Vicary.redact_batch_with_report(texts, IDENTITY)

    assert_equal texts.length, maps.length
    assert_equal "", masked[1]
    assert_empty maps[1], "an empty field gets an empty map, not a missing one"
    assert_empty maps[2], "a field nothing was masked in gets an empty map"
  end

  def test_batch_of_one_nonempty_field_still_reports_its_map
    masked, n, maps, batched = Vicary.redact_batch_with_report(["", "Terrence helped."], IDENTITY)

    assert batched
    assert_equal 1, n
    assert_equal "{NAME_1} helped.", masked[1]
    assert_equal "Terrence", maps[1]["{NAME_1}"]
    assert_empty maps[0]
  end

  def test_batch_of_nothing_is_not_an_error
    assert_equal [[], 0, [], true], Vicary.redact_batch_with_report([], IDENTITY)

    masked, n, maps, batched = Vicary.redact_batch_with_report(["", ""], IDENTITY)
    assert_equal ["", ""], masked
    assert_equal 0, n
    assert_equal [{}, {}], maps
    assert batched
  end

  def test_batch_falls_back_per_field_when_the_separator_is_in_the_text
    # A field carrying the separator splits into more parts than went in. The
    # answer is per-field passes and `batched == false` — never a mis-aligned
    # list, because one field's suggestion pasted into another's is worse than a
    # slower call. Cross-field numbering does not survive it, which is the
    # reason the flag is returned rather than swallowed.
    texts = ["Terrence helped#{Vicary::BATCH_SEPARATOR}and left.", "Samantha too."]
    masked, n, maps, batched = Vicary.redact_batch_with_report(texts, IDENTITY)

    refute batched, "the round trip did not hold, so the caller has to be told"
    assert_equal 2, n
    assert_includes masked[0], "{NAME_1}"
    assert_equal "Terrence", maps[0]["{NAME_1}"]
    assert_equal "Samantha", maps[1]["{NAME_1}"],
                 "per-field numbering on the fallback path, as documented"
  end

  def test_splitting_a_joined_map_reads_occurrence_and_not_order
    map = { "{NAME_1}" => "Terrence", "{NAME_2}" => "Samantha" }
    parts = ["{NAME_2} first.", "{NAME_1} second.", "neither."]

    assert_equal [
      { "{NAME_2}" => "Samantha" },
      { "{NAME_1}" => "Terrence" },
      {},
    ], Vicary.split_joined_restore_map(map, parts)
  end

  def test_batch_masked_bytes_equal_the_single_pass_over_the_joined_document
    # The batch must be the joined pass and nothing else: any extra
    # normalisation here would be a second detector nobody is measuring.
    texts = ["Terrence and Samantha both helped.", "Ask Terrence again."]
    joined = texts.join(Vicary::BATCH_SEPARATOR)
    masked, = Vicary.redact_batch_with_report(texts, IDENTITY)

    assert_equal Vicary.redact(joined, IDENTITY), masked.join(Vicary::BATCH_SEPARATOR)
  end

  def test_the_assignments_sources_keep_their_names_unless_the_essay_ties_one_to_the_writer
    sources = ["The Story of Thor tells how Thor lost his hammer."]
    essay = "Thor carried a hammer. Yesterday Thor and I walked home."
    refute_includes Vicary.redact("Thor carried a hammer.", IDENTITY), "Thor"
    assert_includes Vicary.redact("Thor carried a hammer.", IDENTITY, sources: sources), "Thor"
    refute_includes Vicary.redact(essay, IDENTITY, sources: sources), "Thor"
    assert_includes Vicary.redact(essay, IDENTITY, sources: sources, source_rule: "every"), "Thor"
    built = Vicary::Sources::Allowlist.new(sources, "every")
    assert_equal Vicary.redact(essay, IDENTITY, sources: sources, source_rule: "every"),
                 Vicary.redact(essay, IDENTITY, sources: built)
    assert_raises(ArgumentError) { Vicary.redact(essay, IDENTITY, sources: sources, source_rule: "loose") }
  end

  def test_the_source_associations_are_off_by_default_and_refuse_what_they_cannot_read
    sources = ["The Story of Thor tells how Thor lost his hammer."]
    lent = "I lent my calculator to Thor before the test."
    assert_includes Vicary.redact(lent, IDENTITY, sources: sources), "Thor"
    refute_includes Vicary.redact(lent, IDENTITY, sources: sources, source_associations: ["social"]), "Thor"
    refute_includes Vicary.redact(lent, IDENTITY, sources: sources, source_associations: ["setting"]), "Thor"
    assert_includes Vicary.redact("Thor lost his hammer again.", IDENTITY, sources: sources, source_associations: ["setting"]), "Thor"
    ["relationship", "school_life", "loose"].each do |name|
      assert_raises(ArgumentError) { Vicary.redact(lent, IDENTITY, sources: sources, source_associations: [name]) }
    end
    assert_raises(ArgumentError) { Vicary.redact(lent, IDENTITY, sources: sources, source_associations: "social") }
    assert_raises(ArgumentError) do
      Vicary.redact(lent, IDENTITY, sources: sources, source_rule: "every", source_associations: ["social"])
    end
    sidekick = "My sidekick Thor came."
    assert_includes Vicary.redact(sidekick, IDENTITY, sources: sources, source_associations: ["social"]), "Thor"
    refute_includes Vicary.redact(sidekick, IDENTITY, sources: sources, source_associations: ["social"],
                                            source_association_settings: { social: { terms: ["sidekick"] } }), "Thor"
    far = "Thor fought the giants far from the lunch."
    kwargs = { sources: sources, source_associations: ["setting"] }
    assert_includes Vicary.redact(far, IDENTITY, **kwargs, source_association_settings: { setting: { proximity: 2 } }), "Thor"
    refute_includes Vicary.redact(far, IDENTITY, **kwargs, source_association_settings: { setting: { proximity: 7 } }), "Thor"
    [["social"], { relationship: { terms: ["pal"] } }, { social: ["pal"] }, { social: { words: ["pal"] } },
     { social: { terms: "pal" } }, { social: { terms: ["Pal"] } }, { social: { terms: [] } },
     { social: { terms: ["aa … bb"] } }, { social: { cue: "nearby" } }, { setting: { proximity: 0 } },
     { setting: { proximity: 51 } }, { setting: { proximity: true } }, { setting: { proximity: "paragraph" } },
     { setting: { ignore: ["Lunch"] } }, { interaction: { actions_on_writer: ["aa … bb"] } },
     { interaction: { relation_words: ["pal"] } }].each do |settings|
      assert_raises(ArgumentError, settings.inspect) do
        Vicary.redact(sidekick, IDENTITY, sources: sources, source_association_settings: settings)
      end
    end
  end

  def test_the_caller_sets_how_near_a_genre_word_must_be
    text = "We read a novel in class last week and then Thor walked home with us."
    refute_includes Vicary.redact(text, IDENTITY), "Thor"
    assert_includes Vicary.redact(text, IDENTITY, literary_cue_window: nil), "Thor"
    # "Thor and I" is the writer's own first-person tie, which outweighs the
    # literary keep whatever the window is.
    tied = "We read a novel in class last week and then Thor and I walked home."
    refute_includes Vicary.redact(tied, IDENTITY, literary_cue_window: nil), "Thor"
    near = "The god Thor carried a hammer."
    assert_includes Vicary.redact(near, IDENTITY), "Thor"
    refute_includes Vicary.redact(near, IDENTITY, literary_cue_window: 0), "Thor"
  end

  def test_a_corroborated_surname_keeps_no_uncued_literary_name
    # "Abraham Lincoln" corroborates bare "Lincoln"; that must not keep a bare "Thor" no cue vouches for.
    text = "Abraham Lincoln gave a speech, and Lincoln won. Then Thor walked home."
    masked = Vicary.redact(text, IDENTITY)
    assert_includes masked, "and Lincoln won"
    refute_includes masked, "Thor"
    assert_includes Vicary.redact(text.sub("Then", "The myth says"), IDENTITY), "Thor"
  end

  # --- D4 (0.4.0): collect structured spans, then names on the rendered text ---

  def test_a_candidate_inside_another_is_masked_whole_not_spliced_twice
    # Generation emits "TEENAGE GIRL" and "AGE" inside it. Sequential splicing
    # wrote the second over the first's placeholder.
    text = "SOME BOOKS TALK ABOUT THE REAL DEAL. LIKE HOW TEENAGE GIRL BEING A " \
           "MOTHER AT A YOUNG AGE IS HARD."
    masked, _n, restore_map = Vicary.redact_with_report(text, Person.new)
    refute_includes masked, "TEEN"
    refute_match(/\}[A-Z_0-9]*\}|\w\{|\}\w/, masked)
    assert_equal text, Vicary.restore(masked, restore_map)
  end

  def test_a_url_is_not_evidence_for_a_name_in_the_prose
    # Read raw, the capitalised "Google" inside the URL corroborates the
    # sentence-initial one; names read the text with the URL already replaced.
    text = "Do you ever have a question? www.Google.com has the answer! It finds " \
           "videos, pictures, translators, etc. Google is not the only search engine."
    masked, _n, _map = Vicary.redact_with_report(text, Person.new)
    assert_includes masked, "{URL_1}"
    assert_includes masked, "etc. Google is"
  end

  def test_overlapping_structured_spans_go_to_the_earlier_pass
    # The email's local part is also a name; EMAIL is listed first and wins.
    identity = Person.new(first_name: "Maya", last_name: "Lopez")
    masked, _n, restore_map = Vicary.redact_with_report(
      "Write to maya.lopez@example.com or Maya Lopez.", identity, names: "none"
    )
    assert_equal "Write to {EMAIL_1} or {NAME_1}.", masked
    assert_equal({ "{EMAIL_1}" => "maya.lopez@example.com", "{NAME_1}" => "Maya Lopez" },
                 restore_map.to_h)
  end

  # Every word class was `[A-Za-z]`, so "Dueñas" became "{NAME_1}ñas".
  def test_an_accented_name_is_masked_whole_not_cut_at_the_accent
    {
      "María José Dueñas came." => "{NAME_1} came.",
      "Inés Orta came." => "{NAME_1} came.",
      "My sister Úrsula Galván is in college." => "My sister {NAME_1} is in college.",
    }.each do |text, masked|
      assert_equal masked, Vicary.redact(text, IDENTITY, names: Vicary::NAMES_GAZETTEER), text
    end
  end

  def test_mask_unless_vouched_masks_an_unvouched_subject_of_a_person_verb
    none = Person.new(first_name: "", last_name: "", school_name: "")
    run = ->(t) { Vicary.redact(t, none, names: "gazetteer-lowercase") }
    [['We went home. Horus said, "I will go."', "Horus"],
     ["Zorvath always finishes the draft early.", "Zorvath"],
     ["Don said hello.", "Don"]].each do |text, name|
      refute_includes run.call(text), name, text
    end
    # Vouched for, ordinary, or written lower case elsewhere: kept.
    [["Laughter played a big role in the story.", "Laughter"],
     ["Will said no.", "Will"],
     ["Gatsby walked to the dock in The Great Gatsby.", "Gatsby"],
     ["Frodo said hi. He liked frodo a lot.", "Frodo"]].each do |text, kept|
      assert_includes run.call(text), kept, text
    end
  end

  def test_a_literary_cue_distance_is_counted_in_the_writers_words
    own = Person.new(first_name: "Marguerite", last_name: "Delacroix-Whitfield", school_name: "")
    none = Person.new(first_name: "", last_name: "", school_name: "")
    run = ->(t, who) { Vicary.redact(t, who, names: "gazetteer-lowercase") }
    assert_equal "The myth of {NAME_1} and {NAME_2}.",
                 run.call("The myth of Marguerite Delacroix-Whitfield and Thor.", own)
    assert_equal "The myth said call {PHONE_1} or Thor.",
                 run.call("The myth said call 555 867 5309 or Thor.", none)
    # Inside the name pass the text was already the writer's.
    refute_includes run.call("The myth said Terrence Okonkwo and Thor left.", none), "Thor"
    assert_includes run.call("The myth of Terrence and Thor.", none), "Thor"
  end
end
