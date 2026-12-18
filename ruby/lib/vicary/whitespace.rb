# frozen_string_literal: true

module Vicary
  # The one whitespace class every port reads: the Unicode White_Space property (25
  # characters, listed in conformance/whitespace.json). U+001C-001F and U+FEFF are not
  # members. Ruby's `\s` and `String#strip` are ASCII-only, so text is never stripped or
  # split except through this module.
  module Whitespace
    # Spliced into a pattern string; regex literals write `\p{White_Space}` directly.
    CLASS = "\\p{White_Space}"
    EDGES = /\A\p{White_Space}+|\p{White_Space}+\z/
    RUN = /\p{White_Space}+/

    module_function

    # Python's bare `str.strip()`.
    def strip(text)
      text.gsub(EDGES, "")
    end

    # Python's bare `str.split()`: fields between runs, none empty.
    def split(text)
      text.split(RUN).reject(&:empty?)
    end

    # Python's `not text.strip()`.
    def blank?(text)
      !text.match?(/\P{White_Space}/)
    end
  end
end
