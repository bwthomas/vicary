# frozen_string_literal: true

# Pins on the source checks that a mutant could otherwise slip past: the relation word,
# sentence heads, list refusals and linearity.

require "minitest/autorun"

require "vicary"

class SourceChecksTest < Minitest::Test
  def keeps?(sources, text, terms)
    settings = { "setting" => { "terms" => terms, "cue" => "context" } }
    allowlist = Vicary::Sources::Allowlist.new(sources, "strict", ["setting"], settings)
    Vicary::Sources::Document.new(allowlist, text).keeps?("Thor")
  end

  def test_a_multi_word_term_is_judged_by_its_last_word
    assert keeps?(["Thor rode the truck."], "Thor rode our fire truck.", ["fire truck"])
    refute keeps?(["Thor rode the bus."], "Thor rode our fire truck.", ["fire truck"])
  end

  def test_a_sentence_mark_ends_the_sentence_before_the_name
    [".", "!", "?", "\n"].each do |mark|
      assert keeps?(["Thor won."], "We ate pizza#{mark} Thor won.", ["pizza"]), mark.inspect
    end
    refute keeps?(["Thor won."], "We ate pizza, Thor won.", ["pizza"])
  end

  def test_a_writer_action_that_is_malformed_is_refused
    ["went  with", " went", "… went", "went …", "went … … with", 5].each do |action|
      assert_raises(ArgumentError, action.inspect) do
        Vicary::Sources::Allowlist.new(["Thor won."], "strict", ["setting"], { "interaction" => { "writer_actions" => [action] } })
      end
    end
  end

  def test_a_gap_between_two_words_is_accepted
    Vicary::Sources::Allowlist.new(["Thor won."], "strict", ["setting"], { "interaction" => { "writer_actions" => ["went … with"] } })
  end

  def seconds(sentences)
    allowlist = Vicary::Sources::Allowlist.new(["Thor won."], "strict", ["setting"])
    text = Array.new(sentences, "Thor won it.").join(" ")
    Array.new(2) do
      start = Process.clock_gettime(Process::CLOCK_MONOTONIC)
      Vicary::Sources::Document.new(allowlist, text).keeps?("Thor")
      Process.clock_gettime(Process::CLOCK_MONOTONIC) - start
    end.min
  end

  def test_finding_each_sentence_stays_linear_in_the_essay
    # Four times the essay costs about four times as long; a scan back from every mention costs sixteen.
    assert_operator seconds(32_000), :<, (10 * seconds(8_000)) + 0.05
  end
end
