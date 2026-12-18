# frozen_string_literal: true

require "set"

module Vicary
  # Read an assignment's sources into an explicit list of names redaction should keep.
  #
  # A student asked to write about "The Story of Thor" will write "Thor", and nothing in
  # the essay alone separates him from a classmate. The source does. Mirrors
  # `python/src/vicary/sources.py`; `conformance/primitives.json` holds the shared cases.
  module Sources
    # `strict` masks a listed name the essay ties to the writer, or that the sources only
    # use as the front of a longer name. `every` keeps every listed name.
    RULE_STRICT = "strict"
    RULE_EVERY = "every"
    RULES = [RULE_STRICT, RULE_EVERY].freeze
    DEFAULT_RULE = RULE_STRICT

    # ---- Associations: more ways strict ties a source name to the writer --------------
    # Every type is off by default. Each names a kind of tie a student has to someone they
    # write about, and fires when one of its terms stands near a source name, unless the
    # sources themselves use that term. Turn types on where a leak costs more than a lost name.

    # A type fires on "my"/"our" before one of its terms ("my cousin Luke", "my coach
    # called Luke"), and on the shared writer-action cues ("I lent my notes to Luke",
    # "Luke told me").
    CUE_ROLE = "role"
    # A type fires on one of its terms anywhere near the name ("Luke sat with us at lunch").
    CUE_CONTEXT = "context"
    ASSOCIATION_CUES = [CUE_ROLE, CUE_CONTEXT].freeze
    # How near a term must stand: anywhere in the name's sentence, or a number of words.
    PROXIMITY_SENTENCE = "sentence"
    MAX_PROXIMITY = 50

    FAMILIAL = "familial"
    SOCIAL = "social"
    ACADEMIC = "academic"
    PROFESSIONAL = "professional"
    ORGANIZATIONAL = "organizational"
    SETTING = "setting"
    ASSOCIATION_TYPES = [FAMILIAL, SOCIAL, ACADEMIC, PROFESSIONAL, ORGANIZATIONAL, SETTING].freeze
    DEFAULT_ASSOCIATIONS = [].freeze

    # The word lists of the shared writer-action cues, read whenever a role type is on.
    INTERACTION = "interaction"

    FAMILIAL_TERMS = [
      "mom", "mother", "mommy", "dad", "father", "daddy", "parent", "parents", "stepmom",
      "stepmother", "stepdad", "stepfather", "stepbrother", "stepsister", "brother",
      "brothers", "sister", "sisters", "sibling", "siblings", "twin", "cousin", "cousins",
      "aunt", "auntie", "uncle", "niece", "nephew", "grandma", "grandmother", "granny",
      "nana", "grandpa", "grandfather", "grandparent", "grandparents", "godmother",
      "godfather", "abuela", "abuelo", "tia", "tio", "husband", "wife", "son", "daughter"
    ].freeze
    SOCIAL_TERMS = [
      "friend", "friends", "best friend", "bestie", "bff", "buddy", "pal", "neighbor",
      "neighbour", "neighbors", "neighbours", "roommate", "bunkmate", "pen pal", "girlfriend",
      "boyfriend", "crush", "ex"
    ].freeze
    ACADEMIC_TERMS = [
      "classmate", "classmates", "lab partner", "study partner", "partner", "deskmate",
      "seatmate", "tutor", "teacher", "teachers", "principal", "counselor", "counsellor",
      "librarian", "bus driver"
    ].freeze
    # "work" is left out: "my work" in an essay is nearly always the essay itself.
    PROFESSIONAL_TERMS = [
      "boss", "manager", "supervisor", "coworker", "coworkers", "colleague", "colleagues",
      "employer", "customer", "client", "doctor", "dentist", "nurse", "therapist",
      "babysitter", "nanny", "company", "job", "workplace", "office", "shift", "store",
      "business", "firm", "agency", "internship", "intern", "mentor"
    ].freeze
    ORGANIZATIONAL_TERMS = [
      "teammate", "teammates", "coach", "captain", "team", "club", "band", "orchestra",
      "choir", "squad", "crew", "league", "tournament", "practice", "rehearsal", "rehearsals",
      "concert", "game", "games", "theater", "theatre", "drama", "church", "youth group",
      "pastor", "priest", "rabbi", "imam", "temple", "synagogue", "mosque", "congregation",
      "scouts", "troop", "scoutmaster", "camp", "gym", "ymca"
    ].freeze
    SETTING_TERMS = [
      "homeroom", "lunch", "recess", "cafeteria", "hallway", "playground", "locker",
      "backpack", "bus", "library", "class", "period", "homework", "quiz", "quizzes", "test",
      "exam", "midterm", "project", "notes", "markers", "calculator", "charger", "phone",
      "hoodie", "hoodies", "sleepover", "birthday", "weekend", "summer", "mall", "movie",
      "movies", "party", "house", "yard", "backyard", "porch", "bedroom", "dinner", "pizza"
    ].freeze
    # "I ___ Luke": what the writer does with someone they know. "…" stands for up to
    # four words ("I borrowed my old textbook from Luke").
    WRITER_ACTIONS = [
      "met", "saw", "asked", "told", "helped", "thanked", "called", "texted", "visited",
      "invited", "hugged", "beat", "lent", "gave", "showed", "borrowed … from",
      "traded … with", "argued with", "sat next to", "sat with", "sat beside",
      "went … with", "played … with", "hung out with", "talked to", "talked with",
      "studied with", "worked with", "walked with", "grew up with", "shared … with",
      "waved … to", "owe", "miss", "love", "hate", "trust"
    ].freeze
    # "Luke ___ me": what someone the writer knows does to them.
    ACTIONS_ON_WRITER = %w[
      told asked helped showed gave lent texted called invited taught reminded convinced
      bet owes owed let made sent bought handed dared teased beat joined met hugged
      thanked saved drove picked walked ignored bugs annoys understands understood
    ].freeze

    # Each type's settings: "terms", "cue", "proximity" and "ignore".
    DEFAULT_ASSOCIATION_SETTINGS = {
      FAMILIAL => { "terms" => FAMILIAL_TERMS, "cue" => CUE_ROLE },
      SOCIAL => { "terms" => SOCIAL_TERMS, "cue" => CUE_ROLE },
      ACADEMIC => { "terms" => ACADEMIC_TERMS, "cue" => CUE_ROLE },
      PROFESSIONAL => { "terms" => PROFESSIONAL_TERMS, "cue" => CUE_ROLE },
      ORGANIZATIONAL => { "terms" => ORGANIZATIONAL_TERMS, "cue" => CUE_CONTEXT },
      SETTING => { "terms" => SETTING_TERMS, "cue" => CUE_CONTEXT }
    }.each_value { |settings| settings.merge!("proximity" => PROXIMITY_SENTENCE, "ignore" => [].freeze).freeze }.freeze
    DEFAULT_INTERACTION = {
      "writer_actions" => WRITER_ACTIONS, "actions_on_writer" => ACTIONS_ON_WRITER
    }.freeze

    LETTER = "A-Za-zÀ-ÿ"
    WORD = "[A-Z][#{LETTER}]*(?:['’\\-][#{LETTER}]+)*"
    RUN = /#{WORD}(?: #{WORD}){0,4}/.freeze
    LOWER_WORD = /(?<![#{LETTER}])[a-z][a-z'’\-]*(?![#{LETTER}])/.freeze
    # Text that ends this way leaves the next capital to grammar, not to a name.
    SENTENCE_START = /(?:\A|[.!?:\n])[ "“‘'(\[]*\z/.freeze
    # Words that never begin or end a name, however they are capitalised.
    FUNCTION_WORDS = Set.new(%w[
      the a an and or but of in on at to for from by with as it he she they we i you
      his her their this that these those when where what who why how if then so not
      no is was are were be do does did after before while since because during
      despite although however one two my our your its there here all some many most
    ]).freeze
    WITH_WRITER_BEFORE = /(?<![a-z])(?:me|i) and \z/.freeze
    WITH_WRITER_AFTER = /\A and (?:i|me)(?![a-z])/.freeze
    # "I live in Akron", "my family moved to Akron", "we're from Akron".
    WRITERS_HOME = /(?<![a-z])(?:i|we|my|our)(?![a-z])[^.!?\n]{0,40}(?:(?<![a-z])(?:(?:live|lives|lived|living|born|raised|grew\ up|moved|moving|stay|stayed)\ (?:in|to|near|from|around)|(?:am|are|is|was|were|come|comes|came)\ from|hometown(?:\ of|\ is|,)?)|'(?:m|re)\ from)\ \z/.freeze
    CONTEXT = 90
    # Spelled out rather than \s / \w so the three ports read the same characters.
    S = "[ \\t\\r\\n\\f\\v]"
    W = "[a-z0-9_]"
    # Gap whitespace is the same set without the newline, which ends a sentence and stops a relation.
    G = "[ \\t\\r\\f\\v]"
    # One filler word of a relation: it may carry apostrophes ("teacher's") and hyphens ("step-").
    GW = "[a-z0-9_à-öø-ÿ]"
    GAP = "#{GW}+(?:['’]#{GW}+)*(?:#{G}+|-)"
    SPACED = ->(words) { words.split.join("#{G}+") }
    # One entry of WRITER_ACTIONS as a pattern; "…" allows up to four words.
    PHRASE = ->(words) { words.split("…").map(&SPACED).join("#{G}+(?:#{GAP}){0,4}") }

    # One entry of a list, as its cue reads it: lower-case words separated by single
    # spaces; only "writer_actions" takes "…" between two of them.
    PHRASE_ENTRY = /\A[a-z0-9_]+(?: [a-z0-9_]+)*\z/.freeze
    ACTION_ENTRY = /\A[a-z0-9_]+(?: (?:… )?[a-z0-9_]+)*\z/.freeze
    SETTING_KEYS = %w[terms cue proximity ignore].freeze
    SENTENCE_END = /[.!?\n]/.freeze
    # Abbreviations whose period never ends a sentence. Spelled with two-case classes, not a
    # case-insensitive flag, because the ports fold case differently ("ſ" is "s").
    ABBREVIATIONS = %w[mr mrs ms mx dr prof st jr sr vs etc e.g i.e].freeze
    # char as a class of itself and its single-character upper case, when the two round-trip.
    TWO_CASE = lambda do |char|
      upper = char.upcase
      if upper.length == 1 && upper != char && upper.downcase == char
        "(?:#{Regexp.escape(char)}|#{Regexp.escape(upper)})"
      else
        Regexp.escape(char)
      end
    end
    NOT_AN_END = /(?<![A-Za-z])(?:#{ABBREVIATIONS.map { |abbr| abbr.chars.map(&TWO_CASE).join }.join("|")})\./.freeze
    DIGIT_POINT = /(?<=[0-9])\.(?=[0-9])/.freeze
    SOURCE_SENTENCE = /(?<=[.!?])#{S}+/.freeze
    # Not evidence that an essay sentence retells a source one.
    PRONOUNS = Set.new(%w[i me my mine you your he him his she her hers we us our they them their it its up s]).freeze

    # One type's settings, compiled. The term is group 1 of `near`.
    Association = Struct.new(:cue, :proximity, :ignore, :near, :before, :after, :companion) do
      def self.build(settings)
        terms = settings["terms"].sort_by.with_index { |term, i| [-term.length, i] }.map(&SPACED).join("|")
        if settings["cue"] == CUE_ROLE
          # "my cousin Luke", "Luke, my coach": a term right beside the name fires
          # whatever the sources say.
          # In a source, "his friend Don" or "Don, her coach": a companion the source
          # names (group 1 or 2), not an owner ("his aunt Katie's farm").
          role = "(?:#{W}+#{S}+){0,2}(?:#{terms})"
          new(
            settings["cue"], settings["proximity"], settings["ignore"].to_set,
            /(?<![a-z])(?:my|our)#{G}+(?:#{GAP}){0,2}(#{terms})(?![a-z])/,
            /(?<![a-z])(?:my|our)#{G}+(?:#{GAP}){0,2}(?:#{terms})#{G}*,?#{G}*(?:named#{G}+)?\z/,
            /\A#{G}*(?:,#{G}*)?(?:who#{G}+is#{G}+|was#{G}+)?(?:my|our)#{G}+(?:#{GAP}){0,2}(?:#{terms})(?![a-z])/,
            /(?<![a-zA-Z])(?i:his|her|their|my|our)#{S}+(?i:#{role})(?![a-z])#{S}*,?#{S}*([A-Z][a-z]+)(?![a-zA-Z'’])|(?<![a-zA-Z])([A-Z][a-z]+),?#{S}+(?i:his|her|their)#{S}+(?i:#{role})(?![a-z])/
          )
        else
          new(settings["cue"], settings["proximity"], settings["ignore"].to_set, /(?<![a-z])(#{terms})(?![a-z])/)
        end
      end
    end

    # The shared writer-action cues, read whenever a role type is on.
    Interaction = Struct.new(:writer_acts, :acts_on_writer) do
      def self.build(words)
        new(
          /(?<![a-z])(?:i|we)#{G}+(?:#{GAP}){0,3}?(?:#{words["writer_actions"].map(&PHRASE).join("|")})#{G}+(?:#{GAP}){0,4}\z/,
          /\A[^a-z0-9_\n]*(?:#{GAP}){0,2}?(?:#{words["actions_on_writer"].map(&SPACED).join("|")})#{G}+(?:me|us)(?![a-z])/
        )
      end
    end

    # One list of entries, each matching `shape`; `empty` lets it be empty.
    # +value+ as a whole number in minimum..maximum: any finite number, rounded half
    # away from zero (2.5 is 3, -2.5 is -3), the same in every port. The range applies
    # to the rounded value, and a value that was not whole warns on stderr. NaN,
    # Infinity, booleans, strings and nil raise ArgumentError saying +expected+.
    def self.round_setting(where, value, minimum, maximum, expected)
      refusal = ArgumentError.new("#{where} must be #{expected}, got #{value.inspect}")
      raise refusal unless value.is_a?(Integer) || (value.is_a?(Float) && value.finite?)

      rounded = value
      if value.is_a?(Float)
        magnitude = value.abs.floor
        magnitude += 1 if value.abs - magnitude >= 0.5
        rounded = value.negative? ? -magnitude : magnitude
      end
      raise refusal if rounded < minimum || (maximum && rounded > maximum)

      warn "#{where} is not a whole number (#{value.inspect}); using #{rounded}" unless rounded == value
      rounded
    end

    def self.check_entries(where, entries, shape, empty:)
      entries = Items.string_items(where, entries, only_strings: false)
      bad = entries.reject { |entry| entry.is_a?(String) && entry.match?(shape) }
      return entries.dup.freeze if bad.empty? && (empty || !entries.empty?)

      raise ArgumentError,
            "#{where} must be a #{empty ? "" : "non-empty "}list matching #{shape.source}, got #{bad.empty? ? entries : bad}"
    end

    # Each type's settings and the interaction cues, with `settings`' keys in place. Keys
    # may be strings or symbols.
    def self.check_association_settings(settings)
      return [DEFAULT_ASSOCIATION_SETTINGS, DEFAULT_INTERACTION] if settings.nil?
      raise ArgumentError, "source_association_settings must map type names to settings" unless settings.is_a?(Hash)

      names = ASSOCIATION_TYPES + [INTERACTION]
      unknown = settings.keys.map(&:to_s) - names
      raise ArgumentError, "source_association_settings keys must be drawn from #{names}, got #{unknown.sort}" unless unknown.empty?

      types = DEFAULT_ASSOCIATION_SETTINGS.transform_values(&:dup)
      interaction = DEFAULT_INTERACTION.dup
      settings.each do |name, given|
        name = name.to_s
        where = "source_association_settings[#{name.inspect}]"
        raise ArgumentError, "#{where} must be a mapping" unless given.is_a?(Hash)

        given = given.transform_keys(&:to_s)
        keys = name == INTERACTION ? DEFAULT_INTERACTION.keys : SETTING_KEYS
        extra = given.keys - keys
        raise ArgumentError, "#{where} keys must be drawn from #{keys}, got #{extra.sort}" unless extra.empty?

        if name == INTERACTION
          given.each do |key, entries|
            interaction[key] = check_entries("#{where}[#{key.inspect}]", entries, key == "writer_actions" ? ACTION_ENTRY : PHRASE_ENTRY, empty: false)
          end
          next
        end
        given.each do |key, value|
          types[name][key] =
            case key
            when "terms", "ignore"
              check_entries("#{where}[#{key.inspect}]", value, PHRASE_ENTRY, empty: key == "ignore")
            when "cue"
              raise ArgumentError, "#{where}[\"cue\"] must be one of #{ASSOCIATION_CUES}, got #{value.inspect}" unless ASSOCIATION_CUES.include?(value)

              value
            else
              if value == PROXIMITY_SENTENCE
                value
              else
                round_setting("#{where}[\"proximity\"]", value, 1, MAX_PROXIMITY,
                              "#{PROXIMITY_SENTENCE.inspect} or a number of words that rounds to 1 to #{MAX_PROXIMITY}")
              end
            end
        end
      end
      [types, interaction]
    end

    # The association types as a set, if each is one of ASSOCIATION_TYPES and the rule uses them.
    def self.check_associations(types, rule = RULE_STRICT)
      types = Items.string_items("source_associations", types, only_strings: false).uniq
      unknown = types - ASSOCIATION_TYPES
      raise ArgumentError, "source_associations must be drawn from #{ASSOCIATION_TYPES}, got #{unknown}" unless unknown.empty?
      raise ArgumentError, "source_associations only apply to source_rule \"#{RULE_STRICT}\"" if !types.empty? && rule != RULE_STRICT

      Set.new(types).freeze
    end

    # "Homer's", "Homer’s" or "Achilles'" without the possessive; case is the caller's.
    # No regex: it runs on every word of the literary-evidence read, as in TypeScript.
    # Where each sentence of text ends: a period, "!", "?" or newline, bar abbreviations and "3.5".
    def self.sentence_ends(text)
      skipped = Set.new
      text.to_enum(:scan, NOT_AN_END).each do
        match = Regexp.last_match
        (match.begin(0)...match.end(0)).each { |at| skipped << at if text[at] == "." }
      end
      text.to_enum(:scan, DIGIT_POINT).each { skipped << Regexp.last_match.begin(0) }
      ends = []
      text.to_enum(:scan, SENTENCE_END).each { ends << Regexp.last_match.begin(0) unless skipped.include?(Regexp.last_match.begin(0)) }
      ends
    end

    # The last size characters of before, less a word the cut left half of.
    def self.whole_words(before, size)
      tail = before.length > size ? before[-size..] : before
      if before.length > size && !before[-size - 1].match?(/\A#{S}/)
        cut = tail.match(/#{S}/)
        return cut ? tail[cut.end(0)..] : ""
      end
      tail
    end

    def self.without_possessive(word)
      return word[0...-2] if word.end_with?("'s", "’s")
      return word[0...-1] if word.end_with?("'", "’")

      word
    end

    # The names one assignment's sources supply. Build it once and pass it as `:sources`
    # for every essay on the assignment.
    class Allowlist
      # `terms` is the explicit list, lower-cased; it holds nothing a student wrote.
      # `front_only` are the terms the sources only use as the front of a longer name.
      # `associations` are the types that are on, `settings` and `interaction` every type's
      # settings and the shared cues; `vocabulary` is every word the sources use,
      # lower-cased, and a term whose last word is there never fires.
      attr_reader :terms, :front_only, :rule, :associations, :settings, :interaction, :vocabulary, :types, :interaction_patterns, :verbs, :companions

      def initialize(sources, rule = DEFAULT_RULE, associations = DEFAULT_ASSOCIATIONS, settings = nil)
        raise ArgumentError, "source_rule must be one of #{RULES}, got #{rule.inspect}" unless RULES.include?(rule)
        sources = Items.string_items("sources", sources)

        @rule = rule
        @associations = Sources.check_associations(associations, rule)
        @settings, @interaction = Sources.check_association_settings(settings)
        @types = @associations.sort.to_h { |name| [name, Association.build(@settings[name])] }
        @interaction_patterns = Interaction.build(@interaction) if @types.each_value.any? { |type| type.cue == CUE_ROLE }
        @terms = Set.new
        front = Set.new
        alone = Set.new
        texts = sources.reject { |text| text.nil? || text.empty? }
        lower = Set.new(texts.flat_map { |text| text.scan(LOWER_WORD) })
        texts.each do |text|
          text.scan(RUN) { read_run(Regexp.last_match, text, lower, front, alone) }
        end
        @front_only = (front - alone) & @terms
        @vocabulary = if @associations.any?
                        Set.new(texts.flat_map { |text| text.scan(/[#{LETTER}]+/).map(&:downcase) })
                      else
                        Set.new
                      end
        # One-word interaction verbs: "our sister told" is a role, "our sister planet" is not.
        @verbs = Set.new(@interaction.values.flatten.reject { |action| action.include?(" ") })
        # A companion's first name -> the words of the source sentences naming them.
        @companions = find_companions(texts)
      end

      private

      def find_companions(texts)
        # Every role type's terms, on or off: who the sources call a companion is a fact about them.
        return {} if @interaction_patterns.nil?

        roles = @settings.each_value.select { |settings| settings["cue"] == CUE_ROLE }
                         .map { |settings| Association.build(settings).companion }
        names = Set.new
        texts.each do |text|
          roles.each { |role| text.scan(role) { |first, second| names << (first || second).downcase } }
        end
        echoes = names.to_h { |name| [name, Set.new] }
        texts.each do |text|
          text.split(SOURCE_SENTENCE).each do |sentence|
            words = Set.new(sentence.scan(/[#{LETTER}]+/).map(&:downcase))
            (names & words).each { |name| echoes[name].merge(words - FUNCTION_WORDS - PRONOUNS - [name]) }
          end
        end
        echoes
      end

      def read_run(match, text, lower, front, alone)
        start = match.begin(0)
        raw = match[0].split(" ")
        words = raw.map { |word| Sources.without_possessive(word.downcase) }
        first = 0
        if text[[0, start - 8].max...start].match?(SENTENCE_START)
          first += 1 while first < words.length &&
                           (FUNCTION_WORDS.include?(words[first]) || lower.include?(words[first]))
        end
        (first...words.length).each do |i|
          word = words[i]
          (i + 1 < words.length && raw[i].downcase == word ? front : alone) << word
          (i...words.length).each do |last|
            next if FUNCTION_WORDS.include?(word) || FUNCTION_WORDS.include?(words[last])
            next if last == i && (word.length < 2 || lower.include?(word))

            @terms << words[i..last].join(" ")
          end
        end
      end
    end

    # Which of an allowlist's names to keep in one essay, each answered once for the whole
    # essay: under `strict`, one "my friend Daniel" masks every "Daniel" in it.
    class Document
      def initialize(allowlist, text)
        @allowlist = allowlist
        @text = text
        @answers = {}
        @sentence_near = {}
        @lowered = {}
      end

      def keeps?(name)
        key = Whitespace.split(name.downcase).map { |word| Sources.without_possessive(word) }.join(" ")
        return false unless @allowlist.terms.include?(key)
        return true if @allowlist.rule == RULE_EVERY

        @answers.fetch(key) do
          @answers[key] = !@allowlist.front_only.include?(key) && !tied_to_the_writer?(key)
        end
      end

      private

      def tied_to_the_writer?(key)
        # Only a capitalised mention ties: the first letter upper case, the rest either case.
        first, rest = key[0], key[1..]
        upper = first.upcase
        head = upper.length == 1 && upper != first && upper.downcase == first ? Regexp.escape(upper) : Regexp.escape(first)
        mention = /(?<![#{LETTER}])#{head}#{rest.chars.map(&TWO_CASE).join}(?![#{LETTER}])/
        @text.to_enum(:scan, mention).any? do
          start, finish = Regexp.last_match.offset(0)
          before = @text[[0, start - CONTEXT].max...start].downcase.tr("’", "'")
          after = @text[finish, CONTEXT].downcase
          before.match?(WITH_WRITER_BEFORE) || after.match?(WITH_WRITER_AFTER) ||
            before.match?(WRITERS_HOME) ||
            Candidates.names_someone_the_writer_knows?(@text, start, finish) ||
            associated?(start, finish, before, after)
        end
      end

      # Whether an association type on for this allowlist ties start...finish to the writer.
      def associated?(start, finish, before, after)
        patterns = @allowlist.interaction_patterns
        sentence = nil
        if patterns
          recent = Sources.whole_words(before, 70)
          return true if recent.match?(patterns.writer_acts)

          if after.match?(patterns.acts_on_writer)
            # "Don asked me" retells the source when Don is a companion it names
            # and the sentence shares a word with the source's sentences on him.
            echo = @allowlist.companions[Whitespace.split(@text[start...finish]).first.downcase]
            return true if echo.nil?

            sentence = sentence_around(start, finish)
            return true unless echo.intersect?(Set.new(sentence[0].downcase.scan(/[#{LETTER}]+/)))
          end
        end
        # A full name ("Jim Garvin") is the source's; only a cue beside it ties it to the writer.
        full_name = Whitespace.strip(@text[start...finish]).include?(" ")
        @allowlist.types.each_value do |type|
          if type.cue == CUE_ROLE
            return true if before.match?(type.before)

            role = type.after.match(after)
            # "Venus, our sister planet": a source word after the term makes it a description.
            return true if role && !describes?(after[role.end(0)..])
          end
          next if full_name

          sentence ||= sentence_around(start, finish)
          if type.proximity == PROXIMITY_SENTENCE
            # Sentence proximity: the answer is the same for every mention in it.
            key = [type.object_id, sentence[1], sentence[0].length]
            @sentence_near[key] = names_a_term?(type, lowered(sentence)) unless @sentence_near.key?(key)
            return true if @sentence_near[key]
          else
            return true if names_a_term?(type, window(sentence, start, finish, type.proximity))
          end
        end
        false
      end

      # Whether span holds a term of type that the sources do not use.
      def names_a_term?(type, span)
        span.to_enum(:scan, type.near).any? do
          # "my best friend" with "best friend" ignored: the filler words took "best",
          # so an ignored phrase is checked against the match's tail.
          words = Whitespace.split(Regexp.last_match[0])
          !@allowlist.vocabulary.include?(words.last) &&
            type.ignore.none? { |phrase| (parts = Whitespace.split(phrase)) && words.last(parts.length) == parts }
        end
      end

      # Whether rest opens with a source content word, not a function word or verb.
      def describes?(rest)
        match = /\A#{S}+([a-z]+)/.match(rest)
        return false if match.nil?

        word = match[1]
        @allowlist.vocabulary.include?(word) && !(FUNCTION_WORDS.include?(word) || @allowlist.verbs.include?(word))
      end

      # The sentence holding start...finish as written, and where it begins.
      def sentence_around(start, finish)
        # Where each sentence ends, so a mention's sentence is two searches, not a scan;
        # found on first use, since most essays never ask for a sentence.
        @ends ||= Sources.sentence_ends(@text)
        before = @ends.bsearch_index { |at| at >= start } || @ends.length
        head = before.positive? ? @ends[before - 1] + 1 : 0
        after = @ends.bsearch_index { |at| at >= finish }
        [@text[head...(after ? @ends[after] + 1 : @text.length)], head]
      end

      # The sentence lower-cased, once per sentence.
      def lowered(sentence)
        @lowered[sentence[1]] ||= sentence[0].downcase
      end

      # Up to `words` words either side of start...finish, inside its sentence.
      def window(sentence, start, finish, words)
        text, head = sentence
        left = Whitespace.split(text[0, start - head].downcase)
        right = Whitespace.split(text[(finish - head)..].downcase)
        "#{left.last(words).join(" ")} #{text[(start - head)...(finish - head)].downcase} #{right.first(words).join(" ")}"
      end
    end
  end
end
