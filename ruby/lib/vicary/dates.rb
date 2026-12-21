# frozen_string_literal: true

require "date"
require "set"

module Vicary
  # Full calendar dates (day, month and year), read wherever they appear.
  #
  # The Ruby port of `python/src/vicary/dates.py`. A full date whose year falls in the
  # last {RECENT_YEARS} years may be a student's or a relative's birth date even with no
  # cue beside it ("My mom wrote 3/14/2011 in my baby book"), so the classifier masks it
  # as one. A date the assignment's sources also print ("NHTSA, 8 May 2019") is the
  # source's, not the writer's, and stays.
  module Dates
    # How far back a full date is still read as a possible birth date (Blake, 2026-12-19).
    RECENT_YEARS = 64

    MONTHS = %w[january february march april may june july august september october november december].freeze
    MONTH_NUMBER = begin
      numbers = MONTHS.each_with_index.to_h { |name, i| [name, i + 1] }
      MONTHS.each_with_index { |name, i| numbers[name[0, 3]] = i + 1 }
      numbers["sept"] = 9
      numbers.freeze
    end
    # `word` matching either ASCII case only, so "ſept" is no month in any port.
    ASCII_CASELESS = ->(word) { word.chars.map { |c| "[#{c}#{c.upcase}]" }.join }
    MONTH = "(#{MONTH_NUMBER.keys.sort_by { |name| -name.length }.map(&ASCII_CASELESS).join("|")})\\.?"
    DAY = "([0-9]{1,2})(?:#{%w[st nd rd th].map(&ASCII_CASELESS).join("|")})?"
    # Python's Unicode `\b`, spelt out: Ruby's `\w` is ASCII.
    NOT_WORD_BEFORE = '(?<![\p{L}\p{N}_])'
    NOT_WORD_AFTER = '(?![\p{L}\p{N}_])'
    # ASCII digits and letters only: a Unicode `\d` or case fold differs between the ports' engines.
    NUMERIC_DATE = '(?<![0-9/-])([0-9]{1,2})([/-])([0-9]{1,2})\2([0-9]{4}|[0-9]{2})(?![0-9/-])'
    FULL_DATE = Regexp.new(
      "#{NUMERIC_DATE}" \
      "|#{NOT_WORD_BEFORE}#{MONTH}\\p{White_Space}+#{DAY},?\\p{White_Space}+([0-9]{4})#{NOT_WORD_AFTER}" \
      "|#{NOT_WORD_BEFORE}#{DAY}\\p{White_Space}+(?:#{ASCII_CASELESS.call("of")}\\p{White_Space}+)?#{MONTH},?" \
      "\\p{White_Space}+([0-9]{4})#{NOT_WORD_AFTER}",
    )
    # A year is two or four ASCII digits, and only the numeric form takes two: a text with
    # no two-digit run holds no date, one with no four-digit run only numeric ones.
    NUMERIC_ONLY = Regexp.new(NUMERIC_DATE)
    TWO_DIGITS = /[0-9]{2}/
    FOUR_DIGITS = /[0-9]{4}/

    module_function

    # `[start, end, [year, month, day]]` for each valid full date in `text`. Numeric
    # dates read month first, as US schools write them.
    def full_dates(text)
      return [] unless TWO_DIGITS.match?(text)

      scan = FOUR_DIGITS.match?(text) ? FULL_DATE : NUMERIC_ONLY
      this_year = Date.today.year
      out = []
      pos = 0
      while (m = scan.match(text, pos))
        g = m.captures
        if !g[0].nil?
          month = g[0].to_i
          day = g[2].to_i
          year = g[3].to_i
          year += 2000 + year <= this_year ? 2000 : 1900 if g[3].length == 2
        elsif !g[4].nil?
          month = MONTH_NUMBER[g[4].downcase]
          day = g[5].to_i
          year = g[6].to_i
        else
          day = g[7].to_i
          month = MONTH_NUMBER[g[8].downcase]
          year = g[9].to_i
        end
        # Python's `datetime.date` is proleptic Gregorian and starts at year 1.
        out << [m.begin(0), m.end(0), [year, month, day]] if year >= 1 && Date.valid_date?(year, month, day, Date::GREGORIAN)
        pos = m.end(0)
      end
      out
    end

    # Whether `date`'s year is within the last {RECENT_YEARS} years.
    def recent?(date)
      this_year = Date.today.year
      this_year - RECENT_YEARS <= date[0] && date[0] <= this_year
    end

    # Every full date the given texts print.
    def dates_in(texts)
      Set.new(texts.flat_map { |text| full_dates(text).map { |_, _, date| date } })
    end
  end
end
