# frozen_string_literal: true

# The structured pass, the minter, and identity interpolation.
#
# The counterpart of `typescript/test/structured.test.ts`, and this port had no
# equivalent until now. `structured.rb` and `minter.rb` were reached only through
# `Vicary.redact` — by the 63 conformance frames, which carry PHONE, EMAIL,
# ADDRESS, URL, AGE, SSN, USERNAME and CARD spans, and by the `structured` probe
# in `conformance/probes.json`.
#
# That is genuine coverage and it is the wrong shape. A Luhn regression, a
# never-issued SSN range going live, or the pattern tables being reordered fails
# as a diff in somebody else's frame, naming a fixture case rather than the rule
# that broke. Every test here names one behaviour, so the failure says which.
#
# The declared gap this closes is recorded in `conformance/coverage.json`, and
# `tools/tests/test_coverage_parity.py` fails if its entry outlives it.

require "minitest/autorun"
require "set"

require "vicary"

class StructuredTest < Minitest::Test
  S = Vicary::Structured

  Person = Struct.new(:first_name, :last_name, :school_name, keyword_init: true)

  # The fixture identity every reference arm interpolates.
  IDENTITY = Person.new(first_name: "Marguerite", last_name: "Delacroix-Whitfield",
                        school_name: "Westfield High School").freeze

  def surname_only(surname)
    Person.new(first_name: "", last_name: surname, school_name: "")
  end

  # -------------------------------------------------------------------------
  # Numbering — the property the golden layer exists to pin
  # -------------------------------------------------------------------------

  def test_the_same_original_always_mints_the_same_placeholder
    # A name written five times masks to one placeholder, not five. Beyond
    # restorability: a scoring model reading "{NAME_1} argued … {NAME_1}
    # concluded" sees one person doing two things.
    minter = Vicary::PlaceholderMinter.new
    assert_equal "{NAME_1}", minter.mint("NAME", "Terrence")
    assert_equal "{NAME_1}", minter.mint("NAME", "Terrence")
    assert_equal "{NAME_2}", minter.mint("NAME", "Marisol")
    assert_equal "{NAME_1}", minter.mint("NAME", "Terrence")
  end

  def test_distinct_originals_never_share_a_placeholder
    # Injectivity is what makes restore well-defined. Without it one token means
    # "Marisol" in one paragraph and "Terrence" in the next, and no map keyed on
    # the token can put either back.
    minter = Vicary::PlaceholderMinter.new
    seen = Set.new
    %w[A B C D].each do |name|
      token = minter.mint("NAME", name)
      refute_includes seen, token, token
      seen << token
    end
  end

  def test_each_kind_counts_independently
    minter = Vicary::PlaceholderMinter.new
    assert_equal "{NAME_1}", minter.mint("NAME", "x")
    assert_equal "{PHONE_1}", minter.mint("PHONE", "y")
    assert_equal "{NAME_2}", minter.mint("NAME", "z")
  end

  def test_indices_follow_mint_order_not_position_in_the_text
    # The property a port is most likely to get wrong, because left-to-right
    # numbering passes every leak check, every keep check and every semantic
    # expectation while emitting a restoration mapping that is wrong. Here the
    # later-positioned span is minted first and therefore numbered first.
    minter = Vicary::PlaceholderMinter.new
    assert_equal "{NAME_1}", minter.mint("NAME", "second-in-text")
    assert_equal "{NAME_2}", minter.mint("NAME", "first-in-text")
  end

  def test_numbering_off_reproduces_the_unnumbered_output
    minter = Vicary::PlaceholderMinter.new(number: false)
    assert_equal "{NAME}", minter.mint("NAME", "Terrence")
    assert_equal "{NAME}", minter.mint("NAME", "Marisol")
    assert_empty minter.assigned
  end

  def test_the_restore_map_puts_the_exact_bytes_back
    original = "Call Marguerite at 555-123-4567 or a@b.com."
    masked, _n, map = Vicary.redact_with_report(original, IDENTITY)
    refute_equal original, masked
    assert_equal original, Vicary.restore(masked, map)
  end

  def test_restore_is_not_confused_by_a_placeholder_that_prefixes_another
    # {NAME_1} must not be partially consumed while {NAME_11} is pending, which is
    # why restore works longest-first.
    map = { "{NAME_1}" => "Ann", "{NAME_11}" => "Bea" }
    assert_equal "Bea and Ann", Vicary.restore("{NAME_11} and {NAME_1}", map)
  end

  def test_restore_returns_a_name_containing_a_backslash_unaltered
    # Ruby-specific, and the reason `restore` uses the block form of `gsub`: a
    # replacement *string* interprets `\1`, `\&` and `\\`, so this name would come
    # back mangled from the two-argument form while every ASCII name round-tripped.
    map = { "{NAME_1}" => 'Van\\Dyke' }
    assert_equal 'Van\\Dyke was here.', Vicary.restore("{NAME_1} was here.", map)
  end

  # -------------------------------------------------------------------------
  # Structured entities
  # -------------------------------------------------------------------------

  def test_a_card_is_masked_only_when_it_passes_luhn
    # An un-checked pattern this loose eats any long number a student writes.
    assert S.luhn_ok?("4111111111111111")
    refute S.luhn_ok?("4111111111111112")
    assert_match(/\{CREDIT_DEBIT_CARD_NUMBER_1\}/,
                 Vicary.redact("She read out 4111 1111 1111 1111.", IDENTITY))
    assert_equal "She read out 4111 1111 1111 1112.",
                 Vicary.redact("She read out 4111 1111 1111 1112.", IDENTITY)
  end

  def test_never_issued_ssn_ranges_are_not_masked
    # So dates and score ranges don't trip it.
    ["000-12-3456", "666-12-3456", "900-12-3456", "123-00-6789", "123-45-0000"].each do |bad|
      assert_equal "The form said #{bad}.",
                   Vicary.redact("The form said #{bad}.", IDENTITY), bad
    end
    assert_match(/\{US_SOCIAL_SECURITY_NUMBER_1\}/,
                 Vicary.redact("The form said 123-45-6789.", IDENTITY))
  end

  def test_an_address_needs_a_street_suffix
    # A bare number-plus-words pattern has an unacceptable false-positive rate in
    # prose, which is what the suffix list is for.
    unchanged = "I ran 3 miles down the road and nothing happened."
    assert_equal unchanged, Vicary.redact(unchanged, IDENTITY)
    assert_match(/\{ADDRESS_1\}/,
                 Vicary.redact("We moved to 1428 Elm Street that fall.", IDENTITY))
  end

  def test_upstream_anonymization_markers_survive
    # Text arriving with these has already been redacted, so masking them again
    # destroys information while adding none — and rewriting @PERSON1 to
    # {USERNAME} moves every essay in the evaluation corpus off the distribution
    # the scoring model was trained on.
    text = "Upstream markers @PERSON1 and @CAPS2 must survive."
    assert_equal text, Vicary.redact(text, IDENTITY)
    assert_match(/\{USERNAME_1\}/,
                 Vicary.redact("My handle is @terrence_o now.", IDENTITY))
  end

  def test_a_bare_ten_digit_number_is_not_assumed_to_be_a_phone
    text = "Her number is 5551234567 with no separators."
    assert_equal text, Vicary.redact(text, IDENTITY)
  end

  def test_a_first_person_birth_cue_masks_the_place_unless_a_country_or_state
    out = Vicary.redact("I am from Texas, but I was born in Joplin.", IDENTITY)
    assert_includes out, "Texas"
    refute_includes out, "Joplin"
    assert_equal "I was born in May 2009.", Vicary.redact("I was born in May 2009.", IDENTITY)
    assert_equal "Lincoln was born in Kentucky.", Vicary.redact("Lincoln was born in Kentucky.", IDENTITY)
    assert_equal "My hometown is {LOCATION_1} now.", Vicary.redact("My hometown is St. Louis now.", IDENTITY)
  end

  def test_a_recent_full_date_masks_unless_the_sources_print_it
    sources = Vicary::Sources::Allowlist.new(["Safewise, 7 May 2019."])
    mask = ->(text) { Vicary.redact(text, nil, sources: sources) }
    assert_equal "Mom wrote {DATE_OF_BIRTH_1} in my baby book.", mask.call("Mom wrote 3/14/2011 in my baby book.")
    assert_equal "Safewise said so on 7 May 2019.", mask.call("Safewise said so on 7 May 2019.")
    assert_equal "It was 2/30/2011 or so.", mask.call("It was 2/30/2011 or so.")
    assert_equal "On July 4, 1776, the nation was born.", mask.call("On July 4, 1776, the nation was born.")
  end

  def test_a_front_only_source_name_keeps_beside_its_full_name_unless_a_peer
    sources = Vicary::Sources::Allowlist.new(["Describe the mood the author creates in the memoir.",
                                              "Narciso Rodriguez, from Home: The Blueprints of Our Lives"])
    mask = ->(text) { Vicary.redact(text, nil, sources: sources) }
    kept = "Narciso Rodriguez wrote a memoir. Narciso shows his home was warm."
    assert_equal kept, mask.call(kept)
    assert_includes mask.call("Narciso shows his home was warm."), "{NAME_"
    assert_includes mask.call("Narciso Rodriguez wrote a memoir. Narciso told me we should be besties!"), "{NAME_"
    assert_includes mask.call("Narciso Rodriguez wrote a memoir. Narciso is my best friend."), "{NAME_"
  end

  def test_a_lowercase_address_needs_a_name_like_street_and_no_stop_word
    mask = ->(text) { Vicary.redact(text, nil) }
    assert_equal "I live at {ADDRESS_1}, id {ZIP_CODE_1}.", mask.call("I live at 1234 smith lane apt. 5, boise, id 83702.")
    assert_equal "I ran 3 miles down the road.", mask.call("I ran 3 miles down the road.")
    assert_equal "We have 2 kids per court.", mask.call("We have 2 kids per court.")
    assert_includes mask.call("she lives at 1234 smith lane."), "{ADDRESS_1}"
  end

  def test_a_cued_student_id_masks_only_its_digits
    # Five digits before a full stop are a ZIP's shape; the cue says ID.
    assert_equal "My ID number is {STUDENT_ID_1}.", Vicary.redact("My ID number is 48213.", IDENTITY)
    assert_equal "student number {STUDENT_ID_1} and ID# {STUDENT_ID_2} ok",
                 Vicary.redact("student number 4471023 and ID# 88213 ok", IDENTITY)
    # A bare state code is not a cue: Idaho's ZIPs stay ZIPs.
    assert_includes Vicary.redact("We moved to Boise, ID 83702 last year.", IDENTITY), "ID {ZIP_CODE_1}"
    # "my idea" is not "my ID", and a newline ends the cue.
    assert_equal "my idea 12345 here", Vicary.redact("my idea 12345 here", IDENTITY)
    assert_equal "my ID\n1234 here", Vicary.redact("my ID\n1234 here", IDENTITY)
    # Six digits or more need no cue: an unlabelled number that long is an ID,
    # unless it is money or a count.
    assert_equal "I type {STUDENT_ID_1} into the lunch machine.",
                 Vicary.redact("I type 39397129 into the lunch machine.", IDENTITY)
    assert_equal "Login: {STUDENT_ID_1}", Vicary.redact("Login: 30193507", IDENTITY)
    assert_equal "my ID\n{STUDENT_ID_1} here", Vicary.redact("my ID\n123456 here", IDENTITY)
    assert_equal "The city has 1000000 people.", Vicary.redact("The city has 1000000 people.", IDENTITY)
    assert_equal "He won $1000000 once.", Vicary.redact("He won $1000000 once.", IDENTITY)
    assert_equal "It weighs 250000 pounds.", Vicary.redact("It weighs 250000 pounds.", IDENTITY)
  end

  # Place-of-birth cues, maiden-name cues and lowercase peer frames of the sixth draw.
  SIXTH_DRAW_CASES = [
    ["Where was I born? Tulsa! It was hot.", "Where was I born? {LOCATION_1}! It was hot."],
    ["Where was I born? A hospital! It was hot.", "Where was I born? A hospital! It was hot."],
    ["My mom had me in Tulsa during a storm.", "My mom had me in {LOCATION_1} during a storm."],
    ["My mom had me in the car.", "My mom had me in the car."],
    ["I was a baby in Tulsa when we moved.", "I was a baby in {LOCATION_1} when we moved."],
    ["I was a baby in the photo.", "I was a baby in the photo."],
    ["Tulsa, Oklahoma is where my life started.", "{LOCATION_1}, Oklahoma is where my life started."],
    ["i really miss tulsa where i was born.", "i really miss {LOCATION_1} where i was born."],
    ["my mom's last name used to be fennimore.", "my mom's last name used to be {NAME_1}."],
    ["My mom grew up as Mary Fennimore in Ohio.", "My mom grew up as {NAME_1} in Ohio."],
    ["She grew up as a farmer.", "She grew up as a farmer."],
    ["I was a nerd first and an athlete second.", "I was a nerd first and an athlete second."],
    ["Minfong is my best friend. We walk to school.", "{NAME_1} is my best friend. We walk to school."],
    ["Minfong and I went to the park.", "{NAME_1} and I went to the park."],
    ["Today is the best day of my life.", "Today is the best day of my life."],
    ["the new kid (Minfong) sat next to me.", "the new kid ({NAME_1}) sat next to me."],
    ["i went to the park with minfong and i was happy.", "i went to the park with {NAME_1} and i was happy."],
    ["we ate. minfong and i left.", "we ate. {NAME_1} and i left."],
    ["i love summer and i love fall.", "i love summer and i love fall."],
    ['"wait up!" yelled minfong as we ran. it was fun.', '"wait up!" yelled {NAME_1} as we ran. it was fun.'],
    ["minfong told me a secret. i kept it.", "{NAME_1} told me a secret. i kept it."],
    ["she told me the answer.", "she told me the answer."],
    ["do you know minfong? she is nice.", "do you know {NAME_1}? she is nice."],
    ["minfong is the nicest person in my class.", "{NAME_1} is the nicest person in my class."],
    ["mom and i went home.", "mom and i went home."],
    ["last week minfong and i built a fort.", "last week {NAME_1} and i built a fort."],
    # Over-redactions these frames first made on ASAP essays.
    ["Even at ten I still played with toys, and that was fun.",
     "Even at ten I still played with toys, and that was fun."],
    ["i looked at my friends face, she was shocked.", "i looked at my friends face, she was shocked."],
    ["Thirdly, my friend was watching a movie.", "Thirdly, my friend was watching a movie."],
    ["my ten year old cusin told me that she was happy.", "my ten year old cusin told me that she was happy."],
  ].freeze

  def test_the_sixth_draws_place_maiden_and_peer_frames
    SIXTH_DRAW_CASES.each do |text, expected|
      assert_equal expected, Vicary.redact(text, IDENTITY), text
    end
  end

  SEVENTH_DRAW_CASES = [
    ["dear okonkwo,\ni hope you are well.", "okonkwo", true],
    ["hi tavita! see you soon.", "tavita", true],
    ["dear newspaper, computers are great.", "newspaper", false],
    ["dear newspaper editor, i think this.", "editor", false],
    ["dear newstimes, i really think that.", "newstimes", false],
    ["dear state legislator, you should vote.", "legislator", false],
    ["my sister zheng is in college.", "zheng", true],
    ["my mom (aachal) works nights.", "aachal", true],
    ["the look on my mom face could never be replaced.", "face", false],
    ["my partner for the science fair was dravid.", "dravid", true],
    ["the team captains were okafor and lindqvist.", "okafor", true],
    ["all of my friends were mirthful and talkative.", "mirthful", false],
    ["his family and friends are immigrants and how hard they worked.", "immigrants", false],
    ["i beat tavita at chess.", "tavita", true],
    ["we played against ruangsri in the final.", "ruangsri", true],
    ["i am against censorship in libraries.", "censorship", false],
    ["there was a law against airships in the city.", "airships", false],
    ["my mom was the youngest of the okafor girls before she married.", "okafor", true],
    ["we don't want the littler kids to go home and tell their mom.", "littler", false],
  ].freeze

  def test_lowercase_frames_name_a_person_and_not_a_role
    SEVENTH_DRAW_CASES.each do |text, word, masked|
      out = Vicary.redact(text, IDENTITY)
      assert_equal masked, !out.include?(word), "#{text} -> #{out}"
    end
  end

  # The eighth draw's town after a lowercase address and before its state, as the Python suite pins them.
  EIGHTH_DRAW_CASES = [
    ["i sent a postcard to 50191 gutierrez squares, lubbock, and it took a month.", "lubbock", true],
    ["my address is 600 dunn junctions, new rebeccafurt and the zip is 16834.", "rebeccafurt", true],
    ["we live at 12 oak street, and it is nice.", "nice", false],
    ["mailing address:\n7915 richardson tunnel suite 994\nfarmermouth, mn 25089", "farmermouth", true],
    ["we lived at 233 johns river before we moved to a bigger place in bakersfield.", "bakersfield", true],
    ["we lived at 233 johns river before we moved to a place in south stephanie.", "stephanie", true],
    ["we live at 233 johns river in the summer.", "summer", false],
    ["the hospital where i was born is in lubbock, texas.", "lubbock", true],
    ["we drove to sioux falls, south dakota last summer.", "sioux", true],
    ["first, texas is a big state.", "first", false],
    ["the team won, ohio state lost.", "won", false],
    ["ask tavita, me and you can go.", "tavita", false],
    ["hindenburg was destroyed by fire in lakehurst, new jersey.", "lakehurst", false],
    ["in downtown new york, al smith ran for office.", "york", false],
  ].freeze

  def test_lowercase_city_after_an_address_or_before_its_state
    EIGHTH_DRAW_CASES.each do |text, word, masked|
      out = Vicary.redact(text, IDENTITY)
      assert_equal masked, !out.include?(word), "#{text} -> #{out}"
    end
  end

  # The eleventh draw's identity frames outrank fame, as the Python suite pins them.
  ELEVENTH_DRAW_CASES = [
    ["The new kid in our class (his name is Trotsky) moved here from Ohio.", "Trotsky", true],
    ["the new kid in our class (his name is trotsky) moved here from ohio.", "trotsky", true],
    ["Parent/guardian's mother's name at birth: Lenin (for account recovery)", "Lenin", true],
    ["parent/guardian's mother's name at birth: kant (for account recovery)", "kant", true],
    ["Emergency contact: Thatcher (my aunt)", "Thatcher", true],
    ["In history we read about Trotsky and Lenin.", "Trotsky", false],
    ["The philosopher's name is Kant, and he wrote about duty.", "Kant", false],
  ].freeze

  def test_the_eleventh_draws_identity_frames_outrank_fame
    ELEVENTH_DRAW_CASES.each do |text, word, masked|
      out = Vicary.redact(text, IDENTITY)
      assert_equal masked, !out.include?(word), "#{text} -> #{out}"
    end
  end

  # The ninth draw's address, birthplace, surname and name frames, as the Python suite pins them.
  NINTH_DRAW_CASES = [
    ["we live at 12 oak st. in springfield before school starts.", "springfield", true],
    ["We live at 12 Oak St. in Springfield before school starts.", "Springfield", true],
    ["we went to the park on main st. and played.", "main", false],
    ["i first opened my eyes in fresno and my mom cried.", "fresno", true],
    ["i first opened my eyes in the morning and it was cold.", "morning", false],
    ["people ask me where i am from and i say modesto", "modesto", true],
    ["where i am from we say hello to everyone.", "hello", false],
    ["Mother's maiden name (for the form): Mammen, thanks", "Mammen", true],
    ["on my mom's side, the okafor family came from lagos", "okafor", true],
    ["the smith family next door is nice.", "smith", false],
    ["Parent/Guardian: Juan Antonio Iribarren", "Iribarren", true],
    ["Name: The Giver", "Giver", false],
    ["my tio ramon and i went fishing.", "ramon", true],
    ["the new kid is called dario and he is tall.", "dario", true],
    ["my cat is called fluffy and she is soft.", "fluffy", false],
    ["the book is called holes.", "holes", false],
    ["this is called sexting. it is bad.", "sexting", false],
    ["they think censorship is a good idea.", "censorship", false],
    ["everyone says advay bath is the fastest", "advay", true],
    ["our old apartment was at 2857 ryan village before we moved to a bigger place in new tracy.", "tracy", true],
    ["our old apartment was at 2857 ryan village before we moved to a bigger place in new tracy.", "2857", true],
    ["name: the main idea of the story is courage.", "courage", false],
    ["we met at recess and the new kid is called advay", "advay", true],
  ].freeze

  def test_the_ninth_draws_address_place_surname_and_name_frames
    NINTH_DRAW_CASES.each do |text, word, masked|
      out = Vicary.redact(text, IDENTITY)
      assert_equal masked, !out.include?(word), "#{text} -> #{out}"
    end
  end

  def test_the_age_pattern_masks_the_digits_and_leaves_the_prose
    # "I am … years old" is the student's own writing and has to survive; only the
    # number is PII.
    assert_equal "I am {AGE_1} years old and this is the first thing I finished.",
                 Vicary.redact(
                   "I am 14 years old and this is the first thing I finished.", IDENTITY
                 )
  end

  # -------------------------------------------------------------------------
  # Identity interpolation
  # -------------------------------------------------------------------------

  def test_the_full_name_is_masked_as_one_span_not_two
    # Ordered most-specific-first, so "Marguerite Delacroix-Whitfield" becomes one
    # {NAME} rather than two adjacent placeholders.
    assert_equal "{NAME_1} wrote this.",
                 Vicary.redact("Marguerite Delacroix-Whitfield wrote this.", IDENTITY)
  end

  def test_the_roster_order_is_matched_too
    assert_equal "{NAME_1} is the roster order.",
                 Vicary.redact("Delacroix-Whitfield, Marguerite is the roster order.",
                               IDENTITY)
  end

  def test_a_possessive_is_masked_with_the_name
    # `\b` alone mis-handles a trailing apostrophe-s, which is exactly how a name
    # appears in student prose.
    assert_match(/\A\{NAME_1\} essay/,
                 Vicary.redact("Marguerite's essay was late.", IDENTITY))
  end

  def test_a_curly_possessive_is_masked_with_the_name
    # A word processor turns every apostrophe curly, so this is the common form,
    # not the exotic one. It missed in every port until the Python pattern's
    # duplicated `'s` branch became the curly form it always resembled.
    assert_equal "{NAME_1} essay was late.",
                 Vicary.redact("Marguerite’s essay was late.", IDENTITY)
  end

  def test_a_plural_family_possessive_is_masked_with_the_name
    # "the Delacroix-Whitfields' house" — the `s'` branch the pattern always
    # carried and could never reach, because the boundary after its apostrophe had
    # no word character to hold on to.
    ["I went to the Delacroix-Whitfields' house.",
     "I went to the Delacroix-Whitfields’ house."].each do |text|
      assert_equal "I went to the {NAME_1} house.", Vicary.redact(text, IDENTITY), text
    end
  end

  def test_the_school_acronym_is_matched_case_sensitively
    # Lowercasing it would match ordinary words; three-letter acronyms shaped like
    # "was"/"his" are a real hazard.
    assert_equal "WHS", S.school_acronym("Westfield High School")
    assert_equal "LHS", S.school_acronym("Lincoln High School")
    assert_nil S.school_acronym("Bay School") # two letters is too short
    assert_match(/\{SCHOOL_1\}/, Vicary.redact("I go to WHS on the east side.", IDENTITY))
    lower = "I said whs and meant nothing by it."
    assert_equal lower, Vicary.redact(lower, IDENTITY)
  end

  def test_an_ambiguous_given_name_is_left_alone_standing_on_its_own
    # "Will you go", "a Grace period" — a bare first-name match on one of these
    # destroys prose. The full name and the surname still mask.
    patterns = S.identity_patterns(
      Person.new(first_name: "Grace", last_name: "Okonkwo", school_name: "")
    )
    assert_equal 3, patterns.size # full, roster, surname — no bare "Grace"

    text = "We had a Grace period before the deadline."
    identity = Person.new(first_name: "Grace", last_name: "Okonkwo",
                          school_name: IDENTITY.school_name)
    assert_equal text, Vicary.redact(text, identity, names: Vicary::NAMES_IDENTITY)
    # Scoped to the identity level on purpose: this pins the identity ARM, and at
    # the shippable level candidate generation reaches "Grace" on its own and masks
    # it. Both readings are the reference's — checked against Python at both levels
    # — so the level has to be named rather than assumed.
    assert_equal "We had a {NAME_1} period before the deadline.",
                 Vicary.redact(text, identity)
  end

  def test_an_ambiguous_surname_is_left_alone_too
    patterns = S.identity_patterns(
      Person.new(first_name: "Terrence", last_name: "Young", school_name: "")
    )
    assert_equal 3, patterns.size # full, roster, given — no bare "Young"
  end

  def test_an_empty_identity_contributes_no_patterns
    # A caller that knows nothing still gets the structured entities.
    assert_empty S.identity_patterns(Person.new(first_name: "", last_name: "",
                                                school_name: ""))
    assert_equal "Call me at {PHONE_1}.",
                 Vicary.redact("Call me at 555-123-4567.",
                               Person.new(first_name: "", last_name: "", school_name: ""))
  end

  def test_an_identity_that_answers_nothing_is_not_an_error
    # Ruby-specific: `identity_field` reaches for the accessor with `respond_to?`
    # rather than assuming a Struct, so a host passing its own object with none of
    # the three readers gets the structured pass rather than a NoMethodError.
    assert_equal "Call me at {PHONE_1}.",
                 Vicary.redact("Call me at 555-123-4567.", Object.new)
  end

  def test_a_literal_with_regex_metacharacters_is_escaped
    # A surname is user data. "O'Brien (Jr.)" must not compile as a group.
    #
    # The escaped STRING differs across the three ports and the behaviour must
    # not. Ruby's `Regexp.escape` and Python's `re.escape` both escape the space
    # — `O'Brien\ \(Jr\.\)` — while TypeScript escapes narrower and leaves it
    # bare, because `\ ` is not a valid escape under the `u` flag. An escaped
    # space and a literal space match the same character outside extended mode,
    # so the three patterns are different spellings of one matcher. Asserted here
    # rather than shared, since a spelling is exactly what a port may not copy.
    assert_equal "O'Brien\\ \\(Jr\\.\\)", Regexp.escape("O'Brien (Jr.)")
    S.word_pattern("O'Brien (Jr.)") # must not raise
    assert_equal "{NAME_1} was here.",
                 Vicary.redact("O'Brien was here.", surname_only("O'Brien"))
  end

  def test_a_literal_ending_in_punctuation_is_masked
    # Roster data arrives suffixed, and a trailing `\b` can never hold after a
    # closing paren — so this literal used to mask nothing at all, in every port,
    # while looking configured. The boundary is now asserted only on the side that
    # has a word character to assert against.
    assert_equal "{NAME_1} was here.",
                 Vicary.redact("O'Brien (Jr.) was here.", surname_only("O'Brien (Jr.)"))
  end

  def test_dropping_that_boundary_does_not_widen_an_ordinary_literal
    # The guard on the fix above: the assertion is dropped per-side, not
    # unconditionally, so a name that *can* be bounded still is.
    unchanged = "I grew up near Okonkwoville."
    identity = surname_only("Okonkwo")
    assert_equal unchanged,
                 Vicary.redact(unchanged, identity, names: Vicary::NAMES_IDENTITY)
    # "Okonkwoville" is a capitalised span no oracle keeps, so the shippable level
    # masks it as a name — which is over-firing on a coined place, not the boundary
    # widening this test guards. Naming the level keeps the two apart.
    assert_equal "I grew up near {NAME_1}.", Vicary.redact(unchanged, identity)
  end

  def test_a_hyphenated_surname_survives_escaping
    # Python's re.escape writes `\-`; TypeScript cannot use that under the u flag
    # and escapes narrower. Ruby's Regexp.escape is a third spelling again, and the
    # behaviour must be identical in all three.
    assert_equal "{NAME_1} lent me her notes.",
                 Vicary.redact("Delacroix-Whitfield lent me her notes.", IDENTITY)
  end

  # -------------------------------------------------------------------------
  # The identity-pattern cache
  # -------------------------------------------------------------------------

  def test_two_identities_with_the_same_fields_share_compiled_patterns
    # The cache is keyed on the field VALUES, so this is a hit across two distinct
    # objects — which is the case that makes it worth having, since a host builds a
    # fresh identity per request.
    S.reset_identity_cache
    a = S.identity_patterns(IDENTITY)
    b = S.identity_patterns(Person.new(first_name: IDENTITY.first_name,
                                       last_name: IDENTITY.last_name,
                                       school_name: IDENTITY.school_name))
    assert_same a, b
  end

  def test_a_mutated_identity_object_does_not_serve_the_previous_students_patterns
    # The failure the cache must not have, and the reason it is not keyed on the
    # object: a host reusing one mutable struct per request would otherwise redact
    # the second student's essay against the first student's name — a privacy
    # failure wearing a stale cache's clothes.
    S.reset_identity_cache
    reused = Person.new(first_name: "Marisol", last_name: "Okonkwo", school_name: "")
    Vicary.redact("Marisol Okonkwo wrote this.", reused)

    reused.first_name = "Terrence"
    reused.last_name = "Pritchard"
    assert_equal "{NAME_1} wrote this.",
                 Vicary.redact("Terrence Pritchard wrote this.", reused,
                               names: Vicary::NAMES_IDENTITY)
    # And the previous student's name is no longer being masked out of prose it
    # has nothing to do with.
    assert_equal "Marisol Okonkwo wrote this.",
                 Vicary.redact("Marisol Okonkwo wrote this.", reused,
                               names: Vicary::NAMES_IDENTITY)
  end

  # -------------------------------------------------------------------------
  # Ordering — reordering the tables changes the bytes even when it changes no
  # verdict, so the order is pinned here
  # -------------------------------------------------------------------------

  def test_identity_runs_before_the_loose_structured_patterns
    # An address line can otherwise swallow a surname, and a name half-eaten by
    # another pattern leaks the remainder.
    _masked, _n, map = Vicary.redact_with_report(
      "Marguerite lives at 1428 Elm Street.", IDENTITY
    )
    assert_equal ["{NAME_1}", "{ADDRESS_1}"], map.keys
  end

  def test_email_and_url_are_claimed_before_identity_not_after
    # The other side of the ordering, and the direction that was wrong: a
    # school-issued address IS the writer's name, so identity interpolation
    # running first shredded it into `{NAME_2}.{NAME_1}{USERNAME_1}.k12.oh.us` —
    # the wrong number of placeholders, of the wrong kinds, with the domain tail
    # left in the clear and the span unrestorable. Both patterns are anchored on
    # structure a name cannot supply, so claiming them first cannot cost a surname
    # in prose.
    original = "I sent it to marguerite.delacroix-whitfield@westfieldhigh.k12.oh.us " \
               "by mistake."
    masked, _n, map = Vicary.redact_with_report(original, IDENTITY)
    assert_equal "I sent it to {EMAIL_1} by mistake.", masked
    assert_equal ["{EMAIL_1}"], map.keys
    # And the round trip the shredded form could not survive.
    assert_equal original, Vicary.restore(masked, map)

    url = "My page is https://westfieldhigh.k12.oh.us/students/" \
          "marguerite-delacroix-whitfield now."
    masked, _n, map = Vicary.redact_with_report(url, IDENTITY)
    assert_equal "My page is {URL_1} now.", masked
    assert_equal ["{URL_1}"], map.keys
  end

  def test_a_phone_is_claimed_before_the_bare_digit_patterns
    # ZIP and AGE run last precisely so they cannot claim characters belonging to a
    # phone, SSN, card or street address.
    assert_equal "Reach me at {PHONE_1} today.",
                 Vicary.redact("Reach me at 330-555-0142 today.", IDENTITY)
  end

  def test_email_is_claimed_before_phone
    # An email can contain digits that look like a phone.
    assert_equal "Write to {EMAIL_1} now.",
                 Vicary.redact("Write to a555.123.4567b@example.com now.", IDENTITY)
  end
end
