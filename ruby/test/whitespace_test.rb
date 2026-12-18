# frozen_string_literal: true

# The White_Space class is the same in every port (conformance/whitespace.json).

require "json"
require "minitest/autorun"

require "vicary"

class WhitespaceTest < Minitest::Test
  W = Vicary::Whitespace
  DATA = JSON.parse(File.read(File.expand_path("../../conformance/whitespace.json", __dir__)))
  MEMBERS = DATA["white_space"].map { |u| [u[2..].to_i(16)].pack("U") }
  OTHERS = DATA["not_white_space"].map { |u| [u[2..].to_i(16)].pack("U") }

  def test_every_white_space_character_is_whitespace
    MEMBERS.each do |ch|
      assert_match(/\A\p{White_Space}\z/, ch)
      assert_equal "a", W.strip("#{ch}a#{ch}")
      assert_equal %w[a b], W.split("a#{ch}b")
      assert W.blank?(ch)
    end
  end

  def test_other_characters_are_not
    OTHERS.each do |ch|
      refute_match(/\p{White_Space}/, ch)
      assert_equal "#{ch}a", W.strip("#{ch}a")
      assert_equal ["a#{ch}b"], W.split("a#{ch}b")
      refute W.blank?(ch)
    end
  end

  def test_class_is_exactly_the_listed_set
    assert_equal MEMBERS, (0..0x10FFFF).reject { |c| (0xD800..0xDFFF).cover?(c) }
                                       .map { |c| [c].pack("U") }.grep(/\A\p{White_Space}\z/)
  end

  def test_nbsp_frames
    identity = Struct.new(:first_name, :last_name, :school_name).new("", "", "")
    DATA["nbsp_frames"].each do |frame|
      assert_equal frame["expect"], Vicary.redact(frame["input"], identity, names: "gazetteer-lowercase")
    end
  end
end
