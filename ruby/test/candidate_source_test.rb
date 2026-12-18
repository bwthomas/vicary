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
end
