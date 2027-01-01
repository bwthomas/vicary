# frozen_string_literal: true

require "json"
require "monitor"
require "pathname"
require "set"

module Vicary
  # Path to a JSON file of word-list settings (extend or replace a bundled list).
  LISTS_ENV_VAR = "VICARY_LISTS"

  # Swappable word lists: extend or replace any of the twelve bundled lists, per call.
  #
  # A host passes `lists:` to {Vicary.redact} (or sets `VICARY_LISTS` to a JSON file
  # holding the same mapping), or else gets the bundled lists unchanged:
  #
  # * an Array of entries, or a path (String or Pathname) to a file of them, **extends**
  #   the bundled list;
  # * `{"replace" => <entries or path>}` **replaces** it (`{"extend" => ...}` is also
  #   accepted, and means the bare form).
  #
  # A file holds one entry per line; `#` lines and blank lines are skipped. Entries are
  # folded the way the bundled list is keyed. An entry its list can never match, or an
  # unknown list name, raises ArgumentError rather than leaving the bundled list in
  # force without a word.
  #
  # Scope is the call, never the process: {use} sets the active set in fiber-local
  # storage for the block it wraps, and every lookup outside one reads the bundled
  # lists. Identical settings share one compiled {ListSet}.
  module Lists
    GIVEN_NAMES = "given_names"
    HONORIFICS = "honorifics"
    WORKS = "works"
    NOTABLE_PEOPLE = "notable_people"
    LITERARY = "literary"
    PLACES = "places"
    DEMONYMS = "demonyms"
    SETTLEMENTS = "settlements"
    STOP_WORDS_NEVER_CAPITALISED = "stop_words_never_capitalised"
    STOP_WORDS_SOMETIMES_CAPITALISED = "stop_words_sometimes_capitalised"
    WORDS_BESIDE_A_NAME = "words_beside_a_name"
    WORDS_BEFORE_A_LANDMARK = "words_before_a_landmark"
    # The twelve list names, one per bundled list.
    NAMES = [
      GIVEN_NAMES, HONORIFICS, WORKS, NOTABLE_PEOPLE, LITERARY, PLACES, DEMONYMS,
      SETTLEMENTS, STOP_WORDS_NEVER_CAPITALISED, STOP_WORDS_SOMETIMES_CAPITALISED, WORDS_BESIDE_A_NAME,
      WORDS_BEFORE_A_LANDMARK
    ].freeze

    EXTEND = "extend"
    REPLACE = "replace"
    OPERATIONS = [EXTEND, REPLACE].freeze

    # Lists whose every entry is one word; a longer entry could never match.
    SINGLE_WORD = [GIVEN_NAMES, HONORIFICS, LITERARY, DEMONYMS,
                   STOP_WORDS_NEVER_CAPITALISED, STOP_WORDS_SOMETIMES_CAPITALISED, WORDS_BESIDE_A_NAME,
                   WORDS_BEFORE_A_LANDMARK].freeze

    # Fiber-local (Thread#[]), so threads and fibers never see each other's set.
    ACTIVE_KEY = :vicary_active_lists

    # Distinct settings kept compiled at once; each holds its own gazetteer copy (~7 MB).
    CACHE_LIMIT = 16
    CACHE = {}
    CACHE_LOCK = Monitor.new
    # Python's str.splitlines boundaries, so a list file splits the same in every port.
    LINE_BREAK = /\r\n|[\n\r\v\f\u001c-\u001e\u0085  ]/
    private_constant :CACHE, :CACHE_LOCK, :LINE_BREAK

    # The gazetteer tiers a bundled index was built from, as `Gazetteer::Index.new` reads them.
    TierSource = Struct.new(:tiers, :meta)
    private_constant :TierSource

    # The twelve lists after a host's settings, compiled once per distinct setting.
    class ListSet
      attr_reader :key

      def initialize(key)
        @key = key
        @built = {}
        @lock = Monitor.new
      end

      # The gazetteer index carrying this set's tiers; its derived title heads and prefixes
      # are its own, so a swapped `works` list re-derives them.
      def gazetteer
        memo(:gazetteer) { build_gazetteer }
      end

      def never_capitalised
        memo(:never) { apply(STOP_WORDS_NEVER_CAPITALISED, Candidates.never_capitalised) }
      end

      # Never-capitalised words plus the sometimes-capitalised ones: every word that is not a name.
      def stop_words
        memo(:stop) do
          never_capitalised | apply(STOP_WORDS_SOMETIMES_CAPITALISED, Candidates.sometimes_capitalised)
        end
      end

      def words_beside_a_name
        memo(:beside) { apply(WORDS_BESIDE_A_NAME, Candidates.words_beside_a_name) }
      end

      def words_before_a_landmark
        memo(:before_landmark) { apply(WORDS_BEFORE_A_LANDMARK, Candidates.words_before_a_landmark) }
      end

      def honorifics
        memo(:honorifics) do
          setting = setting_for(HONORIFICS)
          if setting.nil?
            Candidates::HONORIFICS
          elsif setting[0] == REPLACE
            setting[1]
          else
            Candidates::HONORIFICS + setting[1].reject { |e| Candidates::HONORIFICS.include?(e) }
          end
        end
      end

      def honorific_set
        memo(:honorific_set) { Set.new(honorifics.map(&:downcase)).freeze }
      end

      def candidate_re
        memo(:candidate_re) { Candidates.compile_candidate_re(honorifics) }
      end

      private

      def memo(slot)
        return @built[slot] if @built.key?(slot)

        @lock.synchronize { @built.fetch(slot) { @built[slot] = yield } }
      end

      def setting_for(name)
        entry = @key.find { |listed, _, _| listed == name }
        entry && [entry[1], entry[2]]
      end

      def apply(name, bundled)
        setting = setting_for(name)
        return bundled if setting.nil?

        setting[0] == REPLACE ? Set.new(setting[1]).freeze : (bundled | setting[1]).freeze
      end

      def build_gazetteer
        base = Gazetteer.load_base
        replaced_given = setting_for(GIVEN_NAMES)&.first == REPLACE
        full = base.full
        short = base.short
        people = setting_for(NOTABLE_PEOPLE)
        if people
          operation, entries = people
          single, multi = entries.partition { |e| Lists.short?(e) }
          full = operation == REPLACE ? Set.new(multi) : full | multi
          short = operation == REPLACE ? Set.new(single) : short | single
        end
        tiers = {
          "full" => full, "short" => short,
          "given" => apply(GIVEN_NAMES, base.given),
          # Replacing the given names replaces the corroboration increment too, so the
          # list a host wrote is the whole of what vouches for a name.
          "given_corroboration" => replaced_given ? Set.new : base.given_corroboration,
          "title" => apply(WORKS, base.title),
          "literary" => apply(LITERARY, base.literary),
          "place" => apply(PLACES, base.place),
          "demonym" => apply(DEMONYMS, base.demonym),
          "settlement" => apply(SETTLEMENTS, base.settlement)
        }.transform_values(&:freeze)
        Gazetteer::Index.new(TierSource.new(tiers, base.meta))
      end
    end

    class << self
      # The list set for `lists`, else `VICARY_LISTS`, else nil (the bundled lists).
      def resolve(lists = nil)
        return lists if lists.is_a?(ListSet)
        return compiled(parse(lists)) unless lists.nil?

        path = ENV.fetch(LISTS_ENV_VAR, "").strip
        return nil if path.empty?

        file = File.expand_path(path)
        memo = CACHE_LOCK.synchronize { @env_memo }
        return memo[:set] if memo && memo[:files].first == file && stamp_of(memo[:files]) == memo[:stamp]

        # Stamp each file before reading it, so an edit that lands mid-read forces a re-read next call.
        file_stamp = stamp_of([file])
        given = read_json(path)
        base = Pathname.new(file).dirname
        begin
          named = given.is_a?(Hash) ? list_files(given, base) : []
          stamp = file_stamp + stamp_of(named)
          set = compiled(parse(given, base))
        rescue ArgumentError => e
          raise ArgumentError, "#{LISTS_ENV_VAR}=#{path}: #{e.message}"
        end
        CACHE_LOCK.synchronize { @env_memo = { files: [file, *named], stamp: stamp, set: set } }
        set
      end

      # The set in force for this call, or nil for the bundled lists.
      def active
        Thread.current[ACTIVE_KEY]
      end

      # Run the block against `list_set` (nil: the bundled lists), restoring the previous set after.
      def use(list_set)
        previous = Thread.current[ACTIVE_KEY]
        return yield if list_set.nil? && previous.nil?

        Thread.current[ACTIVE_KEY] = list_set
        begin
          yield
        ensure
          Thread.current[ACTIVE_KEY] = previous
        end
      end

      # The stop words for this call: the swapped set's, else the bundled union.
      def stop_words
        active&.stop_words || Candidates.stop_words
      end

      # Canonical, hashable form of `settings`: `[[name, operation, entries], ...]`, sorted by name.
      def parse(settings, base = nil)
        raise ArgumentError, "lists must be a mapping of list name to entries, got #{settings.class}" \
          unless settings.is_a?(Hash)

        named = {}
        settings.each do |name, value|
          name = name.to_s if name.is_a?(Symbol)
          raise ArgumentError, "unknown word list #{name.inspect}; known: #{NAMES.join(', ')}" \
            unless NAMES.include?(name)
          raise ArgumentError, "word list #{name.inspect} is set twice" if named.key?(name)

          named[name] = value
        end
        named.keys.sort.map { |name| [name, *entries_for(name, named[name], base)].freeze }.freeze
      end

      # Whether a notable-people entry is short-tier: one token, or a particle-led pair or triple.
      def short?(key)
        tokens = key.split(" ")
        tokens.length == 1 || (tokens.length <= 3 && Gazetteer::PARTICLES.include?(tokens[0]))
      end

      private

      # The one compiled set for `key`, least recently used evicted past CACHE_LIMIT.
      def compiled(key)
        return nil if key.empty?

        CACHE_LOCK.synchronize do
          found = CACHE.delete(key) || ListSet.new(key)
          CACHE[key] = found
          CACHE.delete(CACHE.each_key.first) while CACHE.size > CACHE_LIMIT
          found
        end
      end

      # The list files a parsed `VICARY_LISTS` mapping names, resolved beside it.
      def list_files(given, base)
        given.values.filter_map do |value|
          inner = value.is_a?(Hash) ? value.values.first : value
          (base + inner).to_s if inner.is_a?(String)
        end
      end

      # Each file's mtime and size; a file that went missing stamps as such, so the next call
      # re-reads and refuses.
      def stamp_of(files)
        files.map do |file|
          stat = File.stat(file)
          [stat.mtime.to_r, stat.size]
        rescue SystemCallError
          :missing
        end
      end

      # The offset of the first byte of +raw+ that is not well-formed UTF-8, or nil. It is the
      # start of the bad sequence, as Python's decoder reports it.
      def invalid_utf8_offset(raw)
        bytes = raw.b.bytes
        i = 0
        while i < bytes.length
          b = bytes[i]
          if b < 0x80 then i += 1
          else
            lo = 0x80
            hi = 0xbf
            need =
              case b
              when 0xc2..0xdf then 1
              when 0xe0 then lo = 0xa0 and 2
              when 0xed then hi = 0x9f and 2
              when 0xe1..0xef then 2
              when 0xf0 then lo = 0x90 and 3
              when 0xf4 then hi = 0x8f and 3
              when 0xf1..0xf3 then 3
              else return i
              end
            1.upto(need) do |k|
              c = bytes[i + k]
              return i if c.nil? || c < (k == 1 ? lo : 0x80) || c > (k == 1 ? hi : 0xbf)
            end
            i += need + 1
          end
        end
        nil
      end

      # +raw+ as UTF-8 without a BOM; raises naming the offset of the first bad byte.
      def decode_utf8(raw)
        raw = raw.b
        bom = raw.start_with?("\xEF\xBB\xBF".b) ? 3 : 0
        bad = invalid_utf8_offset(raw.byteslice(bom..))
        raise EncodingError, "invalid UTF-8 at byte #{bad + bom}" if bad

        raw.byteslice(bom..).force_encoding(Encoding::UTF_8)
      end

      def read_json(path)
        JSON.parse(decode_utf8(File.binread(path)))
      rescue SystemCallError, JSON::ParserError, EncodingError => e
        raise ArgumentError, "#{LISTS_ENV_VAR}=#{path}: #{e.message}"
      end

      def read_lines(name, path, base)
        target = Pathname.new(path.to_s)
        target = base + target if base && !target.absolute?
        text = decode_utf8(File.binread(target.to_s))

        text.split(LINE_BREAK).map { |line| Whitespace.strip(line) }
            .reject { |line| line.empty? || line.start_with?("#") }
      rescue SystemCallError, EncodingError => e
        raise ArgumentError, "list #{name}: cannot read word list #{target}: #{e.message}"
      end

      # `[operation, folded entries]` for one list's setting.
      def entries_for(name, value, base)
        operation = EXTEND
        if value.is_a?(Hash)
          ops = value.keys.map { |k| k.is_a?(Symbol) ? k.to_s : k }
          unless ops.length == 1 && OPERATIONS.include?(ops.first)
            raise ArgumentError, "list #{name.inspect}: a mapping holds exactly one of " \
                                 "#{OPERATIONS.inspect}, got #{ops.sort_by(&:to_s).inspect}"
          end
          operation = ops.first
          value = value.values.first
        end
        raw =
          case value
          when String, Pathname then read_lines(name, value, base)
          when ->(entries) { entries.respond_to?(:each) }
            Items.string_items("list #{name.inspect}", value, only_strings: false)
          else
            raise ArgumentError, "list #{name.inspect}: expected entries, a path, or " \
                                 "{\"replace\" => ...}, got #{value.class}"
          end
        [operation, raw.map { |entry| fold(name, entry) }.uniq.sort.freeze]
      end

      # `entry` as list `name` keys it, or an ArgumentError naming why it never could match.
      def fold(name, entry)
        raise ArgumentError, "list #{name.inspect}: entries are strings, got #{entry.inspect}" \
          unless entry.is_a?(String)

        case name
        when HONORIFICS
          # "dr." and "Dr" both key as "Dr": the pattern takes the stop itself and matches the title capitalised.
          word = Whitespace.strip(entry).delete_suffix(".")
          raise ArgumentError, "list #{name.inspect}: #{entry.inspect} is not one word of letters" \
            unless word.match?(/\A\p{L}+\z/)

          # A one-case entry ("hon", "HON") reads as the title is written; a mixed one ("PhD") is kept.
          one_case = [word.downcase, word.upcase].include?(word)
          one_case ? word[0].upcase + word[1..].downcase : word
        when STOP_WORDS_NEVER_CAPITALISED, STOP_WORDS_SOMETIMES_CAPITALISED, WORDS_BESIDE_A_NAME,
             WORDS_BEFORE_A_LANDMARK
          key = Whitespace.strip(entry).downcase
          if key.empty? || Whitespace.split(key).length != 1 || Candidates.fold(key) != key
            raise ArgumentError, "list #{name.inspect}: #{entry.inspect} can never match; a stop word " \
                                 "is one word with no clitic or edge punctuation"
          end
          key
        else
          key = Gazetteer.normalize(entry)
          raise ArgumentError, "list #{name.inspect}: #{entry.inspect} is empty once folded" if key.empty?

          words = key.split(" ").length
          if SINGLE_WORD.include?(name) && words != 1
            raise ArgumentError, "list #{name.inspect}: #{entry.inspect} is #{words} words; " \
                                 "this list holds one-word entries"
          end
          if name == WORKS && words < 2
            raise ArgumentError, "list #{name.inspect}: #{entry.inspect} is one word; " \
                                 "titles are two words or more"
          end
          key
        end
      end
    end
  end
end
