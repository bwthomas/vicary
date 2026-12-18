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
end
