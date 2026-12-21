# frozen_string_literal: true

module Vicary
  # Per-category or per-entity-type detector settings, `contact=skip,EMAIL=keep`.
  CATEGORIES_ENV_VAR = "VICARY_CATEGORIES"

  # Detector categories: which kinds of PII a host masks, skips or keeps.
  #
  # Every entity type vicary can mint belongs to one category. Each category, and
  # each type inside it, is set to one of three modes:
  #
  # * `on` — detect and mask. Every category's default.
  # * `skip` — the detector does not run, as if it did not exist, so another pass
  #   may still mask that text (a name inside an email with `contact=skip`).
  # * `keep` — detect, leave the text as written, and exempt it from every later
  #   pass, so an email with `contact=keep` comes through whole.
  #
  # A type's setting overrides its category's. Settings come from the call site,
  # or else `VICARY_CATEGORIES`, or else the defaults. A name that is no category
  # or type (names are exact: `contact`, `EMAIL`), a name given twice, or a mode that
  # is not one of the three (modes ignore case) is refused rather than ignored: a typo there would otherwise mask what a host meant to keep, or keep
  # what it meant to mask, without a word.
  module Categories
    ON = "on"
    SKIP = "skip"
    KEEP = "keep"
    MODES = [ON, SKIP, KEEP].freeze

    # Category -> the entity types it switches, as approved for 0.4.0 (D2).
    CATEGORIES = {
      "people" => %w[NAME PERSON],
      "contact" => %w[EMAIL PHONE],
      "online" => %w[URL USERNAME IP_ADDRESS MAC_ADDRESS],
      "location" => %w[ADDRESS ZIP_CODE LOCATION],
      "identity" => %w[AGE DATE_OF_BIRTH US_SOCIAL_SECURITY_NUMBER
                       US_PASSPORT_NUMBER DRIVER_ID LICENSE_PLATE STUDENT_ID],
      "finance" => %w[CREDIT_DEBIT_CARD_NUMBER CREDIT_DEBIT_CARD_CVV
                      CREDIT_DEBIT_CARD_EXPIRY US_BANK_ACCOUNT_NUMBER
                      US_BANK_ROUTING_NUMBER PIN INTERNATIONAL_BANK_ACCOUNT_NUMBER],
      "credentials" => %w[PASSWORD AWS_ACCESS_KEY AWS_SECRET_KEY],
      "affiliation" => %w[ORGANIZATION SCHOOL],
      "vehicle" => %w[VEHICLE_IDENTIFICATION_NUMBER],
    }.freeze

    # Every category's mode when nothing is set.
    DEFAULT_CATEGORY_MODES = CATEGORIES.keys.to_h { |category| [category, ON] }.freeze

    # Entity type -> its category.
    CATEGORY_OF = CATEGORIES.flat_map { |category, kinds| kinds.map { |kind| [kind, category] } }.to_h.freeze

    class << self
      # `"contact=skip, EMAIL=keep"` -> `{"contact" => "skip", "EMAIL" => "keep"}`.
      def parse(raw, source = "categories")
        settings = {}
        raw.split(",").each do |item|
          item = Whitespace.strip(item)
          next if item.empty?

          key, sep, mode = item.partition("=")
          raise ArgumentError, "#{source} entry #{item.inspect} is not name=mode" if sep.empty?

          key = Whitespace.strip(key)
          raise ArgumentError, "#{source} names #{key.inspect} twice" if settings.key?(key)

          settings[key] = Whitespace.strip(mode).downcase
        end
        settings
      end

      # Every entity type's mode, from the call site, the environment or the defaults.
      #
      # `settings` maps a category (lower case) or an entity type (upper case) to a
      # mode; a string is parsed as `VICARY_CATEGORIES` is. `nil` reads the environment.
      def resolve(settings = nil)
        source = "categories"
        settings, source = ENV.fetch(CATEGORIES_ENV_VAR, ""), CATEGORIES_ENV_VAR if settings.nil?
        if settings.is_a?(String)
          settings = parse(settings, source)
        elsif !settings.is_a?(Hash)
          raise ArgumentError, "categories must be a Hash or a #{CATEGORIES_ENV_VAR} string, " \
                               "not #{settings.class}"
        end
        category_modes = DEFAULT_CATEGORY_MODES.dup
        type_modes = {}
        settings.each do |key, mode|
          # Keys are exact; a mode is a word, so its case is not a difference.
          mode = mode.downcase if mode.is_a?(String)
          unless MODES.include?(mode)
            raise ArgumentError, "detector mode for #{key.inspect} must be one of " \
                                 "#{MODES.join(', ')}, not #{mode.inspect}"
          end
          if CATEGORIES.key?(key)
            category_modes[key] = mode
          elsif CATEGORY_OF.key?(key)
            type_modes[key] = mode
          else
            raise ArgumentError, "#{key.inspect} is no detector category " \
                                 "(#{CATEGORIES.keys.join(', ')}) or entity type " \
                                 "(#{CATEGORY_OF.keys.join(', ')})"
          end
        end
        CATEGORY_OF.to_h { |kind, category| [kind, type_modes.fetch(kind) { category_modes[category] }] }
      end

      # Whether `modes` is today's behaviour: every type detected and masked.
      def all_on?(modes)
        modes.values.all? { |mode| mode == ON }
      end
    end
  end
end
