# frozen_string_literal: true

# Adlib behaviour beyond conformance/adlib.json: the redactor option, its
# refusal, the env dials and the round trips.

require "minitest/autorun"
require "vicary"

class AdlibTest < Minitest::Test
  Identity = Struct.new(:first_name, :last_name, :school_name)
  ESSAY = "Maria Lopez helped me. Later Ms. Lopez said Maria's notes were the best."

  def redact_adlib(text, seed = 7)
    Vicary.redact_with_report(text, Identity.new("", "", ""), render: "adlib", adlib_seed: seed)
  end

  def test_the_redactor_renders_over_its_own_placeholders
    masked, = Vicary.redact_with_report(ESSAY, Identity.new("", "", ""))
    text, n, restore, result = redact_adlib(ESSAY)
    assert_operator n, :>, 0
    refute Vicary.has_placeholders?(text), text
    assert_equal ESSAY, result.original
    assert_equal result.restore_map, restore
    assert_equal result.adlib_map.invert, restore
    assert_equal masked.scan(Vicary::Spans::PLACEHOLDER).size, result.spans.size
  end

  def test_one_person_keeps_one_identity_and_the_seed_moves_it
    _, _, _, a = redact_adlib(ESSAY, 7)
    _, _, _, b = redact_adlib(ESSAY, 7)
    _, _, _, c = redact_adlib(ESSAY, 8)
    assert_equal a.text, b.text
    refute_equal a.text, c.text
    given = a.adlib_tokens.key("Maria")
    surname = a.adlib_tokens.key("Lopez")
    assert_includes a.text, "#{given} #{surname} helped me"
    assert_includes a.text, "Ms. #{surname} said #{given}'s notes"
  end

  def test_a_lone_token_in_a_reply_restores
    _, _, restore, r = redact_adlib(ESSAY)
    given = r.adlib_tokens.key("Maria")
    assert_equal "Maria wrote it.", Vicary.restore_adlib("#{given} wrote it.", restore, r.adlib_tokens)
    assert_equal "MARIA!", Vicary.restore_adlib("#{given.upcase}!", {}, r.adlib_tokens)
  end

  def test_adlib_refuses_without_numbered_placeholders
    assert_raises(ArgumentError) do
      Vicary.redact_with_report(ESSAY, Identity.new("", "", ""), render: "adlib", number_placeholders: false)
    end
    assert_raises(ArgumentError) { Vicary.render_adlib("{NAME} said hi", {}, "Maria said hi") }
  end

  def test_render_mode_reads_aliases_and_falls_back_to_placeholders
    assert_equal "adlib", Vicary.render_mode("Invented")
    assert_equal "placeholder", Vicary.render_mode("default")
    _out, err = capture_io { assert_equal "placeholder", Vicary.render_mode("bogus") }
    assert_match(/Unrecognised VICARY_RENDER/, err)
    assert_equal "0", Vicary.resolve_adlib_seed(nil) unless ENV.key?(Vicary::ADLIB_SEED_ENV_VAR)
    assert_equal "12", Vicary.resolve_adlib_seed(12)
  end

  def test_nothing_masked_is_returned_unchanged
    text, n, = redact_adlib("The weather was nice.")
    assert_equal ["The weather was nice.", 0], [text, n]
  end

  def test_every_given_pool_entry_is_a_common_given_name_and_no_surname_is
    Vicary::Adlib.given_pool.each { |g| assert Vicary::Gazetteer.common_given_name?(g), g }
    Vicary::Adlib.surname_pool.each { |s| refute Vicary::Gazetteer.common_given_name?(s), s }
  end

  # -- peer stand-ins: a masked god, hero or character draws its own kind ---------

  def peers = Vicary::Adlib.peer_tables

  def peer_stand_in(name, document, seed, peers: true)
    Vicary::Adlib.invent([["NAME", name]], document: document, seed: seed, peers: peers).stand_ins[0]
  end

  def test_the_peers_file_is_well_formed
    groups, stand_ins = peers
    refute_empty groups
    groups.each_value { |g| assert_match(/-[mf]\z/, g) }
    stand_ins.each do |group, names|
      assert_operator names.length, :>=, 4, group
      names.each { |n| assert_match(/\A[A-Z][a-z]+\z/, n) }
    end
  end

  def test_a_god_draws_from_its_own_pantheon_and_sex
    groups, stand_ins = peers
    { "Thor" => "norse-deity-m", "Krishna" => "hindu-deity-m", "Rama" => "hindu-deity-m" }.each do |name, group|
      assert_equal group, groups.fetch(name.downcase)
      20.times do |seed|
        stand_in = peer_stand_in(name, "#{name} walked.", seed)
        assert_includes stand_ins.fetch(group), stand_in
        refute_equal name, stand_in
      end
    end
  end

  def test_the_peer_draw_is_injective_and_never_names_a_word_the_essay_uses
    result = Vicary::Adlib.invent(%w[Krishna Rama Thor].map { |n| ["NAME", n] },
                                  document: "Krishna, Rama and Thor met Odin and Loki.", seed: 3, peers: true)
    assert_equal 3, result.stand_ins.uniq.length
    assert_empty result.stand_ins & %w[Odin Loki Thor Krishna Rama]
  end

  def test_peers_are_off_by_default_and_a_god_draws_from_the_given_pool
    20.times do |seed|
      stand_in = Vicary::Adlib.invent([["NAME", "Thor"]], document: "Thor walked.", seed: seed).stand_ins[0]
      assert_includes Vicary::Adlib.given_pool, stand_in
    end
  end

  def test_a_group_the_essay_names_in_full_falls_back_to_the_given_pool
    _, stand_ins = peers
    document = (stand_ins.fetch("norse-deity-m") + ["Thor"]).join(" ")
    assert_includes Vicary::Adlib.given_pool, peer_stand_in("Thor", document, 0)
  end

  def test_a_name_with_no_group_keeps_the_ordinary_pool
    refute peers[0].key?("maria")
    assert_includes Vicary::Adlib.given_pool, peer_stand_in("Maria", "Maria.", 0)
  end
end
