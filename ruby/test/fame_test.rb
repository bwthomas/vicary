# frozen_string_literal: true

# The fame dial, `full_name_min_sitelinks` (SCRIBLE-678), against python/tests/test_fame.py
# and the namesake rule's cases from python/tests/test_local_classifier.py.

require "minitest/autorun"

require "vicary"

class FameTest < Minitest::Test
  F = Vicary::Fame

  def redact(text, **options)
    Vicary.redact(text, {}, **options)
  end

  def test_the_default_is_the_tier_as_shipped_and_never_opens_the_asset
    F.reset_cache
    assert_equal "Malcolm Gladwell writes about outliers.", redact("Malcolm Gladwell writes about outliers.")
    assert_nil F.instance_variable_get(:@bands)
  end

  def test_a_dialled_out_full_name_does_not_corroborate_its_surname
    text = "Jackie Robinson played well. Robinson stole home that year."
    assert_equal text, redact(text)
    refute_includes redact(text, full_name_min_sitelinks: 100), "Robinson"
  end

  def test_a_truncated_or_unversioned_asset_raises
    assert_raises(Vicary::Asset::FormatError) { F.parse("#!fame 1\n#!band 20 2\nmalcolm gladwell\n") }
    assert_raises(Vicary::Asset::FormatError) { F.parse("#!band 20 1\nmalcolm gladwell\n") }
    assert_raises(Vicary::Asset::FormatError) { F.parse("#!fame 2\n") }
    assert_equal({ "malcolm gladwell" => 20 },
                 F.parse("#!fame 1\n#!meta {}\n#!band 20 1\nmalcolm gladwell\n#!band 50 0\n"))
  end

  def test_a_famous_full_name_in_the_writers_life_masks_unless_cued
    [
      ["Taylor Swift lives two doors down from me.", nil],
      ["At the science fair, Taylor Swift beat everyone.", nil],
      ["Grandma Rosa Parks turned ninety in May.", nil],
      ["The funniest kid I know is Michael Jordan.", nil],
      ["Some days Michael Jordan lets me borrow a pencil.", nil],
      ["We learned about Rosa Parks in history class.", "Rosa Parks"],
      ["I did my report on Taylor Swift and her albums.", "Taylor Swift"],
      ["Jackie Robinson broke the color line in 1947.", "Jackie Robinson"],
      ["Rosa Parks did not plan to be the story, and that is the point.", "Rosa Parks"],
      ["As Malcolm Gladwell argues, the trend is older than it looks.", "Malcolm Gladwell"],
      ["I read Toni Morrison the way my cousin reads box scores.", "Toni Morrison"],
      ["Michael Jordan is my hero.", "Michael Jordan"],
      # ASAP essays the rule over-fired on: a comedian, a concert, a diary, a paper.
      ["My favorite comedian is Adam Sandler because he is funny.", "Adam Sandler"],
      ["my favorite comedian is adam sandler because he is funny.", "adam sandler"],
      ["Dad, Mom and I were going to see Buddy Guy and it was a long concert.", "Buddy Guy"],
      ["Think where we would be if Anne Frank did not write her diary.", "Anne Frank"],
      # A bare "paper on" is a desk, not an assignment.
      ["At the science fair, I left the paper on the desk and Walt Disney beat everyone.", nil],
      # Cued once, kept everywhere in the document.
      ["We got a research paper on Walt Disney. I didn't know Walt Disney died first.",
       "know Walt Disney died"],
    ].each do |text, kept|
      out = redact(text)
      if kept.nil?
        assert_includes out, "{NAME_", "#{text} -> #{out}"
      else
        assert_includes out, kept, "#{text} -> #{out}"
      end
    end
  end
end
