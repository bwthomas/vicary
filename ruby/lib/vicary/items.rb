# frozen_string_literal: true

module Vicary
  # One reading of "a list of strings" for every option that takes one; mirrors
  # `python/src/vicary/_items.py`.
  module Items
    # +value+'s items as an Array, for any option that expects a list of strings.
    #
    # Duck-typed: anything that responds to +each+ is accepted (Array, Set, Enumerator). A
    # Hash is a mistake worth a warning but not a refusal: its values are used, and they
    # must all be Strings. A String or an object that cannot +each+ raises ArgumentError.
    # With +only_strings+ the items must be Strings too; a caller that checks each item
    # against a pattern passes +false+ and keeps its own message. Messages name classes,
    # never the payload, which may be a student's essay.
    def self.string_items(where, value, only_strings: true)
      raise ArgumentError, "#{where} must be a list of strings, not one String" if value.is_a?(String)
      raise ArgumentError, "#{where} must be a list of strings, not #{value.class}" unless value.respond_to?(:each)

      if value.is_a?(Hash)
        warn "#{where} is a mapping, not a list; using its values"
        items = value.values
        raise ArgumentError, "#{where} is a mapping whose values must all be strings" unless items.all?(String)

        return items
      end
      items = value.to_enum(:each).to_a
      if only_strings
        kinds = items.reject { |item| item.is_a?(String) }.map { |item| item.class.name }.uniq.sort
        raise ArgumentError, "#{where} must hold only strings, got #{kinds.join(", ")}" unless kinds.empty?
      end
      items
    end
  end
end
