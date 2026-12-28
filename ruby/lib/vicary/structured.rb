# frozen_string_literal: true

require "set"

module Vicary
  # Structured entities and interpolated identity — the two legs regex does well.
  #
  # The Ruby port of `python/src/vicary/local_classifier.py`.
  #
  # Structured entities (EMAIL, PHONE, SSN, CARD, IP, ZIP, street ADDRESS) are
  # *syntax*, and regex scored **100%** on them in the harness that measured the
  # Bedrock Guardrail at 97.3%. No model beats 100%, and a regex is free and
  # sub-millisecond.
  #
  # The student's own name and school are the NAME/SCHOOL spans that matter most,
  # and they are not being guessed at: the caller knows who submitted the essay.
  # Interpolating those into patterns turns the hardest category for a detector
  # into an exact match.
  #
  # **Order is the contract, not an optimisation.** The first pattern to claim a
  # span wins, and placeholder indices follow mint order, so reordering these
  # tables changes the output bytes even when it changes no verdict. EMAIL and URL
  # run first, because a school-issued address and a profile URL *contain* the
  # writer's name and both are anchored too tightly to take one out of prose;
  # identity next (an address line can otherwise swallow a surname); SSN and CARD
  # before the generic digit runs; ZIP and AGE last, because both are bare digits
  # and would claim characters belonging to a phone, card or address.
  #
  # ## Regex dialect
  #
  # Ported from Python `re`. Three differences touch this file, each pinned by
  # `test/dialect_test.rb` rather than reasoned about:
  #
  # * `$` in Ruby means end of *line*; in Python without `re.MULTILINE` it means
  #   end of string, or just before a trailing newline. Ruby spells that `\Z`,
  #   and {ZIP} uses it. With a bare `$` any five-digit number ending a line —
  #   a locker combination, a population, a year range — satisfies the ZIP
  #   lookahead and masks, in every hard-wrapped essay. Neither the conformance
  #   frames nor the primitives spec catches that, because both corpora are
  #   single-line.
  # * `\w` is Unicode-aware in Python and ASCII-only in Ruby. Every `\w` here is
  #   written out as {W} so the two agree.
  # * `\d` and `\s` diverge the same way and are left as-is, matching the
  #   TypeScript port, which has the same narrowing and reproduces every frame:
  #   no fixture distinguishes them, and widening them here alone would make this
  #   the odd port out.
  #
  # `\b` is left alone in the structured patterns. Unlike JavaScript's, Ruby's is
  # Unicode-aware and agrees with Python — and it is exact for the ASCII
  # neighbourhoods these patterns match either way. {word_pattern} still spells
  # its boundaries out, because the literal it wraps is a caller's name and may
  # end in punctuation that `\b` cannot assert against at all.
  module Structured
    # Python's `\w`, written out. Ruby's `\w` is `[a-zA-Z0-9_]`, so a phone
    # number preceded by an accented letter would match here and not there if
    # this were left alone.
    W = '\p{L}\p{N}_'

    # Practical email shape. Deliberately not RFC 5322 — the full grammar matches
    # strings no student writes and is a known source of catastrophic
    # backtracking.
    EMAIL = /\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b/

    # US SSN. Excludes the never-issued ranges (000/666/9xx area, 00 group, 0000
    # serial) so dates and score ranges don't trip it.
    # Bare nine digits too: 0 of 15,593 Persuade 2.0 essays hold one, so it costs no prose.
    SSN = Regexp.new(
      '\b(?!000|666|9\d{2})\d{3}[-\p{White_Space}](?!00)\d{2}[-\p{White_Space}](?!0000)\d{4}\b' \
      "|(?<![#{W}$.,/-])" '(?!000|666|9\d{2})\d{3}(?!00)\d{2}(?!0000)\d{4}' "(?![#{W}-]|[.,/]\\d)",
    )

    # Candidate payment-card runs, 13–19 digits with optional space/hyphen
    # grouping. Luhn-checked below, because an un-checked pattern this loose eats
    # any long number a student writes.
    CARD_CANDIDATE = /\b(?:\d[ -]?){12,18}\d\b/

    # NANP phone, plus common international prefix. Requires separators or parens
    # somewhere so a bare 10-digit number isn't assumed to be a phone.
    PHONE = Regexp.new(
      "(?<![#{W}-])" \
      '(?:\+?\d{1,3}[-.\p{White_Space}]?)?' \
      '(?:' \
      '\(\d{3}\)[-.\p{White_Space}]*\d{3}[-.\p{White_Space}]?\d{4}' \
      '|\d{3}[-.\p{White_Space}]\d{3}[-.\p{White_Space}]\d{4}' \
      '|(?<![$.,/])[2-9]\d{2}[2-9]\d{6}(?![.,/]\d)' \
      ')' \
      '(?:\p{White_Space}*(?:x|ext\.?|extension)\p{White_Space}*\d{1,6})?' \
      "(?![#{W}-])",
    )

    IP = /\b(?:(?:25[0-5]|2[0-4]\d|1\d{2}|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d{2}|[1-9]?\d)\b/

    # USPS state, district, territory and military codes.
    USPS_STATES =
      'AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV' \
      '|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|PR|GU|VI|AS|MP' \
      '|FM|MH|PW|AA|AE|AP'

    # US street address: number + street words + a suffix. The suffix list is
    # what keeps this from matching "I ran 3 miles down the road" — a bare
    # number-plus-words pattern has an unacceptable false-positive rate in prose.
    # Python's list plus the USPS Publication 28 primary suffixes, full names only.
    STREET_SUFFIX =
      '(?:Street|St|Avenue|Ave|Boulevard|Blvd|Road|Rd|Drive|Dr|Lane|Ln|Court|Ct|Circle|Cir|' \
      'Place|Pl|Terrace|Ter|Way|Parkway|Pkwy|Highway|Hwy|Trail|Trl|Square|Sq|Loop|Alley|Com' \
      'mons|Annex|Arcade|Bayou|Beach|Bend|Bluffs?|Bottom|Branch|Bridge|Brooks?|Burgs?|Bypas' \
      's|Camp|Canyon|Cape|Causeway|Centers?|Cliffs?|Club|Common|Corners?|Course|Courts|Cove' \
      's?|Creek|Crescent|Crest|Crossing|Crossroad|Curve|Dale|Dam|Divide|Drives|Estates?|Exp' \
      'ressway|Extensions?|Falls?|Ferry|Fields?|Flats?|Forest|Forge|Forks?|Fort|Freeway|Gar' \
      'dens?|Gateway|Glens?|Greens?|Groves?|Harbors?|Haven|Heights|Hills?|Hollow|Inlet|Isla' \
      'nd|Islands|Isle|Junctions?|Knolls?|Lakes?|Landing|Light|Lights|Lodge|Manors?|Meadows' \
      '?|Mews|Mills?|Motorway|Mount|Mountains?|Neck|Orchard|Oval|Overpass|Parks|Pass|Passag' \
      'e|Path|Pike|Pines?|Plains?|Plaza|Points?|Ports?|Prairie|Radial|Ramp|Ranch|Rapids?|Re' \
      'st|Ridges?|River|Roads|Route|Row|Rue|Run|Shoals?|Shores?|Skyway|Springs?|Spurs?|Squa' \
      'res|Station|Stravenue|Stream|Streets|Summit|Throughway|Trace|Track|Trafficway|Tunnel' \
      '|Turnpike|Underpass|Unions?|Valleys?|Viaduct|Views?|Villages?|Ville|Vista|Walks?|Wal' \
      'l|Ways|Wells?|Park|Circles|Fords?|Forges|Keys?|Land|Loaf|Locks?|Mall|Mission|Parkways|Via)'

    # Prepositions that make a four-digit year a date rather than a house number.
    YEAR_NOT_AFTER = %w[in In IN by By of Of since Since until Until from From after After
                        before Before during During around Around circa Circa year Year
                        the The a A new New].map { |w| "(?<!\\b#{w}\\p{White_Space})" }.join
    # A number a document cites is not a house number: "paragraph 24 Carlos Arturo Plaza".
    NUM_NOT_AFTER = %w[paragraph Paragraph page Page chapter Chapter section Section line
                       Line figure Figure verse Verse].map { |w| "(?<!\\b#{w}\\p{White_Space})" }.join
    # The city of a full address, only when a USPS state code follows (which stays).
    ADDRESS_CITY = '(?:,\p{White_Space}*(?:[A-Z][A-Za-z.\'-]*\p{White_Space}+){0,2}[A-Z][A-Za-z.\'-]*' \
                   "(?=,?\\p{White_Space}+(?:#{USPS_STATES})\\b))?"

    ADDRESS = Regexp.new(
      '\b(?=\d)' "#{NUM_NOT_AFTER}" '(?:(?!(?:1[5-9]|20)\d\d\b)\d{1,6}|' "#{YEAR_NOT_AFTER}" '(?:1[5-9]|20)\d\d)\p{White_Space}+' \
      '(?:[NSEW]\.?|North|South|East|West|Northeast|Northwest|Southeast|Southwest)?\p{White_Space}*' \
      "(?:[A-Z][A-Za-z.'-]*\\p{White_Space}+){0,4}" \
      "#{STREET_SUFFIX}" '\b\.?' \
      "(?:\\p{White_Space}*,?\\p{White_Space}*(?:Apt|Apartment|Suite|Ste|Unit|\#)\\.?\\p{White_Space}*[#{W}-]+)?" \
      "#{ADDRESS_CITY}",
    )

    # A plural right after a number means it is a count ("12000 ants"); these words do not.
    PLURAL_NEXT =
      "[ \\t]+(?:people|children|men|women|feet|rpm|mph|percent" \
      "|(?!(?:is|was|has|as|this|its|us|does|says|means|always|sometimes|besides" \
      "|afterwards|nowadays|plus|unless" \
      "|across|perhaps|works|stays|covers|starts)\\b)[a-z]+s)\\b"
    # A lowercase word that opens no new clause or phrase means the same ("12000 angry people").
    NOUN_NEXT =
      "[ \\t]+(?!(?:and|is|was|has|had|as|in|on|at|near|by|but|so|because|with|where" \
      "|which|when|while|since|for|that" \
      "|if|until|till|before|after|though|although|next|across|we|i|he|she|they|it" \
      "|you|my|our|his|her|their|your|this" \
      "|the|a|now|please|right|not|just|from|also|still|there|here|too|usa|us|always" \
      "|sometimes|perhaps|unless|plus" \
      "|does|says|means|besides|who|close|down|up|around|between|inside|outside" \
      "|behind|during|last|every|then|forever" \
      "|to(?![ \\t]+[0-9]))\\b)[a-z]"
    # Suffixes common enough in prose that a lowercase address needs a name-like street
    # word before them; the rest of the USPS list reads as a street on its own.
    CORE_STREET_SUFFIXES = Set.new(%w[
      street st avenue ave road rd drive dr lane ln court ct boulevard blvd way place pl circle cir
      terrace ter trail trl parkway pkwy highway hwy
    ]).freeze
    # The street address written in lowercase: "1234 smith lane apt. 5, boise, id". Words are
    # read in code ({.lowercase_address_ok?}), so "3 miles down the road" stays. The city is
    # taken after a comma or "in" when a state code or a ZIP follows.
    ADDRESS_LC = Regexp.new(
      '\b(?=\d)' "#{NUM_NOT_AFTER}" '(?:(?!(?:1[5-9]|20)\d\d\b)\d{1,6}|' "#{YEAR_NOT_AFTER}" '(?:1[5-9]|20)\d\d)\p{White_Space}+' \
      '(?:(?:[nsew]\.?|north|south|east|west|northeast|northwest|southeast|southwest)\p{White_Space}+)?' \
      "((?:[a-z][a-z.'-]*\\p{White_Space}+){1,3}?)" \
      "(#{STREET_SUFFIX.downcase})" '\b\.?' \
      "(?:\\p{White_Space}*,?\\p{White_Space}*(?:apt|apartment|suite|ste|unit|\\#)\\.?\\p{White_Space}*[#{W}-]+)?" \
      "(?:(?:,|\\p{White_Space}+in)\\p{White_Space}+(?:[a-z][a-z.'-]*\\p{White_Space}+){0,2}[a-z][a-z.'-]*" \
      "(?=,?\\p{White_Space}+(?:#{USPS_STATES.downcase})\\b|,?\\p{White_Space}+\\d{5}\\b))?",
    )
    # A ZIP within a few words after an address the lowercase pass found: ", id 83702".
    ZIP_AFTER_ADDRESS = /\A[\p{White_Space},]*(?:(?:[a-z.'-]+[\p{White_Space},]+){1,3}?(?!\d+#{PLURAL_NEXT})|(?!\d+#{NOUN_NEXT}))(\d{5}(?:-\d{4})?)\b/

    # The city, state and ZIP later in an address's sentence: "... and it's in boise id
    # 83702". Only the city word (with a leading "new", "san", ...) and the ZIP are claimed.
    CITY_STATE_ZIP_LC = Regexp.new(
      "(?<city>(?:\\b(?:north|south|east|west|new|port|lake|fort|mount|saint|san|santa|los|las|el)\\p{White_Space}+)?" \
      "\\b[a-z][a-z.'-]*),?\\p{White_Space}+(?:#{USPS_STATES.downcase}),?\\p{White_Space}+(?<zip>\\d{5}(?:-\\d{4})?)\\b",
    )
    SENTENCE_END = /[.!?\n]/
    # Where an address's city stops being looked for: a mailing block runs onto the next
    # line ("7915 richardson tunnel\nfarmermouth, mn 25089"), so a single newline doesn't end it.
    # An abbreviation's "." ("oak st. in springfield", "apt. 4") is consumed, not an end: group 1 is.
    ADDRESS_BLOCK_END = /(?<![a-z])(?:apt|ste|no|st|ave|rd|dr|ln|blvd|ct|hwy|pkwy|mt|ft|[nsew])\.(?=[ \t]+[a-z0-9#])|([.!?]|\n[ \t]*\n)/
    # The ZIP-less last line of a mailing block, right after the street line: "\ndouglasberg or".
    CITY_STATE_LINE_LC = Regexp.new(
      "\\G[ \\t,]*\n[ \\t]*([a-z][a-z.'-]*(?:[ \\t]+[a-z][a-z.'-]*){0,2}?),?[ \\t]+" \
      "(?:#{USPS_STATES.downcase})\\b",
    )
    # The city right after an address, with no state or ZIP behind it: "50191 gutierrez
    # squares, lubbock, and it took ...", "600 dunn junctions, kevinburgh and the zip is".
    ADDRESS_CITY_TAIL_LC = /\A,[ \t]+([a-z][a-z.'-]*(?:[ \t]+[a-z][a-z.'-]*){0,2})(?=[ \t]*(?:[,.!?;:\n]|\z|[ \t]and\b))/
    # A town later in the address's sentence: "... at 233 johns river before we moved to a
    # bigger place in bakersfield." The run after "in" must close the clause, or stop at a stop
    # word that goes on with it ("in springfield before the 12th"): see {.sentence_towns}.
    ADDRESS_SENTENCE_TOWN_LC = /(?<![a-z])in[ \t]+([a-z][a-z.'-]*(?:[ \t]+[a-z][a-z.'-]*){0,2})(?:(?=[ \t]*(?:[,.!?;:\n]|\z|\d{5}\b))|[ \t]+([a-z][a-z'-]*))?/
    # Words that lead a town's name but are ordinary words alone ("south stephanie", "port lisa").
    TOWN_PREFIXES_LC = Set.new(%w[north south east west new port lake fort mount saint san santa los las el]).freeze

    # A run of words that reads as a town's name: no stop word, and a word no dictionary holds.
    # A leading prefix ("south", "port") may stand before the name-like word.
    def self.lowercase_town?(run)
      words = run.split(/[ \t]+/).map { |t| t.gsub(/\A[.'-]+|[.'-]+\z/, "") }
      words = words.drop(1) if words.length > 1 && TOWN_PREFIXES_LC.include?(words[0])
      stops = Candidates.stop_words
      return false if words.empty? || words.any? { |w| stops.include?(w) }

      !Candidates.a_common_lower_case_word?(words[0])
    end

    TOWN_WORD_LC = /[a-z][a-z.'-]*/
    CLAUSE_CLOSES = /\G[ \t]*(?:[,.!?;:\n]|\z|\d{5}\b)/

    # Where an address's sentence or mailing block ends, an abbreviation's "." aside.
    def self.address_block_limit(text, start, cap)
      head = text[0...cap].to_s
      pos = start
      while (m = ADDRESS_BLOCK_END.match(head, pos))
        return m.begin(0) unless m[1].nil?

        pos = m.end(0)
      end
      [text.length, cap].min
    end

    # Each [start, end] of a town after "in" in an address's sentence, up to `limit`. The town
    # closes its clause or stops at a stop word ("in springfield before the 12th"). Every "in"
    # is tried, so a rejected run ("in it in boise") does not hide the next one.
    def self.sentence_towns(text, start, limit)
      window = text[0...limit].to_s
      stops = Candidates.stop_words
      out = []
      pos = start
      while (m = ADDRESS_SENTENCE_TOWN_LC.match(window, pos))
        pos = m.begin(0) + 2
        run_at = m.begin(1)
        words = []
        m[1].scan(TOWN_WORD_LC) { words << [run_at + Regexp.last_match.begin(0), run_at + Regexp.last_match.end(0), $&] }
        # A leading prefix ("new tracy") is no stop: lowercase_town? reads it.
        lead = words.length > 1 && TOWN_PREFIXES_LC.include?(words[0][2]) ? 1 : 0
        cut = words.each_index.find { |k| k >= lead && stops.include?(words[k][2].gsub(/\A[.'-]+|[.'-]+\z/, "")) }
        next if cut.nil? && CLAUSE_CLOSES.match(window, m.end(1)).nil? && (m[2].nil? || !stops.include?(m[2]))

        run = words[0...cut]
        out << [run[0][0], run[-1][1]] if !run.empty? && lowercase_town?(text[run[0][0]...run[-1][1]])
      end
      out
    end

    # No stop word among the street words, and a name-like one before a rare suffix.
    # `confirmed` (an address cue before it, or a unit, city, state or ZIP after it) stands in
    # for the name-like word: "we live at 010 petty drives in garciahaven, sc".
    def self.lowercase_address_ok?(words, suffix, confirmed = false)
      tokens = Whitespace.split(words)
      stops = Candidates.stop_words
      trim = ->(t) { t.gsub(/\A[.'-]+|[.'-]+\z/, "") }
      return false if tokens.any? { |t| stops.include?(trim.call(t)) }
      # A common plural after the number counts things: "2 kids per court".
      return false if tokens[0].end_with?("s") && Candidates.a_common_lower_case_word?(tokens[0]) && !confirmed

      confirmed || CORE_STREET_SUFFIXES.include?(suffix.sub(/\.+\z/, "")) ||
        tokens.any? { |t| !Candidates.a_common_lower_case_word?(trim.call(t)) }
    end

    # What says a lowercase number-and-street run is an address: a cue right before it
    # ("we live at", "our house at", "ship it to", "return to:", "come over it is"), or a
    # unit, a state code or a ZIP right after it.
    ADDRESS_CUE_BEFORE_LC = Regexp.new(
      '(?:(?<![a-z])(?:live|lives|lived|living|stay|stays|staying|house|home|address|apartment' \
      '|party|located|moved|move)(?:[ \t]+(?:is|was|at|to|on))?' \
      '|(?<![a-z])(?:ship|send|mail|deliver|bring|return)[ \t]+' \
      '(?:it|them|this|that|everything)?[ \t]*to:?' \
      '|(?<![a-z])return[ \t]+to[ \t]*:' \
      "|(?<![a-z])come[ \\t]+over[ \\t]+(?:it|it's|its)(?:[ \\t]+is)?" \
      ')[ \t]+\z',
    )
    ADDRESS_CONFIRMED_AFTER_LC = Regexp.new(
      '\G(?:\p{White_Space}*,?\p{White_Space}*(?:apt|apartment|suite|ste|unit|\#)\b' \
      "|(?:,|\\p{White_Space}+in)?\\p{White_Space}+(?:[a-z][a-z.'-]*\\p{White_Space}+){0,2}[a-z][a-z.'-]*,?" \
      "\\p{White_Space}+(?:#{USPS_STATES.downcase}),?\\p{White_Space}+\\d{5}\\b)",
    )

    # US ZIP, with the optional +4. Bounded so it can't eat a 5-digit year range.
    # `\Z` rather than `$` — see the dialect note above.
    # After a USPS state code the ZIP is a ZIP whatever follows ("ID 83702 please").
    ZIP = Regexp.new(
      '\b\d{5}(?:-\d{4})?\b(?=\p{White_Space}*\Z|\p{White_Space}*[,.]|\p{White_Space}+[A-Z]{2}\b)' \
      "|(?<=\\p{White_Space})(?=\\d)(?<=\\b(?:#{USPS_STATES})\\p{White_Space})" '\d{5}(?:-\d{4})?\b',
    )

    # A ZIP the word "zip" names, on either side: "zip code is 44301", "the 44301 zip code".
    ZIP_AFTER_CUE = Regexp.new(
      "(?<![0-9_A-Za-zÀ-ÖØ-öø-ɏ])zip(?:[ \\t-]?codes?(?![0-9_A-Za-zÀ-ÖØ-öø-ɏ])|" \
      "(?![0-9_A-Za-zÀ-ÖØ-öø-ɏ])(?![ \\t]+(?:to|there|here)\\b" \
      "|[^0-9]{0,40}[0-9]{5}[ \\t]+" \
      "(?:people|children|men|women|feet|percent|miles|times|years|days|dollars)\\b))" \
      "(?:['’]s\\b)?" \
      "(?:[ \\t\\r\\n]*(?:[:#=,(-]|(?:there|here|now|also|is|are|was|were|number|to" \
      "|of)\\b)){0,4}" \
      "[ \\t\\r\\n]*([0-9]{5}(?:-[0-9]{4})?)(?![0-9A-Za-z_-]|[.,/][0-9])", Regexp::IGNORECASE
    )
    ZIP_BEFORE_CUE = Regexp.new(
      "(?<![0-9A-Za-z_$£€.,/-])([0-9]{5}(?:-[0-9]{4})?)(?:,?[ \\t]+|[ \\t]*=[ \\t]*)" \
      "(?:(?:is|was)[ \\t]+)?(?:also[ \\t]+)?" \
      "(?:(?:my|our|the|his|her|their|your)[ \\t]+)?(?:(?:home|old|new)[ \\t]+)?zip" \
      "(?![0-9_A-Za-zÀ-ÖØ-öø-ɏ])" \
      "(?![ \\t-]*(?:codes|lines?|ties?|files?|bags?|locks?)\\b)", Regexp::IGNORECASE
    )
    # A ZIP after a state, or after "in" or "from" and a place: "from Akron 44301 and".
    ZIP_AFTER_PLACE = Regexp.new(
      "(?<![0-9_A-Za-zÀ-ÖØ-öø-ɏ])(?:(?:" \
      "[Aa]labama|[Aa]laska|[Aa]rizona|[Aa]rkansas|[Cc]alifornia|[Cc]olorado" \
      "|[Cc]onnecticut" \
      "|[Dd]elaware|[Ff]lorida|[Gg]eorgia|[Hh]awaii|[Ii]daho|[Ii]llinois|[Ii]ndiana" \
      "|[Ii]owa" \
      "|[Kk]ansas|[Kk]entucky|[Ll]ouisiana|[Mm]aine|[Mm]aryland|[Mm]assachusetts" \
      "|[Mm]ichigan" \
      "|[Mm]innesota|[Mm]ississippi|[Mm]issouri|[Mm]ontana|[Nn]ebraska|[Nn]evada" \
      "|[Nn]ew[ \\t]+(?:[Hh]ampshire|[Jj]ersey|[Mm]exico|[Yy]ork)" \
      "|[Nn]orth[ \\t]+(?:[Cc]arolina|[Dd]akota)|[Oo]hio|[Oo]klahoma|[Oo]regon" \
      "|[Pp]ennsylvania|[Rr]hode[ \\t]+[Ii]sland|[Ss]outh[ \\t]+(?:[Cc]arolina" \
      "|[Dd]akota)" \
      "|[Tt]ennessee|[Tt]exas|[Uu]tah|[Vv]ermont|(?:[Ww]est[ \\t]+)?[Vv]irginia" \
      "|[Ww]ashington" \
      "|[Ww]isconsin|[Ww]yoming" \
      "),?|(?:[Ii]n|[Ff]rom|[Nn]ear|to)[ \\t]+(?!(?:Room|Page|Unit|Number|Route" \
      "|Highway|Building|Level)\\b)" \
      "[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*" \
      "(?:[ \\t]+[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*){0,2},?)[ \\t]+\\(?([0-9]{5}" \
      "(?:-[0-9]{4})?)(?![0-9A-Za-z_-]|[.,/][0-9])(?!" +
      NOUN_NEXT +
      ")"
    )
    # A ZIP in an address: right after the street, or after "in", a city or a state soon after.
    ZIP_IN_ADDRESS = Regexp.new(
      "\\G(?:(?<!\\.)|(?=,))[ \\t\\r\\n,]*(?:(?:(?:(?:[A-Z]\\.)+|(?:[Ss]t|[Mm]t|[Ff]t" \
      "|[Aa]pt|[Ss]te|[Nn]o|[a-z])\\." \
      "|[A-Za-zÀ-ÖØ-öø-ɏ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*|[0-9]{1,4}[A-Za-z]?)[ \\t\\r\\n,]+){0,4}?" \
      "(?:(?:(?:[A-Z]\\.)+|(?!(?:The|Then|About|Over|Nearly|Almost|When|With|And|But" \
      "|So)\\b)[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*)[ \\t\\r\\n,]+" \
      "(?=\\(?[0-9]{5}(?:-[0-9]{4})?(?!" +
      PLURAL_NEXT +
      "))|in[ \\t\\r\\n,]+(?=\\(?[0-9]{5}(?:-[0-9]{4})?(?!" +
      NOUN_NEXT +
      ")))" \
      "|(?=\\(?[0-9]{5}(?:-[0-9]{4})?(?!" +
      NOUN_NEXT +
      ")))\\(?([0-9]{5}(?:-[0-9]{4})?)(?![0-9A-Za-z_-]|[.,/][0-9])"
    )
    # A bracketed ZIP within three words after a street address: "42 birch lane, akron (44301)".
    ZIP_NEAR_ADDRESS = Regexp.new(
      "\\G[ \\t,]*(?:[A-Za-zÀ-ÖØ-öø-ɏ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*[ \\t,]+){1,3}?\\(([0-9]{5}" \
      "(?:-[0-9]{4})?)(?=\\)(?!" +
      NOUN_NEXT +
      "))"
    )

    # A student, school, lunch or library number the sentence names as one: "my
    # ID number is 12345", "student # 4471023", "ID# 88213", "my ID at school is
    # 12345", "my student number, 4471023,". Only the digits are
    # the identifier; the cue stays as the writer's prose. A bare "ID" is a cue
    # only before a marker (number, no, #, :) or after a possessive, so "Boise,
    # ID 83702" stays a ZIP. Spaces and tabs only, so a newline ends the cue.
    STUDENT_ID = Regexp.new(
      '\b(?:(?:student|school|lunch|pupil|library)[ \t]+' \
      '(?:id|i\.d\.|identification|number|num|no\.?|#|code)' \
      '|(?:my|his|her|their|your|our)[ \t]+(?:id|i\.d\.)' \
      '|(?:id|i\.d\.)(?=[ \t]*(?:number|num\b|no\b|#|:)))' \
      '(?:[ \t]*(?:number|num|no\.?|#|code))?' \
      '(?:[ \t]+(?:at|for|in)[ \t]+(?:school|lunch|class|the[ \t]+library))?' \
      '[ \t]*(?:(?:is|was|:|-|,)[ \t]*)*#?[ \t]*' \
      '([0-9]{4,10})(?![0-9A-Za-z_-]|[.,/][0-9])',
      Regexp::IGNORECASE,
    )

    # The same number with its cue after it, in the same sentence: "Put 4471023 on
    # the page, which is my student number." Only the digits are claimed.
    STUDENT_ID_TRAIL = Regexp.new(
      '\b([0-9]{4,10})(?![0-9A-Za-z_-]|[.,/][0-9])' \
      '(?=[^.!?\n]{0,60}?\b(?:is|was)\p{White_Space}+(?:my|his|her|their|our)\p{White_Space}+' \
      '(?:student|school|lunch|pupil|library)\p{White_Space}+(?:id\b|i\.d\.|identification\b|number\b|num\b|no\b|code\b))',
      Regexp::IGNORECASE,
    )

    # A bare "ID" straight before its number ("Show me ID 4829173"). A state's "ID"
    # ("Boise, ID 83702") is told apart in code: see {.state_id?}.
    STUDENT_ID_BARE = /\b(?:id|i\.d\.)[ \t]+([0-9]{4,10})(?![0-9A-Za-z_-]|[.,\/][0-9])/i
    # A bare run of six to nine digits with no label at all ("I type 39397129 into the
    # lunch machine", "Login: 30193507"): too long for a year or a ZIP, and a student
    # writes a count that large with commas or words. Money ("$1000000") and a count
    # the next word names ("1000000 people") stay; a phone or a card claims its digits first.
    UNLABELLED_ID = Regexp.new(
      '(?<![0-9A-Za-z_$£€.,/-])([0-9]{6,9})(?![0-9A-Za-z_%-]|[.,/][0-9])' \
      '(?![ \t]*(?:dollars?|bucks|cents|pounds?|euros?|people|persons|miles?|meters?|metres?' \
      '|kilometers?|km|feet|foot|inches|yards?|acres?|tons?|gallons?|liters?|years?|days?' \
      '|hours?|minutes?|seconds?|times|points?|views|followers|likes|subscribers|copies|votes' \
      '|users|kids|students|cells|degrees|percent|light)(?![a-z]))',
      Regexp::IGNORECASE,
    )
    # A city's last word and an optional comma, ending where the "ID" starts.
    CITY_BEFORE = /[A-Za-z]{2,},?[ \t]+(?=\n?\z)/
    NOT_A_CITY = Set.new(%w[me my the an his her their our your is was use show see new this that with]).freeze

    # Whether "ID <digits>" at +start+ is Idaho before a ZIP, not a student ID.
    def self.state_id?(text, start, digits)
      return false unless digits.length == 5

      head = text[[0, start - 30].max...start]
      city = CITY_BEFORE.match(head)
      return false if city.nil?

      head.rstrip.end_with?(",") || !NOT_A_CITY.include?(city[0].delete(" \t,").downcase)
    end

    # The cheap test that lets most essays skip STUDENT_ID: no four digits, no ID.
    FOUR_DIGITS = /[0-9]{4}/

    # Explicit age statements. Bare numbers are not ages; the phrasing is.
    AGE = /\b(?:(?:I\p{White_Space}+am|I'm|aged?|age(?:d)?\p{White_Space}+of)\p{White_Space}+)(\d{1,2})\b(?=\p{White_Space}*(?:years?\p{White_Space}+old)?)|\b(\d{1,2})\p{White_Space}+years?\p{White_Space}+old\b/i

    # URLs. Student essays cite them, and a personal profile URL is PII.
    URL_PATTERN = %r{\bhttps?://[^\p{White_Space}<>"']+|\bwww\.[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+[^\p{White_Space}<>"']*}

    # Anonymization markers somebody upstream already substituted for real PII.
    #
    # Text arriving with these in it has *already been redacted*, so masking them
    # again destroys information while adding none. The kinds are the closed set
    # the ASAP corpus authors used, measured over the full training set rather
    # than taken from their documentation: 14 distinct kinds across 64,166
    # occurrences.
    #
    # Why this is in the shipped classifier and not just the eval harness: real
    # student prose contains none of these, so production behaviour is unchanged.
    # What changes is every measurement taken over that corpus — a model trained
    # on it saw these tokens at ~22 per essay, and rewriting them to `{USERNAME}`
    # hands it a token it has never seen.
    UPSTREAM_ANON_KINDS = %w[
      CAPS NUM PERSON LOCATION ORGANIZATION MONTH DATE
      PERCENT TIME MONEY EMAIL STATE CITY DR
    ].freeze

    # `@handles`. Requires the `@` so it can't eat ordinary words, and a length
    # floor so it can't eat an email's local part (email runs first anyway). The
    # lookahead spares upstream anonymization markers; a genuine all-caps handle
    # colliding with one of those 14 words is the accepted cost, and it is the
    # right way round — a missed handle is one span, and eating `@PERSON1`
    # corrupts every essay in the evaluation corpus.
    USERNAME = Regexp.new(
      "(?<![#{W}@.])@(?!(?:#{UPSTREAM_ANON_KINDS.join('|')})\\d*\\b)[A-Za-z0-9_]{3,30}\\b",
    )

    MONTH = '(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?'
    # The date after a DOB cue: numeric, "June 25, 2012" or "25 June 2012".
    DOB_DATE =
      '(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}' \
      "|#{MONTH}" '\p{White_Space}+\d{1,2}(?:st|nd|rd|th)?(?:,?\p{White_Space}+\d{4})?' \
      '|\d{1,2}(?:st|nd|rd|th)?\p{White_Space}+(?:of\p{White_Space}+)?' "#{MONTH}" '(?:,?\p{White_Space}+\d{4})?)'
    # A leading DOB cue: "date of birth is", "birthdate:", "born on", "my birthday was
    # on", "came into the world on". The cue is masked with the date, as before.
    DOB_LEAD =
      '(?:(?:date\p{White_Space}+of\p{White_Space}+birth|birth\p{White_Space}*date|d\.?o\.?b\.?|birthday)(?:\p{White_Space}+(?:is|was))?(?:\p{White_Space}+on)?' \
      '|born(?:\p{White_Space}+on)?|came\p{White_Space}+into\p{White_Space}+(?:this|the)\p{White_Space}+world(?:\p{White_Space}+on)?)'
    # A first-person birth cue later in the same clause: "June 3, 2011, the day I was
    # born", "6/3/2011 is my birthday". Only the date is masked; the cue stays as prose.
    DOB_TRAIL =
      '(?=[^.!?\n]{0,60}?\b(?:(?:i\p{White_Space}+was|we\p{White_Space}+were)\p{White_Space}+born' \
      '|(?:my\p{White_Space}+(?:mom|mother|mum|parents?)\p{White_Space}+had|gave\p{White_Space}+birth\p{White_Space}+to)\p{White_Space}+me\b(?!\p{White_Space}+(?!(?:at|in)\b)[a-z])' \
      '|(?:is|was)\p{White_Space}+(?:my|our)\p{White_Space}+(?:birthday|b-?day|birth\p{White_Space}*date|date\p{White_Space}+of\p{White_Space}+birth))\b)'
    # A date the clause before it names as the writer's birth: "The day I was born
    # was June 3, 2011". Only the date (group 1) is claimed.
    DOB_CLAUSE = Regexp.new(
      '\b(?:day|date|night|morning)\p{White_Space}+(?:that\p{White_Space}+)?(?:i\p{White_Space}+was|we\p{White_Space}+were)\p{White_Space}+born\p{White_Space}+(?:was|is)' \
      '(?:\p{White_Space}+on)?\p{White_Space}+(' "#{DOB_DATE}" ')\b',
      Regexp::IGNORECASE,
    )
    DOB = Regexp.new(
      '\b' "#{DOB_LEAD}" '\p{White_Space}*[:,]?\p{White_Space}*' "#{DOB_DATE}" '\b|\b(?=\d|[jfmasond])' "#{DOB_DATE}" '\b' "#{DOB_TRAIL}",
      Regexp::IGNORECASE,
    )
    # DOB's leading-cue alternative alone, and what every DOB_TRAIL cue spells: a text
    # holding none of those words matches DOB only where this matches.
    DOB_LED = Regexp.new(
      '\b' "#{DOB_LEAD}" '\p{White_Space}*[:,]?\p{White_Space}*' "#{DOB_DATE}" '\b', Regexp::IGNORECASE,
    )
    DOB_TRAIL_WORDS = /born|had\p{White_Space}+me|birth|b-?day/i

    # The two structured patterns that run BEFORE identity interpolation, because
    # their match text can legitimately *contain* the writer's own name:
    # `first.last@district.org` and a profile URL ending in a name slug. Identity
    # interpolation is a literal-name substitution, so running it first left these
    # shredded rather than masked — `{NAME_2}.{NAME_1}{USERNAME_1}.k12.oh.us`
    # instead of `{EMAIL_1}`, with the domain tail surviving in the clear and the
    # span unrestorable on the round trip.
    #
    # Putting them first is safe in the direction that matters, and that asymmetry
    # is the whole argument. Both are anchored on structure a name cannot supply —
    # EMAIL needs an `@` and a dotted TLD, URL needs a scheme or a `www.` — so
    # neither can reach into prose and take a bare surname out of it. Patterns
    # that *could* still run after identity.
    STRUCTURED_BEFORE_IDENTITY = [
      ["EMAIL", EMAIL],
      ["URL", URL_PATTERN],
    ].freeze

    # (placeholder kind, pattern) in application order, running AFTER identity
    # interpolation.
    #
    # CARD is handled separately because it needs the Luhn gate; ZIP and AGE run
    # after it for the reason in the module docstring.
    #
    # Numbering is unaffected by which of these two tables a pattern sits in: the
    # minter counts per kind, so `{EMAIL_1}` is the first email whether emails are
    # matched before or after names.
    STRUCTURED = [
      ["US_SOCIAL_SECURITY_NUMBER", SSN],
      ["IP_ADDRESS", IP],
      ["PHONE", PHONE],
      ["ADDRESS", ADDRESS],
      ["DATE_OF_BIRTH", DOB],
      ["USERNAME", USERNAME],
    ].freeze

    # Given names that are also ordinary English words.
    #
    # A bare first-name match on one of these destroys prose ("Will you go", "the
    # Art of war", "a Grace period"), so a standalone occurrence is left alone;
    # the full name and the surname still mask. Skewed toward over-inclusion on
    # purpose: a missed first name is one span, a wrongly-masked common word
    # corrupts every essay that uses it.
    AMBIGUOUS_GIVEN_NAMES = %w[
      art bill brook chase dawn drew faith frank
      grace grant hope jack joy june mark may
      mercy miles nick pat patience penny rich
      robin rose sky summer sunny trinity will wills
    ].to_set.freeze

    # Surnames common enough as words to need the same treatment.
    AMBIGUOUS_SURNAMES = %w[
      young white black green brown king moore price rich stone
    ].to_set.freeze

    # Possessive tails, straight and curly.
    #
    # A word processor turns every apostrophe curly, so the straight forms alone
    # miss the majority of real prose. `s'` is the plural-family form ("the
    # Delacroix-Whitfields' house").
    POSSESSIVE_TAIL = "(?:['’]s|s['’])?"

    # Is this single character a word character? Used to decide whether a literal
    # needs a boundary lookaround on each end.
    #
    # A constant because it was previously built inside {literal_boundaries},
    # which runs five times per redaction: at 50 redactions of one identity that
    # was 250 regex compilations of a pattern that never varies.
    #
    # `Regexp#initialize` was 26% of this port's redaction CPU before this and
    # the identity-pattern cache below; the fold cache in `gazetteer.rb` took the
    # allocation half. Over ten runs of the 25-essay corpus gate, median p50 went
    # 5.79 -> 3.10 ms and median p95 8.46 -> 4.43 ms.
    #
    # The number that mattered is the worst run, not the median: p95 ranged
    # 7.75-11.35 ms before, so the 10 ms latency gate was failing outright about
    # one run in ten and being read as a busy machine. It ranges 4.13-8.63 ms now.
    # Three samples could not see that — the tail is one essay plus a GC pause,
    # and it took ten runs per arm to separate the fix from the noise.
    WORD_CHARACTER = /\A[#{W}]\z/.freeze

    # How many identities' compiled patterns to keep. Small on purpose: the shape
    # this serves is one student's essays in a row, not a working set.
    IDENTITY_CACHE_MAX = 64

    class << self
      # Luhn checksum. Cuts the card pattern's false positives on long numbers.
      def luhn_ok?(digits)
        total = 0
        digits.each_char.reverse_each.with_index do |char, i|
          d = char.ord - 48
          if i.odd?
            d *= 2
            d -= 9 if d > 9
          end
          total += d
        end
        (total % 10).zero?
      end

      # Leading and trailing boundary assertions appropriate to `literal`.
      #
      # `\b` is a boundary only when there is a word character beside it, so a
      # literal *ending* in punctuation — "O'Brien (Jr.)", which is exactly the
      # shape roster data arrives in — can never satisfy a trailing `\b` and
      # silently matches nothing at all. Asserting only on the side that has a
      # word character to assert against masks that literal, and is identical to
      # `\b` for every literal that does not.
      #
      # Written as lookarounds over {W} rather than `\b` because Ruby's `\b` is
      # ASCII-only where Python's is Unicode-aware; these agree with Python for
      # an accented name.
      def literal_boundaries(literal)
        [
          literal[0].to_s.match?(WORD_CHARACTER) ? "(?<![#{W}])" : "",
          literal[-1].to_s.match?(WORD_CHARACTER) ? "(?![#{W}])" : "",
        ]
      end

      # Case-insensitive whole-token match for a literal, possessive-tolerant.
      #
      # A bare boundary mis-handles a trailing apostrophe-s, which is exactly how
      # a name appears in student prose ("Sarah's essay"), so the possessive is
      # part of the match and gets masked with the name.
      def word_pattern(literal)
        lead, trail = literal_boundaries(literal)
        Regexp.new("#{lead}#{Regexp.escape(literal)}#{POSSESSIVE_TAIL}#{trail}", Regexp::IGNORECASE)
      end

      # `"Lincoln High School"` => `"LHS"`. Nil when it would be too short.
      #
      # Students write the acronym far more often than the full name, and a
      # two-letter acronym collides with ordinary words and state codes.
      def school_acronym(name)
        acronym = name.scan(/[A-Za-z][\p{L}\p{N}_'-]*/).map { |word| word[0] }.join.upcase
        acronym.length >= 3 ? acronym : nil
      end

      # Patterns masking this student's own identifying strings.
      #
      # Ordered most-specific-first: the full name is matched before either part
      # of it, so "Jane Quincy-Adams" becomes one `{NAME}` rather than two
      # adjacent placeholders.
      def identity_patterns(identity)
        first = identity_field(identity, :first_name)
        last = identity_field(identity, :last_name)
        school = identity_field(identity, :school_name)
        extras = extra_names(identity).map { |raw| Whitespace.strip(raw.to_s) }

        # Keyed on the field VALUES, never on the identity object: a host that
        # reuses one mutable struct per request would otherwise get the previous
        # student's patterns, which is a privacy failure rather than a stale
        # cache. Two identities with the same fields produce the same patterns by
        # construction, so sharing an entry between them is exact.
        key = [first, last, school, extras].freeze
        cached = @identity_patterns_cache&.[](key)
        return cached if cached

        patterns = build_identity_patterns(first, last, school, extras)

        # Bounded, and cleared wholesale rather than evicted one at a time. The
        # win is a batch redacting many essays for ONE student, where the cache
        # holds a single entry; a long-running host cycling through thousands
        # gets the bound instead of a leak, and refilling it costs what building
        # the patterns cost before this existed.
        @identity_patterns_cache ||= {}
        @identity_patterns_cache.clear if @identity_patterns_cache.size >= IDENTITY_CACHE_MAX
        @identity_patterns_cache[key] = patterns
      end

      # Drop the memoized identity patterns. For tests that measure the build.
      def reset_identity_cache
        @identity_patterns_cache = nil
      end

      def build_identity_patterns(first, last, school, extras)
        out = []

        if !first.empty? && !last.empty?
          out << ["NAME", word_pattern("#{first} #{last}")]
          # "Adams, Jane" — the roster/header order.
          out << ["NAME", word_pattern("#{last}, #{first}")]
        end
        out << ["NAME", word_pattern(last)] if !last.empty? && !AMBIGUOUS_SURNAMES.include?(last.downcase)
        out << ["NAME", word_pattern(first)] if !first.empty? && !AMBIGUOUS_GIVEN_NAMES.include?(first.downcase)

        extras.each do |extra|
          out << ["NAME", word_pattern(extra)] unless extra.empty?
        end

        unless school.empty?
          out << ["SCHOOL", word_pattern(school)]
          acronym = school_acronym(school)
          unless acronym.nil?
            # Case-SENSITIVE for the acronym: lowercasing it would match ordinary
            # words (three-letter acronyms shaped like "was"/"his" are a real
            # hazard).
            out << ["SCHOOL", Regexp.new("\\b#{Regexp.escape(acronym)}\\b")]
          end
        end
        out
      end

      # Mask identity and structured spans, minting through the caller's minter.
      #
      # The minter is passed in rather than created here because it must serve
      # the whole document: candidate generation numbers into the same counters,
      # and a second minter would emit `{NAME_1}` for two different people.
      #
      # Returns `[masked_text, n_masked]`.
      def mask(text, identity, minter, modes = nil, source_dates = Set.new)
        masked, n, = mask_with_reading(text, identity, minter, modes, source_dates)
        [masked, n]
      end

      # {.mask}, plus what the name pass reads. `modes` is entity type -> on/skip/keep
      # (Vicary::Categories; absent, every type is on). A skipped type claims nothing, so a
      # later pass may mask the same text; a kept type claims its span like any other but is
      # rendered as written and not minted. `reading` is the text the name pass reads: each
      # kept span stands there as its bare `{KIND}`, so a kept URL or email is no more prose
      # to the name pass than a masked one. `kept_tokens` is `[[start, end, shift], ...]`,
      # each kept span's token offsets in `reading` and the output's offset minus the
      # reading's just past it. With nothing kept, `reading` is `masked` itself. `source_dates`
      # are the full dates the assignment's sources print, which are never a birth date.
      #
      # Returns `[masked_text, n_masked, reading, kept_tokens]`.
      def mask_with_reading(text, identity, minter, modes = nil, source_dates = Set.new)
        return [text, 0, text, [], text] if text.nil? || text.empty?

        modes ||= {}

        # The structured detectors read the writer's text and report spans; an
        # overlap goes to whichever pass is listed first. Pass order is
        # precedence, not sequencing: no pattern reads another's placeholder.
        spans = []
        claim = lambda do |start, finish, kind|
          # A skipped type never ran, so it claims nothing and a later pass may mask
          # the same text. A kept type claims its span like any other.
          next if modes.fetch(kind, Categories::ON) == Categories::SKIP

          spans << [start, finish, kind] unless spans.any? { |s, e, _| start < e && s < finish }
        end

        # Identity patterns run early: a name is the span most likely to be
        # partially claimed by a looser pattern (an address line can swallow a
        # surname). Email and URL precede it — see STRUCTURED_BEFORE_IDENTITY.
        patterns = STRUCTURED_BEFORE_IDENTITY + identity_patterns(identity) + STRUCTURED
        dob_led_only = !text.match?(DOB_TRAIL_WORDS)
        patterns.each do |kind, pattern|
          pattern = DOB_LED if dob_led_only && pattern.equal?(DOB)
          scan_spans(text, pattern) { |m| claim.call(m.begin(0), m.end(0), kind) }
        end

        # IBAN and VIN claim only on a valid checksum. They run before cards so a
        # spaced IBAN's digit groups are not taken as a Luhn-passing card.
        Identifiers.iban_spans(text).each { |s, e| claim.call(s, e, "INTERNATIONAL_BANK_ACCOUNT_NUMBER") }
        Identifiers.vin_spans(text).each { |s, e| claim.call(s, e, "VEHICLE_IDENTIFICATION_NUMBER") }

        # A street address written in lowercase, after the cased pattern had its turn.
        scan_spans(text, ADDRESS_LC) do |m|
          confirmed = ADDRESS_CUE_BEFORE_LC.match?(text[[0, m.begin(0) - 30].max...m.begin(0)].to_s) ||
                      !ADDRESS_CONFIRMED_AFTER_LC.match(text, m.end(2)).nil?
          next unless lowercase_address_ok?(m[1], m[2], confirmed)

          claim.call(m.begin(0), m.end(0), "ADDRESS")
          z = ZIP_AFTER_ADDRESS.match(text[m.end(0), 40])
          claim.call(m.end(0) + z.begin(1), m.end(0) + z.end(1), "ZIP_CODE") unless z.nil?
          # The address may take its sentence's period ("crest."), or end in an abbreviation's
          # ("oak st."): look from its start, which holds no sentence end.
          limit = address_block_limit(text, m.begin(0), m.end(0) + 80)
          window = text[m.end(0)...[limit, m.end(0)].max].to_s
          c = CITY_STATE_ZIP_LC.match(window)
          unless c.nil?
            claim.call(m.end(0) + c.begin(:city), m.end(0) + c.end(:city), "ADDRESS")
            claim.call(m.end(0) + c.begin(:zip), m.end(0) + c.end(:zip), "ZIP_CODE")
          end
          t = ADDRESS_CITY_TAIL_LC.match(text[m.end(0)..].to_s)
          claim.call(m.end(0) + t.begin(1), m.end(0) + t.end(1), "ADDRESS") if t && lowercase_town?(t[1])
          t = CITY_STATE_LINE_LC.match(text, m.end(0))
          claim.call(t.begin(1), t.end(1), "ADDRESS") if t && lowercase_town?(t[1])
          sentence_towns(text, m.end(0), limit).each { |s, e| claim.call(s, e, "ADDRESS") }
        end

        # A cased address's town later in its sentence or block: "537 Stark Summit in
        # Dominicmouth before the 12th", "Suite 195\nDouglasberg OR". Read on a lowercased copy.
        lowered = text.downcase
        if lowered.length == text.length
          scan_spans(text, ADDRESS) do |m|
            limit = address_block_limit(lowered, m.begin(0), m.end(0) + 80)
            t = CITY_STATE_LINE_LC.match(lowered, m.end(0))
            towns = t && lowercase_town?(t[1]) ? [[t.begin(1), t.end(1)]] : []
            (towns + sentence_towns(lowered, m.end(0), limit)).each do |s, e|
              claim.call(s, e, "ADDRESS") if text[s].match?(/\p{Lu}/)
            end
          end
        end

        scan_spans(text, DOB_CLAUSE) { |m| claim.call(m.begin(1), m.end(1), "DATE_OF_BIRTH") }

        # Any other full date from the last 64 years may be a birth date with no cue
        # ("My mom wrote 3/14/2011 in my baby book"), unless the sources print it.
        Dates.full_dates(text).each do |s, e, date|
          claim.call(s, e, "DATE_OF_BIRTH") if Dates.recent?(date) && !source_dates.include?(date)
        end

        # Cards need the Luhn gate.
        scan_spans(text, CARD_CANDIDATE) do |m|
          claim.call(m.begin(0), m.end(0), "CREDIT_DEBIT_CARD_NUMBER") if luhn_ok?(m[0].gsub(/\D/, ""))
        end

        # A cued student ID before ZIP, which would take "My ID number is 12345."
        # for a ZIP. Only the digits are claimed.
        if text.match?(FOUR_DIGITS)
          scan_spans(text, STUDENT_ID) { |m| claim.call(m.begin(1), m.end(1), "STUDENT_ID") }
          scan_spans(text, STUDENT_ID_TRAIL) { |m| claim.call(m.begin(1), m.end(1), "STUDENT_ID") }
          scan_spans(text, STUDENT_ID_BARE) do |m|
            claim.call(m.begin(1), m.end(1), "STUDENT_ID") unless Structured.state_id?(text, m.begin(0), m[1])
          end
          scan_spans(text, UNLABELLED_ID) { |m| claim.call(m.begin(1), m.end(1), "STUDENT_ID") }
        end

        # ZIP and AGE come last: both are bare digits and would otherwise claim
        # characters belonging to a phone, SSN, card or street address.
        scan_spans(text, ZIP) { |m| claim.call(m.begin(0), m.end(0), "ZIP_CODE") }
        if text.match?(/[0-9]{5}/)
          [ZIP_AFTER_CUE, ZIP_BEFORE_CUE, ZIP_AFTER_PLACE].each do |cue|
            scan_spans(text, cue) { |m| claim.call(m.begin(1), m.end(1), "ZIP_CODE") }
          end
          spans.dup.each do |_, finish, kind|
            next unless kind == "ADDRESS"

            z = ZIP_IN_ADDRESS.match(text, finish) || ZIP_NEAR_ADDRESS.match(text, finish)
            claim.call(z.begin(1), z.end(1), "ZIP_CODE") if z
          end
        end

        # Only the digits are the age; "I am ... years old" is the student's prose.
        scan_spans(text, AGE) do |m|
          digits = /\d{1,2}/.match(m[0])
          claim.call(m.begin(0) + digits.begin(0), m.begin(0) + digits.end(0), "AGE") unless digits.nil?
        end

        # Minting in claim order (pass by pass, left to right within a pass)
        # keeps every index where it was.
        masked_spans = spans.reject { |_, _, kind| modes.fetch(kind, Categories::ON) == Categories::KEEP }
        rendered = masked_spans.to_h { |s, e, kind| [s, minter.mint(kind, text[s...e])] }
        pieces = []
        reading_pieces = []
        kept_tokens = []
        reading_at = 0
        shift = 0
        cursor = 0
        spans.sort.each do |s, e, kind|
          gap = text[cursor...s]
          reading_at += gap.length
          if rendered.key?(s)
            pieces << gap << rendered[s]
            reading_pieces << gap << rendered[s]
            reading_at += rendered[s].length
          else
            token = "{#{kind}}"
            pieces << gap << text[s...e]
            reading_pieces << gap << token
            shift += (e - s) - token.length
            kept_tokens << [reading_at, reading_at + token.length, shift]
            reading_at += token.length
          end
          cursor = e
        end
        pieces << text[cursor..].to_s
        reading_pieces << text[cursor..].to_s
        masked = pieces.join
        reading = kept_tokens.empty? ? masked : reading_pieces.join

        # A literary cue's distance is the writer's, not the placeholders'.
        literary_text = spans.empty? ? text : Candidates.literary_reading(text, spans)
        [masked, masked_spans.length, reading, kept_tokens, literary_text]
      end

      private

      # Yield each match of `pattern` over `text`, left to right.
      def scan_spans(text, pattern)
        pos = 0
        while (m = pattern.match(text, pos))
          yield m
          pos = m.end(0) > m.begin(0) ? m.end(0) : m.end(0) + 1
          break if pos > text.length
        end
      end

      def identity_field(identity, name)
        return "" unless identity.respond_to?(name)

        Whitespace.strip(identity.public_send(name).to_s)
      end

      def extra_names(identity)
        return [] unless identity.respond_to?(:extra_names)

        Array(identity.extra_names)
      end
    end
  end
end
