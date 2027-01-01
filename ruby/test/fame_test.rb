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

  def test_a_famous_name_masked_once_is_masked_at_every_mention
    name = "Albert Einstein"
    refute_includes redact("The best thinker was #{name}. I like #{name}. Many people admire #{name}."), name
    # The first sentence alone never mentions the writer, so it keeps the name.
    assert_includes redact("The best thinker was #{name}."), name
    # A possessive is the same name, whichever form sits beside the writer.
    refute_includes redact("My mom likes #{name}’s work. The best thinker was #{name}."), name
    refute_includes redact("The best thinker was #{name}'s son. I like #{name}."), name
    refute_includes redact("The best thinker was #{name.upcase}. I like #{name}."), "EINSTEIN"
    # Once masked, the full name no longer vouches for its bare surname.
    refute_includes redact("The speaker was Rosa Parks. I like Rosa Parks. The words of Parks matter."), "Parks"
    cued = "I read a research paper on #{name}. I like #{name}'s hair."
    assert_equal cued, redact(cued)
    # A one-word name matches as typed: "Lincoln's speech" doesn't make the friend public.
    refute_includes redact("My mom drove Lincoln to practice. Lincoln's speech was long."), "drove Lincoln"
  end

  def test_a_one_word_famous_name_in_the_writers_life_masks_unless_cued
    [
      ["My mom drove Lincoln to practice.", ["Lincoln"], []],
      ["my mom drove lincoln to practice.", ["lincoln"], []],
      ["In homeroom Lincoln threw a pencil.", ["Lincoln"], []],
      ["My cousin Jordan came over.", ["Jordan"], []],
      ["Georgia is in my homeroom.", ["Georgia"], []],
      ["My mom got a card from Virginia.", ["Virginia"], []],
      # A relative's settled praise keeps a famous name; news about a child does not.
      ["My dad says Lincoln was good.", [], ["Lincoln"]],
      ["my dad says lincoln was good.", [], ["lincoln"]],
      ["My grandma thinks Churchill was a great leader.", [], ["Churchill"]],
      ["My uncle always says that Gandhi was a hero!", [], ["Gandhi"]],
      ["My dad says Lincoln was good today.", ["Lincoln"], []],
      ["My mom said Lincoln was good.", ["Lincoln"], []],
      ["My dad says Lincoln is good.", ["Lincoln"], []],
      ["My dad says Lincoln was good to my cousin.", ["Lincoln"], []],
      ["My cousin Lincoln came over. My dad says Lincoln was good.", ["Lincoln"], []],
      ["My dad says Jordan was good.", ["Jordan"], []],
      ["I admire Gandhi because I want change too.", [], ["Gandhi"]],
      ["In my opinion Einstein is hard for my class to understand.", [], ["Einstein"]],
      ["I agree with Lincoln on this.", [], ["Lincoln"]],
      ["My mom read a book about Lincoln.", [], ["Lincoln"]],
      ["My dad quoted Lincoln at dinner.", [], ["Lincoln"]],
      ["My mom said Lincoln was elected. My cousin likes Lincoln.", [], ["Lincoln was", "likes Lincoln"]],
      ["After homework, Kevin and I read Shakespeare.", ["Kevin"], ["Shakespeare"]],
      ["My mom and I visited Jordan.", [], ["Jordan"]],
      ["My cousin lives in Georgia.", [], ["Georgia"]],
      ["My mom moved to Virginia.", [], ["Virginia"]],
      ["My aunt is from Jordan.", [], ["Jordan"]],
      ["my uncle drove through georgia.", [], ["georgia"]],
      ["My cousin lives in California.", [], ["California"]],
      ["My mom moved here from Vietnam.", [], ["Vietnam"]],
    ].each do |text, masked, kept|
      out = redact(text)
      assert_empty masked.select { |w| out.include?(w) }, out
      assert_empty kept.reject { |w| out.include?(w) }, out
    end
  end

  def test_a_one_word_name_whose_full_name_is_on_the_keep_list_stays
    text = "My mom drove Lincoln to practice."
    refute_includes redact(text), "Lincoln"
    assert_equal text, redact(text, keep: Set["Abraham Lincoln"])
  end
end
