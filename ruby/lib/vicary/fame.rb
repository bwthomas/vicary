# frozen_string_literal: true

require "zlib"

module Vicary
  # The fame dial: keep a `full_name`-tier notable only at or above a sitelink count.
  #
  # The gazetteer's `full` tier is cut at 10 Wikidata sitelinks, and most of its names are
  # people a student is far more likely to share a name with than to write about.
  # `full_name_min_sitelinks` raises that cut at runtime: a full name whose human has fewer
  # sitelinks stops counting as notable, so it masks and does not corroborate a bare surname.
  # 10, the default, is the tier as shipped and never opens `fame.txt.gz`.
  #
  # The asset is written by `vicary_build.fame`; each name sits in the highest band it
  # reaches, so a name is kept at `level` when its band is >= `level`. Mirrors
  # `python/src/vicary/fame.py`.
  module Fame
    FAME_ASSET = "fame.txt.gz"
    SUPPORTED_FORMAT = 1
    # The settings the dial takes. 10 is the `full` tier's own cut, so the default.
    FAME_LEVELS = [10, 20, 50, 100, 200].freeze
    DEFAULT_FULL_NAME_MIN_SITELINKS = 10

    LOCK = Mutex.new

    class << self
      # +level+ as one of {FAME_LEVELS}, or ArgumentError. Only an Integer in the set
      # passes: true, "20", 20.0 and nil are refused.
      def check_full_name_min_sitelinks(level)
        unless level.is_a?(Integer) && FAME_LEVELS.include?(level)
          raise ArgumentError,
                "full_name_min_sitelinks must be one of #{FAME_LEVELS.join(', ')}; got #{level.inspect}"
        end

        level
      end

      # Parse the decompressed asset text into `{key => band}`. Raises
      # {Asset::FormatError} on a missing header, an unknown format or a truncated band.
      def parse(text)
        bands = {}
        declared = {}
        counted = {}
        current = nil
        saw_header = false
        text.split("\n").each do |line|
          if line.start_with?("#!")
            head, _, rest = line[2..].partition(" ")
            if head == "fame"
              saw_header = true
              unless Integer(rest.strip, 10) == SUPPORTED_FORMAT
                raise Asset::FormatError, "fame asset format #{rest.strip} is not #{SUPPORTED_FORMAT}"
              end
            elsif head == "band"
              band, _, count = rest.partition(" ")
              current = Integer(band, 10)
              declared[current] = Integer(count, 10)
              counted[current] = 0
            end
            next
          end
          if !line.empty? && !current.nil?
            bands[line] = current
            counted[current] += 1
          end
        end
        raise Asset::FormatError, "fame asset has no format header" unless saw_header

        declared.each do |level, want|
          next if counted[level] == want

          raise Asset::FormatError,
                "fame band #{level} declares #{want} entries, found #{counted[level]} — asset is truncated"
        end
        bands
      end

      # Gazetteer key -> highest band reached. Loaded once, on first use.
      def bands
        return @bands if @bands

        LOCK.synchronize do
          @bands ||= load_bands
        end
      end

      # Forget the loaded bands. For tests.
      def reset_cache
        LOCK.synchronize { @bands = nil }
      end

      # +notable+, except a `full_name` name below +level+ sitelinks is not. Level 10
      # returns +notable+ itself, so the default costs nothing and never opens the asset.
      def dialled(notable, tier, level)
        level = check_full_name_min_sitelinks(level)
        return notable if level == DEFAULT_FULL_NAME_MIN_SITELINKS

        table = bands
        lambda do |name|
          next false unless notable.call(name)
          next true unless tier.call(name) == "full_name"

          table.fetch(Gazetteer.normalize(name), 10) >= level
        end
      end

      private

      # Raised, never "nothing is famous enough": that fallback masks every notable and
      # reads as a tuning change.
      def load_bands
        dir = Asset.search_path.find { |d| d.join(FAME_ASSET).file? }
        if dir.nil?
          raise Asset::MissingAssetError,
                "no #{FAME_ASSET} found. Looked in: #{Asset.search_path.join(', ')}. " \
                "In a checkout, run `rake sync_assets`."
        end
        parse(Zlib::GzipReader.new(StringIO.new(dir.join(FAME_ASSET).binread)).read.force_encoding("UTF-8"))
      rescue Zlib::Error, SystemCallError => e
        raise Asset::MissingAssetError, "fame asset missing or unreadable: #{e.message}"
      end
    end
  end
end
