# frozen_string_literal: true

# Full dates are read in ASCII only, so every port's regex engine agrees (python/tests/test_dates.py).

require "minitest/autorun"

require "vicary"

class DatesTest < Minitest::Test
  D = Vicary::Dates

  def test_a_month_in_either_ascii_case_reads
    assert_equal [[2011, 5, 3], [2011, 5, 3]],
                 D.full_dates("on MAY 3rd, 2011 and 3 of may 2011").map { |_, _, date| date }
  end

  def test_a_non_ascii_month_or_digit_is_no_date_and_does_not_raise
    # "auguſt" once matched under IGNORECASE in Python and then raised on the month lookup.
    assert_empty D.full_dates("auguſt 3, 2011, ſept 9, 2012, ٣/١٤/٢٠١١, ３/１４/２０１１").to_a
  end

  def test_a_word_glued_to_the_month_is_no_date
    assert_empty D.full_dates("éMay 3, 2011").to_a
  end
end
