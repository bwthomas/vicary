# frozen_string_literal: true

# The port's tokenisation and capitalisation primitives, against the shared spec.
#
# `conformance/frames.json` scores finished output, which is the right final bar
# and a poor first one: a port with nothing implemented scores 0 of 38 and learns
# nothing about which of the forty-odd primitives underneath is wrong.
# `primitives.json` is that missing layer — generated from the Python functions,
# byte-compared against a fresh export by `python/tests/test_conformance.py`, and
# read here rather than transcribed.
#
# **Not a score and not a gate.** A port can be green in this file and mask
# nothing. The frames are still what says a port works; this only says which brick
# is crooked, and says it in one run instead of a bisect.
#
# It is also the answer to a measurement taken on this port the day it landed: of
# eight deliberate mutations to `candidates.rb` — reversed sort ties, swapped
# precedence rows, a wrong corroborating tier, a disabled apostrophe trim — the 36
# conformance frames caught exactly one. The frames say the port works on the
# fixture; this file says the port is the same detector.

require "minitest/autorun"
require "set"

require "vicary"

class PrimitivesTest < Minitest::Test
  SPEC = Vicary::Conformance.load_primitives

  C = Vicary::Candidates

  # The stand-in oracles, built from the spec's own lists.
  #
  # Their semantics are stated in the generator and must be implemented exactly;
  # a port that folds differently here is measuring its fold, not its scan. Real
  # gazetteer tiers are deliberately not used — a primitive that disagreed would
  # then be indistinguishable from a tier lookup that disagreed.
  SETTLEMENTS = Set.new(SPEC["oracles"]["settlements"])
  TITLES = SPEC["oracles"]["titles"]
  GIVEN_NAMES = Set.new(SPEC["oracles"]["given_names"])
  FULL_NAMES = Set.new(SPEC["oracles"]["full_names"])
  ICONIC_SURNAMES = Set.new(SPEC["oracles"]["iconic_surnames"])

  IS_SETTLEMENT = ->(name) { SETTLEMENTS.include?(name.downcase) }
  IS_TITLE = ->(text) { TITLES.include?(text.downcase.gsub("’", "'")) }
  IS_TITLE_PREFIX = ->(key) { TITLES.any? { |t| t == key || t.start_with?("#{key} ") } }
  IS_GIVEN = ->(token) { GIVEN_NAMES.include?(token.downcase) }

  # The tier oracle's four answers, spelled exactly as the generator states them.
  # `place` is here rather than folded into "not full_name" because it is the tier
  # whose keeps must NOT license a surname, and a port that dropped it would be
  # indistinguishable from one that never had it.
  TIER_OF = lambda do |name|
    key = name.downcase
    if FULL_NAMES.include?(key) then "full_name"
    elsif ICONIC_SURNAMES.include?(key) then "iconic_short"
    elsif SETTLEMENTS.include?(key) then "place"
    else "not_notable"
    end
  end
  IS_NOTABLE = ->(name) { TIER_OF.call(name) != "not_notable" }

  # The oracle set the spec's `find_candidates` section is generated with.
  WIRED = {
    given_name: IS_GIVEN, title: IS_TITLE, title_prefix: IS_TITLE_PREFIX,
    settlement: IS_SETTLEMENT,
  }.freeze
  # The full masking wiring the spec's `mask_candidates` arm is generated with.
  MASKING = WIRED.merge(notable: IS_NOTABLE, notability_tier: TIER_OF).freeze

  CORPUS = SPEC["corpus"]
  LISTS = SPEC["token_lists"]
  SPANS = SPEC["span_cases"]
  # The surname functions are keyed by the name itself, so the input *is* the key.
  NAME_FORMS = SPEC["name_forms"].to_h { |n| [n, n] }
  STOP_TOKENS = SPEC["stop_tokens"].to_h { |t| [t, t] }
  KEEPS = Set.new(SPEC["keeps"])

  # Every section this file checks. Read by the completeness test at the bottom.
  CHECKED = []

  class << self
    # Run one section over every case the spec lists for it.
    #
    # The section is read out of `spec["cases"]` rather than iterated from the
    # corpus, so a section the generator stopped emitting fails loudly here
    # instead of passing vacuously. That is the same reasoning as the asset's
    # declared tier counts: a silent shrinkage reads as a pass.
    def section(name, inputs, &produce)
      CHECKED << name
      define_method(:"test_primitive_#{name}") do
        cases = SPEC["cases"][name]
        refute_nil cases, "the spec has no `#{name}` section"
        refute_empty cases,
                     "the spec's `#{name}` section is empty, so this test checks nothing"
        cases.each do |case_name, expected|
          input = inputs[case_name]
          refute_nil input,
                     "`#{name}` names case #{case_name}, which the spec's inputs do not"
          produced = jsonable(produce.call(input, case_name))
          message = "#{name}[#{case_name}] — input #{input.inspect}"
          # `bare_surname_key` answers nil for most of its inputs, and minitest
          # refuses `assert_equal nil` outright rather than comparing it.
          if expected.nil?
            assert_nil produced, message
          else
            assert_equal expected, produced, message
          end
        end
      end
    end
  end

  # Round-trip through JSON so a Set, a Struct or a symbol compares as the plain
  # data the spec holds rather than by Ruby identity.
  def jsonable(value)
    JSON.parse(JSON.generate(value))
  end

  # `[start, end, matched]` per match — the shape the generator emits.
  def self.matches(pattern, text)
    C.each_match(text, pattern).map { |m| [m.begin(0), m.begin(0) + m[0].length, m[0]] }
  end

  # `[start, end, text, kind]` per candidate — the shape the generator emits.
  def self.as_rows(candidates)
    candidates.map { |c| [c.start, c.end, c.text, c.kind] }
  end

  def test_the_specs_constants_are_this_builds_constants
    # Emitted as data because a port that reads the corpus off the spec and the
    # thresholds off a literal it typed can pass every case below and still be
    # tuned differently — the corpus simply may not contain the input that
    # separates 2 from 3.
    assert_equal SPEC["constants"], {
      "allcaps_run" => C::ALLCAPS_RUN,
      "drops_capitals_min_rate" => C::DROPS_CAPITALS_MIN_RATE,
      "heading_max_chars" => C::HEADING_MAX_CHARS,
      "lowercase_min_tokens" => C::LOWERCASE_MIN_TOKENS,
      "marks_proper_nouns_min" => C::MARKS_PROPER_NOUNS_MIN,
      "phonetic_register_min" => C::PHONETIC_REGISTER_MIN,
      "relation_window" => C::RELATION_WINDOW,
      "stop_words" => C.stop_words.size,
      "stop_words_never_capitalised" => C.never_capitalised.size,
      "stop_words_sometimes_capitalised" => C.sometimes_capitalised.size,
      "title_max_tokens" => C::TITLE_MAX_TOKENS,
    }
  end

  def test_the_specs_precedence_table_is_this_builds_precedence_table
    # The rows are emitted as data for the same reason the constants are: a port
    # that reads the corpus off the spec and orders its own rows by hand can pass
    # every case below and still resolve a collision the other way. `classify`
    # cannot catch that on its own — a kept span and a span typed NAME are the
    # same string there — which is what `masks_with_settlement` is for.
    assert_equal SPEC["precedence"],
                 C::PRECEDENCE.map { |r| { "kind" => r.kind, "mask" => r.mask, "tag" => r.tag } }
  end

  def test_the_specs_suffix_lists_are_this_builds_suffix_lists
    # The two classification arms are only as ported as the words they read, and
    # the token lists reach 3 of 46 organisation suffixes and 3 of 36 landmark
    # suffixes — `inc`, `school`, `church` and `library`, `memorial`, `park`.
    # Every other entry was hand-transliterated and, until this assertion,
    # checked by nothing: a port missing `hospital` or `valley` stayed green
    # here, in the frames, and in the gates, and would quietly keep a town or
    # mask a landmark in prose the fixture happens not to contain.
    assert_equal SPEC["suffixes"]["organization"], C::ORG_SUFFIXES.to_a.sort
    assert_equal SPEC["suffixes"]["landmark"], C::LANDMARK_SUFFIXES.to_a.sort
    assert_equal SPEC["suffixes"]["surname_landmark"], C::SURNAME_LANDMARKS.to_a.sort
    assert_equal SPEC["suffixes"]["surname_everyday"], C::EVERYDAY_SURNAMES.to_a.sort
    assert_equal SPEC["suffixes"]["surname_everyday_place"], C::EVERYDAY_PLACE_SURNAMES.to_a.sort
    assert_equal SPEC["suffixes"]["surname_small_word"], C::SMALL_WORD_SURNAMES.to_a.sort
  end

  def test_the_specs_hand_typed_word_lists_are_this_builds_in_order
    # The last data in candidate generation that no case pins: the spec's inputs
    # exercise 7 of 32 honorifics, 3 of 19 particles and 2 of 16 clitics.
    # Compared IN ORDER, not sorted — honorifics and particles become regex
    # alternations and `without_clitic` strips the first match, so a port that
    # reordered any of them builds a different pattern while holding the same
    # set.
    assert_equal SPEC["word_lists"]["honorifics"], C::HONORIFICS
    assert_equal SPEC["word_lists"]["particles"], C::PARTICLES
    assert_equal SPEC["word_lists"]["clitics"], C::CLITICS
    # Keys in insertion order, which the reference keeps sorted.
    assert_equal SPEC["word_lists"]["phonetic_function_words"], C::PHONETIC_FUNCTION_WORDS.keys
  end

  def test_the_specs_relation_word_lists_are_this_builds
    # Same argument as the suffix lists: 37 cues, 13 proximity phrases and 6
    # pronouns, every one typed by hand in each port, and the span cases exercise
    # only a fraction of them. `overridable_tiers` is the policy half — a port
    # that let the override reach `place` would redact a town the tier
    # deliberately keeps, and no case would say so.
    assert_equal SPEC["relation"]["cues"], C::RELATION_CUES.to_a.sort
    assert_equal SPEC["relation"]["proximity_cues"], C::PROXIMITY_CUES
    assert_equal SPEC["relation"]["first_person"], C::FIRST_PERSON.to_a.sort
    assert_equal SPEC["relation"]["overridable_tiers"], C::OVERRIDABLE_TIERS.to_a.sort
  end

  def test_the_specs_mask_unless_vouched_lists_and_questions_are_this_builds
    # Both lists are typed by hand in each port; the questions pin the adverb
    # slot, the -ly reach, the plural-noun trim and the lexicon's possessive fold.
    spec = SPEC["subject_of_a_clause"]
    assert_equal spec["verbs"], C::CLAUSE_VERBS.to_a.sort
    assert_equal spec["adverbs"], C::CLAUSE_ADVERBS.to_a.sort
    spec["leads_a_clause"].each do |q|
      assert_equal q["leads"], C.leads_a_clause?(q["text"], q["end"]), q["text"].inspect
    end
    spec["common_lower_case"].each do |q|
      assert_equal q["common"], C.common_lower_case_word?(q["word"]), q["word"]
    end
  end

  def test_the_specs_corroborating_tier_is_this_builds
    # The policy string, checked separately for the reason `constants` is: a port
    # that compared against "person" or "notable" corroborates nothing, and every
    # corpus entry still passes because the spans involved were being masked
    # either way. The failure is silent in output and visible only here.
    assert_equal SPEC["corroboration"]["tier"], C::CORROBORATING_TIER
  end

  def test_a_bare_literary_names_evidence_matches_the_reference
    spec = SPEC["literary_evidence"]
    assert_equal spec["default_window"], C::DEFAULT_LITERARY_CUE_WINDOW
    assert_equal spec["cues"], C::LITERARY_CUES.to_a.sort
    tier = ->(name) { spec["tiers"].fetch(name.downcase, "not_notable") }
    spec["cases"].each do |row|
      got = C::LiteraryEvidence.new(row["text"], tier, row["window"]).vouches_for?(row["name"])
      assert_equal row["vouches"], got, row.inspect
    end
  end

  def test_a_classmate_named_for_a_figure_leaks_exactly_the_references_names
    spec = SPEC["classmate_probe"]
    none = Struct.new(:first_name, :last_name, :school_name, keyword_init: true)
                 .new(first_name: "", last_name: "", school_name: "")
    got = spec["names"].select do |name|
      Vicary.redact(spec["frame"].sub("{name}", name), none, names: "gazetteer-lowercase").include?(name)
    end
    assert_equal spec["leaks"], got
  end

  def test_an_assignments_sources_give_the_references_list_and_answers
    spec = SPEC["source_allowlist"]
    assert_equal spec["rules"], Vicary::Sources::RULES
    assert_equal spec["function_words"], Vicary::Sources::FUNCTION_WORDS.to_a.sort
    assert_equal spec["default_rule"], Vicary::Sources::DEFAULT_RULE
    assert_equal spec["association_types"], Vicary::Sources::ASSOCIATION_TYPES
    assert_equal spec["default_associations"], Vicary::Sources::DEFAULT_ASSOCIATIONS.sort
    assert_equal spec["cues"], Vicary::Sources::ASSOCIATION_CUES
    assert_equal spec["proximity_sentence"], Vicary::Sources::PROXIMITY_SENTENCE
    assert_equal spec["max_proximity"], Vicary::Sources::MAX_PROXIMITY
    assert_equal spec["abbreviations"], Vicary::Sources::ABBREVIATIONS
    assert_equal spec["association_settings"], Vicary::Sources::DEFAULT_ASSOCIATION_SETTINGS
    assert_equal spec["interaction"], Vicary::Sources::DEFAULT_INTERACTION
    allowlist = Vicary::Sources::Allowlist.new(spec["sources"])
    assert_equal spec["terms"], allowlist.terms.to_a.sort
    assert_equal spec["front_only"], allowlist.front_only.to_a.sort
    spec["cases"].each do |row|
      document = Vicary::Sources::Document.new(
        Vicary::Sources::Allowlist.new(spec["sources"], row["rule"], row["associations"], row["settings"]), row["text"]
      )
      assert_equal row["keeps"], document.keeps?(row["name"]), row.inspect
    end
    assert_raises(ArgumentError) { Vicary::Sources::Allowlist.new(spec["sources"], "loose") }
    assert_raises(ArgumentError) { Vicary::Sources::Allowlist.new("Thor") }
    ["kinship", "relationship", "school_life"].each do |name|
      assert_raises(ArgumentError) { Vicary::Sources::Allowlist.new(spec["sources"], "strict", [name]) }
    end
    assert_raises(ArgumentError) { Vicary::Sources::Allowlist.new(spec["sources"], "every", ["social"]) }
    assert_raises(ArgumentError) { Vicary::Sources::Allowlist.new(spec["sources"], "strict", "social") }
    # Each list takes only entries its cue can match.
    [{ "social" => { "terms" => ["aa … bb"] } }, { "interaction" => { "actions_on_writer" => ["aa … bb"] } },
     { "setting" => { "proximity" => 51 } }, { "social" => { "words" => ["pal"] } }].each do |settings|
      assert_raises(ArgumentError) { Vicary::Sources::Allowlist.new(spec["sources"], "strict", [], settings) }
    end
  end

  def test_a_birth_cue_keeps_a_place_up_to_the_level_the_shared_list_says
    spec = SPEC["cued_place_keep"]
    assert_equal spec["levels"], C::PLACE_KEEP_LEVELS
    assert_equal spec["default"], C::DEFAULT_PLACE_OF_BIRTH_KEEP
    spec["cases"].each do |row|
      got = C.candidates_to_mask(row["text"], place_of_birth_keep: row["level"]).reverse.map(&:text)
      assert_equal row["masks"], got, row.inspect
    end
    spec["refusals"].each do |bad|
      assert_raises(ArgumentError, bad.inspect) { C.check_place_of_birth_keep(bad) }
      assert_raises(ArgumentError, bad.inspect) { C.mask_candidates("I was born in Ohio.", place_of_birth_keep: bad) }
      assert_raises(ArgumentError, bad.inspect) { Vicary.redact("", {}, place_of_birth_keep: bad) }
    end
  end

  def test_the_fame_dial_matches_the_shared_conformance_cases
    spec = SPEC["full_name_fame_dial"]
    assert_equal spec["levels"], Vicary::Fame::FAME_LEVELS
    assert_equal spec["default"], Vicary::Fame::DEFAULT_FULL_NAME_MIN_SITELINKS
    spec["cases"].each do |row|
      got = Vicary.redact(row["text"], {}, full_name_min_sitelinks: row["level"])
      assert_equal row["output"], got, row.inspect
    end
    spec["refusals"].each do |bad|
      assert_raises(ArgumentError, bad.inspect) { Vicary::Fame.check_full_name_min_sitelinks(bad) }
      assert_raises(ArgumentError, bad.inspect) { C.mask_candidates("Thor left.", full_name_min_sitelinks: bad) }
      assert_raises(ArgumentError, bad.inspect) { Vicary.redact("", {}, full_name_min_sitelinks: bad) }
    end
  end

  def test_a_window_that_is_not_a_count_of_words_is_refused
    [-1, -0.5, "4", true].each do |bad|
      assert_raises(ArgumentError) { C.mask_candidates("Thor left.", literary_cue_window: bad) }
    end
  end

  # -------------------------------------------------------------------------
  # List-of-strings options: the shared rows, then what JSON cannot hold.
  # -------------------------------------------------------------------------

  def test_a_list_of_strings_option_reads_what_the_shared_list_says
    SPEC["string_lists"]["values"].each do |row|
      if row["accepted"]
        got = nil
        _out, err = capture_io { got = Vicary::Items.string_items("x", row["value"]) }
        assert_equal row["items"], got, row.inspect
        assert_equal row["warns"], !err.empty?, row.inspect
      else
        assert_raises(ArgumentError, row.inspect) { Vicary::Items.string_items("x", row["value"]) }
      end
    end
  end

  def test_a_list_of_strings_option_duck_types_on_each
    assert_equal %w[a b], Vicary::Items.string_items("x", Set.new(%w[a b]))
    assert_equal %w[a b], Vicary::Items.string_items("x", %w[a b].each)
    assert_equal %w[a b], Vicary::Items.string_items("x", (1..2).lazy.map { |n| (96 + n).chr })
    assert_raises(ArgumentError) { Vicary::Items.string_items("x", :a) }
  end

  def test_a_bad_option_refuses_on_empty_text_and_a_warning_never_prints_the_payload
    identity = Struct.new(:first_name, :last_name, :school_name).new("", "", "")
    SPEC["string_lists"]["redactor_options"].each do |row|
      options = row["options"].transform_keys(&:to_sym)
      if row["accepted"]
        _out, err = capture_io { Vicary.redact_with_report("", identity, options) }
        assert_equal row["warns"], !err.empty?, row.inspect
      else
        assert_raises(ArgumentError, row.inspect) { Vicary.redact_with_report("", identity, options) }
      end
    end
    secret = "Zorblax-Quentin"
    _out, err = capture_io { Vicary::Items.string_items("sources", { "k" => secret }) }
    refute_includes err, secret
    error = assert_raises(ArgumentError) { Vicary::Items.string_items("sources", { "k" => 1, "j" => secret }) }
    refute_includes error.message, secret
  end

  def test_a_prebuilt_allowlist_refuses_any_option_beside_it
    identity = Struct.new(:first_name, :last_name, :school_name).new("", "", "")
    built = Vicary::Sources::Allowlist.new(["Thor and the hammer"])
    Vicary.redact_with_report("", identity, { sources: built })
    [{ source_rule: "every" }, { source_associations: [] }, { source_association_settings: {} }].each do |extra|
      assert_raises(ArgumentError, extra.inspect) do
        Vicary.redact_with_report("", identity, { sources: built }.merge(extra))
      end
    end
    [Vicary::Sources::DEFAULT_ASSOCIATIONS, Vicary::Sources::DEFAULT_ASSOCIATION_SETTINGS,
     Vicary::Sources::DEFAULT_INTERACTION].each { |value| assert value.frozen? }
  end

  def test_the_gazetteer_fold_matches_the_shared_list_final_sigma_included
    SPEC["gazetteer_normalize"].each do |name, key|
      assert_equal key, Vicary::Gazetteer.normalize(name), name
    end
  end

  def test_each_numeric_option_rounds_warns_and_refuses_what_the_shared_list_says
    proximity = ->(value) { Vicary::Sources.check_association_settings({ "social" => { "proximity" => value } })[0]["social"]["proximity"] }
    window = lambda do |value|
      C.mask_candidates("Thor left.", literary_cue_window: value)
      C.check_literary_cue_window(value)
    end
    { "proximity" => proximity, "literary_cue_window" => window }.each do |name, check|
      SPEC["numeric_settings"][name].each do |row|
        if row["accepted"]
          got = nil
          _out, err = capture_io { got = check.call(row["value"]) }
          assert(row["rounded"].nil? ? got.nil? : row["rounded"] == got, row.inspect)
          assert_equal row["warns"], !err.empty?, row.inspect
        else
          assert_raises(ArgumentError, row.inspect) { check.call(row["value"]) }
        end
      end
    end
    # Not JSON, so pinned here.
    [Float::NAN, Float::INFINITY, -Float::INFINITY].each do |bad|
      assert_raises(ArgumentError) { C.mask_candidates("Thor left.", literary_cue_window: bad) }
      assert_raises(ArgumentError) { proximity.call(bad) }
    end
    _out, err = capture_io { assert_equal 3, C.check_literary_cue_window(2.5) }
    assert_match(/literary_cue_window is not a whole number \(2\.5\); using 3/, err)
  end

  # -------------------------------------------------------------------------
  # The sections
  # -------------------------------------------------------------------------

  section("is_stop", STOP_TOKENS) { |token| C.stop?(token) }
  section("is_never_capitalised", STOP_TOKENS) { |token| C.never_capitalised?(token) }

  section("trim", LISTS) { |tokens| C.trim(tokens) }
  PHONETIC_SET = Set.new(SPEC["oracles"]["phonetic"])
  section("trim_phonetic", LISTS) { |tokens| C.trim(tokens, PHONETIC_SET) }
  section("classify", LISTS) { |tokens| C.classify(tokens) }
  section("classify_with_settlement", LISTS) { |tokens| C.classify(tokens, IS_SETTLEMENT) }
  section("classify_tags", LISTS) { |tokens| C.classify_tags(tokens).to_a.sort }
  section("classify_tags_with_settlement", LISTS) do |tokens|
    C.classify_tags(tokens, IS_SETTLEMENT).to_a.sort
  end
  section("masks_with_settlement", LISTS) do |tokens|
    C.resolve(C.classify_tags(tokens, IS_SETTLEMENT)).mask
  end

  section("names_someone_in_the_writers_life", SPANS) do |c|
    C.names_someone_in_the_writers_life?(c["text"], c["start"], c["end"])
  end
  section("names_someone_the_writer_knows", SPANS) do |c|
    C.names_someone_the_writer_knows?(c["text"], c["start"], c["end"])
  end
  section("title_is_the_writers_own_relation", SPANS) do |c|
    C.title_is_the_writers_own_relation?(c["text"], c["start"], c["end"])
  end
  section("relation_led_title_is_internally_mixed", SPANS) do |c|
    C.relation_led_title_is_internally_mixed?(c["text"], c["start"], c["end"])
  end

  section("word_token", CORPUS) { |text| matches(C::WORD_TOKEN, text) }
  section("lower_token", CORPUS) { |text| matches(C::LOWER_TOKEN, text) }
  section("any_token", CORPUS) { |text| matches(C::ANY_TOKEN, text) }
  section("candidate_re", CORPUS) { |text| matches(C::CANDIDATE_RE, text) }
  section("protected", CORPUS) { |text| matches(C::PROTECTED, text) }

  section("sentence_starts", CORPUS) { |text| C.sentence_starts(text).to_a.sort }
  section("emphasis_spans", CORPUS) { |text| C.emphasis_spans(text) }
  section("heading_spans", CORPUS) { |text| C.heading_spans(text) }

  section("title_spans", CORPUS) do |text|
    C.find_title_spans(text, IS_TITLE, IS_TITLE_PREFIX)
  end
  section("title_spans_requires_capital", CORPUS) do |text|
    C.find_title_spans(text, IS_TITLE, IS_TITLE_PREFIX, requires_capital: true)
  end

  section("capitalisation_habit", CORPUS) { |text| C.capitalisation_habit(text) }
  section("capitalisation_habit_with_headings", CORPUS) do |text|
    C.capitalisation_habit(text, C.heading_spans(text))
  end

  section("mid_sentence_capitals", CORPUS) do |text|
    C.mid_sentence_capitals(text, C.sentence_starts(text)).to_a.sort
  end
  section("phonetic_function_words", CORPUS) do |text|
    C.phonetic_function_words(text, C.mid_sentence_capitals(text, C.sentence_starts(text))).to_a.sort
  end
  section("mid_sentence_capitals_with_headings", CORPUS) do |text|
    C.mid_sentence_capitals(text, C.sentence_starts(text), C.heading_spans(text)).to_a.sort
  end

  section("surname_tokens", NAME_FORMS) { |name| C.surname_tokens(name) }
  section("bare_surname_key", NAME_FORMS) { |name| C.bare_surname_key(name) }
  section("surname_forms", NAME_FORMS) { |name| C.surname_forms(name) }

  # Candidate generation, end to end. Both arms, because they are different
  # detectors: without oracles the capitalised route runs alone and the
  # corroboration guard is unreachable by construction, and a port that wired the
  # oracles into only one of the two would pass the other.
  section("find_candidates_without_oracles", CORPUS) { |text| as_rows(C.find_candidates(text)) }
  # The lowercase route at its limit. The only arm that reaches the overlap guard
  # — see the generator for why no realistic oracle does.
  section("find_candidates_permissive_given", CORPUS) do |text|
    as_rows(C.find_candidates(text, given_name: ->(_t) { true }))
  end
  section("find_candidates", CORPUS) { |text| as_rows(C.find_candidates(text, WIRED)) }

  section("corroborated_surnames", CORPUS) do |text|
    C.corroborated_surnames(C.find_candidates(text, WIRED), IS_NOTABLE, Set.new, TIER_OF)
     .to_a.sort
  end
  section("established_name_tokens", CORPUS) do |text|
    C.established_name_tokens(text, IS_NOTABLE, Set.new, TIER_OF).to_a.sort
  end

  # A FRESH minter per text — numbering is per-document, and one minter across the
  # corpus would make every case depend on the case before it.
  section("mask_candidates", CORPUS) do |text|
    C.mask_candidates(text, MASKING.merge(minter: Vicary::PlaceholderMinter.new))
  end
  section("mask_candidates_unnumbered", CORPUS) { |text| C.mask_candidates(text, MASKING) }
  section("mask_candidates_with_keeps", CORPUS) do |text|
    C.mask_candidates(text, MASKING.merge(keep: KEEPS, minter: Vicary::PlaceholderMinter.new))
  end
  section("mask_candidates_without_notability", CORPUS) do |text|
    C.mask_candidates(text, WIRED.merge(minter: Vicary::PlaceholderMinter.new))
  end

  def test_every_section_the_spec_carries_is_checked_by_this_file
    # The one assertion that cannot be written as a section, and the one that
    # keeps this file honest: a primitive added to the generator and not wired up
    # here would otherwise ship unchecked, which is the exact gap the file exists
    # to close.
    assert_equal [], SPEC["cases"].keys - CHECKED,
                 "the spec carries a primitive this port does not check"
  end
end
