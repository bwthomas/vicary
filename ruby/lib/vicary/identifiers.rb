# frozen_string_literal: true

module Vicary
  # Checksummed identifiers: IBAN (ISO 13616) and VIN (ISO 3779).
  #
  # Both are long runs of letters and digits that no regex alone separates from an
  # order number or a product code, so each span is claimed only when its checksum
  # holds: precision first, a malformed number is left as written. Upper case only,
  # as both standards print them.
  module Identifiers
    # ISO 13616 registry: country code -> total IBAN length.
    IBAN_LENGTHS = {
      "AD" => 24, "AE" => 23, "AL" => 28, "AT" => 20, "AZ" => 28, "BA" => 20, "BE" => 16,
      "BG" => 22, "BH" => 22, "BI" => 27, "BR" => 29, "BY" => 28, "CH" => 21, "CR" => 22,
      "CY" => 28, "CZ" => 24, "DE" => 22, "DJ" => 27, "DK" => 18, "DO" => 28, "EE" => 20,
      "EG" => 29, "ES" => 24, "FI" => 18, "FK" => 18, "FO" => 18, "FR" => 27, "GB" => 22,
      "GE" => 22, "GI" => 23, "GL" => 18, "GR" => 27, "GT" => 28, "HR" => 21, "HU" => 28,
      "IE" => 22, "IL" => 23, "IQ" => 23, "IS" => 26, "IT" => 27, "JO" => 30, "KW" => 30,
      "KZ" => 20, "LB" => 28, "LC" => 32, "LI" => 21, "LT" => 20, "LU" => 20, "LV" => 21,
      "LY" => 25, "MC" => 27, "MD" => 24, "ME" => 22, "MK" => 19, "MN" => 20, "MR" => 27,
      "MT" => 31, "MU" => 30, "NI" => 28, "NL" => 18, "NO" => 15, "OM" => 23, "PK" => 24,
      "PL" => 28, "PS" => 29, "PT" => 25, "QA" => 29, "RO" => 24, "RS" => 22, "RU" => 33,
      "SA" => 24, "SC" => 31, "SD" => 18, "SE" => 24, "SI" => 19, "SK" => 24, "SM" => 27,
      "SO" => 23, "ST" => 25, "SV" => 28, "TL" => 23, "TN" => 24, "TR" => 26, "UA" => 29,
      "VA" => 22, "VG" => 24, "XK" => 20, "YE" => 30,
    }.freeze

    # Where an IBAN may start: two capitals and two digits, not inside a word.
    IBAN_START = /(?<![A-Za-z0-9])[A-Z]{2}[0-9]{2}/
    ALNUM_UPPER = /\A[A-Z0-9]\z/
    ALNUM = /\A[A-Za-z0-9]\z/

    # 17 characters, no I, O or Q, not inside a longer alphanumeric run.
    VIN = /(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])/
    VIN_VALUES = (
      ("0".."9").to_h { |d| [d, d.to_i] }
        .merge("ABCDEFGH".chars.zip(1..8).to_h)
        .merge("JKLMN".chars.zip(1..5).to_h)
        .merge("P" => 7, "R" => 9)
        .merge("STUVWXYZ".chars.zip(2..9).to_h)
    ).freeze
    VIN_WEIGHTS = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2].freeze

    class << self
      # ISO 7064 mod 97-10 over the compact IBAN: rotate four, letters A=10..Z=35, remainder 1.
      def iban_ok?(compact)
        remainder = 0
        (compact[4..] + compact[0, 4]).each_char do |ch|
          digits = ch.match?(/[A-Z]/) ? (ch.ord - 55).to_s : ch
          digits.each_char { |d| remainder = (remainder * 10 + d.ord - 48) % 97 }
        end
        remainder == 1
      end

      # `[start, end]` of each checksum-valid IBAN, plain or in groups of four.
      def iban_spans(text)
        spans = []
        n = text.length
        pos = 0
        while (m = IBAN_START.match(text, pos))
          pos = m.end(0)
          length = IBAN_LENGTHS[m[0][0, 2]]
          next if length.nil?

          i = m.end(0)
          count = 4
          while count < length
            # One space is allowed at each group of four, never inside one.
            i += 1 if (count % 4).zero? && i < n && text[i] == " "
            break if i >= n || !text[i].match?(ALNUM_UPPER)

            i += 1
            count += 1
          end
          next if count < length || (i < n && text[i].match?(ALNUM))

          spans << [m.begin(0), i] if iban_ok?(text[m.begin(0)...i].delete(" "))
        end
        spans
      end

      # ISO 3779 check digit (position 9): weighted sum mod 11, `10` written `X`.
      def vin_ok?(vin)
        total = vin.each_char.zip(VIN_WEIGHTS).sum { |ch, w| VIN_VALUES.fetch(ch) * w }
        expected = (total % 11) == 10 ? "X" : (total % 11).to_s
        vin[8] == expected
      end

      # `[start, end]` of each checksum-valid VIN. A run with no letter or no digit is no VIN.
      def vin_spans(text)
        spans = []
        pos = 0
        while (m = VIN.match(text, pos))
          pos = m.end(0)
          run = m[0]
          next unless run.match?(/[0-9]/) && run.match?(/[A-Z]/) && vin_ok?(run)

          spans << [m.begin(0), m.end(0)]
        end
        spans
      end
    end
  end
end
