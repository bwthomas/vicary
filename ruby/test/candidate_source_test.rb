# frozen_string_literal: true

# A caller's candidate source joins native's candidates and faces every native filter.

require "minitest/autorun"
require "set"

require "vicary"

class CandidateSourceTest < Minitest::Test
  Person = Struct.new(:first_name, :last_name, :school_name, keyword_init: true)
  NOBODY = Person.new(first_name: "", last_name: "", school_name: "").freeze
  TEXT = "My friend kowalski and Maria Lopez went to the park."
  C = Vicary::Candidates

  # A fixture source: every occurrence of `word`, as `kind`.
  def spans(word, kind = "NAME")
    lambda do |text|
      out = []
      at = text.index(word)
      while at
        out << C::Candidate.new(word, at, at + word.length, kind)
        at = text.index(word, at + 1)
      end
      out
    end
  end

  def redact(text, options = {})
    Vicary.redact(text, NOBODY, options)
  end

  def test_no_source_and_an_empty_source_redact_alike
    assert_equal redact(TEXT), redact(TEXT, candidate_source: ->(_t) { [] })
  end

  def test_a_contributed_span_native_missed_is_masked
    assert_includes redact(TEXT), "kowalski"
    refute_includes redact(TEXT, candidate_source: spans("kowalski")), "kowalski"
  end

  def test_native_wins_an_overlap
    assert_equal redact(TEXT), redact(TEXT, candidate_source: spans("Lopez went"))
  end

  def test_a_contribution_still_faces_the_notability_filter
    text = "We read about lincoln in class."
    source = spans("lincoln")
    assert_equal 1, C.candidates_to_mask(text, candidate_source: source).length
    assert_equal 0, C.candidates_to_mask(
      text, candidate_source: source, notable: ->(n) { n.downcase == "lincoln" },
    ).length
  end

  def test_a_contribution_carries_its_kind
    masked = redact("We drove to springfield on Sunday.", candidate_source: spans("springfield", "LOCATION"))
    assert_includes masked, "{LOCATION"
    refute_includes masked, "springfield"
  end

  def test_joined_candidates_order_by_start_and_drop_overlapping_contributions
    c = ->(t, s, e) { C::Candidate.new(t, s, e, "NAME") }
    joined = C.join_candidates("ab cd ef", [c.("cd", 3, 5)],
                               [c.("ef", 6, 8), c.("d e", 4, 7), c.("ab", 0, 2), c.("b", 1, 2)])
    assert_equal %w[ab cd ef], joined.map(&:text)
  end

  def test_a_span_that_does_not_hold_its_text_raises
    [["zz", 0, 2], ["ab", -1, 1], ["", 2, 2], ["ab", 7, 99]].each do |t, s, e|
      assert_raises(ArgumentError) do
        C.join_candidates("ab cd ef", [], [C::Candidate.new(t, s, e, "NAME")])
      end
    end
  end

  def masked(text, options = {})
    C.candidates_to_mask(text, options).map(&:text)
  end

  def test_a_contribution_faces_the_keep_list
    assert_includes masked(TEXT, candidate_source: spans("kowalski")), "kowalski"
    refute_includes masked(TEXT, candidate_source: spans("kowalski"), keep: Set["Kowalski"]), "kowalski"
  end

  def test_a_contribution_faces_the_assignment_sources
    text = "We read what kowalski wrote about the farm."
    sources = Vicary::Sources::Allowlist.new(["Kowalski wrote about the farm in 1931."])
    assert_equal ["kowalski"], masked(text, candidate_source: spans("kowalski"))
    assert_equal [], masked(text, candidate_source: spans("kowalski"), sources: sources)
  end

  def test_a_native_span_the_keep_list_drops_does_not_block_an_overlapping_contribution
    # "Maria Lopez" is kept, so it no longer stands between "Lopez went" and the mask.
    keep = Set["Maria Lopez"]
    assert_equal [], masked(TEXT, keep: keep)
    assert_equal ["Lopez went"], masked(TEXT, candidate_source: spans("Lopez went"), keep: keep)
  end

  MARIA_LOPEZ = ->(name) { name == "Maria Lopez" }

  def test_a_native_span_notability_keeps_absorbs_a_contribution_inside_it
    # A source that splits a kept name must not mask the fragment.
    assert_equal [], masked(TEXT, notable: MARIA_LOPEZ)
    assert_equal [], masked(TEXT, notable: MARIA_LOPEZ, candidate_source: spans("Maria"))
    assert_equal [], masked(TEXT, notable: MARIA_LOPEZ, candidate_source: spans("Maria Lopez"))
  end

  def test_a_native_span_the_keep_list_keeps_absorbs_a_contribution_inside_it
    assert_equal [], masked(TEXT, keep: Set["Maria Lopez"], candidate_source: spans("Lopez"))
  end

  def test_a_native_span_the_document_sources_keep_absorbs_a_contribution_inside_it
    sources = Vicary::Sources::Allowlist.new(["Maria Lopez wrote about the park in 1931."])
    assert_equal [], masked(TEXT, sources: sources, candidate_source: spans("Maria"))
  end

  def test_a_contribution_reaching_past_a_kept_native_span_still_masks
    assert_equal ["Lopez went"], masked(TEXT, notable: MARIA_LOPEZ, candidate_source: spans("Lopez went"))
  end

  def test_a_native_span_skip_kinds_drops_absorbs_nothing
    # With organisations off, a name inside one still masks.
    text = "My aunt runs Dana Okafor Industries in town."
    assert_equal ["Dana Okafor Industries"], masked(text)
    assert_equal ["Dana Okafor"],
                 masked(text, candidate_source: spans("Dana Okafor"), skip_kinds: Set["ORGANIZATION"])
  end

  def test_a_native_span_skip_kinds_drops_does_not_block_an_overlapping_contribution
    out = C.candidates_to_mask(TEXT, candidate_source: spans("Lopez went", "LOCATION"), skip_kinds: Set["NAME"])
    assert_equal [["Lopez went", "LOCATION"]], out.map { |c| [c.text, c.kind] }
  end

  LANDMARK = "We hiked through Okafor Park last summer."
  OCONNOR = "We read Flannery O'Connor in class. O'Connor wrote about faith."
  FLANNERY_OCONNOR = ->(name) { name == "Flannery O'Connor" }

  def test_a_native_span_the_landmark_table_keeps_absorbs_a_contribution_inside_it
    assert_equal [], masked(LANDMARK)
    assert_equal [], masked(LANDMARK, candidate_source: spans("Okafor"))
  end

  def test_a_contribution_reaching_past_a_kept_landmark_still_masks
    assert_equal ["Okafor Park last"], masked(LANDMARK, candidate_source: spans("Okafor Park last"))
  end

  def test_a_native_span_surname_corroboration_keeps_absorbs_a_contribution_inside_it
    # A tokenizer that splits "O'Connor" must not mask "Connor" where corroboration kept it.
    assert_equal ["O'Connor"], masked(OCONNOR, notable: FLANNERY_OCONNOR, corroborate: false)
    assert_equal [], masked(OCONNOR, notable: FLANNERY_OCONNOR)
    assert_equal [], masked(OCONNOR, notable: FLANNERY_OCONNOR, candidate_source: spans("Connor"))
  end

  def test_a_contribution_reaching_past_a_corroborated_surname_still_masks
    assert_equal ["Connor wrote"],
                 masked(OCONNOR, notable: FLANNERY_OCONNOR, candidate_source: spans("Connor wrote"))
  end

  def test_a_contribution_equal_to_a_masked_native_span_loses_to_it
    # Equal by value, different kind: native's NAME must survive, not the contribution.
    native = C.candidates_to_mask(TEXT)
    assert_equal native, C.candidates_to_mask(TEXT, candidate_source: spans("Maria Lopez", "ORGANIZATION"))
  end

  def test_a_contribution_faces_skip_kinds
    assert_equal [], masked(TEXT, candidate_source: spans("kowalski"), skip_kinds: Set["NAME"])
  end

  # A contributed notable full name, then each later bare surname.
  ROBINSONS = lambda do |text|
    full = text.index("jackie robinson")
    out = [C::Candidate.new("jackie robinson", full, full + 15, "NAME")]
    at = text.index("robinson", full + 15)
    while at
      out << C::Candidate.new("robinson", at, at + 8, "NAME")
      at = text.index("robinson", at + 1)
    end
    out
  end
  NOTABLE = ->(n) { n.downcase == "jackie robinson" }

  def test_a_contributed_notable_name_corroborates_its_bare_surname
    text = "We studied jackie robinson. Later robinson retired from baseball."
    refute_includes masked(text, candidate_source: ROBINSONS, notable: NOTABLE), "robinson"
  end

  def test_a_corroborated_contribution_still_faces_the_relation_refusal
    text = "We studied jackie robinson. My neighbour robinson came over."
    assert_equal ["robinson"], masked(text, candidate_source: ROBINSONS, notable: NOTABLE)
    assert_equal [], masked(text, candidate_source: ROBINSONS, notable: NOTABLE, relation_refusal: false)
  end

  def test_a_kind_no_category_governs_raises
    %w[PERSON ID name].each do |kind|
      assert_raises(ArgumentError) do
        C.join_candidates(TEXT, [], [C::Candidate.new("kowalski", 10, 18, kind)])
      end
    end
  end

  def test_offsets_are_characters_so_an_astral_character_before_a_name_is_fine
    text = "🙂🙂 My friend kowalski went home."
    refute_includes redact(text, candidate_source: spans("kowalski")), "kowalski"
  end

  def kowalski_source(_text)
    [C::Candidate.new("kowalski", 11, 19, "NAME")] # one off: does not hold its text
  end

  def test_a_bad_span_names_its_source
    err = assert_raises(ArgumentError) { redact(TEXT, candidate_source: method(:kowalski_source)) }
    assert_match(/candidate source kowalski_source span/, err.message)
  end

  def test_a_source_returning_the_wrong_shape_names_itself
    err = assert_raises(TypeError) { redact(TEXT, candidate_source: ->(_t) { nil }) }
    assert_match(/candidate source Proc@candidate_source_test\.rb:\d+ returned NilClass; expected an Enumerable/, err.message)
    err = assert_raises(TypeError) { redact(TEXT, candidate_source: ->(_t) { [["kowalski", 10, 18, "NAME"]] }) }
    assert_match(/yielded .*; expected a Candidate/, err.message)
  end

  def test_the_widest_contribution_wins_whatever_order_the_source_returns
    narrow = C::Candidate.new("b", 1, 2, "NAME")
    wide = C::Candidate.new("ab", 0, 2, "NAME")
    [[narrow, wide], [wide, narrow]].each do |contributed|
      assert_equal %w[ab], C.join_candidates("ab cd ef", [], contributed).map(&:text)
    end
  end

  def test_nothing_added_returns_found_as_given
    found = [C::Candidate.new("cd", 3, 5, "NAME"), C::Candidate.new("ab", 0, 2, "NAME")]
    assert_equal found, C.join_candidates("ab cd ef", found, [])
    assert_equal found, C.join_candidates("ab cd ef", found, [C::Candidate.new("c", 3, 4, "NAME")])
  end

  # Each slice equals the span's text, so only the bounds check refuses it.
  def test_the_bounds_check_refuses_a_span_whose_slice_still_matches
    [["f", -1, 8], ["ef", 6, 99]].each do |t, st, e|
      assert_equal t, "ab cd ef"[st...e]
      err = assert_raises(ArgumentError) do
        C.join_candidates("ab cd ef", [], [C::Candidate.new(t, st, e, "NAME")])
      end
      assert_match(/does not match the text/, err.message)
    end
  end

  # The same bytes as the Python reference, case by case.
  def test_the_shared_candidate_source_cases_match_the_reference
    spec = Vicary::Conformance.load_candidate_source
    who = spec.fetch("identity")
    identity = Person.new(first_name: who.fetch("first_name"), last_name: who.fetch("last_name"),
                          school_name: who.fetch("school_name"))
    assert_operator spec.fetch("cases").size, :>=, 10
    spec.fetch("cases").each do |c|
      parts = c.fetch("contribute").map { |w| spans(w.fetch("word"), w.fetch("kind")) }
      source = ->(t) { parts.flat_map { |part| part.call(t) } }
      options = c.fetch("options", {})
      redact_options = { candidate_source: source }
      redact_options[:keep] = Set.new(options["keep"]) if options.key?("keep")
      redact_options[:categories] = options["categories"] if options.key?("categories")
      assert_equal c.fetch("masked"), Vicary.redact(c.fetch("text"), identity, redact_options),
                   c.fetch("case_id")
    end
  end
end
