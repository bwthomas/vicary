"""Full dates are read in ASCII only, so every port's regex engine agrees."""
from vicary import dates


def test_a_month_in_either_ascii_case_reads():
    assert [d for _, _, d in dates.full_dates("on MAY 3rd, 2011 and 3 of may 2011")] == [
        (2011, 5, 3), (2011, 5, 3)]


def test_a_non_ascii_month_or_digit_is_no_date_and_does_not_raise():
    # "auguſt" once matched under IGNORECASE and then raised KeyError on the month lookup.
    assert list(dates.full_dates("auguſt 3, 2011, ſept 9, 2012, ٣/١٤/٢٠١١, ３/１４/２０１１")) == []


def test_a_word_glued_to_the_month_is_no_date():
    assert list(dates.full_dates("éMay 3, 2011")) == []
