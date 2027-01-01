# frozen_string_literal: true

require "set"

module Vicary
  # Find the person-names a student wrote, so the notability filter can decide.
  #
  # The Ruby port of `python/src/vicary/name_candidates.py`.
  #
  # Why generation runs before the notability lookup, rather than instead of it
  # ---------------------------------------------------------------------------
  # Finding capitalised name-shaped spans in English student prose is close to
  # free. The hard half is deciding which ones to *keep*, and the two cases look
  # identical syntactically:
  #
  #     My cousin Terrence Okonkwo came over that summer     => redact
  #     My inspiration, Vincent van Gogh, painted for years  => keep
  #
  # Both are first-person possessive, so a relational-trigger rule gets van Gogh
  # wrong. The discriminator has to be **notability**, which is a lookup rather
  # than a model. So: generate broadly here, then `notable => keep, everything
  # else => redact`.
  #
  # Capitalisation is a clue, never the answer
  # ------------------------------------------
  # Every rule in this file weighs case rather than obeying it, because a writer
  # who capitalises most of their proper nouns still misses some and informal
  # writers shout in ALL CAPS. Each threshold below was measured on 27
  # un-scrubbed student documents rather than argued from the shape of English;
  # the numbers travel with the constants.
  #
  # ## Regex dialect
  #
  # Ported from Python `re`. Two differences run through this whole file:
  #
  # * `^` and `$` are start- and end-of-*line* in Ruby, where Python without
  #   `re.MULTILINE` means the whole string. Every one of them is written `\A` or
  #   `\z` here. This is not cosmetic, and **neither shared spec layer catches it
  #   if somebody writes it back**: with a bare `$`, {RELATION_ATTACHED_BEFORE}
  #   attaches "my cousin" on one line to a name on the next, and all 36
  #   conformance frames and all 2,526 primitive assertions stay green while it
  #   does. `test/dialect_test.rb` is what catches it.
  # * `\w` is ASCII-only in Ruby and Unicode-aware in Python, which is why
  #   {NOT_WORD_BEFORE} spells its character class out rather than using `\w`.
  #   `\d` and `\s` diverge the same way and are deliberately left as-is,
  #   matching the TypeScript port, which has the identical narrowing and
  #   reproduces every frame.
  #
  # `\b` is NOT one of the differences, which is worth stating because the
  # TypeScript port's identical-looking lookarounds exist for a reason that does
  # not apply here: *JavaScript's* `\b` is ASCII-only and finds a boundary inside
  # `naïve` that Python does not. Ruby's `\b` is Unicode-aware and already agrees
  # with Python.
  module Candidates
    # Python's `\b` before a letter, written out.
    #
    # Belt-and-braces rather than load-bearing in Ruby — see the dialect note
    # above — and kept because this is the form the shared spec pins, and
    # `[\p{L}\p{N}_]` is the same set the gazetteer folds on.
    NOT_WORD_BEFORE = '(?<![\p{L}\p{N}_])'

    # The same on the trailing side: `\b` *after* a letter.
    NOT_WORD_AFTER = '(?![\p{L}\p{N}_])'

    # Role titles and honorifics that introduce a name. Part of the span: masking
    # "Okonkwo" out of "Mrs. Okonkwo" leaves the relationship and the surname's
    # position, and students name teachers and coaches constantly.
    HONORIFICS = %w[
      Mr Mrs Ms Miss Mx Dr Prof Professor Coach
      Officer Principal Rev Reverend Sgt Sergeant Capt
      Captain Sir Madam Fr Sister Brother Nurse Chief
      Aunt Uncle Grandma Grandpa Grandmother Grandfather
      Cousin Auntie
    ].freeze

    # Lowercase particles that sit *inside* a name. Without these, "Vincent van
    # Gogh" generates two candidates and the gazetteer has to know both halves.
    PARTICLES = %w[
      van von de del della der den di da du la
      le los bin ibn al of the y
    ].freeze

    # Suffixes that make a capitalised span an organisation rather than a person.
    # Typed separately because the placeholder is what a student reads outbound.
    ORG_SUFFIXES = Set.new(%w[
      inc inc. llc ltd corp corp. corporation company
      co co. insurance bank hospital clinic university
      college school academy institute foundation church
      temple mosque synagogue association society union
      department agency bureau committee council league
      team club store market restaurant airlines motors
      industries systems technologies group partners holdings
    ]).freeze

    # Suffixes that make a capitalised span a public landmark — topical by
    # construction, so kept without consulting the gazetteer. "Lincoln Memorial"
    # is the essay's subject; "Akron" in the same sentence is the student's town.
    LANDMARK_SUFFIXES = Set.new(%w[
      memorial monument museum cathedral capitol bridge
      tower stadium arena park gardens canyon falls
      island mountain mountains river lake ocean sea
      desert valley peninsula statue palace castle temple
      pyramid wall trail highway zoo aquarium planetarium
      observatory library
    ]).freeze

    # Capitalised words that are not names, read from the vendored lexicon.
    #
    # Deliberately broad: this list is the only thing standing between candidate
    # generation and "mask every capitalised word", and a capitalised ordinary
    # word is overwhelmingly sentence-initial. Skewed toward over-inclusion on
    # purpose — a missed name is one span and shows up in the recall number,
    # while a wrongly-masked common word corrupts every essay that uses it and
    # shows up nowhere unless somebody reads the prose.
    #
    # It is *data*, not a literal, because all three front doors need the same
    # 421 words and a hand-transliterated stoplist diverges silently. Loaded at
    # first use rather than at require time — the difference from Python's
    # load-at-import is that a host may `require "vicary"` to read
    # {Vicary::VERSION} without a vendored asset, and raising there would fail a
    # program that never redacts anything.
    #
    # **The union of two files, and every veto must use the union.** The split is
    # not thematic: `stop_words_never_capitalised` holds the words a mid-sentence
    # capital is a *mistake* on, and `stop_words_sometimes_capitalised` the ones
    # correct English capitalises inside a proper name ("Lincoln School"), in a
    # date ("in July") or as a nationality. Only a document-level *signal* needs
    # that distinction; candidate generation needs all 794 and always did.
    def self.stop_words
      @stop_words ||= Lexicon.stop_words
    end

    # The half of the stoplist a mid-sentence capital is never orthographic on.
    # Its own list because reading the whole stoplist for that question counts
    # "in July" as evidence that the writer capitalises sloppily, which it is
    # not — see the file header in `asset/lexicon/`.
    def self.never_capitalised
      @never_capitalised ||= Lexicon.load(Lexicon::NEVER_CAPITALISED)
    end

    # The other half: stop words English does capitalise mid-sentence — months,
    # weekdays, honorifics, nationalities, and the nouns and adjectives that sit
    # inside proper names.
    def self.sometimes_capitalised
      @sometimes_capitalised ||= Lexicon.load(Lexicon::SOMETIMES_CAPITALISED)
    end

    # Words beside a name that are no half of it; {.inverted_name_halves} reads it.
    def self.words_beside_a_name
      @words_beside_a_name ||= Lexicon.load(Lexicon::WORDS_BESIDE_A_NAME)
    end

    # Words right before a landmark in US places ("Memorial Park"); {.landmark_shaped_person?} reads it.
    def self.words_before_a_landmark
      @words_before_a_landmark ||= Lexicon.load(Lexicon::WORDS_BEFORE_A_LANDMARK)
    end

    # Words whose capital at a sentence start is the sentence's, not a name's: the
    # measured lexicon {.subject_of_a_clause?} exempts ("Laughter played").
    def self.common_lower_case
      @common_lower_case ||= Lexicon.load(Lexicon::COMMON_LOWER_CASE)
    end

    # Whether English writes `word` lower case far more often than capitalised mid-sentence.
    def self.a_common_lower_case_word?(word)
      Sources.without_possessive(word).downcase.then { |w| common_lower_case.include?(w) }
    end

    # Name words the corpora mostly write lower case: never a lone lower-case name.
    def self.name_words_lower_case
      @name_words_lower_case ||= Lexicon.load(Lexicon::NAME_WORDS_LOWER_CASE)
    end

    # Every word of a country or first-level division ("jersey" of new_jersey,
    # "america"): never a lone lower-case name.
    def self.place_lexicon_words
      @place_lexicon_words ||= Set.new(
        [Lexicon::PLACE_COUNTRIES, Lexicon::PLACE_FIRST_LEVEL].flat_map do |name|
          Lexicon.load(name).flat_map { |entry| entry.split("_", -1) }
        end,
      ).freeze
    end

    # What may follow a lone lower-case name: a space, the end, or clause punctuation.
    # "don\x92t" and "don`t" split at a stray apostrophe, and "don" is a given name.
    # Python's `str.isspace()` on one character: White_Space plus U+001C-001F.
    PYTHON_SPACE = /\A[\p{White_Space}\u001C-\u001F]\z/
    LONE_NAME_FOLLOWERS = Set.new(['.', ',', ';', ':', '!', '?', ')', '"', "\u201D"]).freeze

    # Verbs whose subject is almost always a person: reporting verbs and the
    # common things people do, in the past and third-person present forms a
    # sentence-initial subject takes. Closed on purpose: an open class ("any word
    # ending -s") would read "Technology changes" as a person, and a present form
    # that is also a plural noun ("laughs", "screams", "studies") is left out
    # because "Boisterous laughs rang" reads as a subject and verb. Pinned in
    # `conformance/primitives.json`.
    CLAUSE_VERBS = Set.new(%w[
      said says asked asks told tells replied answered
      explained explains shouted yelled whispered wrote
      writes added laughed smiled cried nodded agreed
      agrees argued argues insisted insists admitted admits
      warned warns promised mentioned exclaimed muttered
      screamed sighed thinks believes knew wants wanted
      wondered wonders finishes finished walked ran went
      came played lived sat stood ate slept studied
      learned met visited loves loved liked hates hated
      decided decides tried texted drove called
    ]).freeze

    # Adverbs that may stand between the subject and the verb ("X always
    # finishes"), beside any lower-case word ending in -ly.
    CLAUSE_ADVERBS = Set.new(%w[
      always never often also just then still even
      sometimes once soon already again almost seldom
    ]).freeze

    # Contraction and possessive tails. `[A-Z][A-Za-z'’]*` matches "I'm" as one
    # token, so without stripping these the stoplist never sees the word — "I'm"
    # and "As" were the two most common over-fires on real prose. The
    # *un*-apostrophized spellings students actually type ("im", "dont",
    # "thats") cannot be stripped this way because there is no clitic boundary to
    # find, so they are listed in the stoplist directly. "im" is a given name in
    # Wikidata, which is how "im faithfull" and "im going" became name
    # candidates.
    CLITICS = ["n't", "n’t", "'s", "’s", "'m", "’m", "'re", "’re", "'ve", "’ve",
               "'ll", "’ll", "'d", "’d", "'t", "’t"].freeze

    # An all-caps run this long or longer means capitalisation is not a signal,
    # so the stoplist carries the whole decision and a capital neither helps nor
    # hurts. A run *shorter* than this in an otherwise mixed-case document is the
    # opposite case: informal writers put one or two words in caps to shout, and
    # "SLAM", "WHACK" and "Nooooooo" are not names. Measured on 27 un-scrubbed
    # student documents, short all-caps runs were emphasis in every instance.
    ALLCAPS_RUN = 3

    # Any word token, used to find all-caps runs and mid-sentence capitals.
    # The letters a word is made of, pinned as explicit ranges so all three ports
    # agree byte for byte: ASCII plus the Latin-1 letters (U+00C0-U+00FF less the
    # multiplication and division signs). With `[A-Za-z]` alone, "María José
    # Dueñas" was cut at each accent and "ía", "é" and "ñas" survived masking.
    UPPER = "A-Z\u00C0-\u00D6\u00D8-\u00DE"
    LOWER = "a-z\u00DF-\u00F6\u00F8-\u00FF"
    LETTER = UPPER + LOWER
    UPPER_CHAR = /[#{UPPER}]/
    LOWER_CHAR = /\A[#{LOWER}]/
    WORD_TOKEN = /[#{LETTER}][#{LETTER}'’-]*/

    # Word-initial particles that legitimately carry an interior capital, so an
    # interior capital on one of them is a name shape rather than orthographic
    # noise. Closed and small, which is the whole of this signal's safety
    # argument: `McDonald`, `MacArthur`, `DeShawn`, `DiCaprio`, `LaGrange`,
    # `VanHalen`.
    #
    # The exemption is paid for in misses and the price is named here rather
    # than discovered later — `LaTer` and `DeCide` are indistinguishable from
    # `LaGrange` and `DeShawn` by orthography alone. It allows the particle
    # exactly ONE capital, at the position right after it, so a second interior
    # capital still fires; `dePenDs` is caught that way.
    INTERIOR_CAPITAL_PREFIXES = %w[mc mac de di la le van von du da del san st].freeze

    # Splits a word into the pieces an apostrophe or hyphen makes. `O'Brien` and
    # `Jean-Luc` are two initial capitals rather than one interior capital, and
    # without this split both read as orthographic noise — which would veto two
    # of the commonest surname shapes there are.
    PIECE = /[^'’\-‐-―]+/

    # The only shape a word with an interior capital can carry: a capital with a
    # word character in front of it. Every capital {Candidates.interior_capital?}
    # is allowed to fire on sits at word-index 1 or later, so it is preceded
    # either by the word's own first character or by one of `[A-Za-z'’-]`, and
    # both are inside this class. A document that fails this has no interior
    # capital and needs no word scan at all; a document that passes has told the
    # scan exactly where to look. That makes this a filter and never a second
    # opinion — the answer stays that method's.
    #
    # Two characters, and it cannot backtrack. It replaced a precise word
    # pattern (`[A-Za-z][a-z'’-]*[A-Z][A-Za-z'’-]*`) that did: `[a-z'’-]*[A-Z]`
    # is retried at every letter of every word that has no capital after it,
    # which is most words in most documents, and running it over the whole text
    # cost threefold what running this one and walking out from its hits costs —
    # 57 µs per document against 17.5 on the twenty-essay gate corpus. The walk
    # is in {Candidates.capitalises_inside_a_word?}; the word it reaches is the
    # same substring {WORD_TOKEN} would have produced, because the walk uses
    # that token's own continuation class.
    INTERIOR_CAP_HINT = /[#{LETTER}'’-][#{UPPER}]/

    # The complement of {WORD_TOKEN}'s continuation class, and its first-character
    # class. The interior-capital walk reads outwards from a hint rather than
    # forwards from a word, so it needs the boundary rather than the token.
    NOT_WORD_CHARACTER = /[^#{LETTER}'’-]/
    WORD_FIRST_CHARACTER = /[#{LETTER}]/

    # Where a sentence begins: start of text, after terminal punctuation and any
    # closing quote, after a line break, or immediately inside an *opening*
    # quote. A capital in one of these positions is required by orthography, so
    # it is evidence of nothing — which is the whole of the objection to treating
    # a capital as proof that a word is a name.
    #
    # The opening-quote arm was missing, and quoted material is how feedback
    # refers to a student's own words: "vivid words like 'Giggles filled the
    # school'" put a capital on `Giggles` for the same orthographic reason a full
    # stop does, and it masked as a name in text a student reads. Only the
    # *capital* is discounted — a real name inside quotes still carries the
    # given-name tier.
    #
    # An apostrophe inside a word cannot match: the quote must not be preceded by
    # a letter, so "don't" and "Narciso's" are untouched.
    #
    # `\A` rather than `^`, so it is start-of-text and not start-of-line — the
    # two differ here and the difference is every hard-wrapped line in the
    # corpus.
    SENTENCE_BREAK = /(?:\A|[.!?]["'’”)]*\p{White_Space}+|\n+|(?:(?<=\p{White_Space})|\A)["'‘“](?=[#{LETTER}]))\p{White_Space}*/

    # Words whose trailing period abbreviates rather than ends a sentence, and
    # which are followed by a name more often than not.
    #
    # Load-bearing for {.sentence_starts}, and the reason is a leak. The break
    # pattern reads `[.!?]\s+` as a sentence boundary, so "Mrs. Okonkwo" put
    # "Okonkwo" in sentence-initial position — where a capital is orthographically
    # required and therefore proves nothing — and the document's one piece of
    # testimony about that surname was discarded. In a persuade-20 carrier essay
    # that withdrew the corroboration the lowercase route needed and leaked
    # "terrence okonkwo". An honorific is the exact case where the capital that
    # follows is *most* likely to be a name, so reading it as a sentence start
    # inverts the signal.
    #
    # Deliberately only titles, not every abbreviation. "etc." or "vs." are also
    # not sentence ends, but nothing follows them that this set exists to protect,
    # and a wider list costs precision everywhere for no recall.
    TITLE_ABBREVIATIONS = Set.new(%w[
      mr mrs ms mx dr prof rev fr sr jr st
      sgt capt lt col gen gov sen rep hon
    ]).freeze

    WHITESPACE_CHAR = /\A\p{White_Space}\z/
    LETTER_CHAR = /\A[#{LETTER}]\z/

    # The abbreviation a break candidate sits directly behind: the letters before a
    # final "." that only whitespace follows, as /([LETTER]+)\.\p{White_Space}*\z/
    # would match on text[0...finish]. Scanned backward from finish so each break
    # costs the length of that word, not of the whole prefix.
    def self.trailing_word(text, finish)
      dot = finish
      dot -= 1 while dot.positive? && WHITESPACE_CHAR.match?(text[dot - 1])
      return nil if dot.zero? || text[dot - 1] != "."

      start = dot - 1
      start -= 1 while start.positive? && LETTER_CHAR.match?(text[start - 1])
      start == dot - 1 ? nil : text[start...(dot - 1)]
    end

    # Words that name the letter after them as a letter: "a capital C", "a big M".
    # Feedback on spelling and capitals says this all the time, and the letter
    # then stood alone mid-sentence with nothing to tell it from an initial.
    # Measured on 696 generated replies: 4 of the 39 placeholders a host's guard
    # had to remove.
    LETTER_NAMING_WORDS = Set.new(%w[capital big small lowercase uppercase letter]).freeze

    # The word directly before a span, read back over whitespace and an opening quote.
    PRECEDING_WORD = /([#{LETTER}]+)[\p{White_Space}'"‘“]*\z/
    SPACE_OR_QUOTE_CHAR = /\A[\p{White_Space}'"‘“]\z/
    LETTER_ONE_CHAR = /\A[#{LETTER}]\z/

    # {SENTENCE_BREAK} with the `\A` arm removed, so it cannot match empty.
    #
    # A dialect difference, and it moved a number. `SENTENCE_BREAK` matches the
    # empty string at offset 0 via its `\A` arm. Python's `re` then retries a
    # **non-empty** match at that same offset before advancing; {.each_match}
    # advances past a zero-width match instead and never looks again. On an essay
    # that opens with a quotation — `"Pedestrian, bicycle, private cars…` —
    # Python records sentence starts at both 0 and 1, this port recorded only 0,
    # and `Pedestrian` lost the sentence-initial discount its capital is owed. It
    # was then read as a name and masked: one over-fire span on `persuade-20`
    # that Python does not produce.
    #
    # Every arm here consumes at least one character, which is what makes the
    # retry terminate.
    SENTENCE_BREAK_NONEMPTY =
      /(?:[.!?]["'’”)]*\p{White_Space}+|\n+|(?:(?<=\p{White_Space})|\A)["'‘“](?=[#{LETTER}]))\p{White_Space}*/

    # One entirely-lowercase word. The leading boundary is what keeps this from
    # matching the tail of a capitalised word — there is no word boundary between
    # the "T" and the "errence" of "Terrence", so the capitalised route keeps
    # exclusive claim on anything it can see.
    LOWER_TOKEN = Regexp.new("#{NOT_WORD_BEFORE}[#{LOWER}][#{LOWER}'’-]*")
    # The one or two lower-case words after a span, anchored at the span's end
    # (`\G`): {.leads_a_clause?} reads them for a person verb.
    FOLLOWING_WORDS = Regexp.new("\\G[ \t]+([#{LOWER}]+)(?:[ \t]+([#{LOWER}]+))?(?![#{LETTER}'’-])")

    # Tokens a lowercase span must reach before it is emitted at all. Set to 2
    # deliberately, and it is the single decision that makes the lowercase route
    # affordable.
    LOWERCASE_MIN_TOKENS = 2

    # Determiners that make the word after them a common noun rather than a name.
    # "a little bit", "the guy thats", "our joy" — English does not put a bare
    # determiner in front of a person's given name, so this is a clean structural
    # signal rather than a word blacklist, and it does not grow with the corpus.
    # Measured on 25 ASAP essays it accounted for 22 of ~34 lowercase over-fire
    # seeds, `a` alone for 12. Possessives are included: a student writes "my
    # cousin terrence", never "my terrence".
    # Subject pronouns: the lowercase word after one is a verb, never a name seed.
    SUBJECT_PRONOUNS = Set.new(%w[i we you they he she]).freeze

    DETERMINERS = Set.new(%w[
      a an the this that these those
      my your his her its our their
      some any no every each either neither both all
      another other such one two three
      most much many few several enough
    ]).freeze

    # Phonetic spellings of English stop words, each with the stop word it
    # spells. Young writers, and young Spanish-L1 writers most of all,
    # spell the closed-class words by ear — "dey sai ai smel", "so ai dont get
    # mai clos dirtier" — and several of those spellings are given names the
    # tier knows, so the lowercase route masked "sai ai" and "mai clos" and the
    # sentence-initial rule let the tier vouch for "Ai", "Mi" and "De". A
    # spelling of a stop word is the same word, so in a document that writes
    # this way it is a stop word too. Only the spellings are read; the pairing
    # is documentation. See `phonetic_function_words` for when a document
    # qualifies.
    PHONETIC_FUNCTION_WORDS = {
      "ai" => "i", "becuz" => "because", "bicuz" => "because", "bot" => "but",
      "cud" => "could", "da" => "the", "dan" => "than", "dat" => "that",
      "de" => "the", "deir" => "their", "dem" => "them", "den" => "then",
      "dere" => "there", "dese" => "these", "dey" => "they", "dis" => "this",
      "dose" => "those", "frum" => "from", "hiz" => "his", "iz" => "is",
      "mai" => "my", "mi" => "me", "sai" => "say", "sed" => "said",
      "shud" => "should", "sum" => "some", "tu" => "to", "wat" => "what",
      "wen" => "when", "wud" => "would", "wuz" => "was", "yu" => "you",
      "yur" => "your",
    }.freeze

    # Distinct phonetic spellings a document must write in lower case before
    # any of them is read as a word rather than a name. One is a coincidence —
    # a friend called Mai — two different ones is a writer spelling by ear.
    PHONETIC_REGISTER_MIN = 2

    PHONETIC_TOKEN = Regexp.new(
      "(?<![#{LETTER}'’-])(?:" +
        PHONETIC_FUNCTION_WORDS.keys.sort_by { |w| [-w.length, w] }.join("|") +
        ")(?![#{LETTER}'’-])"
    )

    HONORIFIC_SET = Set.new(HONORIFICS.map(&:downcase)).freeze

    # One capitalised word, hyphens and apostrophes included so
    # "Raghunathan-Bell" and "O'Brien" stay whole, and the possessive comes with
    # the name rather than being left behind as a fragment.
    WORD = "[#{UPPER}][#{LETTER}'’]*(?:-[#{UPPER}][#{LETTER}'’]*)*"

    # A capitalised, name-shaped span: an optional honorific, optional initials,
    # then one or more capitalised words joined by optional lowercase particles.
    #
    # The honorific alternation is leftmost-first in all three languages, which
    # is what makes "Mrs." work: `Mr` matches first, its trailing `\s+` fails
    # against the "s", and the engine backtracks into `Mrs`.
    #
    # Built per honorific list so a swapped list ({Vicary::Lists}) compiles its own; an empty
    # list drops the honorific group.
    def self.compile_candidate_re(honorifics)
      lead = honorifics.empty? ? "" : "(?:(?:#{honorifics.map { |h| Regexp.escape(h) }.join('|')})\\.?\\p{White_Space}+)?"
      Regexp.new(
        "#{NOT_WORD_BEFORE}" \
        "#{lead}" \
        "(?:[#{UPPER}]\\.\\p{White_Space}*)*" \
        "#{WORD}" \
        "(?:\\p{White_Space}+(?:(?:#{PARTICLES.join('|')})\\p{White_Space}+)?#{WORD})*",
      )
    end

    CANDIDATE_RE = compile_candidate_re(HONORIFICS)

    # Spans that are already redacted and must be left strictly alone. Two kinds,
    # and both were live defects rather than hypotheticals:
    #
    # * `{NAME}` — our own placeholders. The bare word inside the braces is
    #   capitalised, so without this a second pass generates "NAME" as a
    #   candidate and masking stops being idempotent. Both directions run this
    #   classifier and the outbound pass sees text the inbound pass already
    #   masked.
    # * `@PERSON1` — an upstream anonymization marker. The `@` is not part of a
    #   capitalised-word match, so `PERSON` matched on its own and every ASAP
    #   marker's kind-word became a candidate: 23.24 spans/essay of "over-firing"
    #   that was really this.
    PROTECTED = /\{[A-Za-z_0-9]*\}|@[A-Za-z]+\d*/

    # Any word token, either case. Used only by the title scan, which cannot key
    # on capitalisation because a student may write a title however they like.
    ANY_TOKEN = /[#{LETTER}][#{LETTER}'’-]*/

    # The one fold the title scan applies before consulting the prefix index. A
    # word processor turns every apostrophe curly, so "Charlotte’s Web" tokenises
    # with a character the gazetteer's keys never contain and the walk would stop
    # on its first token. Deliberately not the gazetteer's full `normalize`: that
    # does an NFKD decomposition and a per-character rebuild, and this runs once
    # per word of every essay. An accented title head still fails the walk, which
    # loses a keep and never a redaction.
    CURLY_APOSTROPHE = /[’‘ʼ′]/

    # How many tokens a title match may span. See {.find_title_spans}.
    TITLE_MAX_TOKENS = 8

    # Longest line still readable as a heading. Body prose in these documents is
    # hard-wrapped at ~60–590 chars per line, so length alone does not separate a
    # heading from a wrapped line — the blank line above it is what does.
    HEADING_MAX_CHARS = 60

    # A name-shaped span, with the placeholder it would be masked as.
    #
    # `LOCATION` was absent until 2026-08-07 on the argument that telling a place
    # from a person needs NER and the inbound path does not need the distinction
    # — both are placeholders in the training distribution. The first half of
    # that is what changed: a settlement gazetteer tier is not NER, and it types
    # the case that actually occurs. The second half was always the weaker claim,
    # because the inbound path is not the only reader — a host that echoes the
    # placeholder back writes "your trip to {NAME}".
    #
    # Still no `LOCATION` for a place that is *kept* (a landmark, a country): a
    # kept span is never masked, so it has no placeholder to type.
    Candidate = Struct.new(:text, :start, :end, :kind)

    # One row of the precedence table: a tag, and what it decides.
    PrecedenceRow = Struct.new(:tag, :mask, :kind)

    # What one pass over a document's words says about how the writer cases
    # them. See {Candidates.document_casing}; either half is empty when the
    # caller did not ask for it.
    DocumentCasing = Struct.new(:written_as_a_capital, :written_in_lower_case)

    # The precedence table. The first row whose tag the span carries decides both
    # the mask/keep verdict and the placeholder, and that is the whole
    # classification policy.
    #
    # Pinned against `precedence` in `conformance/primitives.json`, because this
    # is the one part of the detector a port can get wrong while passing every
    # frame: reordering two rows changes which spans survive, and only a
    # colliding span can tell. The reference's frame set had no colliding span
    # for the detector's whole life, which is how 383 real settlements came to be
    # kept.
    #
    # **One principle orders the whole table: a lookup beats a guess, and a guess
    # that masks beats a guess that keeps.** Tier membership is a lookup — the
    # gazetteer positively asserts this exact string is a town. A suffix match is
    # a guess from a word ending.
    #
    # 1. `LOCATION` first, the only row backed by a lookup. `settlement?` is an
    #    **exact** match on a normalised key, not a prefix reading, so a span
    #    reaches this row only where the tier vouches for the whole string. Of
    #    the 16 real tier entries that also carry an org suffix, 12 are ordinary
    #    towns (Falls Church, Cut Bank, Union, Agency, College, Council, ...) and
    #    4 are tier noise (Byumba Hospital, Zeyrek Mosque, ...), so this is the
    #    better label 12 times in 16 — and a place is the more identifying
    #    reading.
    # 2. `ORGANIZATION` second. The suffix is still direct evidence about *this*
    #    string, and it types the case that actually occurs: "Progressive
    #    Insurance" is in nobody's settlement tier, so the order above costs it
    #    nothing.
    # 3. `LANDMARK` third — a guess like an org suffix, but one that *keeps*
    #    rather than masks, so it ranks below both. Ranking it above `LOCATION`
    #    is what kept 383 real hometowns whose names end in park, lake, valley or
    #    falls.
    # 4. `PERSON` last, and always matching, so the table is total. Below
    #    `LANDMARK` is not a redact-wins violation: `PERSON` is the absence of
    #    evidence, and keeping "Lincoln Memorial" is the landmark row's whole
    #    purpose.
    #
    # Nothing outside this table branches on the kind — it selects the
    # placeholder string and the minter's numbering namespace, while `mask` alone
    # carries the verdict. So rows 1 and 2 trade label accuracy only, with no
    # recall or privacy risk either way.
    PRECEDENCE = [
      PrecedenceRow.new("LOCATION", true, "LOCATION"),
      PrecedenceRow.new("ORGANIZATION", true, "ORGANIZATION"),
      PrecedenceRow.new("LANDMARK", false, nil),
      PrecedenceRow.new("PERSON", true, "NAME"),
    ].freeze

    # Mid-sentence capital. "I" is excluded because every writer capitalises it
    # whether or not they capitalise names, so it is the one capital that says
    # nothing about their habits.
    MID_SENTENCE_CAP = /(?<=[#{LOWER},;:]\p{White_Space})([#{UPPER}][#{LOWER}]{2,})/

    # Mid-sentence capitals above which a document is taken to mark its proper
    # nouns with capitals — at which point a *lowercase* token is evidence
    # against a name.
    #
    # Measured on 36 un-scrubbed essay documents (~3,300 chars each, Project
    # Gutenberg) against a lower-cased copy of the same text: as written the
    # median is 10.5 and 35/36 documents are non-zero; lower-cased every document
    # is 0. Clean separation, so the threshold is not delicate — 2 rather than 1
    # only to tolerate a single stray capital.
    #
    # **A rate was measured against this floor and rejected.** A count is
    # length-blind, so the obvious repair is marks per 1,000 characters — and on
    # the 27 un-scrubbed student documents that does not separate the deciding
    # band, it only re-orders it. Both documents sitting at exactly 2 marks with
    # the closest rates are decided *the wrong way round* by a rate: `141-693`
    # marks "Powerball" twice in 3,478 characters (0.58 per 1k, a genuine
    # capitaliser) and `141-433` marks "The" and "There" in 1,144 (1.75 per 1k,
    # both artefacts of a sentence break the detector missed). A rate threshold
    # demotes the real one and promotes the false one. What actually separates
    # them is the *content* of the mark, which is per-token evidence — so the
    # band falls through to {.mid_sentence_capitals} rather than being decided at
    # document level, and that is what `INCONSISTENT` is for.
    MARKS_PROPER_NOUNS_MIN = 2

    # How many ordinary words a document must capitalise mid-sentence before its
    # capitals stop counting as testimony. One is enough, and the reason it is
    # not a rate: a word on the never-capitalised half of the stoplist is not a
    # name AND is not a word English capitalises, so a capital on one is neither
    # orthographic nor ambiguous. A floor of one is only defensible while that
    # list stays that clean, which is what the sibling lexicon is for.
    STRAY_CAPITALS_MIN = 1

    # A sentence opening on a lower-case letter, which is the writer telling us
    # directly that they are not keeping standard capitalisation. Matched at the
    # start of the text as well as after a sentence break.
    LOWERCASE_SENTENCE_START = /(?:\A|(?<=[.!?]\p{White_Space}))\p{White_Space}*[#{LOWER}]/

    # A bare lower-case first-person "i" — the other unambiguous tell, and the
    # one that survives a writer who does capitalise sentence openings.
    BARE_LOWERCASE_I = Regexp.new("#{NOT_WORD_BEFORE}i#{NOT_WORD_AFTER}")

    # One terminal-punctuation unit. The denominator for the drop rate, and it
    # has to be this rather than {.sentence_starts}: that counts `\n` as a break
    # too, and these documents are hard-wrapped, so it would report a wrapped
    # line as a sentence and halve the rate. This is the population
    # {LOWERCASE_SENTENCE_START} actually draws from.
    SENTENCE_UNIT = /[^.!?]+[.!?]*/

    # Fraction of sentence openings that must be lower-case before a writer who
    # *does* mark proper nouns is read as also dropping capitals, rather than as
    # having made a typo. Read {.capitalisation_habit} for the reason this is
    # consulted on only one side of the floor — it is the load-bearing half.
    #
    # On the 27 un-scrubbed student documents the boolean "any lower-case
    # opening" fires on 8, and the openings split in two with a gap between 12.5%
    # and 7%:
    #
    # * habit — `my-fabit-book` 2 of 3 openings (67%), `141-433` 6 of 35 (17%),
    #   `121-816` 1 of 8 (12.5%);
    # * not — `my-first-tooth-gone` 1 of 14 (7%), `marching-to-his-own-beat` 3 of
    #   60 (5%), `141-140` 2 of 41 (5%), `121-502` 1 of 25 (4%).
    #
    # Every opening in the second group was read, and they are line wraps,
    # citations and one stylistic `Boy! did we cry`.
    # `marching-to-his-own-beat` is an NWP anchor paper that marks 26 proper
    # nouns correctly; the boolean called it a writer who does not keep standard
    # capitalisation, on three artefacts.
    DROPS_CAPITALS_MIN_RATE = 0.1

    # What a document has told us about how its writer uses capital letters.
    #
    # These replace two booleans — "does it capitalise its proper nouns" and
    # "does it drop standard capitals" — which were consulted separately and
    # *contradict each other on 7 of 27 un-scrubbed student documents*. `141-433`
    # has two mid-sentence capitals and six lower-case sentence openings, so it
    # was simultaneously a writer who capitalises and a writer who does not, and
    # whichever predicate a call site happened to read decided the treatment.
    #
    # Four states, because the two signals are independent and all four cells
    # occur:
    #
    # `consistent`
    #     Marks its proper nouns, and does not drop sentence capitals. A
    #     lower-case token here is evidence *against* a name. 15 of the 27.
    # `inconsistent`
    #     Does both. This is the writer the booleans had no cell for, and **both
    #     document-level treatments are wrong for them** — suppressing the
    #     lowercase route loses the names they wrote lower-case, and opening it
    #     wide fires on ordinary words. So there is no document-level answer here
    #     on purpose: the band falls through to per-token evidence
    #     ({.mid_sentence_capitals}), which is the right granularity and already
    #     existed. 4 of the 27.
    # `lowercase`
    #     Drops capitals and marks nothing. The given-name tier is the only
    #     handle left, and the lowercase route runs without corroboration. 1 of
    #     the 27.
    # `silent`
    #     Says nothing either way: no proper nouns to capitalise, and no dropped
    #     openings. **Silence is not consent.** Reading it as consent is what put
    #     "line circles" and "tone toward" in front of a student, because a
    #     108-290 character feedback field is ordinary prose with nothing in it
    #     to capitalise. Treated like `inconsistent`: per-token evidence, never
    #     the permissive path. 7 of the 27.
    #
    # Strings rather than symbols so they survive a JSON round trip into and out
    # of the conformance spec unchanged, and so the three languages can be diffed
    # on the wire without a mapping table in between.
    CONSISTENT = "consistent"
    INCONSISTENT = "inconsistent"
    LOWERCASE = "lowercase"
    SILENT = "silent"

    # The tiers whose keeps a first-person relation may override.
    #
    # Both are built from strings that are *also* ordinary people's names: 578
    # title keys and 33,682 full-name keys are a common given name beside an
    # ordinary US surname ("Alice Adams" is a 1921 novel; "Alan Ford" is a
    # footballer), and each keeps whichever private individual happens to carry
    # it.
    #
    # `iconic_short` joined on 2026-12-18: the tier holds bare given names too
    # ("Teresa", "Peter", "Calvin"), and "My cousin Teresa" or "Me and Peter"
    # kept the writer's own relative or classmate. Only the strict attached tie
    # of {.names_someone_the_writer_knows?} reaches it; a bare iconic surname
    # discussed impersonally still has its document-level rule
    # ({.names_someone_in_the_writers_life?}). `place` stays excluded: a place
    # is not a person.
    OVERRIDABLE_TIERS = Set.new(%w[title full_name demonym literary iconic_short]).freeze

    # Words that make a nearby bare surname somebody in the WRITER'S life rather
    # than the public figure the document established.
    #
    # Deliberately NOT "the appositive contains a first-person pronoun", which
    # was the first design and is wrong: literary prose writes "Wright, who
    # taught me to look away from nothing", and refusing corroboration there
    # re-destroys the author the essay is about. A first-person pronoun says the
    # sentence is personal; only these cues say the *person* is.
    #
    # Closed and hand-written on purpose rather than "any noun before the name":
    # *hero*, *muse*, *inspiration*, *role model* and *favourite* are admiration
    # invocations that pair with public figures as readily as with relatives,
    # which is exactly why they are not evidence.
    RELATION_CUES = Set.new(%w[
      neighbor neighbour neighbors neighbours
      cousin cousins brother brothers sister sisters
      uncle aunt grandma grandpa grandmother grandfather
      mom mother dad father stepdad stepmom
      coach teacher tutor principal babysitter
      friend friends bestfriend classmate classmates roommate
      teammate teammates boss coworker partner partners
    ]).freeze

    # Multi-word proximity phrases, matched on the folded context string.
    #
    # Needed because the shape that actually occurs is "lives two doors down from
    # us" — a relation expressed as distance, with no relation noun in it
    # anywhere.
    PROXIMITY_CUES = [
      "doors down", "door down", "down the street", "next door",
      "across the street", "up the block", "down the block",
      "in my class", "in my grade", "on my team", "at my school",
      "in my neighborhood", "in my neighbourhood",
    ].freeze

    # First-person tokens, for the proximity leg. A proximity phrase says
    # somebody lives nearby; only a first-person pronoun says nearby *to the
    # writer*.
    FIRST_PERSON = Set.new(%w[i me my we us our]).freeze

    # How far around a bare surname to look for the cues. One clause either side:
    # long enough for "Robinson, who lives two doors down from us," and short
    # enough that the next sentence's unrelated cousin does not reach back.
    RELATION_WINDOW = 90

    # The relation nouns as a regex alternation. Sorted so the pattern is stable
    # across runs and diffs — and so it is the *same* pattern the reference
    # builds, since `sorted()` over the Python frozenset and a sort here must
    # agree.
    RELATION_ALTERNATION = RELATION_CUES.to_a.sort.join("|")

    # The frame's own nouns, never the name it points at: "my aunt, uncle and cousin".
    FRAME_WORDS = (RELATION_CUES + Set.new(%w[
      grandma grandpa granny nana abuela abuelo auntie aunt
      girls boy guy lady doctor name girlfriend wife baby author
    ])).freeze

    # A kin word used as a title right before a lowercase name: "grandma yochana
    # kalita", "uncle ravi". Read by the framed lowercase route only.
    KIN_TITLE_BEFORE = Regexp.new(
      "(?<![a-z'’])(?:grandma|grandpa|granny|nana|abuela|abuelo|aunt|auntie|uncle|cousin" \
      "|t[ií]o|t[ií]a|primo|prima)\\p{White_Space}+\\z",
    )

    # Words that follow a verb, not a name: "my cousin goes to", "my dad complains
    # about". A span the relation or kin frame points at and one of these follows is
    # the frame's verb.
    AFTER_A_VERB = Set.new(%w[
      to the a an my his her their our your with
      on in at about it me him them us up out
      home that this for from into so too back over
    ]).freeze

    # Games, apps and devices a contact frame points at as if they were friends ("me
    # and fortnite"). Authored, read by the framed lowercase route only.
    NOT_A_PERSON = Set.new(%w[
      fortnite minecraft roblox youtube tiktok instagram snapchat
      facebook netflix xbox playstation nintendo google iphone
      ipad discord twitter spotify
    ]).freeze

    # Endings that make a second word a verb or an adverb ("me and libni skedaddled").
    VERB_SHAPED = %w[ed ing ly].freeze

    # Up to two words may sit between the possessive and the relation noun — "my
    # next-door neighbor", "my best friend", "my old soccer coach".
    #
    # The reference comments this class as "lower-case only, so a capitalised
    # name cannot be swallowed as a modifier". That is **not** what it does:
    # every caller folds its window with `.lower()` before matching, so no
    # capital ever reaches `[a-z]` and the restriction cannot fire. "My Old
    # soccer coach Deshawn" is accepted exactly as "my old soccer coach Deshawn"
    # is. Kept as-is because the behaviour is identical in all three languages
    # and a port is the wrong place to change a rule.
    MODIFIERS = "(?:[#{LOWER}][#{LOWER}'’-]*\\p{White_Space}+){0,2}"

    # "my cousin " immediately before the span. Anchored at the end: the relation
    # phrase has to run right up to the name, which is what makes it name *that*
    # person rather than merely appear in the same sentence. One comma may close
    # the relation noun, because the appositive "My dad, Kevin Hill, is a nurse"
    # is the commonest way a student introduces a relative, and without it every
    # relative who shares a notable person's name shipped unmasked.
    RELATION_ATTACHED_BEFORE = Regexp.new(
      "#{NOT_WORD_BEFORE}(?:my|our)\\p{White_Space}+#{MODIFIERS}(?:#{RELATION_ALTERNATION}),?\\p{White_Space}+\\z",
    )

    # The writer coordinated with the name: "me and Jennifer Brady", "Jennifer
    # Brady and I". The writer is in the clause with this person, which is the
    # first-person tie itself rather than a clue about it. Same shape as the
    # sources module's with-writer patterns.
    COORDINATED_BEFORE = /(?<![a-z])(?:me|i) and \z/
    COORDINATED_AFTER = /\A and (?:i|me)(?![a-z])/

    # The writer did something to the person, right before the name ("I asked
    # Oviya"). Contact verbs only, so "I read Lincoln" stays kept.
    CONTACT_VERBS = "asked|texted|told|called|messaged|emailed|hugged|invited|thanked" \
                    "|sat with|talked to|talked with|walked with|hung out with"
    WS = "\\p{White_Space}"
    WRITER_CONTACTS_BEFORE = /\b(?:i|we)#{WS}+(?:#{CONTACT_VERBS})#{WS}+\z/
    # The person did something to the writer, right after the name ("Cathy texted
    # me"). Physical or messaging contact only: a book "taught" a student things too.
    CONTACT_TO_WRITER = "texted|called|messaged|emailed|hugged|pushed|invited|tagged|dared"
    PERSON_CONTACTS_WRITER_AFTER = /\A#{WS}+(?:[a-z]+#{WS}+){0,1}(?:(?:#{CONTACT_TO_WRITER})#{WS}+(?:me|us)\b|sat#{WS}+(?:next#{WS}+to|beside|by|with)#{WS}+(?:me|us)\b)/
    # A peer the writer knows, introduced by role: "a kid in my class named Thomas
    # Hill", "The new kid, James Henry,". "a girl named Katniss Everdeen" retells a book.
    PEER = "kid|student|boy|girl|guy|classmate"
    # The sentence names the person outright: "(his name is Trotsky)". Needs the
    # writer's life in the sentence too; "the boy's father, his name is Atticus" retells a book.
    NAMED_AS_BEFORE = /(?<![a-z])(?:his|her|their|my|our)#{WS}+(?:first#{WS}+|full#{WS}+|real#{WS}+)?name#{WS}+(?:is|was)#{WS}*[:,-]?#{WS}*\(?#{WS}*\z/
    # A form field that only ever holds a private person: "Emergency contact:", "mother's name at birth:".
    PERSON_FIELD_BEFORE = /(?<![a-z])(?:emergency#{WS}+contact|name#{WS}+at#{WS}+birth|maiden#{WS}+name)#{WS}*\??#{WS}*:#{WS}*\z/
    # The same field with the value's first words already read: lowercase splits
    # "emergency contact: julio césar castellanos" into two candidates.
    PERSON_FIELD_VALUE_BEFORE = /(?<![a-z])(?:emergency#{WS}+contact|name#{WS}+at#{WS}+birth|maiden#{WS}+name)#{WS}*\??#{WS}*:#{WS}*(?:\p{L}[\p{L}'’-]*#{WS}+){1,3}\z/
    PEER_INTRODUCED_BEFORE = /\b(?:the|a|an|this|that|one)#{WS}+(?:new#{WS}+(?:#{PEER})|#{MODIFIERS}(?:#{PEER})#{WS}+(?:in|from|at|on)#{WS}+(?:my|our)#{WS}+[a-z]+)(?:#{WS}+(?:named|called)#{WS}+|#{WS}*,#{WS}+|#{WS}*\(#{WS}*)\z/

    # Lowercase-only frames around a peer's name, which a capital makes unnecessary on
    # cased text: the speaker of a line of dialogue before it; the writer coordinated
    # with or told by the name after it.
    LOWERCASE_PEER_BEFORE = /["”]#{WS}*(?:yelled|said|asked|shouted|screamed|whispered|replied|called)#{WS}+\z/
    LOWERCASE_PEER_AFTER = /\A +(?:and +(?:i|me)|(?:told|tells|texted|showed) +(?:me|us))(?![a-z])/
    # Those hold only where a clause's subject (or "with"'s object) goes: after "i
    # love", "summer and i" is a season, and "my cusin told me" is the cousin.
    SUBJECT_OR_COMPANION_SLOT = Regexp.new(
      "(?:\\A|[.!?\\n]#{WS}*|,#{WS}+|(?<![a-z])with#{WS}+" \
      "|(?<![a-z])(?:yesterday|today|tonight|then|last +(?:week|night|year|summer)|one +day" \
      "|after +school)#{WS}+)\\z",
    )
    # "do you know x?": asked about by name, so a person.
    ASKED_ABOUT_BEFORE = /(?<![a-z])(?:do|did) +you +(?:know|remember|like) +\z/

    # A letter or note's salutation: "dear luis,", "hi charan!". The word after is who it is to.
    VOCATIVE_BEFORE = Regexp.new("(?:\\A|[\\n.!?:]#{WS}*)(?:dear|hi|hey|hello)#{WS}+\\z")
    NOT_ADDRESSED = Set.new(%w[
      sir madam diary reader readers everyone everybody all guys friend friends mom dad teacher
      principal team class world there future self parents editor editors journalist company
      legislator senator governor mayor superintendent board council committee community citizens
      people residents students staff family librarian librarians officials state local mr mrs ms
    ]).freeze
    # A letter's addressee that is a publication, not a person: "dear newspaper,", "dear newstimes,".
    PUBLICATION = /news|papers?\z|times\z|journal/
    # A kin noun of the writer's right before a name, no comma: "my sister zheng is",
    # "my mom (aachal) works". Read with what follows (AFTER_A_NAME).
    KIN_BEFORE_LC = Regexp.new(
      "(?<![a-z])(?:my|our)#{WS}+(?:(?:little|big|older|younger|baby|twin|step|half|best)#{WS}+)?" \
      "(?:sister|brother|sis|bro|mom|mother|mum|mama|dad|father|papa|cousin|aunt|auntie|uncle" \
      "|grandma|grandpa|granny|stepmom|stepdad|stepsister|stepbrother|son|daughter|niece|nephew" \
      "|friend|bff|neighbor|neighbour)#{WS}+(\\(#{WS}*)?\\z",
    )
    # What a kin's missing 's leaves before a verb: "my mom face could", "my dad car was".
    POSSESSED_NOUN = Set.new(%w[
      face car truck house home room phone job work birthday hair voice eyes hand hands dog cat
      friend friends boss boyfriend girlfriend wife husband side family name cooking food office
      computer laptop garden yard bike favorite idea rule rules
    ]).freeze
    # What a name's own clause goes on with: an auxiliary or a past tense, never an object.
    AFTER_A_NAME = Set.new(%w[
      is was has had will would can could does did isn't wasn't doesn't didn't can't won't always
      never just also still ate went came made took got gave saw ran said told left fell broke
      drove rode won lost sang threw wrote bought brought caught taught found kept slept sat stood
      built felt heard held knew met paid sent thought wore hid fought flew grew drew became began
      forgot works lives likes loves says wants gets goes
    ]).freeze
    # A relation or a peer's role, then the verb that names them: "my partner for the
    # science fair was x", "the smartest person in our class is probably x".
    PREDICATE_NAMES_BEFORE = Regexp.new(
      "(?:(?<![a-z])(?:my|our)#{WS}+(?:[a-z'’-]+#{WS}+){0,2}" \
      "(?:partner|friend|bff|buddy|teammate|classmate|neighbor|neighbour|crush|cousin|tutor|coach" \
      "|lab#{WS}+partner|seat#{WS}+partner|best#{WS}+friend)" \
      "(?:#{WS}+(?:for|in|on|at|from)#{WS}+(?:[a-z'’-]+#{WS}+){0,3}?[a-z'’-]+)?" \
      "|(?:person|kid|student|one|girl|boy|guy|player)#{WS}+(?:in|on|at)#{WS}+(?:my|our)#{WS}+" \
      "(?:class|grade|school|team|bus|street))" \
      "#{WS}+(?:is|was|will#{WS}+be)#{WS}+(?:probably#{WS}+|definitely#{WS}+|still#{WS}+|now#{WS}+)?\\z",
    )
    AUXILIARIES = Set.new(%w[is was has had will would can could does did]).freeze
    # Who the writer or a peer plays against: "nobody can beat nelson at four square".
    OPPONENT_BEFORE = Regexp.new(
      "(?<![a-z])(?:beat|beats|versus|vs\\.?" \
      "|(?:play|plays|played|playing|race|raced|racing|wrestled|competed|went#{WS}+up)#{WS}+against)#{WS}+\\z",
    )
    NOT_A_PREDICATE_NAME = Set.new(%w[hilarious bossy rich absent gone home]).freeze
    # Two people who are the same kind of thing: "team captains were x and jaylen".
    ROLE_PAIR_BEFORE = Regexp.new(
      "(?<![a-z])(?:captains|partners|winners|leaders|teammates|twins|finalists)" \
      "#{WS}+(?:were|are)#{WS}+\\z",
    )
    # A form's or list's label right before a name, or an earlier entry of its list: "parent/guardian:
    # irena netto", "group members: rosa; dana; me".
    LABEL_BEFORE_LC = Regexp.new(
      "(?:\\A|[\n.!?][ \t]*)(?:[a-z'’]+[ /]+){0,3}?" \
      "(?:name|guardian|parent|members?|partners?|contact|teammates?)[ \t]*:(?:[^\n:]*[;,])?[ \t]*\\z",
    )
    # Who the writer or peers call or choose by name: "the new kid is called x", "we elected x (".
    CALLED_BEFORE = Regexp.new("(?<![a-z])(?:is|was|'s|’s|are|were)#{WS}+(?:called|named)#{WS}+\\z")
    # Only a person is called by a name here: "the new kid is called x", "my cousin is named x",
    # "she is called x". A definition ("this is called sexting") or a pet stays.
    CALLED_PERSON = Regexp.new(
      "(?<![a-z])(?:(?:he|she)|(?:the|a|my|our|this|that|his|her|their)#{WS}+(?:[a-z]+#{WS}+){0,2}" \
      "(?:kid|boy|girl|guy|man|woman|lady|baby|student|teacher|coach|friend|neighbou?r|" \
      "brother|sister|cousin|aunt|uncle|grandma|grandpa|grandmother|grandfather|son|daughter|" \
      "classmate|teammate|roommate|tutor|principal|nurse|doctor|person))#{WS}+\\z",
    )
    CHOSEN_BEFORE = Regexp.new(
      "(?<![a-z])(?:we|they|i|everyone|everybody)#{WS}+(?:elected|voted#{WS}+for|picked|chose|nominated)#{WS}+\\z",
    )
    # What everyone says of a person, before the name's own verb: "everyone says x y is the fastest".
    HEARSAY_BEFORE = Regexp.new(
      "(?<![a-z])(?:everyone|everybody|people|kids)#{WS}+(?:says?|said)" \
      "#{WS}+(?:that#{WS}+)?\\z",
    )

    # A place the writer says they were born in, grew up in or come from: "I was
    # born in Murphyfurt", "I'm originally from Toledo, Ohio", "my hometown is
    # Kearney". The cue is first-person syntax, so it masks the capitalised run
    # after it as a LOCATION whatever the oracles think of it. Only the
    # gazetteer's `place` tier (a country or state) is kept, and so is a month
    # ("born in May"). "Lincoln was born in ..." is a biography, so the cue needs
    # "I", "we", "my" or "our". Words are joined by single spaces and "." joins
    # nothing but St./Ft./Mt., so "Toledo. Then" stays "Toledo".
    PLACE_WORD = "(?:(?:St|Ft|Mt)\\. +)?[#{UPPER}][#{LETTER}'’-]*"
    PLACE_CUE_HEAD =
      "(?<![#{LETTER}])(?:" \
      "(?:[Ii]|[Ww]e) +(?:was|were) +(?:born(?: +and +raised)?|raised) +in" \
      "|(?:[Ii]|[Ww]e) +grew +up +in" \
      "|(?:[Ii]|[Ww]e) +(?:live|lived|have +lived|am +living|are +living) +in" \
      "|(?:[Ii]'m|[Ii]’m|[Ii] +am|[Ii] +was|[Ww]e're|[Ww]e’re|[Ww]e +are|[Ww]e +were)" \
      " +(?:originally +)?from" \
      "|(?:[Mm]y|[Oo]ur) +(?:family|parents|ancestors?) +(?:is|are|was|were|came|comes|come)" \
      " +(?:originally +)?from" \
      "|(?:[Mm]y|[Oo]ur) +(?:hometown|home +town|birthplace|birth +place) +(?:is|was)(?: +in)?" \
      "|(?:[Mm]y|[Oo]ur) +(?:very +)?(?:first|old|original|childhood|baby|real)" \
      " +(?:home|house|apartment|town) +(?:is|was)(?: +in)?" \
      "|(?:[Bb]irth ?[Pp]lace|[Pp]lace +of +[Bb]irth|[Hh]ome ?[Tt]own) *:" \
      "|(?:[Mm]y|[Oo]ur) +(?:mom|mother|mum|dad|father|parents) +had +(?:me|us) +in" \
      "|(?:[Ii]|[Ww]e) +(?:was|were) +(?:a +baby|babies|little|tiny) +in" \
      "|(?:[Ii]|[Ww]e) +(?:first +)?opened +(?:my|our) +eyes +in" \
      "|[Ww]here +(?:[Ii]|we) +(?:am|are|come|came) +from +[^.!?\\n]{0,30}?(?:[Ii]|[Ww]e)" \
      " +(?:say|said|tell +(?:them|people)|answer|reply)" \
      "(?! +(?:[Hh]ello|[Hh]i|[Hh]ey|[Hh]ola|[Bb]ye|[Gg]oodbye|[Hh]owdy)(?![a-z]))" \
      "|[Ww]here +(?:was|were) +(?:[Ii]|we|you) +born *[?:!]" \
      "(?= +(?!(?:[Aa]n?|[Tt]he|[Ii]n|[Aa]t|[Oo]n|[Mm]y|[Oo]ur|[Tt]his|[Tt]hat)(?![a-z])))" \
      ")"
    PLACE_CUE = Regexp.new("#{PLACE_CUE_HEAD} +(#{PLACE_WORD}(?: #{PLACE_WORD}){0,2})")

    # The same cues before a place written in lowercase ("i was born in boise"). The
    # words are read in code: see {.lowercase_place_span}.
    PLACE_WORD_LC = "[#{LOWER}][#{LOWER}'’-]*"
    PLACE_CUE_LC = Regexp.new("(?i:#{PLACE_CUE_HEAD}) +(#{PLACE_WORD_LC}(?: #{PLACE_WORD_LC}){0,2})")
    # Any cue head in either case. Every cue match opens with one, so a text without one skips
    # both cue scans.
    PLACE_CUE_HEAD_ANY = Regexp.new("(?i:(?=[iwmobph])#{PLACE_CUE_HEAD})")
    # What every trailing frame below holds, in either case, so a text without it skips both
    # trailing scans: "is my home…", "where i was born", "where my life started", "where it all began".
    PLACE_TRAIL_FRAME = Regexp.new(
      "(?i:(?:is|was) +(?:my|our) +(?:home|birth)|(?:where|that) +(?:i|we) +(?:was|were) +born" \
      "|where +(?:my|our) +(?:life|lives) +(?:start|began|begin)|where +it +all +(?:started|began))",
    )
    PLACE_TRAIL_LC = Regexp.new(
      "(?<![#{LETTER}])(#{PLACE_WORD_LC}(?: #{PLACE_WORD_LC}){0,2})" \
      "(?=(?:, +#{PLACE_WORD_LC}(?: #{PLACE_WORD_LC})?)?,? +(?:" \
      "(?:is|was) +(?:my|our) +(?:hometown|home +town|home|birthplace|birth +place)(?![#{LETTER}])" \
      "|(?:is|was) +(?:the|a) +[^.!?\\n]{0,30}?(?:where|that) +(?:i|we) +(?:was|were) +born" \
      "|(?:where|that) +(?:i|we) +(?:was|were) +born" \
      "|(?:is|was) +where +(?:(?:my|our) +(?:life|lives) +(?:started|began|begins|starts)" \
      "|(?:i|we) +(?:was|were) +born|it +all +(?:started|began))" \
      "))",
    )
    # A parallel participle after "Born in X," shares its subject: "born in boise, raised in texas".
    BORN_LEAD_GOES_ON = "(?:and +)?(?:[Rr]aised|[Gg]rew +up|[Mm]oved|[Ll]ived)"
    # A sentence that opens "Born in X," and goes on as the writer ("Born in Boise, I
    # ..."): the participle's subject is the "I" or "we" after the comma.
    PLACE_BORN_LEAD = Regexp.new(
      "(?<![#{LETTER}] )(?<![#{LETTER}])[Bb]orn(?: +and +raised)? +in +(" \
      "#{PLACE_WORD}(?: #{PLACE_WORD}){0,2})(?=, +(?:I|[Ww]e|#{BORN_LEAD_GOES_ON})(?![#{LETTER}]))",
    )
    PLACE_BORN_LEAD_LC = Regexp.new(
      "(?<![#{LETTER}] )(?<![#{LETTER}])[Bb]orn(?: +and +raised)? +in +(" \
      "#{PLACE_WORD_LC}(?: #{PLACE_WORD_LC}){0,2})(?=, +(?:[Ii]|[Ww]e|#{BORN_LEAD_GOES_ON})(?![#{LETTER}]))",
    )
    # What opens a trailing cue but is no place: "This is my hometown", "Mom is my home".
    NOT_A_TRAIL_PLACE = Set.new(%w[this that it here there which what where]).freeze

    # Words that lead a town's name but are ordinary words on their own ("new lisa",
    # "port kevin"): one may open a lowercase place when a place word follows it.
    PLACE_PREFIXES_LC = Set.new(%w[
      north south east west new port lake fort mount saint san santa los las el
    ]).freeze

    # Verbs that take a place as their object and are missing from the word lists
    # ("i miss tulsa where i was born"), so a trailing cue's run stops at them.
    PLACE_OBJECT_VERBS_LC = Set.new(%w[miss missed misses love loved visit visited left leave remember]).freeze

    # The same place with its cue after it: "Toledo is the town where I was born".
    PLACE_TRAIL = Regexp.new(
      "(?<![#{LETTER}])(#{PLACE_WORD}(?: #{PLACE_WORD}){0,2})" \
      "(?=(?:, +#{PLACE_WORD}(?: #{PLACE_WORD})?)?,? +(?:" \
      "(?:is|was) +(?:my|our) +(?:hometown|home +town|home|birthplace|birth +place)(?![#{LETTER}])" \
      "|(?:is|was) +(?:the|a) +[^.!?\\n]{0,30}?(?:where|that) +(?:I|we) +(?:was|were) +born" \
      "|(?:where|that) +(?:I|i|[Ww]e) +(?:was|were) +born" \
      "|(?:is|was) +where +(?:(?:my|our) +(?:life|lives) +(?:started|began|begins|starts)" \
      "|(?:I|i|[Ww]e) +(?:was|were) +born|it +all +(?:started|began))" \
      "))",
    )

    # How far up the place hierarchy a first-person birth or origin cue keeps a place:
    # "state" (countries and US and Canadian first-level divisions), "country", or
    # "none". Foreign first-level divisions, counties, parishes, cities and towns
    # always mask: the worldwide division list shares names with US cities (Toledo).
    PLACE_KEEP_LEVELS = %w[state country none].freeze
    DEFAULT_PLACE_OF_BIRTH_KEEP = "state"

    # Months, which follow "born in" as often as places do.
    MONTHS = Set.new(%w[
      january february march april may june july august september october november december
      jan feb mar apr jun jul aug sep sept oct nov dec
    ]).freeze

    # What every PLACE_CUE alternative contains: a cue word, or "from" after a
    # word ending m/e/s/y (I'm, am, are, were, came, was, is, originally). A text
    # with none skips the regex; a bare "from" alone would let nearly every essay in.
    # Read on lower-cased text, so the lower-case cues pass it too.
    # A lowercase town before ", <state or province by name>": "lubbock, texas", "sioux
    # falls, south dakota", in a sentence about the writer ("i", "my", "we", "our"): a
    # source's "fire in lakehurst, new jersey" stays. The town is read from the right like a
    # trailing cue's run; a postal code or a common word ("al", "me") is no division.
    CITY_DIVISION_LC = Regexp.new(
      "(?<![#{LETTER}])(#{PLACE_WORD_LC}(?: #{PLACE_WORD_LC}){0,2}), +" \
      "(#{PLACE_WORD_LC}(?: #{PLACE_WORD_LC}){0,2})(?![#{LETTER}])",
    )
    # What follows each comma, read the way CITY_DIVISION_LC's second group reads it. Its literal
    # comma lets the engine jump between commas, so a text whose commas precede no division skips
    # the scan, which tries every word.
    AFTER_COMMA_LC = Regexp.new(", +(#{PLACE_WORD_LC}(?: #{PLACE_WORD_LC}){0,2})(?![#{LETTER}])")
    FIRST_PERSON_LC = /(?<![a-z'’])(?:i|my|me|we|our|us)(?![a-z'’])/
    # Ordinary words that end a town's name ("sioux falls", "palm springs").
    TOWN_TAILS_LC = Set.new(%w[
      falls springs city beach heights park rapids creek rock bluffs harbor valley hills island point
      junction grove ridge bay
    ]).freeze

    # A place the sentence goes to or visits, when it later says that is where the writer was
    # born: "we drove back to biloxi last summer to see where i was born".
    PLACE_GONE_TO = Regexp.new(
      "(?<![#{LETTER}])(?:back +to|return(?:ed)? +to|visit(?:ed)?|went +to|go +to|in)" \
      " +(#{PLACE_WORD}(?: #{PLACE_WORD}){0,2}|#{PLACE_WORD_LC}(?: #{PLACE_WORD_LC}){0,2})",
    )
    WHERE_BORN_LATER = /(?i:(?:where|that) +(?:i|we) +(?:was|were) +born)/
    # A place the sentence calls a town, in a sentence about the writer or their family: "my
    # grandfather always says that lake adamfurt is the best town in the world".
    PLACE_IS_A_TOWN = Regexp.new(
      "(?<![#{LETTER}])(#{PLACE_WORD}(?: #{PLACE_WORD}){0,2}|#{PLACE_WORD_LC}" \
      "(?: #{PLACE_WORD_LC}){0,2}) +(?:is|was) +(?:the|a|my|our) +(?:[#{LOWER}]+ +){0,3}?" \
      "(?:town|city|village|hometown)(?![#{LETTER}])",
    )

    # What a lowercase place cue spells. Looked up as literals: Onigmo tries every branch of an
    # alternation at every position, and String#include? is a memory search.
    PLACE_CUE_WORDS_LC = [
      "born", "eyes", "raised", "grew", "home", "live", "living", "birth", "lace of", "had me",
      "had us", "baby", "babies", "little", "tiny", "started", "began", "begins", "starts",
    ].freeze
    PLACE_CUE_FROM_LC = /[mesy] +from/

    # What follows a kept-level place and makes it a city of the same name instead:
    # ", <state or postal code>" ("New York, NY"), or a trailing cue that calls it a
    # town. Mirrors Python's `_place_reads_as_a_city`.
    PLACE_THEN_DIVISION = Regexp.new("\\A,? +(#{PLACE_WORD}(?: #{PLACE_WORD}){0,2})(?![#{LETTER}])")
    # PLACE_IS_A_TOWN's frame anywhere in a text, so a text without it skips that scan.
    PLACE_TOWN_FRAME = Regexp.new(
      " +(?:is|was) +(?:the|a|my|our) +(?:[#{LOWER}]+ +){0,3}?" \
      "(?:town|city|village|hometown)(?![#{LETTER}])",
    )
    PLACE_THEN_TOWN = Regexp.new(
      "\\A,? +(?:is|was) +(?:the|a|my|our) +(?:[#{LOWER}]+ +){0,3}?" \
      "(?:town|city|village|hometown)(?![#{LETTER}])",
    )

    # A surname the sentence itself declares to be one: "my mom's maiden name was
    # Bora", "her last name used to be Montoya", "my last name is Ortiz". The cue
    # is syntax, not a lookup, so it masks whatever capitalised word follows.
    # Graded like the relation tie: "maiden name" and "used to be" are personal
    # by themselves; a plain "last name is" needs the writer's own "my"/"our",
    # unless the sentence dates the name to "before" something. Words are joined
    # by spaces only, so a newline ends the cue.
    # A name kept through a marriage ("kept her family name, Day,"), a name "before
    # marriage", a "still Miss Prado", "was born Lin and took my dad's name" and
    # "was a Washington before she married" declare one too, as do a label ending in
    # a colon, comma or dash ("Mother's maiden name - Moreno") and "grew up with the
    # last name". The surname may be lower case, because students often write it so;
    # a lower-case one is one word and is masked only when it is no English word
    # (see {SURNAME_NOT_WORDS}).
    SURNAME_WORD = "[#{UPPER}][#{LETTER}'’-]*"
    SURNAME_ANY = "[#{LETTER}][#{LETTER}'’-]*"
    SURNAME_CUE = Regexp.new(
      "(?<![#{LETTER}])(?:(?:" \
      "[Mm]aiden +[Nn]ame(?: +(?:was|is)| *[:,\\-–—])(?: *(?:which|that|and +it) +(?:is|was))?" \
      "|(?:(?:[Ll]ast|[Ff]amily|[Mm]aiden|[Oo]ld|[Hh]er|[Mm]y +[Mm]om(?:'s|’s)) +[Nn]ame|[Ss]urname)" \
      " +used +to +be" \
      "|(?:[Mm]om|[Mm]other|[Mm]um) +grew +up +as" \
      "|(?:grew +up|was +born|were +born) +with +(?:the|a|her|his|their|my|our)" \
      " +(?:last|family|maiden) +name(?: *[:,\\-–—])?" \
      "|(?:[Mm]y|[Oo]ur) +(?:[#{LOWER}][#{LOWER}'’]* +){0,2}" \
      "(?:[Ll]ast +[Nn]ame|[Ss]urname) +(?:was|is)" \
      ") +(#{SURNAME_ANY}(?: #{SURNAME_WORD})?)" \
      "|(?:[Ll]ast +[Nn]ame|[Ss]urname) +was +(" \
      "#{SURNAME_ANY}(?: #{SURNAME_WORD})?) +before(?![#{LETTER}])" \
      "|(?:" \
      "(?:[Kk]ept|[Kk]eeps|[Kk]eep) +(?:her|his|their|my|our) +(?:(?:old|original) +)?" \
      "(?:family|maiden|last|old)" \
      " +name *[:,\\-–—]?" \
      "|[Nn]ame +before +(?:marriage|(?:she|he|they) +(?:got +)?married|the +wedding)" \
      " +(?:was|is) *[:,\\-–—]?" \
      "|(?:still|was|is|called|named) +(?:[Mm]iss|[Mm]s\\.?|[Mm]rs\\.?)" \
      ") +(#{SURNAME_ANY}(?: #{SURNAME_WORD})?)" \
      "|(?:was|were) +born +(#{SURNAME_ANY})" \
      "(?=,? +(?:and|but) +(?:took|changed|kept|became|then))" \
      "|(?:was|were|used +to +be) +an? +(#{SURNAME_ANY})" \
      " +before +(?:she|he|they) +(?:(?:got +)?married|(?:was|became) +an? +[#{LETTER}])" \
      "|(?:was|were) +an? +(#{SURNAME_ANY}) +first(?![#{LETTER}])" \
      "(?=[^.!?\\n]{0,40}?(?<![#{LETTER}])(?:[Mm]om|[Mm]other|[Mm]um)(?![#{LETTER}]))" \
      "|married,? +(?:my +(?:mom|mother|mum)|she) +was +an? +(#{SURNAME_ANY})" \
      ")",
    )

    # Surname cues that hold only in a sentence about a mother or a marriage: "before my
    # mom married my dad, her last name was king", "everybody knew her as the youngest
    # khurana girl". Without that sentence, "his last name is Capulet" is a book report.
    SURNAME_CUE_IN_CONTEXT = Regexp.new(
      "(?<![#{LETTER}])(?:(?:[Hh]er|[Hh]is|[Tt]heir) +(?:(?:old|original|real) +)?" \
      "(?:last|family|maiden) +name +(?:was|is) *[:,\\-–—]? *(#{SURNAME_ANY})" \
      "|(?:as|was|were|is|of) +(?:the +|one +of +the +)?" \
      "(?:(?:youngest|oldest|eldest|middle|only|little|baby|last|first) +)?(#{SURNAME_ANY})" \
      " +(?:girls?|sisters?|kids?|children|family|clan|household)(?![#{LETTER}])" \
      ")",
    )
    # Frames that name the mother's surname outright, so a lowercase one is masked even when it is
    # an English word ("brown", "mall"): a maiden-name label with words before its colon ("maiden
    # name of mother: berry"), "on mom's side, the dorham family", and a word the sentence then
    # calls her old name ("the answer is mall, because that is my mom's old family name"), and a
    # last name the sentence dates to a marriage ("before she got married my mom's last name was petty").
    SURNAME_STRONG = Regexp.new(
      "(?<![#{LETTER}])(?:[Mm]aiden +[Nn]ame[^:\\n.!?]{1,30}?: *(#{SURNAME_ANY})(?![#{LETTER}])" \
      "|(?:side|family),? +the +(#{SURNAME_ANY}) +family(?![#{LETTER}])" \
      "|(#{SURNAME_ANY}),? +(?:because +|since +|as +)?(?:that|which|it)" \
      "(?:'s|’s| +is| +was) +(?:my +|her +)?(?:mom|mother|mum)(?:'s|’s) +(?:(?:old|original|first)" \
      " +)?(?:family|maiden|last) +name(?![#{LETTER}])" \
      "|[Bb]efore +(?:she|he|they) +(?:got +)?married[^.!?\\n]{0,40}?(?:last|family|maiden) +name" \
      " +(?:was|is) *[:,\\-–—]? *(#{SURNAME_ANY})(?![#{LETTER}])" \
      ")",
    )
    # "my mom was born a valdivia": a surname at birth, in a sentence about a mother or a marriage.
    BORN_A_SURNAME = Regexp.new(
      "(?<![#{LETTER}])(?:was|were) +born +an? +(#{SURNAME_ANY})(?![#{LETTER}])",
    )
    # Words, lowercased, one of which every SURNAME_CUE alternative holds.
    SURNAME_CUE_WORDS = ["name", "grew", "born", "married", "mom", "mum", "mother", " miss", " ms", " mrs"].freeze
    MOTHER_OR_MARRIAGE = /(?<![a-z])(?:mom|mother|mum|mama|grandma|grandmother|married|marriage|wedding|maiden)(?![a-z])/i
    # What every SURNAME_CUE alternative spells, read on the lowered text, beyond the words
    # surname_cue_possible? checks alone.
    SURNAME_CUE_LITERALS = [
      /used +to +be/, /grew +up +as/, /name +(?:was|is|before)/,
      /with +(?:the|a|her|his|their|my|our) +(?:last|family|maiden) +name/,
      /ke(?:pt|eps?) +(?:her|his|their|my|our)/, /m(?:iss|rs|s)[. ]/,
      /before +(?:she|he|they) +(?:was|became) +an? /,
    ].freeze
    # "was a X before she was a Smith" names a role as often as a surname, so X keeps the
    # English-word filter even when capitalised ("a Teacher before she was a Principal").
    BEFORE_A_ROLE = /before +(?:she|he|they) +(?:was|became) +an? +\S+\z/

    SURNAME_STRONG_MOTHERS = /(?:mom|mother|mum)['’]s +(?:(?:old|original|first) +)?(?:family|maiden|last) +name/
    # What every PLACE_TRAIL_FRAME alternative spells beyond "born", on the folded text.
    MY_HOME_OR_BIRTH = /(?:my|our) +(?:home|birth)/
    IT_ALL_BEGAN = /all +(?:started|began)/
    # What every PLACE_CUE_HEAD alternative spells, on the folded text, beyond the words
    # place_cue_possible? checks alone. "from" is checked by what precedes it.
    # Each pattern with the words one of which it must contain, so a text without them skips it.
    PLACE_CUE_LITERALS = [
      [/raised +in/, ["raised"]], [/grew +up +in/, ["grew"]], [/liv(?:e|ed|ing) +in/, ["liv"]],
      [/(?:home|birth) *(?:town|place)/, %w[town place]], [/place +of +birth/, ["birth"]],
      [/(?:home|house|apartment|town) +(?:is|was)/, %w[home house apartment town]],
      [/had +(?:me|us) +in/, ["had "]], [/(?:baby|babies|little|tiny) +in/, %w[baby babies little tiny]],
    ].freeze
    # The words a "from" alternative puts before "from" (and an optional "originally").
    BEFORE_FROM = ["'m", "’m", "am", "was", "'re", "’re", "are", "were", "is", "came", "comes", "come"].freeze

    # Lower-case words after a surname cue that describe the name rather than give
    # it, and that neither lexicon lists: "my last name is hyphenated".
    SURNAME_NOT_WORDS = Set.new(%w[hyphenated spelled spelt pronounced]).freeze

    # The slot a maiden-name cue governs, wherever it sits: beside the cue ("maiden name is
    # young", "name at birth: Long"), the answer turn of a question ("Q: Mother's maiden
    # name?\nA: Trotsky"), a clause later ("what is your moms maiden name and i put macron"),
    # or before it ("grew up as a Leopardi (that's her maiden name)"). The cue asserts a
    # surname, so fame and the English-word lists do not apply in the slot: only a function
    # word or a word that describes a name (MAIDEN_SLOT_NOT_NAMES) is kept. Each shape is its
    # own scan, so one shape's miss cannot consume the text another needs; the cue-before-name
    # connectors (dash, "is", comma) start differently, so they share one.
    MAIDEN_CUE = "(?:maiden +name|name +at +birth)"
    MAIDEN_MOTHERS = "(?:mom|mother|mum)(?:'s|’s|s)"
    MAIDEN_POSS = "(?:(?:her|his|their|my|our|your)(?: +#{MAIDEN_MOTHERS})?|#{MAIDEN_MOTHERS}|the)"
    MAIDEN_HEDGE = "(?:actually|just|still|also|probably|originally|now|really|spelled|spelt)"
    MAIDEN_SAYS = "(?:that['’]s|that +(?:is|was)|which +(?:is|was)|it['’]s|it +(?:is|was))"
    MAIDEN_SLOT = [
      "(?<![a-z])#{MAIDEN_CUE}[^:\n.!?]{0,30}?:[ \t]*(?:\r?\n[ \t]*)?(#{SURNAME_ANY})(?![#{LETTER}]| *:)",
      "(?<![a-z])#{MAIDEN_CUE}(?: *[\\-–—] *| +(?:is|was)(?: +#{MAIDEN_HEDGE})? *[,\\-–—]? *" \
      "| *, *(?:(?:which|that|and +it) +(?:is|was) +)?)(#{SURNAME_ANY})",
      "(?<![a-z])ke(?:pt|eps?) +(?:her|his|their|my|our) +(?:(?:old|original) +)?maiden +name +(#{SURNAME_ANY})",
      "(?<![a-z])#{MAIDEN_CUE}[^\n]{0,40}\\?[ \t]*(?:\r?\n[ \t]*){0,3}(?:a|answer|ans|my +answer)" \
      "[ \t]*[:.)\\-–—][ \t]*(#{SURNAME_ANY})",
      "(?<![a-z])#{MAIDEN_CUE}[^.!?\n]{0,40}?(?<![a-z])(?:i|we) +(?:typed|put|wrote|entered" \
      "|said|answered|chose|picked|used|gave)(?: +(?:in|down))? +(#{SURNAME_ANY})",
      "(?<![#{LETTER}])(#{SURNAME_ANY}) *(?:\\( *(?:#{MAIDEN_SAYS} *(?:#{MAIDEN_POSS} +)?|#{MAIDEN_POSS} +)" \
      "|, *#{MAIDEN_SAYS} *(?:#{MAIDEN_POSS} +)?)maiden +name(?= *[).,;:!?\r\n]|$)",
      "(?<![#{LETTER}])(#{SURNAME_ANY}) +(?:that['’]s|which +(?:is|was)|is|was) +#{MAIDEN_POSS} +maiden +name",
    ].map { |p| Regexp.new(p, Regexp::IGNORECASE) }.freeze

    # Words a maiden-name slot holds that describe the name rather than give it.
    MAIDEN_SLOT_NOT_NAMES = (SURNAME_NOT_WORDS | Set.new(%w[
      different same secret unknown unusual weird funny unique special cool complicated common
      rare private blank wrong correct fake real important easy hard confidential nothing none
      idk something whatever pretty beautiful interesting changed required optional available male
      female mom dad mother father mum of on at for to from with by as also probably originally now
      really spelled spelt
    ])).freeze
    MAIDEN_SLOT_DESCRIBES = /\G +(?:to|than)(?![a-z])/i

    # Words that put a person in the public record: what they made, did or are known
    # for, or where a student meets them. A `full_name`-tier notable keeps only with
    # one of these in its sentence. Plain ASCII, matched on the lower-cased sentence.
    PUBLIC_CUE = Regexp.new(
      "(?<![a-z])(?:" \
      "(?:learned|learning|read|reading|heard|wrote|writing|report|reports|article" \
      "|essay|(?:research|school|term|history) +paper|documentary|movie|film|book|video)" \
      " +(?:about|on)" \
      "|according +to|once +said|famously|quoted?|quotes|known +for|author|novel" \
      "|poem|poet|history|historical|historian|president|king|queen|emperor|famous" \
      "|celebrity|documentary|movie|film|actor|actress|singer|songs?|album|rapper" \
      "|comedian|concert|diary" \
      "|nba|nfl|mlb|olympics?|championships?|scientist|invented|inventor|discovered" \
      "|theory|textbook|chapter|biography|speech|war|century|painting|painted|artist" \
      "|composer|civil +rights|senator|governor|congress|elected|election|news" \
      "|youtube|nobel|award|museum|statue|hero|legend|studied|studying" \
      ")(?![a-z])" \
      "|(?<![0-9])(?:1[0-9]|20)[0-9]{2}s?(?![0-9])",
    )

    # The name read or cited as a source, checked on the text either side of it.
    READ_BEFORE = /(?<![a-z])(?:i|we|you) +(?:read|reread|quote|cite) +\z/
    READ_BY = /(?<![a-z])(?:read|reading|reread)(?![a-z]).* by +\z/
    # One encounter is the public figure's mark, not a contact's.
    MET_BEFORE = /(?<![a-z])(?:met|meet|see|saw|seen) +\z/
    MET_ONCE = /\A +(?:once|one +time|in +person)(?![a-z])/
    CITED_AS = /(?:\A|,) *as +\z/
    CITED_VERB = Regexp.new(
      "\\A(?:'s)? +(?:argues|argued|writes|wrote|says|said|puts +it|notes|noted" \
      "|explains|explained|observes|observed|claims|claimed)(?![a-z])",
    )

    # A school day or the family's own words for itself, which put the writer's life
    # in a sentence as surely as "I" does. A public cue still outranks it.
    WRITERS_LIFE = Regexp.new(
      "(?<![a-z])(?:science +fair|spelling +bee|classmates?" \
      "|homeroom|recess|cafeteria|tryouts|field +trip|sleepover" \
      "|playground|locker|homework" \
      "|mom|moms|mommy|dad|dads|daddy|grandma|grandpa|granny|nana|abuela|abuelo" \
      "|uncle|aunt|auntie|cousin|cousins|stepmom|stepdad|stepbrother|stepsister)(?![a-z])",
    )

    # The writer read or toured it: "My cousin and I read Austen", "we visited Jordan".
    READ_OR_VISITED = Regexp.new(
      "(?<![a-z])(?:i|we) +(?:(?:also|once|then|just|have|had) +)?" \
      "(?:read|reread|visited|toured)(?![a-z])",
    )

    # A relative's settled praise of a famous person: "My dad says Lincoln was good."
    # Present "says" and a past "was" that ends the sentence: "said he was good today" is
    # about a child.
    RELATIVE_SAYS = Regexp.new(
      "(?<![a-z])(?:my|our) +(?:mom|mommy|dad|daddy|grandma|grandpa|granny|nana|abuela|abuelo" \
      "|uncle|aunt|auntie|cousin|stepmom|stepdad|stepbrother|stepsister)" \
      "(?: +always)? +(?:says|thinks|believes)(?: +that)? +\\z",
    )
    WAS_PRAISED = Regexp.new(
      "\\A +was +(?:(?:a|an|the|one +of +the|so|very|really) +)*" \
      "(?:(?:good|great|brave|wise|honest|important|famous|best|greatest)" \
      "(?: +(?:man|woman|person|people|presidents?|leaders?|writers?|scientist))?" \
      "|hero|genius|legend) *\\z",
    )

    # The words before a place that make it a place, not a person who shares its name.
    WHERE_BEFORE = Regexp.new(
      "(?<![a-z])(?:in|through|across" \
      "|(?:(?:mov|driv|com)(?:e|es|ing)|moved|drove|came|go|goes|going|went|fly|flies|flying" \
      "|flew|trips?|travel(?:s|ed|ing)?|back) +(?:to|from)" \
      "|(?:is|are|was|were|family|relatives) +from) +\\z",
    )

    # More first-person contact shapes around a name: a superlative, a buddy, "in my
    # class,", "me and", "partners with" before it; "is my", "lives two doors down",
    # "lets me" after it. Admiration ("is my favorite") is not contact.
    PEOPLE = "(?:person|people|kid|kids|friend|girl|boy|guy|player|student|teacher|man|woman|lady)"
    MORE_BEFORE = Regexp.new(
      "(?:(?<![a-z])the +(?:[a-z]+est|most +[a-z]+|best|worst) +#{PEOPLE}" \
      " +(?:i +(?:know|knew|have +ever +met|ever +met)|in +my +[a-z]+|at +my +[a-z]+)" \
      " +(?:is|was) +" \
      "|(?<![a-z])(?:my|our) +(?:buddy|pal|bff|bestie|partner|teammate|lab +partner) +" \
      "|(?<![a-z])(?:in|from) +my +(?:class|grade|school|neighborhood|street|team|church),? +" \
      "|(?<![a-z])me +and +|(?<![a-z])partners? +with +)\\z",
    )
    MORE_AFTER = Regexp.new(
      "\\A(?:'s)? +(?:is|was) +(?:my|our) +" \
      "(?!(?:all[ -]+time +)?(?:favou?rite|hero|idol|role +model|inspiration)(?![a-z]))" \
      "|\\A +(?:is|was) +the +(?:[a-z]+est|best|worst|most +[a-z]+) +#{PEOPLE}" \
      " +(?:in|at|i)(?![a-z])" \
      "|\\A +(?:lives|lived) +(?:next +door|down +the +street|across +the +street" \
      "|near +(?:me|us)|by +(?:me|us)|on +my +street|[a-z]+ +doors? +down)" \
      "|\\A +(?:always +|sometimes +|never +)?(?:lets|let|lent|lends|gave|gives|drove" \
      "|drives|picked|picks|beat|beats) +(?:me|us)(?![a-z])",
    )

    # ", my next-door neighbor" immediately after it. The comma is required — an
    # appositive is punctuated and a prepositional phrase is not, and that is the
    # whole difference between "Alice Adams, my neighbor," and "Harry Potter …
    # with my little brother".
    RELATION_ATTACHED_AFTER = Regexp.new(
      "\\A\\p{White_Space}*,\\p{White_Space}*(?:who\\p{White_Space}+(?:is|was)\\p{White_Space}+)?(?:my|our)\\p{White_Space}+#{MODIFIERS}" \
      "(?:#{RELATION_ALTERNATION})#{NOT_WORD_AFTER}",
    )

    # A title whose own first words are a first-person relation — "My Cousin
    # Vinny", "My Sister Eileen", "My Best Friend Anne Frank". 41 keys in the
    # shipped tier, and they are the most dangerous shape in it: the phrase they
    # occupy is `kinship-possessive`, the single commonest frame a student names
    # somebody in.
    TITLE_LEADS_WITH_RELATION = Regexp.new(
      "\\A(?:my|our)\\p{White_Space}+#{MODIFIERS}(?:#{RELATION_ALTERNATION})#{NOT_WORD_AFTER}",
    )

    # The tier a candidate must resolve to before it may establish a surname.
    #
    # A place, a landmark, a work title and an already-bare iconic surname are
    # all excluded: none of them is a person written first-name-then-surname, so
    # none carries evidence about what a bare surname in the same document means.
    #
    # Pinned against `corroboration.tier` in `conformance/primitives.json`,
    # because a port that compared against some other string would corroborate
    # nothing and still pass every other case — a corroboration that never fires
    # is invisible in output the span was going to be masked in anyway.
    CORROBORATING_TIER = "full_name"

    # `PARTICLES` as a set, for the membership tests the surname folding does.
    PARTICLE_SET = Set.new(PARTICLES).freeze

    # Words that say an essay is about literature or myth; mirrors Python's _LITERARY_CUES.
    LITERARY_CUES = Set.new(%w[
      myth myths mythology mythological gods goddess goddesses deity deities legend
      legends epic novel novels novella poem poems poet playwright author authors
      protagonist antagonist character characters narrator
    ]).freeze
    POSSESSIVE_ENDINGS = ["", "'s", "\u2019s", "'", "\u2019"].freeze
    # Each cue with its possessive too ("the poet's Thor"); a name's own possessive is no cue.
    LITERARY_CUE_SPELLINGS = Set.new(LITERARY_CUES.flat_map { |cue| POSSESSIVE_ENDINGS.map { |ending| cue + ending } }).freeze
    # "god" counts in lower case only, possessive included.
    GOD_SPELLINGS = Set.new(POSSESSIVE_ENDINGS.map { |ending| "god#{ending}" }).freeze
    LITERARY_WORD = /[#{LETTER}][#{LETTER}'’]*/
    # LITERARY_WORD's matches, each with the run of non-letters before it.
    GAP_THEN_LITERARY_WORD = /([^#{LETTER}]*)([#{LETTER}][#{LETTER}'’]*)/
    # Every NOT_A_LITERARY_CUE phrase spells one of these.
    NON_CUE_WORDS = %w[god character legend epic novel].freeze
    # Everyday phrases that spell a cue word without being about literature.
    NOT_A_LITERARY_CUE = /
      (?<![#{LETTER}])(?:
      oh,?[ ]my[ ]god|oh,?[ ]god|my[ ]god|thank[ ]god|thank[ ]the[ ]gods|god[ ]knows
      |swear[ ]to[ ]god|for[ ]god'?s[ ]sake|god[ ]forbid|god[ ]bless
      |(?:great|good|strong|bad|real|nice|such[ ]a|what[ ]a|of|in|out[ ]of)[ ]characters?
      |(?:a|the|total|living|absolute|local)[ ]legend|legend[ ](?:in|on|at|of[ ]our)
      |(?:so|was|is|pretty|really|totally|super|kind[ ]of|kinda)[ ]epic
      |epic[ ](?:fail|win|day|time|night|game|moment|party)|novel[ ]idea
      )(?![#{LETTER}])
    /xi
    # How many words may separate a bare literary name from its cue.
    DEFAULT_LITERARY_CUE_WINDOW = 4

    # Which bare literary-tier names one document vouches for: the token also
    # stands inside a title or full name ("The Great Gatsby", "Jay Gatsby"), or a
    # word from LITERARY_CUES is within +window+ words of one of its mentions
    # (anywhere, when +window+ is nil). "Yesterday Thor and I walked home" has
    # neither, so it masks. The text is read once and each name answered once.
    # Mirrors Python's LiteraryEvidence.
    LETTER_ONE = /[#{LETTER}]/

    # The writer's `text` as LiteraryEvidence reads it beside placeholders.
    #
    # Each letter inside a span (an identity, email or phone the structured pass
    # claimed) is overwritten in place, so the span keeps the words the writer
    # wrote: a placeholder can't move a name into or out of the cue window ("The
    # myth of Marguerite Delacroix-Whitfield and Thor" stays six words from the cue,
    # not four), but no word of it is a cue, a mention or part of a longer name.
    def self.literary_reading(text, spans)
      out = +""
      cursor = 0
      spans.map { |s, e, *| [s, e] }.sort.each do |start, stop|
        out << text[cursor...start] << text[start...stop].gsub(LETTER_ONE, "x")
        cursor = stop
      end
      out << text[cursor..].to_s
    end

    class LiteraryEvidence
      def initialize(text, tier, window = DEFAULT_LITERARY_CUE_WINDOW)
        @text = text
        @tier = tier
        @window = Candidates.check_literary_cue_window(window)
        @answers = {}
        @lowered = []
        @cues = []
      end

      def vouches_for?(name)
        key = Sources.without_possessive(name.downcase)
        @answers.fetch(key) { @answers[key] = decide(key) }
      end

      private

      def read
        # Blanked, not cut, so every offset still points into the writer's text.
        text = @text
        text = text.gsub(NOT_A_LITERARY_CUE) { |phrase| " " * phrase.length } if Candidates.may_hold_a_non_cue?(text)
        # One scan yields every word, its fold, its cue status and its offsets: a MatchData per word cost more than the rest of the read.
        @lowered = []
        @cues = []
        @starts = []
        @ends = []
        at = 0
        text.scan(GAP_THEN_LITERARY_WORD) do |gap, word|
          at += gap.length
          lowered = word.downcase
          # "god" counts only in lower case, so "God" in a church narrative is no cue.
          @cues << @lowered.length if LITERARY_CUE_SPELLINGS.include?(lowered) || (word.start_with?("god") && GOD_SPELLINGS.include?(word))
          @lowered << lowered
          @starts << at
          @ends << (at += word.length)
        end
        true
      end

      # Only these five spellings can lose a possessive and leave `key`.
      def mentions(key)
        spellings = [key, "#{key}'s", "#{key}\u2019s", "#{key}'", "#{key}\u2019"]
        @lowered.each_index.select do |i|
          word = @lowered[i]
          word.start_with?(key) && spellings.include?(word) && Sources.without_possessive(word) == key
        end
      end

      def decide(key)
        @read ||= read
        return true if @window.nil? && @cues.any?

        mentions(key).any? { |i| cue_near?(i) || inside_a_longer_name?(i) }
      end

      def cue_near?(index)
        return false if @window.nil?

        cue = @cues.bsearch { |at| at >= index - @window }
        !cue.nil? && cue <= index + @window
      end

      def inside_a_longer_name?(index)
        ([0, index - 4].max..index).any? do |lo|
          ([index, lo + 1].max...[@lowered.length, lo + 5].min).any? do |hi|
            %w[title full_name].include?(@tier.call(@text[@starts[lo]...@ends[hi]]))
          end
        end
      end
    end

    # What separates the members of a coordinated list: a comma or semicolon, either
    # with a conjunction, or a conjunction alone ("Maya, Jordan, and Ines").
    LIST_SEPARATOR = /[,;] *(?:(?:and|or|&) +)?| +(?:and|or|&) +/i
    # Where a list stops: a sentence end, a line, or a clause mark ("Teammates: Maya, ...").
    LIST_CLAUSE = /[^.!?\n:;()\[\]"“”]+/
    # The same, read across semicolons, for a list a semicolon separates.
    LIST_SEMICOLON_CLAUSE = /[^.!?\n:()\[\]"“”]+/
    LIST_TOKEN = /[#{LETTER}][#{LETTER}'’-]*/
    LIST_CAPITAL = /[#{UPPER}]/
    # The pronoun "I" (and "I'm"): a writer who capitalises nothing else still writes it.
    LIST_PRONOUN_I = /(?<![#{LETTER}'’-])I(?![#{LETTER}])/
    # The longest member a list rule reads as one name ("Maria de la Cruz" is four).
    LIST_MEMBER_MAX_TOKENS = 4

    # Landmark words over 900 people bear as a surname (2010 census); "Library" is not one.
    SURNAME_LANDMARKS = Set.new(%w[
      park wall lake temple castle falls arena bridge valley tower trail mountain island river sea
    ]).freeze
    # Stop-listed words over 3,000 people bear as a surname (2010 census), read as the
    # surname right after a first name ("Emma Young") or a title ("Mr. Long").
    EVERYDAY_SURNAMES = Set.new(%w[
      young long short small best good low hard true back read call parent friend person weeks million look
    ]).freeze
    # The same, for words that as often end a place, a date or a nationality ("Lincoln High").
    EVERYDAY_PLACE_SURNAMES = Set.new(%w[
      day may house high way place french english irish march june august
    ]).freeze
    # The same, for small words: a surname only after a listed first name or a title.
    SMALL_WORD_SURNAMES = Set.new(%w[do he her to see an so will still more just]).freeze
    # One space and the word after it: a line break or a full stop never joins a surname.
    NEXT_WORD_RE = /\G (?!(?:March|May|June|August)(?: [0-9]|, [0-9]{4})|He['’]s)([#{LETTER}]+(?:['’]s)?)(?!['’]?[#{LETTER}-])/
    # Titles that are also nouns: after a determiner, "the Dr." is not the start of a name.
    NOUN_TITLES = Set.new(%w[dr prof sgt capt]).freeze
    DETERMINER_BEFORE = /(?<![#{LETTER}'’-])(?:[Tt]he|[Aa]n?|[Mm]y|[Yy]our|[Hh]is|[Hh]er|[Oo]ur|[Tt]heir)[ \t\r\n]+\z/
    # The capitalised word before "Dr.", and a preposition before that: "on Maple Dr.".
    STREET_BEFORE = /(?<![#{LETTER}'’-])((?:on|at|off|down|along|near)[ \t\r\n]+)?([#{UPPER}][#{LETTER}'’-]*)[ \t\r\n]+\z/
    # Right before a place and hardly ever before a person: "talked to" and "yelled at" take a person, so "to" and "at" need a verb.
    LANDMARK_PLACE_BEFORE = /(?<![#{LETTER}'’-])(?:the|an?|every|each|another|any|local|nearby|nearest|in|inside|across|explor(?:e|es|ed|ing)|(?:go|goes|going|went|gone|drive|drives|drove|driving|trips?|hik(?:e|es|ed|ing)|bik(?:e|es|ed|ing)|travel(?:s|ed|led|ing|ling)?)#{WS}+to|(?:camp(?:s|ed|ing)?|fish(?:ed|ing)?|swim(?:s|ming)?|swam|hik(?:e|es|ed|ing)|picnic(?:s|ked|king)?|vacation(?:s|ed|ing)?|part(?:y|ies)|day|weekend)#{WS}+(?:at|on|by|near)|walk(?:s|ed|ing)?#{WS}+(?:around|along)|(?:lives?|lived|living|house|home|school|town)(?:#{WS}+(?:is|was))?#{WS}+(?:near|around|by|along))#{WS}+\z/i
    # Right after a place: "was crowded", "is my favorite place", but not "is a park ranger".
    LANDMARK_PLACE_AFTER = /\G(?:#{WS}+(?:is|was)#{WS}+(?:(?:so|very|really|too)#{WS}+)?(?:crowded|closed|(?:an?|the|my|our|one#{WS}+of#{WS}+(?:the|my|our))#{WS}+(?:(?!(?:from|at|by|near|in|on|with|of|who|that)#{WS})[#{LOWER}]+#{WS}+){0,3}(?:places?|parks?|lakes?|rivers?|bridges?|falls|waterfalls?|mountains?|islands?|valleys?|trails?|towers?|castles?|spots?))(?![#{LETTER}'’-])(?!#{WS}+(?!(?:in|on|near|by|at|to|for|with|because|where|that|which|and|but|or|of|when|if|since|so|ever|around|from|I|we|you)(?![#{LETTER}'’-]))[#{LETTER}]))/i
    # Words that only a person fits, for a first name no list knows ("Minjun Park").
    LANDMARK_PERSON_BEFORE = /(?<![#{LETTER}'’-])(?:asked|told|texted|invited|thanked|hugged|(?:talk(?:s|ed|ing)?|spoke|speak(?:s|ing)?)#{WS}+(?:to|with)|(?:believed?|believes|faith|trust|confidence)#{WS}+in|(?:ran|run|running|bump(?:s|ed|ing)?)#{WS}+into|(?:partner|teammate|classmate|roommate|friend|buddy|neighbou?r|cousin|brother|sister|teacher|coach)s?(?:#{WS}+(?:is|was|are|were|named|called))?)#{WS}+\z/i
    # The same, right after the name.
    LANDMARK_PERSON_AFTER = /\G(?:#{WS}+(?:told|tells|asked|asks|replied|laughed|smiled|cried|yelled|shouted|whispered|texted|hugged)(?![#{LETTER}'’-]))/i
    # Before a name that is not who acts: "the sign at Memorial Park told us".
    LANDMARK_OBJECT_BEFORE = /(?<![#{LETTER}'’-])(?:at|in|on|of|near|by|from|to|around|along|into|through|inside|across|the|visit(?:s|ed|ing)?)#{WS}+\z/i
    # After a place that only describes the next word: "Memorial Park rangers".
    LANDMARK_STAFF_AFTER = /\G(?:#{WS}+(?:staff|rangers?|workers?|officials|employees|visitors|regulars|security|police)(?![#{LETTER}'’-]))/i
    # How far before a name the frames above read, in characters.
    LANDMARK_BEFORE_REACH = 40

    # After the given half: no verb ("According to Smith, Hamlet is") and no citation year.
    INVERTED_NAME_END = /\G(?: [#{LETTER}](?![#{LETTER}])\.?)?(?: *(?:\z|[.!?\r\n\t:;)|"”]|\((?!\d{4})|[-–—] |, *\d)| +(?:for|in|at|on|from|to|with|about|who|because|during|after|before|as|when|while|and +(?:i|we|he|she|they))(?![#{LETTER}'’]))/i
    # What comes right before a person and not before a place or a plain noun.
    INVERTED_PERSON_BEFORE = /(?<![#{LETTER}])(?:with|named|asked|told|texted|invited|helped|thanked|(?:talked|spoke|(?:sat|sits?|sitting) +next) +to|(?:partner|teammate|classmate|friend|buddy)s? +(?:is|was|are|were))(?: +| *\r?\n *)\z/i
    # Where a "Surname, Given" entry opens: a sentence, a line, a label or a list item.
    INVERTED_ENTRY_OPENS = /(?:\A|[.!?\n:;(|•*–—-]|\d[.)])[ \t]*\z/
    # Where an entry that holds one name ends, a period, grade or status included.
    INVERTED_ENTRY_ENDS = /\G(?: [#{UPPER}])?\.? *(?:[;\r\n\t(|]|[-–—] |, *\d|\z)/
    INVERTED_WORD_BEFORE = /(?<![#{LETTER}'’-])[#{LETTER}][#{LETTER}'’-]*\z/
    # How far either side of the comma a half and its context are read, in characters.
    INVERTED_REACH = 60

    class << self
      # ---------------------------------------------------------------------
      # Primitives
      # ---------------------------------------------------------------------

      # Every match of `pattern` in `text`, with offsets — Ruby's answer to
      # `re.finditer`.
      #
      # A zero-length match advances by one character rather than looping
      # forever, which is what both other languages' global iteration does.
      # {SENTENCE_BREAK} can match empty at offset 0, so this is reached rather
      # than theoretical.
      def each_match(text, pattern)
        return enum_for(:each_match, text, pattern) unless block_given?

        pos = 0
        length = text.length
        while pos <= length && (m = pattern.match(text, pos))
          yield m
          pos = m.end(0) > m.begin(0) ? m.end(0) : m.begin(0) + 1
        end
      end

      # Each LOWER_TOKEN in `text` with its offsets; both lowercase routes read the same essay,
      # so the last one's are kept.
      def lower_tokens(text)
        memo = @lower_tokens
        return memo[1] if memo && memo[0] == text

        tokens = each_match(text, LOWER_TOKEN).map { |m| [m[0], m.begin(0), m.begin(0) + m[0].length].freeze }.freeze
        @lower_tokens = [text.dup.freeze, tokens].freeze
        tokens
      end

      # Python's `str.strip(chars)`: drop any of `chars` from both ends. `chars` never holds
      # a letter, so a token with an ASCII letter at each end returns before the per-character walk.
      def strip(text, chars)
        return text if ascii_letter?(text.getbyte(0)) && ascii_letter?(text.getbyte(-1))

        first = 0
        last = text.length
        first += 1 while first < last && chars.include?(text[first])
        last -= 1 while last > first && chars.include?(text[last - 1])
        text[first...last]
      end

      def ascii_letter?(byte)
        !byte.nil? && (byte |= 32) >= 97 && byte <= 122
      end

      # Python's `str.isupper()` for a token this module's patterns can produce.
      #
      # True when the token has at least one cased character and none of them is
      # lowercase. Every token here starts with an ASCII letter, so the cased set
      # is non-empty and the comparison is the whole test; the apostrophes and
      # hyphens in between are uncased and drop out of it in every language.
      def upper?(token)
        token == token.upcase && token != token.downcase
      end

      # Python's `str.islower()` for a token this module produces.
      #
      # Every token here comes from {ANY_TOKEN}, which is `[A-Za-z][A-Za-z'’-]*`
      # — so a cased character is always present and the "at least one cased
      # char" half of Python's contract is satisfied by construction, leaving the
      # comparison.
      def lower?(token)
        token == token.downcase
      end

      # `word` with one trailing contraction or possessive tail removed.
      #
      # Returns `word` unchanged when there is nothing to remove, so a caller can
      # compare the two and tell whether the fold did anything. Only one tail
      # comes off — "Terrence's" is a name plus a possessive, not a name plus
      # two.
      def without_clitic(word)
        return word unless word.include?("'") || word.include?("’") # every clitic carries an apostrophe
        CLITICS.each do |clitic|
          return word[0...-clitic.length] if word.end_with?(clitic) && word.length > clitic.length
        end
        word
      end

      # Whether `token` is an ordinary word that must never become a candidate.
      #
      # The one place inflection is folded at runtime, and it folds exactly one
      # thing: a trailing clitic, so `Nazi's` is looked up as `nazi`. Plurals are
      # NOT folded here — they are written into the asset by
      # `python -m vicary_build lexicon`, which drops any form an American bears
      # as a surname before emitting it, so all three front doors inherit the
      # behaviour from the same bytes instead of implementing it three times.
      def stop?(token)
        (Lists.active&.stop_words || stop_words).include?(fold(token))
      end

      # `token` as the stoplists are keyed: lower-cased, clitic and edge
      # punctuation off. Extracted so the two lookups cannot fold differently.
      def fold(token)
        strip(without_clitic(strip(token.downcase, ".,")), "'’")
      end

      # The phonetic spellings this document uses as words, to be read as
      # stops. Empty unless the document writes at least PHONETIC_REGISTER_MIN
      # distinct spellings in lower case. When it does, the spellings it writes
      # in lower case — the writer's own testimony that the token is a word to
      # them — less any it also capitalises mid-sentence, which is the opposite
      # testimony and wins.
      def phonetic_function_words(text, written_as_a_capital = Set.new)
        seen = Set.new
        each_match(text, PHONETIC_TOKEN) { |m| seen << m[0] }
        return Set.new if seen.size < PHONETIC_REGISTER_MIN

        Set.new(seen.reject { |w| written_as_a_capital.include?(w) })
      end

      # Whether a capital on `token` mid-sentence is a mistake rather than a
      # construction — the narrow half of the stoplist.
      #
      # The question {.capitalises_ordinary_words?} needs and {.stop?} does not
      # answer: every word here is a stop word, but a stop word may be a month, a
      # nationality or the noun in "Lincoln School", and English capitalises all
      # three correctly.
      def never_capitalised?(token)
        (Lists.active&.never_capitalised || never_capitalised).include?(fold(token))
      end

      # Words split on whitespace, the way Python's bare `str.split()` does.
      def words(text)
        Whitespace.split(text)
      end

      # Every {ANY_TOKEN} match in `text`, as Python's `findall` returns them.
      def any_tokens(text)
        text.scan(ANY_TOKEN)
      end

      # The first clause of `text` — the scan stops at terminal punctuation.
      def first_clause(text)
        text.split(/[.!?\n]/, -1)[0].to_s
      end

      # Whether `[start, finish)` overlaps any of `spans`.
      def overlaps?(spans, start, finish)
        spans.any? { |span_start, span_end| start < span_end && finish > span_start }
      end

      # ---------------------------------------------------------------------
      # Classification
      # ---------------------------------------------------------------------

      # The placeholder a candidate of this kind masks as.
      def placeholder_for(kind)
        %w[ORGANIZATION LOCATION].include?(kind) ? "{#{kind}}" : "{NAME}"
      end

      # Every tag the evidence supports for this span. Decides nothing.
      #
      # Separated from the decision on purpose: this reads evidence and
      # {PRECEDENCE} applies policy, so changing what we do about a collision is
      # an edit to a table rather than to a detector.
      #
      # `settlement` absent means the `LOCATION` tag is never reachable — the
      # behaviour before the tier existed, and the behaviour a caller that wires
      # no oracles still gets.
      def classify_tags(tokens, settlement = nil)
        # PERSON is unconditional: the span reached the table because it is
        # name-shaped, so the tag records that there is no evidence *beyond* the
        # shape. Making it unconditional is what makes the table total.
        tags = Set.new(["PERSON"])
        # No tokens is no evidence, which is what a bare PERSON tag already says.
        return tags if tokens.empty?

        tail = strip(tokens[-1].downcase, ".,")
        tags << "ORGANIZATION" if ORG_SUFFIXES.include?(tail)
        tags << "LOCATION" if !settlement.nil? && settlement.call(tokens.join(" "))
        # Multi-token only: a bare "Park" is a surname far more often than a
        # place.
        tags << "LANDMARK" if tokens.length > 1 && LANDMARK_SUFFIXES.include?(tail)
        tags
      end

      # The first row of {PRECEDENCE} this span carries the tag for.
      def resolve(tags)
        row = PRECEDENCE.find { |r| tags.include?(r.tag) }
        # Unreachable: PERSON is unconditional, so the last row always matches.
        raise "no precedence row matched #{tags.to_a.sort.join(',')}" if row.nil?

        row
      end

      # Which placeholder kind this span would mask as.
      #
      # The kind half of the table's verdict. A span the table *keeps* has no
      # placeholder, and types `NAME` here as an inert default — nothing reads
      # it, because the masking pass asks the same table for the verdict first.
      def classify(tokens, settlement = nil)
        resolve(classify_tags(tokens, settlement)).kind || "NAME"
      end

      # Whether `name` carries the `LANDMARK` tag — a suffix guess, no lookup.
      #
      # A tag, not a verdict. It says the span *looks* like a landmark, which is
      # all a word ending can say; whether that keeps the span is {PRECEDENCE}'s
      # call, and a settlement lookup outranks it.
      def public_landmark?(name)
        classify_tags(words(name)).include?("LANDMARK")
      end

      # Whether `token` is a capitalised everyday word many people bear as a surname.
      def an_everyday_surname?(token, small: true)
        word = fold(token)
        upper?(token[0, 1]) && !upper?(token) &&
          (EVERYDAY_SURNAMES.include?(word) || EVERYDAY_PLACE_SURNAMES.include?(word) ||
            (small && SMALL_WORD_SURNAMES.include?(word)))
      end

      # Whether the title at `index` makes the word after it a surname: "Mr. Long", but
      # not across a sentence end ("my Coach. Long days", "saw the Dr. He was nice"). A
      # full name always counts: "Dr. Will Smith".
      def titles_an_everyday_surname?(tokens, index, before)
        title = tokens[index]
        word = tokens[index + 1]
        bare = strip(title.downcase, ".,")
        return false if title.end_with?(".") && !TITLE_ABBREVIATIONS.include?(bare)
        return an_everyday_surname?(word) if index + 2 < tokens.length && !stop?(tokens[index + 2])
        return false if index.zero? && NOUN_TITLES.include?(bare) && DETERMINER_BEFORE.match?(before)

        an_everyday_surname?(word, small: !title.end_with?(".") || bare != "dr")
      end

      # Whether `title` ends a phrase instead of opening a name: "the dr. may", or the
      # street in "Oak Hill Dr. Young people" and "on Maple Dr. Back then".
      def titles_a_noun?(title, before)
        bare = strip(title.downcase, ".,")
        return true if NOUN_TITLES.include?(bare) && DETERMINER_BEFORE.match?(before)

        street = bare == "dr" ? STREET_BEFORE.match(before) : nil
        !street.nil? && (!street[1].nil? || !stop?(street[2]))
      end

      # The everyday-word surname right after `run`: "Young" in "Emma Young won".
      def everyday_surname_after(text, finish, run, given_name)
        word = NEXT_WORD_RE.match(text, finish)&.[](1)
        return nil if word.nil? || (upper?(run.last) && run.last.length > 2) || run.last.match?(/['’]s?\z/)

        head = fold(run.last)
        listed = given_name&.call(head) ? true : false
        return nil unless an_everyday_surname?(word, small: listed)

        listed || !a_common_lower_case_word?(head) ? word : nil
      end

      # Drop stoplisted tokens, splitting the span where one sits inside it.
      #
      # "MY BEST FRIEND DESHAWN PRITCHARD WOULD NEVER" is one match, because in
      # an all-caps sentence every token is capitalised. Trimming the edges is
      # not enough — the name is in the middle — so an interior stopword ends the
      # run and starts a new one.
      #
      # The exception is an honorific introducing a name. "Mrs" and "Dr" are in
      # the stoplist so that a bare "Mrs." cannot become a candidate on its own,
      # but "Mrs. Okonkwo" has to stay whole: masking only the surname leaves the
      # relationship and the surname's position in the text. The word it introduces
      # may be an everyday one: "Mr. Long", "Coach Young".
      #
      # `phonetic` is `phonetic_function_words` for the document: spellings read
      # as stop words here. Except a particle *inside* a run — "Maria de Cruz"
      # keeps its `de` however the rest of the document spells "the".
      def trim(tokens, phonetic = Set.new, before = "")
        runs = []
        current = []
        honorific_set = Lists.active&.honorific_set || HONORIFIC_SET
        tokens.each_with_index do |token, index|
          introduces_a_name =
            honorific_set.include?(strip(token.downcase, ".,")) &&
            index + 1 < tokens.length &&
            (!stop?(tokens[index + 1]) || titles_an_everyday_surname?(tokens, index, before))
          introduced = index.positive? && honorific_set.include?(strip(tokens[index - 1].downcase, ".,")) &&
                       titles_an_everyday_surname?(tokens, index - 1, before)
          spelled_stop = !phonetic.empty? && phonetic.include?(fold(token)) &&
                         !(index.positive? && index < tokens.length - 1 &&
                           PARTICLES.include?(token))
          if (stop?(token) || spelled_stop) && !introduces_a_name && !introduced
            unless current.empty?
              runs << current
              current = []
            end
            next
          end
          current << token
        end
        runs << current unless current.empty?
        runs
      end

      # ---------------------------------------------------------------------
      # Reading the document's own orthography
      # ---------------------------------------------------------------------

      # A lone capital that is a label or a letter, never an initial: glued to a
      # digit (`E9`, a quote label the word pattern used to cut at the digit) or
      # named as a letter by the word before it ({LETTER_NAMING_WORDS}). Only a
      # single character is ever released; `Jake2009` stays a candidate.
      def letter_not_a_name?(text, start, finish)
        return false unless finish - start == 1
        return true if finish < text.length && text[finish].match?(/[0-9]/)

        preceding = PRECEDING_WORD.match(text[0...start])
        !preceding.nil? && LETTER_NAMING_WORDS.include?(preceding[1].downcase)
      end

      # Offsets at which a sentence begins.
      #
      # A break directly behind a title abbreviation is not one — see
      # {TITLE_ABBREVIATIONS} for the leak that rule exists to close.
      def sentence_starts(text)
        out = Set.new
        keep = lambda do |finish|
          preceding = Candidates.trailing_word(text, finish)
          next if preceding && TITLE_ABBREVIATIONS.include?(preceding.downcase)

          out << finish
        end

        pos = 0
        while pos <= text.length && (m = SENTENCE_BREAK.match(text, pos))
          keep.call(m.begin(0) + m[0].length)
          if m[0].empty?
            # Empty match: Python retries a non-empty one here before moving on.
            again = SENTENCE_BREAK_NONEMPTY.match(text, m.begin(0))
            if again && again.begin(0) == m.begin(0)
              keep.call(again.end(0))
              pos = again.end(0)
            else
              pos = m.begin(0) + 1
            end
          else
            pos = m.end(0)
          end
        end
        out
      end

      # Character ranges of all-caps runs SHORTER than {ALLCAPS_RUN}.
      #
      # A long all-caps run is a writer who has stopped using case at all, and
      # the stoplist handles it. A one- or two-word run inside mixed-case prose
      # is emphasis — the informal register's italics — and it is where "SLAM",
      # "WHACK", "LAUGHTER" and "REDACT" came from on real student writing.
      #
      # Single-character tokens are excluded: "I" is upper-case for every writer,
      # and the initials in "J. R. Tolkien" are part of a name rather than a
      # shout.
      def emphasis_spans(text)
        runs = []
        current = []
        each_match(text, WORD_TOKEN) do |m|
          token = m[0]
          if token.length > 1 && upper?(token)
            current << [m.begin(0), m.begin(0) + token.length]
            next
          end
          unless current.empty?
            runs << current
            current = []
          end
        end
        runs << current unless current.empty?
        runs.select { |run| run.length < ALLCAPS_RUN }
            .map { |run| [run[0][0], run[-1][1]] }
      end

      # Character ranges of lines that are section headings, not prose.
      #
      # A heading is title-cased by convention, so **every capital in it is
      # orthographic** and none of it is testimony about any word. This replaces
      # a rule that read the same spans as emphasis, which the data does not
      # support: across the 27 un-scrubbed documents there was not one instance
      # of a writer capitalising an initial letter for emphasis. Emphasis in
      # student prose is ALL CAPS ("this is BULLSHIT") or mixed caps, and
      # {.emphasis_spans} already has it. What actually generates these spans is
      # layout — "Horses" on its own line, "Horse Families", "Breeds I Like", "My
      # Description of a Horse".
      #
      # Three conditions, all structural and none of them a word list:
      #
      # * short — under {HEADING_MAX_CHARS};
      # * no terminal punctuation — a heading is not a sentence;
      # * preceded by a blank line, or first in the document.
      #
      # The blank line is load-bearing rather than belt-and-braces. Body prose
      # here is hard-wrapped, so "The INternet as we know it today first" is a
      # short unpunctuated line too, and without the blank-line test it would
      # read as a heading and take a real name's evidence with it.
      def heading_spans(text)
        out = []
        offset = 0
        previous_blank = true # start of document counts
        # `-1` keeps the trailing empty field, so a document ending in a newline
        # advances the offset the same way one that does not.
        text.split("\n", -1).each do |line|
          stripped = Whitespace.strip(line)
          if !stripped.empty? &&
             stripped.length < HEADING_MAX_CHARS &&
             !".!?".include?(stripped[-1]) &&
             previous_blank
            out << [offset, offset + line.length]
          end
          previous_blank = stripped.empty?
          offset += line.length + 1
        end
        out
      end

      # Classify how this document's writer uses capitals. See {CONSISTENT} and
      # its siblings.
      #
      # Two independent readings, each taken from evidence the writer supplied
      # rather than inferred from what is missing.
      #
      # **Does it mark proper nouns?** Count mid-sentence capitals, excluding any
      # that fall inside a heading. Sentence-initial capitals are not counted at
      # all: a student who capitalises the start of each sentence but not the
      # names inside them is exactly the case the lowercase route exists for, and
      # counting those would suppress the route on them. The heading exclusion
      # brings this counter into line with {.mid_sentence_capitals}, which the
      # inconsistent band falls through to — the two channels were reading the
      # same evidence through different rules, which is a defect whatever the
      # threshold is. Its measured effect on the 27 documents is **none**: it
      # lowers five counts (`horses` 52 to 27 is the largest) and none of them
      # crosses the floor. It is a precision repair, not a fix, and is recorded
      # as one.
      #
      # **Does it drop standard capitals?** A bare lower-case "i" anywhere, or a
      # lower-case sentence opening. Both are the writer's own doing rather than
      # an inference from what is missing.
      #
      # **The rate is consulted on only one side of the floor, and that asymmetry
      # is the measurement, not an oversight.** Above the floor there is a
      # presence signal to weigh the drop side against, so the rate can say "26
      # marks and 3 dropped openings is a writer who typed three typos" — which
      # is `marching-to-his-own-beat`, an NWP anchor paper the boolean libelled.
      # Below the floor there is nothing to weigh it against, and applying it
      # there **costs a held-out name**: the `lowercase-writing` fixture frame
      # rides in two carrier essays, and in 20739 (one mid-sentence capital, one
      # lower-case opening in 59 sentences, no bare "i") a 1.7% drop rate demoted
      # a genuine lower-case-writing document to `silent`, withdrew the
      # permissive path, and leaked "terrence okonkwo". Held-out recall 28/28 to
      # 27/28 for one span of over-firing — the wrong direction for a tool whose
      # whole bias is over-redact rather than leak.
      #
      # So below the floor the document has given us one bit and it is taken
      # conservatively: any tell at all means `lowercase`. The cost of that is
      # `my-first-tooth-gone` staying on the permissive path when it is really a
      # capitaliser with nothing to capitalise — and that cost was measured at
      # **zero** spans, because its only candidate is "Boy" from the capitalised
      # route under either reading. A guard whose failing case costs nothing,
      # against a rate whose correction costs a name, is not a guard worth
      # having.
      #
      # @param headings spans whose capitals are orthographic because title case
      #   put them there. Passed in rather than computed so the arm that turns
      #   the heading rule off stays coherent — with it off, this reads headings
      #   as prose, exactly like every other consumer of that flag.
      def capitalisation_habit(text, headings = [])
        marks = 0
        each_match(text, MID_SENTENCE_CAP) do |m|
          # The lookbehind consumes nothing, so group 1 starts where the match
          # does — which is what the reference's `m.start(1)` resolves to too.
          marks += 1 unless overlaps?(headings, m.begin(0), m.begin(0) + m[0].length)
        end
        openings = each_match(text, LOWERCASE_SENTENCE_START).count
        # The bare "i" stays a boolean on both sides. It is the higher-precision
        # tell — 26 of the 27 un-scrubbed documents have none at all, and the one
        # that does has nine — so there is no noise for a rate to remove.
        bare_i = BARE_LOWERCASE_I.match?(text)

        if marks >= MARKS_PROPER_NOUNS_MIN
          sentences = each_match(text, SENTENCE_UNIT).count { |m| !Whitespace.blank?(m[0]) }
          habitual = openings.to_f / [1, sentences].max >= DROPS_CAPITALS_MIN_RATE
          return bare_i || habitual ? INCONSISTENT : CONSISTENT
        end
        bare_i || openings.positive? ? LOWERCASE : SILENT
      end

      # Whether the writer puts capitals on proper nouns at all.
      #
      # True for both `consistent` and `inconsistent`: an inconsistent writer who
      # capitalised "Vinny" and left "cousin" lower-case made a choice, and that
      # choice is testimony. It is the *absence* of a capital that means nothing
      # in a `lowercase` or `silent` document.
      def marks_proper_nouns?(habit)
        habit == CONSISTENT || habit == INCONSISTENT
      end

      # Whether the writer drops standard capitals as a habit.
      def drops_capitals?(habit)
        habit == INCONSISTENT || habit == LOWERCASE
      end

      # Lower-cased forms of every word this document capitalises mid-sentence.
      #
      # The document's own testimony about a particular word, which is the graded
      # version of {.capitalisation_habit}, and what its `inconsistent` state
      # falls through to. A writer who put a capital on "Cade" somewhere other
      # than a sentence start has told us "Cade" is a name in this document; one
      # who only ever writes "Eventually" after a full stop has told us nothing,
      # because orthography would have put that capital there anyway.
      #
      # An entirely upper-case token is excluded, and that exclusion is
      # load-bearing rather than tidy. Without it "SLAM" corroborates itself —
      # the token is its own mid-sentence capital — so every emphasis shout would
      # clear the bar the emphasis rule had just raised. A capital is testimony
      # only where the writer had a lower-case alternative and declined it.
      #
      # A heading is excluded for the same reason: it is title-cased, so its
      # non-initial capitals are orthographic too. Counting them let "The First
      # Horses" vouch for "Horses" as a name — the heading corroborating itself,
      # one line removed.
      def mid_sentence_capitals(text, starts, headings = [])
        document_casing(text, starts, headings, lower_case: false).written_as_a_capital
      end

      # Both halves of the document's casing testimony, from ONE pass over its
      # words.
      #
      # {.mid_sentence_capitals} and {.written_in_lower_case} ask opposite
      # questions of the same tokens — one reads the words a writer capitalised
      # where orthography would not have, the other the words they left
      # lower-case — and a token answers exactly one of them, because a word's
      # first character is either a capital or it is not. Run separately they
      # tokenised every document twice.
      #
      # That second tokenisation is what this exists to remove, and it is worth
      # a method rather than a comment: the pair was most of what the two
      # orthography channels added to the release latency gate.
      #
      # Each half is opt-in because each has a caller that does not want it. The
      # lower-case set is evidence only where the writer marks proper nouns at
      # all (see `lower_cased` in {.find_candidates}), and asking for a set that
      # will be discarded is the cost this method was written to avoid.
      def document_casing(text, starts = Set.new, headings = [], capitals: true, lower_case: true)
        capitalised = Set.new
        lowered = Set.new
        each_match(text, WORD_TOKEN) do |m|
          token = m[0]
          # A byte comparison rather than `token[0].match?(/[A-Z]/)`, which
          # allocated a one-character string and ran a regex for every word of
          # every document. Exact, not an approximation: {WORD_TOKEN}'s first
          # character is a LETTER; an ASCII one is a single byte, and
          # lower-case exactly when it is not upper-case — which is what splits
          # the two halves, at one test rather than two.
          first = token.getbyte(0)
          if first >= 97 ? first <= 122 : (first >= 0xC3 && token.match?(LOWER_CHAR))
            next unless lower_case

            # {.strip} copies the string whether or not it takes anything off,
            # and almost no word ends in an apostrophe. Same value either way —
            # a strip that removes nothing returns an equal string, and the set
            # holds values.
            #
            # Only the tail is worth testing. {.strip} works in from both ends,
            # and the head was just established to be a lower-case ASCII letter,
            # so the leading pass stops on the first character every time.
            lowered_token = token.downcase
            lowered_token = strip(lowered_token, "'’") if lowered_token.end_with?("'", "’")
            lowered << lowered_token
            next
          end
          next unless capitals
          next if starts.include?(m.begin(0))
          next if token.length > 1 && upper?(token)
          next if overlaps?(headings, m.begin(0), m.begin(0) + token.length)

          capitalised << strip(token.downcase, "'’")
        end
        DocumentCasing.new(capitalised, lowered)
      end

      # ---------------------------------------------------------------------
      # The sentence-initial guard
      # ---------------------------------------------------------------------

      # Whether this span rests on a capital that had to be there anyway.
      #
      # Three shapes are excluded, because each carries evidence beyond the
      # capital: a multi-token span ("Sadie Johnson") is a *shape*; an honorific
      # in front of the name is a relationship; and a capital in the middle of a
      # sentence is a choice the writer made rather than one orthography made for
      # them.
      #
      # A heading is the exception to the first of those. Title case capitalises
      # every word, so "Horse Families" is not a shape there — the second capital
      # is as orthographic as the first, and a multi-token span inside a heading
      # has no more evidence than a single-token one. So the multi-token
      # exemption does not apply inside a heading, and "My Brother Terrence
      # Okonkwo" as a heading is still caught: it needs the given-name tier
      # rather than its own capitals, which is exactly the bar every other
      # unevidenced capital has to clear.
      def capital_is_the_only_evidence?(tokens, start, starts, emphasis, headings = [])
        finish = start + tokens.join(" ").length
        in_heading = overlaps?(headings, start, finish)
        return false if tokens.length > 1 && !in_heading
        return true if in_heading
        return true if overlaps?(emphasis, start, finish)

        starts.include?(start)
      end

      # A second signal, for a span whose capital proves nothing on its own.
      #
      # Two channels: the document's own mid-sentence capitalisation of the word
      # (`written_as_a_capital`, from {.mid_sentence_capitals}), and the
      # given-name tier. `is_given` is passed in rather than defaulted so this is
      # only reachable on the path where an oracle exists.
      #
      # **The tier is read at a lower floor here than it is for generation**,
      # when the caller supplies `is_given_for_corroboration`. Absent, it
      # defaults to `is_given` and this behaves exactly as it did before the dial
      # existed. The two roles cost differently: a generation hit invents a span
      # out of lower-case prose, a corroboration hit can only restore one the
      # writer's own capital already proposed, and the shipped 1,800-birth knee
      # was measured against the first. **This is the only rule that reads the
      # lower floor** — the mid-sentence stray rule and the case-variance rule
      # both keep the generation floor, because the corpus that priced this
      # channel has zero true catches in the first one's suppressed set.
      #
      # ANY token counts, not just the first, and the heading rule is what made
      # that distinction load-bearing. Before it, this was only ever reached for
      # single-token spans, so "first token" and "any token" were the same thing.
      # A heading is title-cased, so a multi-token span inside one also arrives
      # here — and "My Brother Terrence Okonkwo" leads with an honorific, so
      # checking only the first token consulted "Brother" and leaked the name.
      def corroborated?(tokens, written_as_a_capital, is_given,
                        is_given_for_corroboration = nil)
        vouches = is_given_for_corroboration || is_given
        # Both channels see the same stripped token, and the strip set is `.,'’`
        # rather than the `'’` {.mid_sentence_capitals} folds with. That
        # asymmetry is deliberate and was a defect once: the capital channel
        # stripped `.,'’` and the given-name channel got the raw token, so a name
        # against a closing quote — "words like 'Terrence'", which the candidate
        # pattern hands over as `Terrence'` because an apostrophe is a name
        # character — asked the tier about `Terrence'` and was told no.
        tokens.each do |token|
          stripped = strip(token.downcase, ".,'’")
          return true if written_as_a_capital.include?(stripped) || vouches.call(stripped)

          # ...and again with the possessive off. "Terrence's" at a sentence
          # start is the shape this is for: the writer capitalised "Terrence"
          # elsewhere in the document, which is testimony about the name, and the
          # `'s` is not part of it. Without this the document's own capital
          # cannot vouch for its own possessive, so the span is suppressed and
          # the name ships.
          #
          # The gazetteer's given-name tier folds possessives itself, so the
          # shipped arm already behaved this way through channel two and nothing
          # changes for it. What the fold buys is the *first* channel, which had
          # no such normalisation, and independence from an oracle contract
          # nobody wrote down.
          #
          # Strictly additive: it can turn a false into a true and never the
          # reverse, so it can only reduce suppression, never increase it.
          folded = without_clitic(stripped)
          if folded != stripped &&
             (written_as_a_capital.include?(folded) || vouches.call(folded))
            return true
          end
        end
        false
      end

      # Drop a lone capital on a word this same document also writes lower-case.
      #
      # The third of the capital-discounting rules, and the only one that needs
      # neither a position nor a list. {.suppressed_as_an_unevidenced_capital?}
      # asks whether orthography required the capital;
      # {.suppressed_as_a_stray_mid_sentence_capital?} asks whether the writer
      # is a sloppy capitaliser in general. This asks the narrowest question of
      # the three and the one with the best evidence behind it: did the writer,
      # in this document, write this exact word as a word? If they did, a
      # capital elsewhere on the same letters is not testimony about a name.
      #
      # The given-name tier still rescues, exactly as it does in
      # {.corroborated?}, and it is the reason this is safe to run outside the
      # stray-capital gate. `Bill` in a document that also writes "bill"
      # survives on the tier; `Summer`, `Space`, `Love` and `Fight` do not.
      #
      # Measured on the 56-paper NWP corpus as a post-hoc arm over the recorded
      # spans: +7 false positives recovered, 0 public entities, 0 PII lost, and
      # it is the only free arm that moves papers-damaged-for-nothing on its own
      # (23 -> 20).
      # +run+ less its leading and trailing words the document also writes lower-case.
      def without_lower_cased_edges(run, lower_cased)
        lowered = ->(token) { lower_cased.include?(strip(token.downcase, ".,'’")) }
        lo = 0
        hi = run.length
        lo += 1 while lo < hi && lowered.call(run[lo])
        hi -= 1 while hi > lo && lowered.call(run[hi - 1])
        run[lo...hi]
      end

      # A span inside a heading that no relation ("my sister") ties to the writer's
      # life. Title case pulls the relation into the run ("Sister Hope"), so each
      # word's suffix of the span is asked, not just the span.
      def in_a_heading_unrelated?(text, start, finish, headings)
        return false unless overlaps?(headings, start, finish)

        word_starts = [start] + (start...finish).select { |i| text[i] == " " }.map { |i| i + 1 }
        word_starts.none? { |s| names_someone_in_the_writers_life?(text, s, finish) }
      end

      def suppressed_as_a_word_the_writer_also_writes_lower_case?(tokens, lower_cased, is_given,
                                                                  in_a_heading = false)
        return false unless tokens.length == 1

        stripped = strip(tokens[0].downcase, ".,'’")
        return false unless lower_cased.include?(stripped)
        # Title case put the capital there, so the writer's lower-case use outweighs the tier.
        return true if in_a_heading
        return false if is_given.call(stripped)

        folded = without_clitic(stripped)
        !(folded != stripped && is_given.call(folded))
      end

      # The sentence-initial guard: drop a span whose only evidence is a capital
      # that orthography required, unless a second channel vouches for it.
      #
      # The two halves are separate methods because they answer separate
      # questions — "is the capital all we have?" and "is there anything else?" —
      # and this is the conjunction {.find_candidates} applies.
      #
      # **Requiring a second signal is only sound when there is a second signal
      # to require.** Without a given-name list the document's own capitalisation
      # is the sole channel, and a name mentioned once at a sentence start is
      # then genuinely indistinguishable from "Eventually" — so the no-oracle arm
      # keeps its recall-maximal, precision-minimal character rather than
      # becoming quietly stricter. That is why the caller reaches this only when
      # an oracle was passed, and why this takes `is_given` rather than treating
      # its absence as permissive.
      #
      # Measured on real prose: 133 occurrences over 101 distinct spans
      # suppressed, 99 of the 101 correctly — about 98% precise. The two it gets
      # wrong are names written once, at a sentence start, that no tier knows.
      # **Do not "fix" it**; the tier feeding it was the defect, and that was
      # addressed in 0.1.0 by adding SSA births to the given-name tier.
      def suppressed_as_an_unevidenced_capital?(tokens, start, starts, emphasis, headings,
                                                written_as_a_capital, is_given,
                                                is_given_for_corroboration = nil)
        capital_is_the_only_evidence?(tokens, start, starts, emphasis, headings) &&
          !corroborated?(tokens, written_as_a_capital, is_given,
                         is_given_for_corroboration)
      end

      # A lone sentence-initial capital, outside emphasis, that {.leads_a_clause?}
      # or that a first-person contact frame ties to the writer ("Minfong is my best
      # friend", "Minfong and I"), and that the document never writes lower-case. A
      # heading does not exempt it: the lower-case verb shows the line is not in
      # title case, so its first capital is a sentence start's.
      def subject_of_a_clause?(run, start, finish, text, starts, emphasis)
        run.length == 1 && starts.include?(start) &&
          !common_lower_case_word?(run[0]) &&
          !overlaps?(emphasis, start, finish) &&
          (leads_a_clause?(text, finish) ||
           (run[0].length > 1 && !run[0].downcase.end_with?("ly") && # "Thirdly, my friend"
            names_someone_the_writer_knows?(text, start, finish))) &&
          !written_lower_case_elsewhere?(text, run[0])
      end

      # Whether English writes `word` lower case far more often than capitalised
      # mid-sentence, per the measured `common_lower_case_words` lexicon.
      # "Laughter", "Will" and "Hope" are; "Don" and "Bob" are not.
      def common_lower_case_word?(word)
        Candidates.common_lower_case.include?(Sources.without_possessive(word).downcase)
      end

      # Whether `text` also writes `word` as a lower-case word: "Laughter played a
      # big role" in an essay about laughter. Read whatever the writer's habit,
      # since it only ever leaves a capital as dropped as it was before.
      def written_lower_case_elsewhere?(text, word)
        lowered = Sources.without_possessive(word.downcase)
        return false unless text.include?(lowered)

        lower_tokens(text).any? { |w, _, _| Sources.without_possessive(w) == lowered }
      end

      # Whether the span ending at `finish` is followed by a verb a person does:
      # "Horus said", "Zorvath always finishes". Such a capital is the subject of
      # its sentence, which a name is far more often than an ordinary word, so a
      # sentence-initial capital here is masked unless something vouches for it
      # (a title, a genre word, the sources) rather than dropped as orthography.
      def leads_a_clause?(text, finish)
        match = FOLLOWING_WORDS.match(text, finish)
        return false if match.nil?

        first = match[1]
        second = match[2]
        return true if CLAUSE_VERBS.include?(first)

        !second.nil? && CLAUSE_VERBS.include?(second) &&
          (CLAUSE_ADVERBS.include?(first) || (first.end_with?("ly") && first.length > 3))
      end

      # Whether this document capitalises words that cannot be names.
      #
      # Counts mid-sentence capitals landing on the **never-capitalised** half of
      # the stoplist, which is a narrower question than {.stop?} answers and the
      # reason that list is a file of its own.
      #
      # It used to read the whole stoplist, and that was wrong in a way no
      # threshold fixes. The stoplist carries months, weekdays, honorifics,
      # nationalities, religions and ordinary nouns — `English` is on it because
      # a 34-word paper by an English-language learner had the word masked — and
      # every one of those is *correctly* capitalised. A document writing "in
      # July" tripped this having told us nothing, which suppressed `Alvarez` in
      # "We stayed with the Alvarez family in July."
      #
      # Unlike `marks_proper_nouns?`, which counts every mid-sentence capital and
      # therefore counts the names too, this cannot be satisfied by a document
      # that simply names a lot of people. Headings are excluded because title
      # case capitalises every word in one.
      #
      # Two channels. The stray-capital channel needs a
      # mid-sentence capital to land on a hand-curated list, so it can only ever
      # speak about words someone thought to curate. The second channel —
      # {.capitalises_inside_a_word?} — needs no list, because a capital in the
      # middle of a word is not a shape English produces under any rule.
      #
      # Measured on the 56-paper NWP corpus: the curated channel fires on 10
      # papers, the interior channel on 12 (14 counting headings, which it does
      # count), they overlap on 7, and 5 papers are reached by the interior
      # channel alone.
      def capitalises_ordinary_words?(text, headings = [])
        count = 0
        each_match(text, MID_SENTENCE_CAP) do |m|
          word = m[1]
          next unless never_capitalised?(word)

          start = m.begin(1)
          finish = start + word.length
          next if headings.any? { |h_start, h_end| start < h_end && finish > h_start }

          count += 1
        end
        return true if count >= STRAY_CAPITALS_MIN

        capitalises_inside_a_word?(text)
      end

      # A capital in a non-initial position that no name form explains.
      #
      # Four exemptions, and each one is a real name shape rather than a hedge:
      # all-caps pieces (`BILL` is a writer who stopped using case, a different
      # defect with a different rule), apostrophes and hyphens split (`O'Brien`
      # and `Jean-Luc` are two initial capitals — see {PIECE}), particles (see
      # {INTERIOR_CAPITAL_PREFIXES}), and single characters (`T.V` splits to `T`
      # and `V`; an initial has no interior).
      #
      # What survives is `ChoaCh`, `PoSitive`, `grandParints`, `surPise` —
      # orthographic noise, and unlike a mid-sentence capital it cannot be
      # confused with correct English, because correct English has no such form.
      def interior_capital?(word)
        word.scan(PIECE).each do |piece|
          next if piece.length < 2 || !piece.match?(/\A[#{LETTER}]+\z/o) || upper?(piece)

          lowered = piece.downcase
          start = 1
          INTERIOR_CAPITAL_PREFIXES.each do |prefix|
            next unless lowered.start_with?(prefix) && piece.length > prefix.length &&
                        piece[prefix.length].match?(UPPER_CHAR)

            start = [start, prefix.length + 1].max
          end
          return true if piece[start..].to_s.match?(UPPER_CHAR)
        end
        false
      end

      # Whether this document puts a capital in the middle of a word.
      #
      # Headings are NOT excluded here, and that is a departure with a reason.
      # Everywhere else a heading's capitals are discounted because title case
      # put them there. Title case does not put a capital in the *middle* of a
      # word, so the argument does not transfer — and excluding headings anyway
      # costs signal that is measured rather than hypothetical: on the 56-paper
      # NWP corpus 14 papers carry an interior capital and 2 of them (`SPecial`,
      # `AFter`) carry it only inside a heading.
      #
      # The scan is driven off {INTERIOR_CAP_HINT} rather than run over every
      # word token, which is a filter and not a change of answer — see that
      # pattern. Each hit names a capital and the walk reaches the word carrying
      # it; the hit need not be interior itself (`'ChoaCh'` hints at its own
      # first letter), so the WHOLE token is handed over rather than the
      # position being judged here.
      def capitalises_inside_a_word?(text)
        pos = 0
        while (hint = INTERIOR_CAP_HINT.match(text, pos))
          capital = hint.begin(0) + 1
          boundary = text.rindex(NOT_WORD_CHARACTER, capital - 1)
          # A word begins on a letter, so a run of leading apostrophes or
          # hyphens the walk crossed belongs to no word — `'Abc` tokenises to
          # `Abc`. The capital is itself a letter, so this never runs past it.
          start = text.index(WORD_FIRST_CHARACTER, boundary.nil? ? 0 : boundary + 1)
          stop = text.index(NOT_WORD_CHARACTER, capital + 1) || text.length
          return true if interior_capital?(text[start...stop])

          # Past the whole word: it has just been read in full, so a second
          # capital inside it would ask the same question again.
          pos = stop
        end
        false
      end

      # Lower-cased forms of every word this document writes with a lower-case
      # initial.
      #
      # The mirror of {.mid_sentence_capitals}: the same scan read for the
      # opposite testimony. That method records the words a document capitalises
      # where orthography would not have and reads them as evidence those words
      # are names; this records the words the writer themself also wrote as
      # words.
      #
      # Case-insensitively *equal*, not merely similar — no plural fold, no edit
      # distance, no stem. The evidence is the writer's own hand on the same
      # letters, which is what keeps the rule free of any imported collision: it
      # consults no list, so it cannot inherit one's mistakes.
      def written_in_lower_case(text)
        document_casing(text, capitals: false).written_in_lower_case
      end

      # The mid-sentence guard: drop a lone capital a sloppy capitaliser chose.
      #
      # The mirror of {.suppressed_as_an_unevidenced_capital?}, and it exists
      # because that rule guards the smaller hole. A sentence-initial capital is
      # orthographically required, so it proves nothing — that is the rule
      # already there, and on the NWP corpus it is **4 of 66** false-positive
      # spans. A *mid-sentence* capital was taken as sufficient evidence on its
      # own, and that is **41 of 66**.
      #
      # So a mid-sentence capital stops being self-sufficient, but **only in a
      # document that has shown its capitals are unreliable** — see
      # {.capitalises_ordinary_words?}. In every other document nothing changes.
      #
      # Two channels can still keep the span, and the document's own
      # capitalisation is deliberately not one of them: `written_as_a_capital`
      # *is* the mid-sentence capital, so consulting it here would be the span
      # vouching for itself. What is left is evidence from outside the document —
      # the given-name tier, and a first-person relation in the local context
      # ("my friend Cade"), which is testimony that the token names a person
      # whatever its case.
      #
      # **The measured weakness, which is an equity exposure and not just a
      # coverage one.** Of the true catches this leaves intact on the NWP corpus,
      # three — `Amy`, `Barry`, `Whitney` — survive on the given-name tier alone.
      # Given-name coverage is systematically thinner for less common and
      # non-Anglo names, so the population this rule is most likely to leak is
      # not a random sample of children.
      def suppressed_as_a_stray_mid_sentence_capital?(tokens, start, finish, text, starts,
                                                      is_given)
        return false unless tokens.length == 1
        # A sentence-initial capital belongs to the other rule, which already
        # consults a channel this one must not.
        return false if starts.any? { |s| s <= start && start <= s + 2 }

        stripped = strip(tokens[0].downcase, ".,'’")
        return false if is_given.call(stripped)

        folded = without_clitic(stripped)
        return false if folded != stripped && is_given.call(folded)

        !names_someone_in_the_writers_life?(text, start, finish)
      end

      # ---------------------------------------------------------------------
      # Titles, and the relations that override them
      # ---------------------------------------------------------------------

      # Character ranges covered by a work title or a fictional character name.
      #
      # Runs against the raw text *before* candidate generation, longest match
      # first, and the ranges it returns are protected exactly like an upstream
      # anonymization marker. That ordering is the whole point: the notability
      # oracle cannot save a title, because generation never hands it one. "To
      # Kill a Mockingbird" is split by the stoplisted "a" into two candidates,
      # and no lookup on either half recovers the book.
      #
      # Matches do not overlap — once a span is claimed the scan resumes after it
      # — so "The Lion King" cannot also match a shorter title inside itself.
      #
      # The 8-token limit is a named limit, not an oversight: the tier's longest
      # entry is 36 tokens, but scanning that far costs 36 lookups per token
      # position for titles nobody writes in an essay. 8 covers "To Kill a
      # Mockingbird"; "The Curious Incident of the Dog in the Night-Time" is 10
      # and is NOT matched.
      #
      # @param is_prefix answers "does some title start with these folded
      #   tokens?" and is the automaton this scan walks. It doubles as the
      #   first-token prefilter, since a length-1 prefix *is* a title head.
      #   Supplied, the walk stops as soon as no title can still be reached — one
      #   or two tokens on ordinary prose, against the eight-lookup worst case
      #   the length-descending scan paid at every position whose first word
      #   happens to head some title ("the", "a", "my"). Absent, every length up
      #   to {TITLE_MAX_TOKENS} is tried and the result is identical; only the
      #   cost differs.
      # @param requires_capital in a document that capitalises its proper nouns,
      #   a title's first word is capitalised too. Requiring that skips almost
      #   every position in ordinary prose. Documents that do NOT capitalise are
      #   scanned at every position, because there the case carries nothing.
      def find_title_spans(text, is_title, is_prefix = nil, requires_capital: false)
        tokens = each_match(text, ANY_TOKEN).map do |m|
          [m.begin(0), m.begin(0) + m[0].length, m[0].downcase.gsub(CURLY_APOSTROPHE, "'")]
        end
        spans = []
        index = 0
        while index < tokens.length
          head_start, head_end, = tokens[index]
          if requires_capital && !text[head_start].match?(UPPER_CHAR)
            index += 1
            next
          end
          longest = 0
          longest_end = head_end
          key = ""
          limit = [TITLE_MAX_TOKENS, tokens.length - index].min
          (1..limit).each do |length|
            _, token_end, token_key = tokens[index + length - 1]
            key = length == 1 ? token_key : "#{key} #{token_key}"
            # Multi-token only: "It" and "Up" must not make ordinary words
            # permanently notable.
            if length > 1 && is_title.call(text[head_start...token_end])
              longest = length
              longest_end = token_end
            end
            break if !is_prefix.nil? && !is_prefix.call(key)
          end
          spans << [head_start, longest_end] if longest.positive?
          index += longest.positive? ? longest : 1
        end
        spans
      end

      # Whether the local context marks this surname as personal, not public.
      #
      # Checked only for a bare surname the document has otherwise *established*
      # as a public figure's, and it is the one signal that can separate the two
      # readings of "Robinson" in a document containing "Jackie Robinson": the
      # neighbour carries an appositive about the writer's own life, and the
      # ballplayer does not.
      #
      # Looks after the span for an appositive or relative clause, and before it
      # for a possessive introduction ("my neighbour Robinson"). Both sides
      # matter — English puts the relation either place — and neither reaches
      # past one clause.
      def names_someone_in_the_writers_life?(text, start, finish)
        after = text[finish, RELATION_WINDOW].to_s.downcase
        before = text[[0, start - RELATION_WINDOW].max...start].to_s.downcase
        return true if writer_meets?(before, after)

        # After: only an appositive or relative clause counts. A new sentence
        # does not, so the scan stops at terminal punctuation. `before` is NOT
        # clipped the same way — the reference scans the whole leading window.
        [first_clause(after), before].each do |window|
          return true if PROXIMITY_CUES.any? { |cue| window.include?(cue) }
          return true if any_tokens(window).any? { |token| RELATION_CUES.include?(token) }
        end
        false
      end

      # Whether a relation-led title span is really the writer naming somebody.
      #
      # "My Cousin Vinny is my favorite movie" and "My cousin Vinny Delgado came
      # over that summer" fold to the same lookup key, and the tier keeps both.
      # The difference is one the writer supplied: a title is title-cased, so its
      # relation word carries a capital, and a sentence about a relative does
      # not.
      #
      # That is the same evidence the heading rule reads and the same evidence
      # rule 1 of the capitalisation rules reads — the document's own
      # orthography, not a guess about intent. Callers gate this on
      # {.marks_proper_nouns?}, because in a document that capitalises nothing
      # the absent capital is not testimony about anything. An INCONSISTENT
      # writer passes that gate: they put a capital on "Vinny" and left "cousin"
      # lower-case, and that is a choice rather than an absence.
      #
      # The cost of being wrong is a student who writes "my cousin vinny is my
      # favorite movie" losing the film to a placeholder inbound. The cost of the
      # other error is a cousin's name reaching a third-party model.
      def title_is_the_writers_own_relation?(text, start, finish)
        span = text[start...finish].to_s
        return false unless TITLE_LEADS_WITH_RELATION.match?(span.downcase)

        # Everything after the leading possessive: "Cousin Vinny" in the title,
        # "cousin Vinny" in the sentence. The relation word is the one that
        # differs.
        any_tokens(span)[1, 2].to_a.any? { |token| lower?(token) }
      end

      # Whether the span alone proves the writer used capitals and skipped one.
      #
      # The document-level gate on {.title_is_the_writers_own_relation?} costs a
      # leak on the shortest documents. `marks_proper_nouns?` needs two
      # capitalised names *somewhere else* to be true, and "My cousin Vinny came
      # over that summer and never left." has none — the only other capital is
      # sentence-initial. So the refusal switched off, the 1992 film kept the
      # span, and the cousin's name shipped. Measured, not supposed: adding one
      # unrelated name ("the Alvarez family") to the same sentence flips the
      # document tell and the same cousin masks correctly. A leak that depends on
      # how much *else* the student wrote is a leak.
      #
      # What this reads instead is confined to the span, so it needs no document:
      #
      #     My Cousin Vinny   -- every token capitalised; the film. Already
      #                          excluded by title_is_the_writers_own_relation?.
      #     My cousin Vinny   -- the name carries a capital and the relation word
      #                          does not. MIXED: the writer uses capitals, and
      #                          chose not to put one on "cousin". A relative.
      #     my cousin vinny   -- nothing carries a capital. Not mixed, and the
      #                          document gate above applies in full.
      #
      # The trailing token is the test rather than "any token", because the
      # leading possessive is sentence-initial in every frame this shape occurs
      # in, and a sentence-initial capital is orthography, not evidence.
      def relation_led_title_is_internally_mixed?(text, start, finish)
        tokens = any_tokens(text[start...finish].to_s)
        return false if tokens.length < 2

        last = tokens[-1]
        initial = last[0, 1]
        # Python's `[:1].isupper()`; the character is an ASCII letter by
        # construction.
        starts_upper = !initial.empty? && initial == initial.upcase
        starts_upper && tokens[1, 2].to_a.any? { |token| lower?(token) }
      end

      # False only when NOT_A_LITERARY_CUE cannot match +text+: dotless ı and dotted İ
      # are the letters an /i "i" matches that downcase does not turn into one.
      def may_hold_a_non_cue?(text)
        lowered = text.downcase
        lowered.include?("ı") || lowered.include?("̇") || NON_CUE_WORDS.any? { |word| lowered.include?(word) }
      end

      # +window+ as a count of words (any finite number, rounded), or nil for the whole text.
      def check_literary_cue_window(window)
        return nil if window.nil?

        Sources.round_setting("literary_cue_window", window, 0, nil,
                              "a finite number that rounds to 0 or more, or nil")
      end

      # +level+ folded to one of {PLACE_KEEP_LEVELS}, or ArgumentError.
      def check_place_of_birth_keep(level)
        valid = PLACE_KEEP_LEVELS.join(", ")
        unless level.is_a?(String)
          raise ArgumentError, "place_of_birth_keep must be a string, one of #{valid}; got #{level.class}"
        end

        folded = level.downcase
        raise ArgumentError, "place_of_birth_keep #{level.inspect} is not one of #{valid}" unless PLACE_KEEP_LEVELS.include?(folded)

        folded
      end

      # The lexicon keys (lower case, `_` between words) a cue keeps at +level+.
      def place_keep_names(level)
        @place_keep_names ||= begin
          countries = Lexicon.load(Lexicon::PLACE_COUNTRIES)
          {
            "none" => Set.new,
            "country" => countries,
            "state" => countries | Lexicon.load(Lexicon::PLACE_US_CA),
          }
        end
        @place_keep_names.fetch(level)
      end

      # True when what follows +place+ says it is a city, not the division it is named like.
      def place_reads_as_a_city?(text, place)
        rest = text[place.end, 80] || ""
        return true if rest.match?(PLACE_THEN_TOWN)

        m = PLACE_THEN_DIVISION.match(rest)
        return false if m.nil? || !rest.start_with?(",")

        divisions = first_level_divisions
        # The longest prefix that names a division ("Savannah, Georgia" counts though
        # Georgia is also a country); a country alone after it ("Ohio, USA") does not.
        words = m[1].split(" ")
        words.length.downto(1).any? { |n| divisions.include?(place_keep_key(words.first(n).join(" "))) }
      end

      # How a place's text is looked up in {place_keep_names}.
      def place_keep_key(text)
        text.downcase.tr("\u2019", "'").tr(" ", "_")
      end

      # Whether a first-person relation is syntactically attached to this name.
      #
      # The strict sibling of {.names_someone_in_the_writers_life?}, and strict
      # for a measured reason. That method scans a window for any relation cue,
      # which is right for a bare surname the document itself established — but
      # applied to the title tier it refuses six of the seven curriculum
      # characters it must keep, because characters are *described by* their
      # relations: Atticus Finch is a father, Peter Parker lives with his aunt,
      # Tom Sawyer talks his friends into whitewashing a fence. A relation noun
      # in the window is therefore no evidence at all about a work title.
      #
      # Two things separate "My neighbor Alice Adams" from those. The relation is
      # **first-person** — the writer's own — and it is **attached** to the name,
      # either immediately before it or inside the appositive immediately after
      # it. Both are required. First person alone keeps "I read Harry Potter with
      # my little brother"; attachment alone keeps "Atticus Finch, a father
      # who…".
      #
      # The error costs are asymmetric and that is what makes the rule affordable
      # at all: a title hit overridden wrongly over-redacts a book the student
      # wrote about, which the inbound placeholder absorbs; a title hit honoured
      # wrongly ships a classmate's name to a third-party model.
      # Whether the lower-cased context puts the writer in contact with this person.
      def writer_meets?(before, after)
        WRITER_CONTACTS_BEFORE.match?(before) ||
          PEER_INTRODUCED_BEFORE.match?(before) ||
          PERSON_CONTACTS_WRITER_AFTER.match?(after)
      end

      # Whether a superlative, buddy, classmate or neighbour frame ties the name to
      # the writer; `before` and `after` are the lower-cased text either side of it.
      def more_contact_frames?(before, after)
        MORE_BEFORE.match?(before) || MORE_AFTER.match?(after)
      end

      # The lower-cased text of the name's sentence either side of it.
      def sentence_around(text, start, finish)
        left = text[[0, start - RELATION_WINDOW].max...start].to_s.split(/[.!?\n]/, -1).last.to_s.downcase
        right = text[finish, RELATION_WINDOW].to_s.split(/[.!?\n]/, 2).first.to_s.downcase
        [left, right]
      end

      # Whether the name's own sentence, the name excluded, says it is a public one.
      def public_cue?(text, start, finish)
        left, right = sentence_around(text, start, finish)
        return true if PUBLIC_CUE.match?(left) || PUBLIC_CUE.match?(right)
        return true if READ_BEFORE.match?(left) || READ_BY.match?(left)
        return true if MET_BEFORE.match?(left) && MET_ONCE.match?(right)

        CITED_AS.match?(left) && CITED_VERB.match?(right)
      end

      # Whether the name's sentence has the writer's life in it and no sign the name
      # is public: when a `full_name`-tier notable is masked as a namesake.
      def puts_the_writer_beside_an_uncued_name?(text, start, finish)
        left, right = sentence_around(text, start, finish)
        sentence = "#{left} #{right}"
        (any_tokens(sentence).any? { |t| FIRST_PERSON.include?(t) } || WRITERS_LIFE.match?(sentence)) &&
          !public_cue?(text, start, finish)
      end

      # Whether the name's sentence is only a relative's praise: "My dad says X was good".
      def relatives_praise?(text, start, finish)
        left, right = sentence_around(text, start, finish)
        RELATIVE_SAYS.match?(left) && WAS_PRAISED.match?(right)
      end

      # Whether a one-word famous name sits in a sentence about the writer's home or
      # school. "I" alone is not enough: "I admire Gandhi" is an essay about Gandhi.
      # A `place` must also be used as a person: "my cousin lives in Georgia" keeps.
      def puts_a_short_name_in_the_writers_life?(text, start, finish, place: false)
        left, right = sentence_around(text, start, finish)
        WRITERS_LIFE.match?("#{left} #{right}") &&
          !READ_OR_VISITED.match?(left) && !READ_OR_VISITED.match?(right) &&
          !(place && WHERE_BEFORE.match?(left)) &&
          !public_cue?(text, start, finish)
      end

      # Both identity frames spell "name" or "contact"; the include? skips their unanchored scans.
      def identity_frame_before?(before, text, start, finish)
        return false unless before.include?("name") || before.include?("contact")
        PERSON_FIELD_BEFORE.match?(before) ||
          (NAMED_AS_BEFORE.match?(before) && puts_the_writer_beside_an_uncued_name?(text, start, finish))
      end

      def names_someone_the_writer_knows?(text, start, finish)
        before = text[[0, start - RELATION_WINDOW].max...start].to_s.downcase
        after = text[finish, RELATION_WINDOW].to_s.downcase
        return true if RELATION_ATTACHED_BEFORE.match?(before)
        # Anchored at the start of the window by the pattern's own `\A`, which is
        # what the reference's `match` rather than `search` carries.
        return true if RELATION_ATTACHED_AFTER.match?(after)
        return true if writer_meets?(before, after)
        return true if COORDINATED_BEFORE.match?(before) || COORDINATED_AFTER.match?(after)
        return true if more_contact_frames?(before, after)
        # An identity frame outranks fame: the sentence says who this person is to the writer.
        return true if identity_frame_before?(before, text, start, finish)

        # The relation expressed as distance — "Alice Adams, who lives two doors
        # down from us". Same attachment requirement (the clause is the
        # appositive that follows the name), plus a first-person pronoun, because
        # "two doors down" on its own says nothing about whose street it is.
        if Whitespace.strip(after).start_with?(",")
          clause = first_clause(after)
          if PROXIMITY_CUES.any? { |cue| clause.include?(cue) } &&
             any_tokens(clause).any? { |token| FIRST_PERSON.include?(token) }
            return true
          end
        end
        false
      end

      # Whether the words around this mention say it is a place, and it owns nothing.
      def in_a_place_frame?(text, candidate)
        return false if candidate.text.end_with?("'s", "’s") ||
                        ["'s", "’s"].include?(text[candidate.end, 2])

        before = text[[0, candidate.start - LANDMARK_BEFORE_REACH].max...candidate.start]
        LANDMARK_PLACE_BEFORE.match?(before) || LANDMARK_PLACE_AFTER.match?(text, candidate.end)
      end

      # Whether the words around this mention fit only a person.
      def in_a_person_frame?(text, candidate)
        return false if LANDMARK_STAFF_AFTER.match?(text, candidate.end)

        before = text[[0, candidate.start - LANDMARK_BEFORE_REACH].max...candidate.start]
        LANDMARK_PERSON_BEFORE.match?(before) ||
          (LANDMARK_PERSON_AFTER.match?(text, candidate.end) && !LANDMARK_OBJECT_BEFORE.match?(before))
      end

      # `candidate`, or only its head where its last word is no surname: "Lincoln High",
      # "China August". `keeps` says which names stay readable on their own.
      def without_an_everyday_ending(text, candidate, keeps, given_name = nil, settlement = nil)
        head, space, last = candidate.text.rpartition(" ")
        return candidate if space.empty? || !an_everyday_surname?(last) || keeps.call(candidate.text)

        parts = surname_tokens(head)
        return candidate if (Lists.active&.honorific_set || HONORIFIC_SET).include?(parts.first)
        return candidate unless keeps.call(head) || settlement&.call(head)
        return candidate if in_a_person_frame?(text, candidate) ||
                            (EVERYDAY_SURNAMES.include?(fold(last)) && given_name&.call(parts.last))

        Candidate.new(head, candidate.start, candidate.start + head.length, classify(words(head), settlement))
      end

      # Whether a landmark-shaped `name` ("Priya Park", "Mr. Lake") is a person here.
      def landmark_shaped_person?(text, name, mentions, given_name = nil, known = nil)
        parts = surname_tokens(name)
        return false if parts.length < 2 || !SURNAME_LANDMARKS.include?(parts.last)
        listed = Lists.active&.words_before_a_landmark || words_before_a_landmark
        heads = parts[0...-1]
        if (Lists.active&.honorific_set || HONORIFIC_SET).include?(parts.first)
          # "Chief Mountain", "Sister Falls": some titles name places too.
          return !listed.include?(heads.last) || mentions.none? { |c| in_a_place_frame?(text, c) }
        end
        return true if mentions.any? { |c| in_a_person_frame?(text, c) }
        return false if given_name.nil? || listed.include?(heads.last)
        # "Yosemite Park": a first word that is famous, a town or an ordinary word names the place.
        return false if !heads.all? { |w| w.length == 1 || given_name.call(w) } &&
                        heads.any? { |w| common_lower_case_word?(w) || stop?(w) || known&.call(w) }

        mentions.none? { |c| in_a_place_frame?(text, c) }
      end

      # ---------------------------------------------------------------------
      # Corroboration
      # ---------------------------------------------------------------------

      # Lower-cased tokens of `name` with the possessive tail removed.
      #
      # "Wright’s" and "Wright" must fold together or corroboration reaches the
      # citation form of the name and not the one literary analysis actually
      # writes — on the un-scrubbed corpus the possessive was 10 of the 27 masked
      # "Wright" spans, so this is most of the effect rather than an edge case.
      def surname_tokens(name)
        folded = name.gsub(CURLY_APOSTROPHE, "'").downcase
        out = []
        Whitespace.split(folded).each do |raw|
          token = strip(raw, ".,;:!?'\"")
          token = token[0...-2] if token.end_with?("'s") && token.length > 3
          out << token unless token.empty?
        end
        out
      end

      # `name` as a corroboration key, or nil if it is not a bare form.
      #
      # A bare surname is one token, or a particle-led run ("van Gogh", "de
      # Beauvoir") where every token but the last is a particle. Anything else —
      # "Coach Wright", "Priya Wright" — is a *different* candidate that happens
      # to share a surname, and must not be reached by another name's
      # corroboration.
      def bare_surname_key(name)
        tokens = surname_tokens(name)
        return nil if tokens.empty?
        return tokens[0] if tokens.length == 1
        return tokens.join(" ") if tokens.length <= 3 && tokens[0...-1].all? { |t| PARTICLE_SET.include?(t) }

        nil
      end

      # The bare surface forms a writer may substitute for `name` later on.
      #
      # `"Richard Wright"` yields `["wright"]`; `"Vincent van Gogh"` yields
      # `["gogh", "van gogh"]`. The bare *first* name is never a form, for the
      # same reason the builder refuses to emit one: a first name is the
      # commonest private surface form in student prose, and corroborating it
      # would make one notable full name keep every "Terrence" in the document.
      #
      # Returns `[]` for a single-token name — a mononym corroborates nothing,
      # because it is already the bare form.
      def surname_forms(name)
        tokens = surname_tokens(name)
        return [] if tokens.length < 2

        forms = [tokens[-1]]
        if PARTICLE_SET.include?(tokens[-2])
          forms << tokens[-2..].join(" ")
          forms << tokens[-3..].join(" ") if tokens.length >= 3 && PARTICLE_SET.include?(tokens[-3])
        end
        forms
      end

      # Whether `name` may establish a surname, given the two oracle shapes a
      # caller might have. Factored out because {.corroborated_surnames} and
      # {.established_name_tokens} apply the identical three-way test and the two
      # drifting apart is a silent asymmetry between the inbound and outbound
      # paths.
      def establishes?(name, notable, lowered_keep, tier = nil)
        # A name the assignment prompt supplied. Topical by construction, and the
        # prompt naming "Richard Wright" is the same evidence as the essay naming
        # him — arguably better, since it is not the student's writing.
        return true if lowered_keep.include?(name.downcase)
        return tier.call(name) == CORROBORATING_TIER unless tier.nil?

        notable.call(name) && !public_landmark?(name)
      end

      # Surnames this document has already established belong to a public figure.
      #
      # The observation is narrow and it is free: if a document writes "Richard
      # Wright" somewhere, and the gazetteer keeps "Richard Wright", then a bare
      # "Wright" elsewhere in *that document* is that person. Literary-analysis
      # convention makes this the dominant shape of the problem — a student names
      # the author once and writes the surname for the rest of the essay. On the
      # 27 un-scrubbed student essays the shipped arm masked "Wright" or
      # "Wright's" 27 times in a single document that also contained "Richard
      # Wright's".
      #
      # What it deliberately cannot do: corroborate from a name the gazetteer
      # does *not* keep. A student's own "Terrence Okonkwo" establishes nothing,
      # so bare "Okonkwo" still redacts.
      #
      # @param tier restricts corroboration to human full names, see
      #   {CORROBORATING_TIER}. Strongly recommended: without it a kept *place*
      #   can license a surname, which is a measured defect and not a
      #   hypothetical one. Absent, landmark-shaped names are excluded as a
      #   partial substitute and the rest of the place tier is not.
      #
      # @param refuse an optional callable over a Candidate; with a tier, a full name it
      #   refuses does not vouch for its surname (a namesake sentence masks it).
      def corroborated_surnames(candidates, notable, keep = Set.new, tier = nil, refuse = nil)
        lowered_keep = Set.new(keep.map(&:downcase))
        out = Set.new
        candidates.each do |candidate|
          name = candidate.text
          next if words(name).length < 2

          if !lowered_keep.include?(name.downcase) && !tier.nil?
            # `notable` and `refuse` too: a full name the fame dial or a namesake
            # sentence masks must not vouch for its bare surname elsewhere.
            next if tier.call(name) != CORROBORATING_TIER || !notable.call(name) ||
                    (!refuse.nil? && refuse.call(candidate))
          else
            next unless establishes?(name, notable, lowered_keep, tier)
          end

          surname_forms(name).each { |form| out << form }
        end
        out
      end

      # Every bare token of every notable full name `text` establishes.
      #
      # `"Narciso Rodriguez's memoir"` yields `{"narciso", "rodriguez"}`. The
      # **first** name is included, which is exactly what {.surname_forms}
      # refuses to do, so the difference has to be justified rather than assumed.
      #
      # {.surname_forms} is for the INBOUND pass, over prose a student wrote,
      # where a bare first name is the commonest private surface form there is.
      # That argument does not survive the trip to the outbound pass, and the
      # reason is structural rather than a judgement call: **outbound text was
      # generated from already-redacted input.** A classmate named Narciso was
      # masked on the way in, so the model never saw the token and cannot have
      # written it back. The only "Narciso" that can appear in feedback about
      # this essay is the one the essay kept.
      #
      # That is conditional on the pipeline shape — inbound first, outbound over
      # text derived only from the inbound result. A host that redacts outbound
      # text from some *other* source must not feed it this set.
      #
      # Only multi-token names contribute. A mononym is already the bare form and
      # establishes nothing new.
      def established_name_tokens(text, notable, keep = Set.new, tier = nil)
        lowered_keep = Set.new(keep.map(&:downcase))
        out = Set.new
        find_candidates(text).each do |candidate|
          name = candidate.text
          next if words(name).length < 2
          next unless establishes?(name, notable, lowered_keep, tier)

          surname_tokens(name).each do |token|
            out << token if token.length > 1 && !PARTICLE_SET.include?(token)
          end
        end
        out
      end

      # ---------------------------------------------------------------------
      # Generation
      # ---------------------------------------------------------------------

      # Names written in lowercase, seeded on the gazetteer's given-name tier.
      #
      # A given-name hit says "a person is being named", which inbound means
      # redact. But a hit on its own is not enough to fire on, and this is the
      # whole design problem: plenty of common given names are also ordinary
      # English words — hope, grace, mark, rose, art, may — so a single lowercase
      # hit in prose is indistinguishable from prose. Firing on one token would
      # put the given-name tier's 10,469 entries directly into the over-firing
      # number.
      #
      # So a span has to reach a second adjacent token that is not stoplisted,
      # which is the given-name-plus-surname shape ("terrence okonkwo"), with one
      # exception. In a document with no capitalisation signal (`corroborate` is nil)
      # a lone token stands when English does not write it lower case: it is in
      # neither `common_lower_case_words` nor the measured
      # `name_words_written_lower_case` ("grace", "mark", "rose"), and it is not a
      # month. "help from elias" masks; "i had hope that day" still emits nothing. A
      # possessive seed ("sherry's") is always lone, masked without its suffix.
      #
      # Adjacency is strict: only whitespace may sit between two tokens of one
      # span. "terrence, my cousin" therefore stops at the comma and drops to one
      # token. The span reaches exactly one token past the seed — a surname — and
      # a third only across a name particle ("maria de cruz"). Reaching two
      # ordinary tokens masks "terrence okonkwo showed" out of "then terrence
      # okonkwo showed up", because the stoplist is a few hundred words and
      # English is not.
      #
      # A seed sitting directly after a determiner is dropped: see {DETERMINERS}.
      # That is where most of the remaining over-firing lives, and it is
      # structural rather than a word list.
      #
      # @param corroborate how {.capitalisation_habit} participates without being
      #   a kill switch. In a document that marks its proper nouns with capitals
      #   a lowercase token is weak evidence, so the seed must additionally
      #   appear *capitalised mid-sentence somewhere in the same document* — the
      #   writer's own testimony that this particular word is a name they
      #   sometimes slip on. Passing nil means the document supplies no
      #   capitalisation signal, and the seed stands on the given-name tier
      #   alone.
      def find_lowercase_candidates(text, is_given, protected_span, corroborate = nil,
                                    settlement = nil, phonetic = Set.new)
        tokens = lower_tokens(text)
        # Resolved once: this loop asks it of every lowercase word in the essay.
        stop_set = Lists.active&.stop_words || stop_words
        out = []
        index = 0
        while index < tokens.length
          word, start, = tokens[index]
          # A possessive seed ("sherry's little brother") is its own whole span.
          base = Sources.without_possessive(word)
          possessive = base != word
          # A phonetic spelling may not SEED a span ("sai ai smel"), but may
          # still be the token a real seed reaches ("jeni sai") — see the
          # reference.
          if stop_set.include?(fold(word)) || phonetic.include?(word) || !is_given.call(base)
            index += 1
            next
          end
          # A contraction cut by an odd apostrophe ("don\x92t", "don'{username_1}") is no name.
          tail = text[tokens[index][2], 2].to_s
          if (["'", "\u2019"].include?(word[-1]) && !tail.empty? && !tail[0].match?(PYTHON_SPACE) &&
              !LONE_NAME_FOLLOWERS.include?(tail[0])) ||
             (["\u0092", "`"].include?(tail[0]) && tail[1].to_s.match?(/\A\p{Alpha}\z/))
            index += 1
            next
          end
          if index.positive? && DETERMINERS.include?(tokens[index - 1][0])
            # Only a directly-adjacent determiner counts. "the day terrence
            # arrived" must stay reachable, and punctuation between the two means
            # they are not one noun phrase.
            preceding = text[tokens[index - 1][2]...start]
            if !preceding.empty? && Whitespace.blank?(preceding)
              index += 1
              next
            end
          end
          # A word straight after a subject pronoun is its verb ("i love music"), not a name.
          if index.positive? && SUBJECT_PRONOUNS.include?(tokens[index - 1][0])
            between = text[tokens[index - 1][2]...start]
            if !between.empty? && Whitespace.blank?(between)
              index += 1
              next
            end
          end
          reach = index
          while !possessive && reach + 1 < tokens.length
            break if reach > index && !PARTICLE_SET.include?(tokens[reach][0])

            next_word, next_start, = tokens[reach + 1]
            gap = text[tokens[reach][2]...next_start]
            break if gap.empty? || !Whitespace.blank?(gap) || next_word.length < 2 || stop_set.include?(fold(next_word))

            reach += 1
          end
          # A span may not end on a particle: "maria de," is the name plus a
          # fragment of the next clause, and masking the fragment is a visible
          # defect on the outbound path.
          reach -= 1 while reach > index && PARTICLE_SET.include?(tokens[reach][0])
          span_end = possessive ? start + base.length : tokens[reach][2]
          # A lone given name ("help from elias") stands only where the document gives
          # no capitalisation signal and English does not write the word lowercase.
          folded = fold(base)
          after = text[span_end, 1].to_s
          lone = reach == index && corroborate.nil? && folded.length >= 3 &&
                 !common_lower_case.include?(folded) && !Candidates.name_words_lower_case.include?(folded) &&
                 !MONTHS.include?(folded) && !Candidates.place_lexicon_words.include?(folded) &&
                 (after.empty? || after.match?(PYTHON_SPACE) || LONE_NAME_FOLLOWERS.include?(after) ||
                  possessive) &&
                 !(index.positive? && PLACE_PREFIXES_LC.include?(fold(tokens[index - 1][0])))
          if (reach - index + 1 < LOWERCASE_MIN_TOKENS && !lone) || protected_span.call(start, span_end)
            index += 1
            next
          end
          # Corroboration is asked of the WHOLE span, not of its first token, and
          # it is asked here rather than before `reach` is known because the span's
          # extent is what decides which tokens may vouch for it.
          #
          # Checking only the given name is what leaked "terrence okonkwo" out of a
          # persuade-20 carrier essay. That document is INCONSISTENT, so this route
          # runs with corroboration required; it capitalises "Okonkwo" mid-sentence
          # and never writes "Terrence" at all, so the one token consulted was the
          # one the writer happened not to capitalise — while the surname of the
          # same person sat in the same document as exactly the evidence being
          # asked for. {.corroborated?} already settled this question the other way
          # ("ANY token counts, not just the first"); this channel simply never
          # adopted it.
          if !corroborate.nil? && (index..reach).none? { |i| corroborate.include?(strip(tokens[i][0], "'’")) }
            index += 1
            next
          end
          joined = text[start...span_end]
          out << Candidate.new(joined, start, span_end, classify(words(joined), settlement))
          index = reach + 1
        end
        out
      end

      # A title abbreviation and the word it introduces, the title in any case.
      # With a period every title in the set counts; without one only `mr` and
      # `mrs`, because a bare `ms` or `dr` is as often "ms paint" or "dr" for drive.
      TITLED_WORD_RE = /\b(?:(?:mrs|mr|ms|dr|prof)\.[ \t]+|(?:mrs|mr)[ \t]+)([#{LETTER}][#{LETTER}'’]*(?:-[#{LETTER}][#{LETTER}'’]*)*)/i

      # A surname written in lowercase behind a title: "mr. kowalski". The
      # lowercase route seeds on the given-name tier, so a surname alone never
      # reaches it, and the capitalised route needs the capital the writer left
      # off. A title is the one place the word after it is a name whatever its
      # case, so the span is the title and that one word. A stop word or a single
      # letter after the title is skipped.
      # A lowercase word no dictionary or stop list holds, so it reads as a name.
      def lowercase_place_word?(word)
        folded = fold(word)
        folded.length >= 2 && !(Lists.active&.stop_words || stop_words).include?(folded) &&
          !common_lower_case.include?(folded) && !MONTHS.include?(folded)
      end

      # Which of a cue's lowercase words are the place, as a [first, last+1] word range.
      #
      # Before the cue the place ends the run ("we moved, but boise is my hometown"), so
      # the range is read from the right; after it the place opens the run.
      def lowercase_place_span(words, trailing)
        good = words.map { |w| lowercase_place_word?(w) }
        if trailing
          good = good.each_with_index.map { |g, i| g && !PLACE_OBJECT_VERBS_LC.include?(fold(words[i])) }
          return nil unless good[-1]

          first = words.length - 1
          first -= 1 while first.positive? && (good[first - 1] || PLACE_PREFIXES_LC.include?(fold(words[first - 1])))
          # A prefix may lead a place, not stand alone at its edge.
          first += 1 while first < words.length - 1 && !good[first]
          return [first, words.length]
        end
        first = !good[0] && words.length > 1 && PLACE_PREFIXES_LC.include?(fold(words[0])) ? 1 : 0
        last = first
        last += 1 while last < words.length && good[last]
        last > first ? [0, last] : nil
      end

      # The first-level divisions (states, provinces), read once: a per-call read cost 4 ms an essay.
      def first_level_divisions
        @first_level_divisions ||= Lexicon.load(Lexicon::PLACE_FIRST_LEVEL)
      end

      # The key of each division's first word: a run whose first word is none of them names none.
      def division_first_words(divisions)
        @division_first_words ||= {}.compare_by_identity
        @division_first_words[divisions] ||= divisions.to_set { |d| d.split("_").first.to_s }
      end

      # The longest leading words of +run+ that name a first-level division, if any.
      def division_opening(run, divisions)
        after = run.split(" ")
        return nil if after.empty? || !division_first_words(divisions).include?(place_keep_key(after.first))

        after.length.downto(1).map { |n| after.first(n).join(" ") }.find { |d| divisions.include?(place_keep_key(d)) }
      end

      # The division +run+ opens with, unless a postal code or a common word ("al", "me").
      def division_named(run, divisions)
        named = division_opening(run, divisions)
        return nil if named.nil? || named.length < 3 || (Lists.active&.stop_words || stop_words).include?(named) ||
                      (!named.include?(" ") && Candidates.a_common_lower_case_word?(named))

        named
      end

      # +text+ lowered the way an ignore-case match folds it (ß, ſ, K, ligatures), so a word
      # an ignore-case match spells is in the copy as written.
      def folded_for_gates(text)
        text.ascii_only? ? text.downcase : text.downcase(:fold)
      end

      # False only when PLACE_TRAIL_FRAME cannot match: each alternative's words.
      def place_trail_possible?(folded)
        folded.include?("born") ||
          ((folded.include?("home") || folded.include?("birth")) && folded.match?(MY_HOME_OR_BIRTH)) ||
          (folded.include?("where") && (folded.include?("life") || folded.include?("lives") ||
                                        folded.match?(IT_ALL_BEGAN)))
      end

      def place_cue_word?(lowered)
        PLACE_CUE_WORDS_LC.any? { |w| lowered.include?(w) } ||
          (lowered.include?(" from") && lowered.match?(PLACE_CUE_FROM_LC))
      end

      # False only when no PLACE_CUE_HEAD alternative can match.
      def place_cue_possible?(folded)
        return true if folded.include?("born") || folded.include?("eyes") ||
                       PLACE_CUE_LITERALS.any? { |rx, words| words.any? { |w| folded.include?(w) } && folded.match?(rx) }

        at = folded.index("from")
        while at
          before = folded[0, at].sub(/ +\z/, "")
          before = before[0...-"originally".length].sub(/ +\z/, "") if before.end_with?("originally")
          return true if before.end_with?(*BEFORE_FROM)

          at = folded.index("from", at + 4)
        end
        false
      end

      # False only when no SURNAME_CUE alternative can match: each needs one of these.
      def surname_cue_possible?(lowered)
        %w[maiden born married].any? { |w| lowered.include?(w) } ||
          (lowered.include?("first") && %w[mom mother mum].any? { |w| lowered.include?(w) }) ||
          SURNAME_CUE_LITERALS.any? { |rx| lowered.match?(rx) }
      end

      # Every lowercase town written before its state or province, as LOCATION candidates.
      def lowercase_city_divisions(text)
        return [] unless text.include?(", ")

        divisions = first_level_divisions
        return [] unless each_match(text, AFTER_COMMA_LC).any? { |m| division_named(m[1], divisions) }

        out = []
        each_match(text, CITY_DIVISION_LC) do |m|
          next if division_named(m[2], divisions).nil? ||
                  !sentence_text(text, m.begin(0), m.end(0)).match?(FIRST_PERSON_LC)

          words = m[1].split(/ /, -1)
          tail = words.length > 1 && TOWN_TAILS_LC.include?(fold(words[-1]))
          span = lowercase_place_span(tail ? words[0...-1] : words, true)
          next if span.nil?

          start = m.begin(1) + words[0...span[0]].sum { |w| w.length + 1 }
          finish = tail ? m.end(1) : start + words[span[0]...span[1]].join(" ").length
          out << Candidate.new(text[start...finish], start, finish, "LOCATION")
        end
        out
      end

      # Every place a first-person birth or origin cue names, as LOCATION candidates.
      #
      # A place written in lowercase is read too, a word at a time (see
      # {.lowercase_place_word?}), so "i was born in a tiny town" masks nothing.
      # A lowercase town before its state needs no cue ({.lowercase_city_divisions}).
      def cued_places(text)
        lowered = text.downcase
        return lowercase_city_divisions(text) + sentence_scoped_places(text) unless place_cue_word?(lowered)

        out = lowercase_city_divisions(text) + sentence_scoped_places(text)
        folded = folded_for_gates(text)
        trails = place_trail_possible?(folded) && PLACE_TRAIL_FRAME.match?(text)
        cues = place_cue_possible?(folded) && PLACE_CUE_HEAD_ANY.match?(text)
        born = text.include?("orn")
        [PLACE_CUE, PLACE_TRAIL, PLACE_BORN_LEAD].each do |rx|
          next if (rx.equal?(PLACE_TRAIL) && !trails) || (rx.equal?(PLACE_CUE) && !cues) ||
                  (rx.equal?(PLACE_BORN_LEAD) && !born)

          each_match(text, rx) do |m|
            next if MONTHS.include?(m[1].downcase)
            next if rx.equal?(PLACE_TRAIL) && no_trail_place?(m[1])

            out << Candidate.new(m[1], m.begin(1), m.end(1), "LOCATION")
          end
        end
        [[PLACE_CUE_LC, false], [PLACE_TRAIL_LC, true], [PLACE_BORN_LEAD_LC, false]].each do |rx, trailing|
          next if (trailing && !trails) || (rx.equal?(PLACE_CUE_LC) && !cues) ||
                  (rx.equal?(PLACE_BORN_LEAD_LC) && !born)

          each_match(text, rx) do |m|
            words = m[1].split(/ /, -1)
            span = lowercase_place_span(words, trailing)
            next if span.nil?

            start = m.begin(1) + words[0...span[0]].sum { |w| w.length + 1 }
            finish = start + words[span[0]...span[1]].join(" ").length
            out << Candidate.new(text[start...finish], start, finish, "LOCATION")
          end
        end
        # A sentence-scoped rule may restate a cue's own find ("Toledo is the town where I was born").
        out.uniq { |c| [c.start, c.end] }
      end

      # Places a sentence ties to the writer from further off than a cue's own frame.
      def sentence_scoped_places(text)
        out = []
        [[PLACE_GONE_TO, WHERE_BORN_LATER, WHERE_BORN_LATER],
         [PLACE_IS_A_TOWN, FIRST_PERSON_LC, PLACE_TOWN_FRAME]].each do |rx, needs, frame|
          # Each frame's own words must be somewhere in the text before its scan can match.
          next unless (if frame.equal?(PLACE_TOWN_FRAME)
                         text.include?("town") || text.include?("city") || text.include?("village")
                       else
                         text.downcase.include?("born")
                       end) && frame.match?(text)

          each_match(text, rx) do |m|
            sentence = sentence_text(text, m.begin(0), m.end(0))
            next unless needs.match?(needs.equal?(FIRST_PERSON_LC) ? sentence.downcase : sentence)
            next if rx.equal?(PLACE_GONE_TO) &&
                    !text[0, m.end(1) + sentence.length].match?(WHERE_BORN_LATER, m.end(1))

            run = m[1]
            if run[0].match?(/\p{Lu}/)
              next if MONTHS.include?(run.downcase) || no_trail_place?(run)

              out << Candidate.new(run, m.begin(1), m.end(1), "LOCATION")
              next
            end
            words = run.split(/ /, -1)
            span = lowercase_place_span(words, rx.equal?(PLACE_IS_A_TOWN))
            next if span.nil?

            start = m.begin(1) + words[0...span[0]].sum { |w| w.length + 1 }
            finish = start + words[span[0]...span[1]].join(" ").length
            out << Candidate.new(text[start...finish], start, finish, "LOCATION")
          end
        end
        out
      end

      # Whether a trailing cue's one-word run is a pronoun or a common word ("This", "Mom").
      def no_trail_place?(run)
        !run.include?(" ") && (NOT_A_TRAIL_PLACE.include?(run.downcase) ||
                               Candidates.a_common_lower_case_word?(run.downcase))
      end

      # Whether a cue's lower-case +word+ reads as a surname, not an English word.
      def cued_surname?(word)
        folded = fold(word)
        !(stop?(word) || common_lower_case.include?(folded) || SURNAME_NOT_WORDS.include?(folded))
      end

      # Every surname a maiden-name or last-name cue declares, as NAME candidates.
      def cued_surnames(text)
        out = []
        lowered = text.downcase
        folded = folded_for_gates(text)
        # Each scan's cue words must be somewhere in the text before the scan can match.
        contextual = if %w[mom mother mum mama grandma marri wedding maiden].any? { |w| folded.include?(w) } &&
                        MOTHER_OR_MARRIAGE.match?(text)
                       [SURNAME_CUE_IN_CONTEXT, BORN_A_SURNAME].flat_map { |rx| each_match(text, rx).to_a }.select do |m|
                         MOTHER_OR_MARRIAGE.match?(sentence_text(text, m.begin(0), m.end(0)))
                       end
                     else
                       []
                     end
        # Each alternative's own words: "maiden" before a colon, "family", "married", or a mother's name.
        strong = if (text.include?("aiden") && text.include?(":")) || text.include?("family") ||
                    lowered.include?("married") || lowered.match?(SURNAME_STRONG_MOTHERS)
                   each_match(text, SURNAME_STRONG).to_a
                 else
                   []
                 end
        cued = if SURNAME_CUE_WORDS.any? { |w| lowered.include?(w) } && surname_cue_possible?(lowered)
                 each_match(text, SURNAME_CUE).to_a
               else
                 []
               end
        [*strong, *cued, *contextual].each do |m|
          group = m.captures.index { |c| !c.nil? } + 1
          start = m.begin(group)
          finish = m.end(group)
          if m.regexp.equal?(SURNAME_STRONG)
            folded = fold(m[group])
            next if (Lists.active&.stop_words || stop_words).include?(folded) || SURNAME_NOT_WORDS.include?(folded)
          elsif !text[start].match?(/\A\p{Lu}\z/)
            finish = start + m[group].split(/ /, -1).first.length
            next unless cued_surname?(text[start...finish])
          elsif BEFORE_A_ROLE.match?(m[0]) && !cued_surname?(m[group])
            next
          end
          out << Candidate.new(text[start...finish], start, finish, "NAME") unless out.any? { |f| f.start == start && f.end == finish }
        end
        maiden_slot_surnames(text).each do |c|
          out << c unless out.any? { |f| f.start <= c.start && c.end <= f.end }
        end
        out
      end

      # Every surname a maiden-name cue governs, beside it, after it or in its answer turn.
      def maiden_slot_surnames(text)
        lowered = text.downcase
        return [] unless lowered.include?("maiden") || lowered.include?("at birth")

        found = []
        MAIDEN_SLOT.each do |rx|
          each_match(text, rx).each do |m|
            start = m.begin(1)
            finish = m.end(1)
            word = text[start...finish]
            folded = fold(word)
            next if folded.length < 2 || never_capitalised?(word) || MAIDEN_SLOT_NOT_NAMES.include?(folded) ||
                    %w[maiden name].include?(folded) || MAIDEN_SLOT_DESCRIBES.match?(text, finish)

            found << Candidate.new(word, start, finish, "NAME") unless found.any? { |f| f.start == start && f.end == finish }
          end
        end
        found
      end

      # A form field that holds a person's name, written with capitals: "Parent/Guardian: Juan
      # Antonio Iribarren". The value's capitals are forced after a label, so no corroboration is
      # owed; a field names someone in the writer's life, so a namesake is masked too.
      NAME_LABEL = Regexp.new(
        "(?:\\A|(?<=[\n.!?])[ \t]*)[ \t]*(?:[A-Z][a-z]*[ /]+){0,3}?" \
        "(?:Name|Guardian|Parent|Mother|Father|Contact|Members?|Partners?)[ \t]*:[ \t]*" \
        "(#{SURNAME_WORD}(?: (?!#{SURNAME_WORD}[ \t]*:)#{SURNAME_WORD}){0,3})" \
        "(?![#{LETTER}])",
      )

      # Every capitalised name a form's person label holds, as NAME candidates. A title is no
      # name: a run holding a stop word ("Name: The Giver") is skipped.
      def labelled_names(text)
        return [] unless text.include?(":") &&
                         %w[Name Guardian Parent Mother Father Contact Member Partner].any? { |w| text.include?(w) }

        each_match(text, NAME_LABEL).filter_map do |m|
          next if m[1].split(" ", -1).any? { |w| stop?(w) }

          Candidate.new(m[1], m.begin(1), m.end(1), "NAME")
        end
      end

      # The sentence holding text[start...finish]: from the last terminator before to the next.
      def sentence_text(text, start, finish)
        head = ".!?\n".each_char.map { |c| text[0...start].rindex(c) || -1 }.max + 1
        tails = ".!?\n".each_char.filter_map { |c| text.index(c, finish) }
        text[head...(tails.empty? ? text.length : tails.min)]
      end

      def find_titled_lowercase_candidates(text, protected_span, settlement = nil)
        out = []
        each_match(text, TITLED_WORD_RE) do |m|
          word = m[1]
          start = m.begin(0)
          stop = start + m[0].length
          everyday = an_everyday_surname?(word.capitalize, small: false) &&
                     !titles_a_noun?(words(m[0]).first, text[[start - 40, 0].max...start])
          next if word.length < 2 || (stop?(word.downcase) && !everyday) || protected_span.call(start, stop)

          out << Candidate.new(m[0], start, stop, classify(words(m[0]), settlement))
        end
        out
      end

      # The contact frames that hold up on lowercase text, without a capital to help.
      # Besides the shared frames: the writer after the name ("x and i", "x told me"),
      # a line of dialogue's speaker ('"wait up!" yelled x'), "do you know x?" and
      # "playing with x". A relation or kin frame also needs the next word not to be a
      # verb's object, and a relation a comma on either side of the name.
      def frames_a_lowercase_name?(text, start, finish)
        before = text[[0, start - RELATION_WINDOW].max...start].to_s.downcase
        after = text[finish, RELATION_WINDOW].to_s.downcase
        word = fold((text[start...finish].split(/ /, -1).first || ""))
        if VOCATIVE_BEFORE.match?(before) && [",", "!"].include?(after[0, 1]) &&
           Whitespace.split(text[start...finish].downcase).none? { |w| (w = fold(w)) && (NOT_ADDRESSED.include?(w) || PUBLICATION.match?(w)) }
          return true
        end
        kin = KIN_BEFORE_LC.match(before)
        if !kin.nil? && !POSSESSED_NOUN.include?(word)
          rest = after.sub(/\A#{WS}+/, "")
          nxt = LOWER_TOKEN.match(rest)
          nxt = nil unless !nxt.nil? && nxt.begin(0).zero?
          if (kin[1] && rest.start_with?(")")) ||
             (text[start...finish].strip.include?(" ") && /\A(?: and |[,.;!?]|(?=\n?\z))/.match?(after)) ||
             (after[0, 1] == " " && !nxt.nil? && AFTER_A_NAME.include?(nxt[0]) &&
              (AUXILIARIES.include?(nxt[0]) || !word.end_with?("s", "ed", "ing")))
            return true
          end
        end
        return true if PREDICATE_NAMES_BEFORE.match?(before) && !NOT_A_PREDICATE_NAME.include?(word) &&
                       /\A#{WS}*(?:[,.!?;]|\z|#{WS}+and#{WS})/.match?(after)
        return true if ROLE_PAIR_BEFORE.match?(before) && after.start_with?(" and ")
        return true if LABEL_BEFORE_LC.match?(before) && /\A[ \t]*(?:[\n;,.]|(?=\n?\z))/.match?(after)
        # The identity frames of names_someone_the_writer_knows?, closed by punctuation.
        return true if /\A#{WS}*(?:[\n;,.!?()]|(?=\n?\z))/.match?(after) &&
                       (identity_frame_before?(before, text, start, finish) ||
                        (before.include?(":") && PERSON_FIELD_VALUE_BEFORE.match?(before)))

        called = CALLED_BEFORE.match(before)
        return true if (called && CALLED_PERSON.match?(before[0, called.begin(0)])) ||
                       (CHOSEN_BEFORE.match?(before) &&
                        /\A[ \t]*(?:[\n;,.!?(]|(?=\n?\z)|as#{WS}|and#{WS})/.match?(after))

        if HEARSAY_BEFORE.match?(before) && after[0, 1] == " "
          hear = LOWER_TOKEN.match(after.sub(/\A#{WS}+/, ""))
          return true if hear && hear.begin(0).zero? && AUXILIARIES.include?(hear[0])
        end
        return true if OPPONENT_BEFORE.match?(before) && /\A (?:at|in) /.match?(after)
        return true if writer_meets?(before, after) || COORDINATED_BEFORE.match?(before) ||
                       more_contact_frames?(before, after) || LOWERCASE_PEER_BEFORE.match?(before) ||
                       (LOWERCASE_PEER_AFTER.match?(after) && SUBJECT_OR_COMPANION_SLOT.match?(before)) ||
                       (ASKED_ABOUT_BEFORE.match?(before) && after.lstrip.start_with?("?"))

        relation = RELATION_ATTACHED_BEFORE.match(before)
        # "my friend, x," but not "my friends face," (a plural relation is a possessive).
        return true if relation && after.start_with?(",") && !relation[0].rstrip.end_with?("s")

        return false unless KIN_TITLE_BEFORE.match?(before[[before.length - 16, 0].max..]) ||
                            (relation && relation[0].include?(","))

        following = LOWER_TOKEN.match(Whitespace.strip(after))
        # "my aunt libni's the best": the 's is the name's own, so "the" is no verb's object.
        return true if following.nil? || !following.begin(0).zero? || text[start...finish].end_with?("'s", "\u2019s")

        !AFTER_A_VERB.include?(following[0])
      end

      # The letters PRECEDING_WORD finds at the end of `before`, read backwards: a search for
      # that pattern tries every letter in it, this walk costs the word's length.
      def preceding_word(before)
        finish = before.length
        finish -= 1 while finish.positive? && before[finish - 1].match?(SPACE_OR_QUOTE_CHAR)
        start = finish
        start -= 1 while start.positive? && before[start - 1].match?(LETTER_ONE_CHAR)
        start < finish ? before[start...finish] : nil
      end

      # A name written in lowercase where a first-person contact frame points at it:
      # "my buddy libni", "grandma yochana kalita". The frame is the evidence, so the
      # span needs no given-name seed. One or two adjacent words, the two-word reading
      # first; a span right after a determiner is a common noun, and a first word in
      # "-ly" an adverb unless `given_name` knows it. `corroborate` is the lowercase
      # route's.
      def find_framed_lowercase_candidates(text, protected_span, settlement = nil, corroborate = nil,
                                           given_name = nil)
        # U+0092 is a cp1252 apostrophe decoded as Latin-1; swapped one-for-one, so
        # offsets still index `text`.
        source = text.gsub("\u0092", "'")
        # A span is kept only with a word of `corroborate` in it, so a text holding none has none.
        return [] if !corroborate.nil? && corroborate.none? { |w| source.include?(w) }

        tokens = lower_tokens(source)
        stop_set = Lists.active&.stop_words || stop_words
        seen = {} # an essay repeats most of its words
        plain = lambda do |word|
          seen.fetch(word) do
            folded = fold(word)
            seen[word] = folded.length >= 2 && !word.end_with?("n't", "n’t") && !stop_set.include?(folded) &&
                         !common_lower_case.include?(folded) && !PARTICLE_SET.include?(folded) &&
                         !FRAME_WORDS.include?(folded) && !NOT_A_PERSON.include?(folded)
          end
        end
        known = ->(word) { !!(given_name && given_name.call(fold(word))) }
        # Only a word of `corroborate`, or the word before one, opens a span that can be kept.
        openers = corroborate&.then do |vouch|
          tokens.each_index.select { |i| vouch.include?(strip(tokens[i][0], "'’")) }
                .flat_map { |i| [i - 1, i] }.select { |j| j >= 0 }.uniq.sort
        end
        out = []
        index = 0
        while index < tokens.length
          if openers
            index = openers.bsearch { |o| o >= index }
            break if index.nil?
          end
          word, start, finish = tokens[index]
          unless plain.call(word)
            index += 1
            next
          end
          # The word right before, capitalised or not: LOWER_TOKEN skips "The".
          previous = (preceding_word(text[[0, start - 40].max...start]) || "").downcase
          if DETERMINERS.include?(previous) || (word.end_with?("ly") && !known.call(word))
            index += 1
            next
          end
          spans = [[finish, 1]]
          # A possessive first word owns the next one ("libni's dog"), and a verb- or
          # adverb-shaped second word is what the name did ("libni skedaddled").
          if index + 1 < tokens.length && !word.end_with?("'s", "’s")
            following, following_start, following_end = tokens[index + 1]
            gap = text[finish...following_start]
            if !gap.empty? && Whitespace.blank?(gap) && plain.call(following) &&
               (!following.end_with?(*VERB_SHAPED) || known.call(following))
              spans.unshift([following_end, 2])
            end
          end
          found = false
          spans.each do |span_end, width|
            next if protected_span.call(start, span_end)
            next if !corroborate.nil? &&
                    !(index...(index + width)).any? { |i| corroborate.include?(strip(tokens[i][0], "'’")) }
            next unless frames_a_lowercase_name?(text, start, span_end)

            joined = text[start...span_end]
            out << Candidate.new(joined, start, span_end, classify(words(joined), settlement))
            index += width
            found = true
            break
          end
          index += 1 unless found
        end
        out
      end

      # Every name-shaped span, before any notability decision.
      #
      # High recall and deliberately poor precision — precision is what the
      # notability filter buys. Offsets are into `text`.
      #
      # Options, all optional:
      # * `:given_name` — turns on the lowercase route. Absent, this keys on
      #   capitalisation alone and misses lowercase writing by construction.
      # * `:given_name_corroboration` — the same tier at its permissive floor,
      #   read by the sentence-initial rule ONLY. Absent, that rule reads
      #   `:given_name` and nothing changes. Inert without `:given_name`.
      # * `:title`, `:title_prefix` — protect work titles and fictional-character
      #   names from generation entirely. Absent, a student writing about a book
      #   has the book redacted.
      # * `:settlement` — types a masked span `{LOCATION}` instead of `{NAME}`.
      #   Changes no verdict — it cannot make a span keep or stop a span masking,
      #   only relabel one that was already going to be masked.
      # * `:headings_are_orthographic` — treat a section heading's capitals as
      #   required by title case rather than chosen by the writer. On by default.
      # * `:title_relation_refusal` — withdraw title protection from a span with
      #   a first-person relation attached to it — "My neighbor Alice Adams". The
      #   protection is applied *here*, before generation, so the refusal has to
      #   be applied here too; the notability gate on the masking side is the
      #   second half of the same rule and neither half works alone.
      def find_candidates(text, options = {})
        given_name = options[:given_name]
        given_name_corroboration = options[:given_name_corroboration]
        title = options[:title]
        title_prefix = options[:title_prefix]
        settlement = options[:settlement]
        headings_are_orthographic = options.fetch(:headings_are_orthographic, true)
        title_relation_refusal = options.fetch(:title_relation_refusal, true)
        mid_sentence_corroboration = options.fetch(:mid_sentence_corroboration, true)
        case_variance = options.fetch(:case_variance, true)

        blocked = each_match(text, PROTECTED).map { |m| [m.begin(0), m.begin(0) + m[0].length] }
        starts = sentence_starts(text)
        emphasis = emphasis_spans(text)
        headings = headings_are_orthographic ? heading_spans(text) : []
        # Read before the title pass, because the title pass needs it. The habit
        # is a property of the whole document, so it is computed once and every
        # consumer reads the same verdict — which two separate booleans could not
        # guarantee.
        habit = capitalisation_habit(text, headings)
        unless title.nil?
          title_spans = find_title_spans(text, title, title_prefix,
                                         requires_capital: marks_proper_nouns?(habit))
          if title_relation_refusal
            title_spans = title_spans.reject do |s, e|
              names_someone_the_writer_knows?(text, s, e) ||
                # ...or the title is itself a relation phrase the writer is using
                # literally. The document's capitalisation signal answers this,
                # EXCEPT on a document too short to have one — where the span's
                # own mixed case answers it instead, and the missing answer used
                # to ship a cousin's name.
                ((marks_proper_nouns?(habit) ||
                  relation_led_title_is_internally_mixed?(text, s, e)) &&
                 title_is_the_writers_own_relation?(text, s, e))
            end
          end
          blocked.concat(title_spans)
        end

        is_protected = lambda do |start, finish|
          blocked.any? { |block_start, block_end| start < block_end && finish > block_start }
        end

        # Both casing questions, read once from one pass over the words, for the
        # same reason `habit` is read once: two call sites computing it
        # separately could disagree.
        #
        # The lower-case half is asked for only where the writer marks proper
        # nouns at all: that rule reads the ABSENCE of a capital as testimony,
        # and the habit states in as many words that an absence means nothing in
        # a LOWERCASE or SILENT document. Running it there would suppress every
        # capital the writer did manage.
        casing = document_casing(
          text, starts, headings,
          lower_case: case_variance && !given_name.nil? && marks_proper_nouns?(habit),
        )
        written_as_a_capital = casing.written_as_a_capital
        lower_cased = casing.written_in_lower_case
        # Read off the same casing pass, so a spelling the writer capitalises
        # mid-sentence is never one of them; and only where a given-name oracle
        # exists, because it only withdraws what the tier proposed or vouched for.
        phonetic = given_name.nil? ? Set.new : phonetic_function_words(text, written_as_a_capital)
        stray_capitals = mid_sentence_corroboration && !given_name.nil? &&
                         capitalises_ordinary_words?(text, headings)

        out = []
        each_match(text, Lists.active&.candidate_re || CANDIDATE_RE) do |m|
          span = m[0]
          next if is_protected.call(m.begin(0), m.begin(0) + span.length)

          tokens = words(span)
          # A long all-caps run means the capitalisation told us nothing, so the
          # stoplist is carrying the whole decision.
          trim(tokens, phonetic, text[[m.begin(0) - 8, 0].max...m.begin(0)]).each do |run|
            next if run.empty?

            joined = run.join(" ")
            # Locate the run inside the original span so offsets stay exact.
            offset = span.index(joined)
            next if offset.nil?

            start = m.begin(0) + offset
            next if is_protected.call(start, start + joined.length)
            next if letter_not_a_name?(text, start, start + joined.length)

            surname = everyday_surname_after(text, start + joined.length, run, given_name)
            # "Milky Way", "Car-Free Day": a place or date word is no evidence of a
            # name, so an unlisted head is judged alone and takes the word after.
            if surname && (EVERYDAY_SURNAMES.include?(fold(surname)) || given_name&.call(fold(run.last)))
              run += [surname]
              joined = "#{joined} #{surname}"
              surname = nil
            end
            head_end = start + joined.length

            in_a_heading = !lower_cased.empty? &&
                           in_a_heading_unrelated?(text, start, start + joined.length, headings)
            # Title case capitalises every word of a heading, so "Love Conquers"
            # reaches here as one run. Edge words the writer also writes lower-case
            # are themes, not names: the remainder is judged alone.
            if in_a_heading && run.length > 1
              kept = without_lower_cased_edges(run, lower_cased)
              next if kept.empty?

              if kept.length != run.length
                start += joined.index(kept.join(" "))
                run = kept
                joined = kept.join(" ")
              end
            end

            # Cheapest of the three capital-discounting rules and the only one
            # that reads neither position nor list, so it goes first.
            if !lower_cased.empty? && !given_name.nil? &&
               suppressed_as_a_word_the_writer_also_writes_lower_case?(run, lower_cased,
                                                                       given_name, in_a_heading)
              next
            end

            # Requiring a second signal is only sound when there is a second
            # signal to require, which is why this is reached only where an
            # oracle exists.
            if !given_name.nil? &&
               suppressed_as_an_unevidenced_capital?(run, start, starts, emphasis, headings,
                                                     written_as_a_capital, given_name,
                                                     given_name_corroboration) &&
               # ...except a sentence-initial subject of a verb a person does,
               # which is masked unless a title, a genre word or the sources
               # vouch for it.
               !subject_of_a_clause?(run, start,
                                     start + joined.length + (surname ? surname.length + 1 : 0),
                                     text, starts, emphasis)
              next
            end

            # ...and the other half of the same question, for the capital the
            # rule above reads as evidence. Only in a document that has shown its
            # capitals are worth less than that.
            if stray_capitals &&
               # A town the settlement tier knows is evidence from outside the document.
               !settlement&.call(joined) &&
               suppressed_as_a_stray_mid_sentence_capital?(run, start, start + joined.length,
                                                           text, starts, given_name)
              next
            end

            if surname && start + joined.length == head_end
              run += [surname]
              joined = "#{joined} #{surname}"
            end
            # A *trailing* apostrophe is the closing quote, not part of the name.
            # The candidate pattern treats `'` as a name character so O'Brien
            # survives, which also means "words like 'Terrence'" arrives as
            # `Terrence'` — and masking that ate the quote. Possessives are
            # untouched because they end in `s`. The one case this trims wrongly
            # is a plural possessive ("the Smiths'"), which reads `the {NAME_1}'`
            # — cosmetically odd, against a defect that unbalances a quotation in
            # text a student reads.
            finish = joined.length
            finish -= 1 while finish.positive? && ["'", "’"].include?(joined[finish - 1])
            masked_text = joined[0, finish]
            next if masked_text.empty?

            out << Candidate.new(masked_text, start, start + masked_text.length,
                                 classify(run, settlement))
          end
        end

        unless given_name.nil?
          # The capitalised route claimed first, so a lowercase span overlapping
          # one it already found is dropped rather than merged: two candidates
          # over the same characters would mask the outer one and leave the inner
          # placeholder's braces as debris.
          claimed = out.map { |candidate| [candidate.start, candidate.end] }
          lone = []
          # nil here is the permissive path: "no capitalisation signal, so the
          # given-name tier stands alone". Exactly one of the four habits reaches
          # it. It is NOT reached on the mere absence of capitals — absence is
          # what a text with no names in it looks like, and reading its silence
          # as consent is what put "line circles" in front of a student — and it
          # is not reached by the INCONSISTENT writer either, who has per-token
          # evidence to offer and is better served by it.
          find_lowercase_candidates(
            text, given_name, is_protected,
            habit == LOWERCASE ? nil : written_as_a_capital, settlement, phonetic
          ).each do |candidate|
            next if claimed.any? { |s, e| candidate.start < e && candidate.end > s }

            # A lone token waits for the titled and framed routes, which may take it
            # with its surname: "some days megha dani lets me" is one person.
            (Whitespace.split(candidate.text).length == 1 ? lone : out) << candidate
          end
          claimed = out.map { |candidate| [candidate.start, candidate.end] }
          find_titled_lowercase_candidates(text, is_protected, settlement).each do |candidate|
            next if claimed.any? { |s, e| candidate.start < e && candidate.end > s }

            out << candidate
          end
          claimed = out.map { |candidate| [candidate.start, candidate.end] }
          # A claimed span is protected rather than filtered afterwards, so the route
          # steps past it: "maría josé aguayo lives two doors down" still frames "aguayo".
          protected_or_claimed = lambda do |start, finish|
            is_protected.call(start, finish) || claimed.any? { |s, e| start < e && finish > s }
          end
          find_framed_lowercase_candidates(
            text, protected_or_claimed, settlement, habit == LOWERCASE ? nil : written_as_a_capital, given_name
          ).each do |candidate|
            out << candidate
          end
          lone.each { |c| out << c unless out.any? { |o| c.start < o.end && c.end > o.start } }
        end
        out
      end

      # Mask every candidate the notability filter does not keep.
      #
      # Returns `[masked_text, count]`.
      #
      # The order of the four gates is the policy, and each one is the exception
      # to the one before it: the prompt's own keeps win outright, then the
      # precedence table decides mask-or-keep, then the notability oracle keeps a
      # public figure *unless* a first-person relation is attached to the name,
      # then a document-established surname keeps *unless* the sentence says this
      # one is somebody the writer knows.
      #
      # Options are {.find_candidates}'s, plus:
      # * `:notable` — returns true for a public figure. Absent, nothing is kept,
      #   which is the recall-maximal, precision-minimal posture.
      # * `:keep` — exact strings to keep regardless, case-insensitively.
      # * `:corroborate` — keep a bare surname when the same document also writes
      #   a full name the oracle keeps. No effect without `:notable`.
      # * `:notability_tier` — which tier vouched for a name. Needed by
      #   `:title_relation_refusal`: the boolean oracle cannot say, and
      #   overriding every tier would redact "my hero Abraham Lincoln".
      # * `:minter` — numbers the placeholders so masking is reversible. Shared
      #   with the caller's identity and structured passes so indices do not
      #   collide across them.
      # * `:relation_refusal` — refuse corroboration for a bare surname whose
      #   local context marks it as someone in the writer's life.
      # * `:sources` — a {Sources::Allowlist} of the names the assignment's sources use.
      def mask_candidates(text, options = {})
        minter = options[:minter]
        masked = candidates_to_mask(text, options)
        out = text
        # Right to left so earlier offsets stay valid as the text shrinks.
        masked.each do |candidate|
          placeholder = minter.nil? ? placeholder_for(candidate.kind) : minter.mint(candidate.kind, candidate.text)
          out = out[0, candidate.start] + placeholder + out[candidate.end..].to_s
        end
        [out, masked.length]
      end

      SOURCE_KINDS = %w[NAME ORGANIZATION LOCATION].freeze

      # How an error names a candidate source: a Method's name, else its class and source location.
      def source_name(source)
        return source.name.to_s if source.respond_to?(:name) && source.is_a?(Method)
        loc = source.respond_to?(:source_location) ? source.source_location : nil
        loc ? "#{source.class.name}@#{File.basename(loc[0])}:#{loc[1]}" : source.class.name
      end

      # `contributed` as an Array, after checking every span against `text`.
      #
      # A span whose offsets do not hold its text is a provider bug and raises rather
      # than masking the wrong characters, and so does a kind no category setting
      # governs. Every error names `source`, the callable that returned `contributed`.
      def check_contributions(text, contributed, source = nil)
        name = source.nil? ? "candidate source" : "candidate source #{source_name(source)}"
        unless contributed.respond_to?(:each)
          raise TypeError, "#{name} returned #{contributed.class.name}; expected an Enumerable of Candidate"
        end
        valid = []
        contributed.each do |c|
          raise TypeError, "#{name} yielded #{c.inspect}; expected a Candidate" unless c.is_a?(Candidate)
          # A kind no category setting governs would mask as {KIND_n} past every skip.
          unless SOURCE_KINDS.include?(c.kind)
            raise ArgumentError, "#{name} span #{c.to_a.inspect} has a kind other than NAME, ORGANIZATION or LOCATION"
          end
          unless c.start >= 0 && c.start < c.end && c.end <= text.length && text[c.start...c.end] == c.text
            raise ArgumentError, "#{name} span #{c.to_a.inspect} does not match the text"
          end
          valid << c
        end
        valid
      end

      # `found` plus each contributed candidate that overlaps none kept so far, by start.
      #
      # `found` wins every overlap, and so does a wider contribution (then a leftmost
      # one). Contributions are checked as {.check_contributions} checks them.
      # {.candidates_to_mask} joins only after every filter has run, so `found` there
      # is the native spans that survived: a native span a keep filter drops blocks
      # no source span here, though {.candidates_to_mask} has already dropped any
      # source span lying wholly inside a kept one.
      def join_candidates(text, found, contributed, source = nil)
        valid = check_contributions(text, contributed, source)
        # Widest first, then leftmost, so the order a source returns spans in never
        # decides which of two overlapping contributions survives.
        joined = found.dup
        valid.each_with_index.sort_by { |c, i| [c.start - c.end, c.start, c.kind, i] }.each do |c, _|
          joined << c unless joined.any? { |j| c.start < j.end && j.start < c.end }
        end
        return found.dup if joined.length == found.length
        # Stable, as the reference's sort is: `sort_by` alone is not.
        joined.each_with_index.sort_by { |c, i| [c.start, i] }.map(&:first)
      end

      # The candidates {.mask_candidates} would mask, right to left.
      #
      # Reads `text` and never rewrites it, so a caller can resolve these spans
      # against other detectors' before rendering once. Options are as for
      # {.mask_candidates}, plus `:candidate_source`: a caller's own detector, called
      # with the text, whose Candidates face every filter here; overlaps resolve
      # after the filters, so a source span loses to a native span that is itself
      # masked ({.join_candidates}), and is dropped when it lies wholly inside a
      # native span the keep list, the document's sources, the landmark/settlement
      # table, the notability filter or surname corroboration kept. A span reaching past that kept span still masks, and a span
      # `:skip_kinds` dropped absorbs nothing. Unset, nothing changes.
      # `:place_of_birth_keep` ("state" by default, "country" or "none") is how far up the hierarchy
      # a first-person birth or origin cue keeps a place. `:full_name_min_sitelinks` (10, 20, 50,
      # 100 or 200; default 10) is the fame dial, see {Vicary::Fame}.
      def candidates_to_mask(text, options = {})
        notable = options[:notable]
        keep = options[:keep] || Set.new
        settlement = options[:settlement]
        corroborate = options.fetch(:corroborate, true)
        notability_tier = options[:notability_tier]
        relation_refusal = options.fetch(:relation_refusal, true)
        title_relation_refusal = options.fetch(:title_relation_refusal, true)
        place_of_birth_keep = check_place_of_birth_keep(
          options.fetch(:place_of_birth_keep, DEFAULT_PLACE_OF_BIRTH_KEEP),
        )
        literary_cue_window = check_literary_cue_window(
          options.fetch(:literary_cue_window, DEFAULT_LITERARY_CUE_WINDOW),
        )
        # The fame dial: a full_name-tier name with fewer sitelinks is not notable.
        full_name_min_sitelinks = options.fetch(:full_name_min_sitelinks, Fame::DEFAULT_FULL_NAME_MIN_SITELINKS)
        if !notable.nil? && !notability_tier.nil?
          notable = Fame.dialled(notable, notability_tier, full_name_min_sitelinks)
        else
          Fame.check_full_name_min_sitelinks(full_name_min_sitelinks)
        end
        # Kinds whose detector is switched off, dropped before overlaps resolve so a
        # name inside a skipped organisation still masks.
        skip_kinds = options[:skip_kinds] || Set.new

        # Built on the writer's text, before any of it is masked.
        literary = notability_tier &&
                   LiteraryEvidence.new(options[:literary_text] || text, notability_tier, literary_cue_window)
        lowered_keep = Set.new(keep.map(&:downcase))
        from_sources = options[:sources] && Sources::Document.new(options[:sources], text)
        stays_readable = lambda do |name|
          lowered_keep.include?(surname_tokens(name).join(" ")) || from_sources&.keeps?(name) ||
            notable&.call(name)
        end
        candidates = find_candidates(text, options).map do |c|
          without_an_everyday_ending(text, c, stays_readable, options[:given_name], settlement)
        end
        source = options[:candidate_source]
        contributed = source ? check_contributions(text, source.call(text), source) : []
        candidates += contributed
        # By identity: a source span can equal a native one and must still lose to it.
        from_source = Set.new.compare_by_identity.merge(contributed)
        # A full name the document cues as public once is the public one everywhere in it.
        # Read a spelling at a time, only for the names uncued_namesake is asked about.
        cue_pool = candidates
        mentions = nil
        mentions_of = lambda do |key|
          mentions ||= cue_pool.group_by { |c| surname_tokens(c.text).join(" ") }
          mentions.fetch(key, [])
        end
        public_cue_memo = {}
        publicly_cued = lambda do |name|
          key = surname_tokens(name).join(" ")
          public_cue_memo.fetch(key) do
            public_cue_memo[key] = mentions_of.call(key).any? { |c| public_cue?(text, c.start, c.end) }
          end
        end
        # A relative's praise keeps, unless the name is someone in the writer's life elsewhere.
        only_praised = lambda do |name, candidate|
          relatives_praise?(text, candidate.start, candidate.end) && cue_pool.none? do |c|
            c.text.downcase == name &&
              puts_a_short_name_in_the_writers_life?(text, c.start, c.end) &&
              !relatives_praise?(text, c.start, c.end)
          end
        end
        # One mention beside the writer masks them all: a name left readable once hides nobody.
        namesake_memo = {}
        uncued_namesake = lambda do |c|
          key = surname_tokens(c.text).join(" ")
          namesake_memo.fetch(key) do
            namesake_memo[key] = !publicly_cued.call(c.text) && mentions_of.call(key).any? do |other|
              puts_the_writer_beside_an_uncued_name?(text, other.start, other.end)
            end
          end
        end
        landmark_memo = {}
        landmark_person = lambda do |name|
          key = surname_tokens(name).join(" ")
          landmark_memo.fetch(key) do
            landmark_memo[key] = landmark_shaped_person?(
              text, name, mentions_of.call(key), options[:given_name],
              ->(w) { notable&.call(w) || settlement&.call(w) },
            )
          end
        end
        established =
          if corroborate && !notable.nil?
            corroborated_surnames(
              candidates, notable, keep, notability_tier,
              uncued_namesake,
            )
          else
            Set.new
          end

        masked = []
        # The sort must be STABLE and ties must NOT be reversed, which is what keeps
        # the minter handing out the same indices as the reference — Ruby's
        # `sort_by` is not stable, so the original position rides along as the
        # tiebreaker.
        ordered = candidates.each_with_index.sort_by { |c, i| [-c.start, i] }.map(&:first)
        # Native spans the keep list, the document's sources, the
        # landmark/settlement table, notability or surname corroboration kept; a
        # source span wholly inside one is a fragment of a kept name and is
        # dropped.
        absorbing = []
        ordered.each do |candidate|
          name = candidate.text
          native_span = !from_source.include?(candidate)
          if from_sources&.keeps?(name)
            absorbing << candidate if native_span
            next
          end

          # The possessive folds into the keep, for the same reason it folds into
          # corroboration: literary analysis writes "Wright's" far more often
          # than "Wright", and a keep list that only matched the citation form
          # would miss the shape students actually use.
          if lowered_keep.include?(name.downcase) ||
             lowered_keep.include?(surname_tokens(name).join(" "))
            absorbing << candidate if native_span
            next
          end
          # The table decides keep-or-mask, and it is the only thing that does. A
          # bare landmark-suffix test here kept 383 real settlements — a
          # student's hometown leaked whenever it was named after a park, lake,
          # valley or falls.
          row = resolve(classify_tags(words(name), settlement))
          unless row.mask || (row.tag == "LANDMARK" && landmark_person.call(name))
            absorbing << candidate if native_span
            next
          end

          if !notable.nil? && notable.call(name)
            # A bare literary token keeps only where the document vouches for it.
            uncued_literary = !notability_tier.nil? && !name.include?(" ") &&
                              notability_tier.call(name) == "literary" &&
                              !literary.vouches_for?(name)
            # ...unless a work title is standing in for a person the writer
            # knows. "Alice Adams" is a 1921 novel and also 589 real people's
            # names in this tier alone; no threshold separates them from the
            # curriculum, so the separation has to come from the sentence.
            overridden = title_relation_refusal && !notability_tier.nil? &&
                         OVERRIDABLE_TIERS.include?(notability_tier.call(name)) &&
                         names_someone_the_writer_knows?(text, candidate.start, candidate.end)
            # A full_name-tier notable in a sentence about the writer keeps only where
            # the sentence says it is a public one; otherwise it is masked as the
            # namesake it usually is.
            uncued_full = !notability_tier.nil? && notability_tier.call(name) == "full_name" &&
                          uncued_namesake.call(candidate)
            # A one-word famous name or given-name place beside the writer's family or
            # school day is a namesake too, unless the keep list holds its full name.
            tier = notability_tier.call(name) unless notability_tier.nil? || name.include?(" ")
            uncued_short = (tier == "iconic_short" || (tier == "place" && options[:given_name]&.call(name))) &&
                           puts_a_short_name_in_the_writers_life?(
                             text, candidate.start, candidate.end, place: tier == "place",
                           ) &&
                           # As typed only: "Lincoln's speech" says nothing about a friend called Lincoln.
                           mentions_of.call(surname_tokens(name).join(" ")).none? { |c|
                             c.text.downcase == name.downcase && public_cue?(text, c.start, c.end)
                           } &&
                           lowered_keep.none? { |k| k.split.last == name.downcase } &&
                           !(tier == "iconic_short" && only_praised.call(name.downcase, candidate))
            unless uncued_literary || uncued_full || uncued_short || overridden
              absorbing << candidate if native_span
              next
            end
          end

          # Only the bare form corroborates. "Coach Wright" and "Priya Wright"
          # stay masked even where "Wright" is established.
          bare = bare_surname_key(name)
          if !established.empty? && !bare.nil? && established.include?(bare)
            # ...unless the local context says this one is someone in the
            # writer's life who happens to share the surname. Corroboration is a
            # document-level inference and this is the sentence-level exception
            # to it; without it a neighbour named Robinson is protected by Jackie
            # Robinson's fame.
            refused = relation_refusal &&
                      names_someone_in_the_writers_life?(text, candidate.start, candidate.end)
            unless refused
              absorbing << candidate if native_span
              next
            end
          end

          next if skip_kinds.include?(candidate.kind)

          masked << candidate
        end
        unless skip_kinds.include?("NAME")
          cued_surnames(text).each do |candidate|
            masked << candidate unless lowered_keep.include?(candidate.text.downcase)
          end
          masked.concat(labelled_names(text))
        end
        unless skip_kinds.include?("LOCATION")
          kept_places = place_keep_names(place_of_birth_keep)
          cued = cued_places(text).reject { |c| lowered_keep.include?(c.text.downcase) }
          # A place the level keeps stays as written, whatever else read it as a name
          # ("China" is also a given name): its inner candidates are dropped too.
          kept_spans, cued_masked = cued.partition do |c|
            kept_places.include?(place_keep_key(c.text)) && !place_reads_as_a_city?(text, c)
          end
          masked.reject! { |c| kept_spans.any? { |k| k.start <= c.start && c.end <= k.end } }
          absorbing.concat(kept_spans)
          masked.concat(cued_masked)
        end
        # Generation can emit a span twice, or one inside another ("TEENAGE GIRL"
        # and "AGE"). The widest wins, so no fragment of a masked span is left
        # showing and no placeholder is spliced into another.
        kept = []
        native = masked.reject { |c| from_source.include?(c) }
        native.each_with_index.sort_by { |c, i| [c.start - c.end, c.start, i] }.map(&:first).each do |candidate|
          kept << candidate unless kept.any? { |k| candidate.start < k.end && k.start < candidate.end }
        end
        unless from_source.empty?
          # A kept name absorbs its fragments: a source that split "John
          # Steinbeck" must not mask "John" where native kept the whole name. A
          # span reaching past the kept one still masks, and a span skip_kinds
          # dropped absorbs nothing.
          contributed_masked = masked.select do |c|
            from_source.include?(c) &&
              absorbing.none? { |k| k.start <= c.start && c.end <= k.end }
          end
          kept = join_candidates(text, kept, contributed_masked)
        end
        unless skip_kinds.include?("NAME")
          list_keeps = lambda do |name|
            lowered_keep.include?(name.downcase) || from_sources&.keeps?(name) ||
              (literary && notability_tier.call(name) == "literary" && literary.vouches_for?(name))
          end
          kept += coordinated_list_members(text, kept, candidates, settlement: settlement, keeps: list_keeps)
          kept += inverted_name_halves(text, kept, candidates, settlement: settlement, given_name: options[:given_name],
                                                               notable: notable, keeps: list_keeps)
        end
        kept.sort_by { |c| -c.start }
      end

      # Whether `token` can be part of a person's name in a list: capitalised, or,
      # where the writer does not capitalise at all, a word that is neither a stop
      # word nor common.
      def list_name_shaped?(token, lower_clause)
        folded = fold(token)
        return false if (Lists.active&.stop_words || stop_words).include?(folded)
        return true if LIST_CAPITAL.match?(token[0])

        lower_clause && !common_lower_case.include?(folded)
      end

      # The other members of a list one of whose members is masked as a person.
      #
      # "Teammates: Maya, Jordan, and Maria Martinez" names three people the writer
      # knows; once Maya is masked, the fame keep on "Maria Martinez" and the place
      # keep on "Jordan" say nothing about them. A list is three or more members
      # joined by commas and ending in "and", "or" or "&", inside one clause. A seed
      # is a masked `NAME` the settlement table does not read as a place, so "Paris,
      # Rome, and Jordan" does not spread from a city masked as a name. In text with
      # capitals every member must hold a name a generator proposed; in a clause with
      # none a member of name-shaped words is proposed outright ("harshil wason").
      # The keep list, the document's sources and a vouched literary name still keep.
      #
      # Commas are read first, inside semicolons; a second pass reads across them, for
      # "Maya; Jordan and Ines". It only adds, so a semicolon that joins two sentences
      # never costs the comma list on either side of it.
      def coordinated_list_members(text, masked, candidates, settlement: nil, keeps: ->(_name) { false })
        return [] if masked.empty? || !text.match?(/[,;]/)

        seeds = masked.select { |c| c.kind == "NAME" && !settlement&.call(c.text) }
        return [] if seeds.empty?

        added = []
        taken = masked.dup
        within = ->(s, e, list) { list.any? { |c| s <= c.start && c.end <= e } }
        clauses = text.to_enum(:scan, LIST_CLAUSE).map { Regexp.last_match }.select { |c| c[0].include?(",") }
        if text.include?(";")
          clauses += text.to_enum(:scan, LIST_SEMICOLON_CLAUSE).map { Regexp.last_match }
                         .select { |c| c[0].include?(";") }
        end
        clauses.each do |clause|
          # A clause no seed is in has nothing to spread from; skipping it only saves time.
          next unless within.call(clause.begin(0), clause.end(0), seeds)

          body = clause[0]
          base = clause.begin(0)
          lower_clause = !LIST_CAPITAL.match?(body.gsub(LIST_PRONOUN_I, "i"))
          # Segments between separators, with the separator that ends each one.
          segments = []
          at = 0
          body.to_enum(:scan, LIST_SEPARATOR).each do
            sep = Regexp.last_match
            segments << [at, sep.begin(0), sep[0]]
            at = sep.end(0)
          end
          segments << [at, body.length, ""]

          shaped_tokens = lambda do |s, e|
            tokens = []
            body[s...e].to_enum(:scan, LIST_TOKEN).each do
              m = Regexp.last_match
              tokens << [s + m.begin(0), s + m.end(0), m[0]]
            end
            [tokens, tokens.map { |t| list_name_shaped?(t[2], lower_clause) }]
          end
          span = lambda do |tokens|
            next nil if tokens.empty? || tokens.length > LIST_MEMBER_MAX_TOKENS

            [base + tokens.first[0], base + tokens.last[1]]
          end
          spread = lambda do |spans|
            next unless spans.any? { |s, e| within.call(s, e, seeds) }
            # With capitals, every member must hold a name a generator proposed: a
            # capitalised member none did ("Earth, Venus, and Mars") says the list
            # is not of people, so nothing spreads.
            next if !lower_clause && !spans.all? { |s, e| within.call(s, e, candidates) }

            spans.each do |s, e|
              next if taken.any? { |c| s < c.end && c.start < e }

              name = text[s...e]
              # A lowercase member no generator proposed needs a given name and a
              # surname's shape: "chocolate chip, bacon, and sausage" names no one.
              next if !name.include?(" ") && !within.call(s, e, candidates)
              next if keeps.call(name)

              member = Candidate.new(name, s, e, "NAME")
              added << member
              taken << member
            end
          end

          i = 0
          while i < segments.length - 2
            tokens, shaped = shaped_tokens.call(segments[i][0], segments[i][1])
            k = tokens.length
            k -= 1 while k.positive? && shaped[k - 1]
            # The first member is the name-shaped tail of its segment ("with Maya").
            run = [span.call(tokens[k..])]
            opens = i.zero? && k.zero?
            j = i + 1
            while !run.last.nil? && j < segments.length
              sep = segments[j - 1][2]
              tokens, shaped = shaped_tokens.call(segments[j][0], segments[j][1])
              if %w[and or &].include?(sep.delete(",; ").downcase)
                # The last member is the name-shaped head of its segment.
                k = 0
                k += 1 while k < tokens.length && shaped[k]
                run << span.call(tokens[0...k])
                break
              end
              # A middle member is a whole segment of name-shaped words.
              run << (shaped.all? ? span.call(tokens) : nil)
              j += 1
            end
            if run.length >= 3 && !run.include?(nil) && j < segments.length
              # A lone semicolon more often joins two sentences ("We visited Paris; Maya
              # and Jordan came"), so a run with exactly one opens or closes the clause.
              closes = j == segments.length - 1 && k == tokens.length
              spread.call(run) if opens || closes || segments[i...j].count { |s| s[2].include?(";") } != 1
              i = j + 1
            else
              # Every start before the segment that failed reaches it the same way and
              # fails there too; resuming at it keeps a long clause linear.
              i = [i + 1, i + run.length - 1].max
            end
          end
        end
        added
      end

      # The unmasked half of a "Surname, Given" name whose other half is masked.
      def inverted_name_halves(text, masked, candidates, settlement: nil, given_name: nil, notable: nil,
                               keeps: ->(_name) { false })
        return [] if masked.empty? || !text.include?(", ")

        added = []
        no_half = FRAME_WORDS | (Lists.active&.words_beside_a_name || words_beside_a_name)
        is_given = ->(name) { given_name ? given_name.call(name.split(" ").first.downcase) : false }
        is_place = lambda do |name|
          settlement&.call(name) || first_level_divisions.include?(place_keep_key(name)) ||
            place_keep_names("country").include?(place_keep_key(name))
        end
        common = ->(name) { Candidates.a_common_lower_case_word?(name) }
        masked.each do |seed|
          next unless %w[NAME LOCATION].include?(seed.kind)

          # `leads`: the masked half is the surname, before the comma.
          [true, false].each do |leads|
            next unless (leads ? text[seed.end, 2] : text[[0, seed.start - 2].max...seed.start]) == ", "

            half = inverted_half(text, seed, candidates, leads)
            next if half.nil? || (masked + added).any? { |c| half.start < c.end && c.start < half.end }
            next if no_half.include?(fold(half.text)) || FRAME_WORDS.include?(fold(seed.text))

            surname, given = leads ? [seed, half] : [half, seed]
            capital = LIST_CAPITAL.match?(half.text[0])
            # "with rough, quiet kids": a common word is a surname only beside one given name.
            next if !capital && common.call(half.text) &&
                    (leads || given.text.include?(" ") || common.call(given.text))
            next unless INVERTED_NAME_END.match?(text, given.end)

            before = text[[0, surname.start - INVERTED_REACH].max...surname.start]
            if INVERTED_PERSON_BEFORE.match?(before)
              next if never_capitalised?(half.text) ||
                      (is_place.call(given.text) && !is_given.call(given.text))
            elsif !INVERTED_ENTRY_OPENS.match?(before) || !is_given.call(given.text) || is_place.call(given.text)
              next
            elsif candidates.none? { |c| half.start == c.start && half.end == c.end } &&
                  # "Luckily, Kevin for once": a half no generator proposed needs its own entry.
                  (common.call(half.text) || !INVERTED_ENTRY_ENDS.match?(text, given.end))
              next
            end
            whole = "#{given.text} #{surname.text}"
            famous = notable&.call(whole)
            # "with Kevin, goalie" is a noun about them; "jack, badou" is a famous person.
            next if is_given.call(surname.text) && !is_given.call(given.text) && !famous &&
                    (!LIST_CAPITAL.match?(given.text[0]) || common.call(given.text))
            next if keeps.call(half.text) || keeps.call(whole)
            next if famous && !puts_the_writer_beside_an_uncued_name?(text, surname.start, given.end)

            added << half
          end
        end
        added
      end

      # The widest name proposed across `seed`'s comma, else one word cased as the seed is.
      def inverted_half(text, seed, candidates, leads)
        at = leads ? seed.end + 2 : seed.start - 2
        widest = candidates.select { |c| (leads ? c.start : c.end) == at }.max_by { |c| c.end - c.start }
        return Candidate.new(widest.text, widest.start, widest.end, "NAME") if widest

        name = leads ? text[at..][/\A#{LIST_TOKEN}/] : text[[0, at - INVERTED_REACH].max...at][INVERTED_WORD_BEFORE]
        return nil if name.nil? || LIST_CAPITAL.match?(name[0]) != LIST_CAPITAL.match?(seed.text[0])

        start = leads ? at : at - name.length
        Candidate.new(name, start, start + name.length, "NAME")
      end
    end
  end
end
