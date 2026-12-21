# frozen_string_literal: true

# Detector categories (0.4.0 D2): every type on by default; skip, keep and the refusals,
# then the shared `detector_categories` cases in conformance/primitives.json.

require "minitest/autorun"
require "set"

require "vicary"

class CategoriesTest < Minitest::Test
  Person = Struct.new(:first_name, :last_name, :school_name, keyword_init: true)

  C = Vicary::Categories
  JANE = Person.new(first_name: "Jane", last_name: "Smith", school_name: "Lincoln High").freeze
  NOBODY = Person.new(first_name: "", last_name: "", school_name: "").freeze

  def with_env(value)
    saved = ENV.fetch(Vicary::CATEGORIES_ENV_VAR, nil)
    value.nil? ? ENV.delete(Vicary::CATEGORIES_ENV_VAR) : ENV[Vicary::CATEGORIES_ENV_VAR] = value
    yield
  ensure
    saved.nil? ? ENV.delete(Vicary::CATEGORIES_ENV_VAR) : ENV[Vicary::CATEGORIES_ENV_VAR] = saved
  end

  # The classifier's output for `settings`; `names` turns the recall-maximal name pass
  # (no oracles) on. Never reads the environment: settings are passed, as a host would.
  def run_classifier(text, settings, identity: JANE, names: false)
    with_no_oracles(names) { Vicary.redact_with_report(text, identity, categories: settings) }
  end

  # The recall-maximal arm: generation on or off, no gazetteer oracle, for the block.
  def with_no_oracles(candidates)
    original = Vicary.method(:gazetteer_oracles)
    Vicary.define_singleton_method(:gazetteer_oracles) { |_level| { candidates: candidates } }
    yield
  ensure
    Vicary.define_singleton_method(:gazetteer_oracles, original)
  end

  # Candidate generation replaced by a fixed list for the block, then put back.
  def stub_find_candidates(found)
    original = Vicary::Candidates.method(:find_candidates)
    Vicary::Candidates.define_singleton_method(:find_candidates) { |*_args| found }
    yield
  ensure
    Vicary::Candidates.define_singleton_method(:find_candidates, original)
  end

  def mask(text, settings, names: false)
    run_classifier(text, settings, names: names)[0]
  end

  def test_every_placeholder_kind_is_in_exactly_one_category
    listed = C::CATEGORIES.values.flatten
    assert_equal listed.length, listed.uniq.length
    assert_equal Vicary::Placeholders::PLACEHOLDER_KINDS.to_set, listed.to_set
  end

  def test_default_is_every_type_on_and_matches_no_setting
    assert C.all_on?(C.resolve({}))
    text = "Jane at jane@example.com, 555-123-4567, Lincoln High, age 14 years old."
    # Pinned, not just equal: both sides share one path, so equality alone proves little.
    golden = "{NAME_1} at {EMAIL_1}, {PHONE_1}, {SCHOOL_1}, age {AGE_1} years old."
    assert_equal golden, run_classifier(text, nil)[0]
    assert_equal golden, mask(text, {})
  end

  def test_type_overrides_its_category
    modes = C.resolve({ "contact" => "skip", "EMAIL" => "keep" })
    assert_equal "keep", modes["EMAIL"]
    assert_equal "skip", modes["PHONE"]
    assert_equal "on", modes["URL"]
  end

  def test_skip_lets_another_pass_mask_the_text
    # The email detector never ran, so the identity patterns reach its local part
    # (surname before given name: the claim order the patterns run in).
    assert_equal "Write to {NAME_2}.{NAME_1}@example.com today.",
                 mask("Write to jane.smith@example.com today.", { "contact" => "skip" })
  end

  def test_keep_leaves_the_span_whole_and_unminted
    masked, n, map = run_classifier("Write to jane.smith@example.com, Jane.", { "contact" => "keep" })
    assert_equal "Write to jane.smith@example.com, {NAME_1}.", masked
    assert_equal 1, n
    refute_includes map.values, "jane.smith@example.com"
  end

  def test_keep_exempts_the_span_from_the_name_pass
    # Without the exemption the name pass reads "Google" inside a kept URL.
    out = mask("See www.Google.com for it. Maria Lopez helped.", { "online" => "keep" }, names: true)
    assert_includes out, "www.Google.com"
    refute_includes out, "Maria Lopez"
  end

  def test_names_after_a_kept_span_land_at_the_right_offset
    out = mask("Mail jane.smith@example.com now; Maria Lopez and Carlos Ruiz came.",
               { "contact" => "keep" }, names: true)
    assert_includes out, "jane.smith@example.com now; {NAME_"
    assert out.end_with?(" came."), out
    refute_includes out, "Maria"
    refute_includes out, "Carlos"
  end

  def test_a_skipped_kind_drops_out_before_the_widest_wins
    # Generation can emit a span inside another (see the TEENAGE GIRL case). A skipped
    # organisation never ran, so the name inside it is the widest left; a kept one still
    # wins the overlap and is then left as written.
    text = "Maria Lopez Industries hired me."
    found = [
      Vicary::Candidates::Candidate.new("Maria Lopez Industries", 0, 22, "ORGANIZATION"),
      Vicary::Candidates::Candidate.new("Maria Lopez", 0, 11, "NAME"),
    ]
    stub_find_candidates(found) do
      assert_equal "{ORGANIZATION_1} hired me.", mask(text, {}, names: true)
      assert_equal "{NAME_1} Industries hired me.", mask(text, { "affiliation" => "skip" }, names: true)
      assert_equal text, mask(text, { "ORGANIZATION" => "keep" }, names: true)
    end
  end

  def test_people_skip_turns_the_name_pass_off
    text = "Maria Lopez and Jane met."
    assert_equal text, mask(text, { "people" => "skip", "location" => "skip", "affiliation" => "skip" },
                            names: true)
  end

  def test_the_pipeline_reads_the_environment
    with_env("contact=keep") do
      assert_equal "jane@example.com", Vicary.redact_with_report("jane@example.com", JANE, names: "identity")[0]
    end
  end

  def test_call_site_beats_the_environment
    with_env("contact=keep") do
      assert_equal "{EMAIL_1}",
                   Vicary.redact_with_report("jane@example.com", JANE, names: "identity", categories: {})[0]
    end
  end

  def test_resolve_nil_reads_the_environment_and_unset_is_every_type_on
    with_env("contact=skip") { assert_equal "skip", C.resolve(nil)["EMAIL"] }
    with_env(nil) { assert C.all_on?(C.resolve(nil)) }
    with_env("") { assert C.all_on?(C.resolve(nil)) }
  end

  def test_a_string_is_parsed_as_the_environment_form_is_and_the_mode_is_downcased
    modes = C.resolve(" contact = SKIP , EMAIL=keep,, ")
    assert_equal "skip", modes["PHONE"]
    assert_equal "keep", modes["EMAIL"]
  end

  [
    { "contct" => "skip" }, { "contact" => "off" }, { "email" => "keep" }, "contact",
    "Contact=skip", "contact=SKIPPED",
  ].each_with_index do |settings, i|
    define_method("test_a_bad_setting_is_refused_#{i}") do
      assert_raises(ArgumentError) { Vicary.redact_with_report("x", JANE, categories: settings) }
      assert_raises(ArgumentError) { C.resolve(settings) }
    end
  end

  def test_a_mapping_with_skip_is_accepted_and_values_ignore_case
    assert_equal "bob@example.com", mask("bob@example.com", { "contact" => "SKIP" })
  end

  def test_a_kept_span_round_trips
    # The kept email shifts no offset, so the restore must still reach past it.
    text = "Write to jane.smith@example.com now; Maria Lopez came with Jane."
    masked, _, map = Vicary.redact_with_report(text, JANE, names: "gazetteer", categories: "contact=keep")
    assert_equal "Write to jane.smith@example.com now; {NAME_2} came with {NAME_1}.", masked
    assert_equal text, Vicary.restore(masked, map)
  end

  def test_a_repeated_key_is_refused
    err = assert_raises(ArgumentError) { C.resolve("contact=skip,contact=keep") }
    assert_match(/contact/, err.message)
  end

  def test_a_parse_error_names_where_the_string_came_from
    ["contact=skip,contact=keep", "contact"].each do |bad|
      err = assert_raises(ArgumentError) { C.resolve(bad) }
      assert_match(/\Acategories /, err.message)
      with_env(bad) do
        err = assert_raises(ArgumentError) { C.resolve(nil) }
        assert_match(/\A#{Vicary::CATEGORIES_ENV_VAR} /, err.message)
      end
    end
  end

  def test_a_non_mapping_is_refused
    assert_raises(ArgumentError) { C.resolve(["contact=skip"]) }
    assert_raises(ArgumentError) { C.resolve(7) }
  end

  def test_an_unknown_name_lists_the_valid_categories_and_types
    err = assert_raises(ArgumentError) { C.resolve("contct=skip") }
    assert_includes err.message, "vehicle"
    assert_includes err.message, "INTERNATIONAL_BANK_ACCOUNT_NUMBER"
  end

  %w[skip keep].each do |mode|
    define_method("test_location_alone_#{mode}_leaves_place_names_to_the_name_pass") do
      text = "We toured Springfield."
      assert_equal "We toured {NAME_1}.", mask(text, {}, names: true)
      assert_equal "We toured {NAME_1}.", mask(text, { "location" => mode }, names: true)
    end
  end

  def test_iban_and_vin_follow_their_type_and_category
    iban = "GB82WEST12345698765432"
    vin = "1M8GDM9AXKP042788"
    text = "Pay #{iban}, car #{vin}."
    assert_equal "Pay {INTERNATIONAL_BANK_ACCOUNT_NUMBER_1}, car {VEHICLE_IDENTIFICATION_NUMBER_1}.", mask(text, {})
    assert_equal "Pay #{iban}, car {VEHICLE_IDENTIFICATION_NUMBER_1}.", mask(text, { "finance" => "skip" })
    assert_equal "Pay {INTERNATIONAL_BANK_ACCOUNT_NUMBER_1}, car #{vin}.", mask(text, { "vehicle" => "keep" })
    assert_equal text, mask(text, { "vehicle" => "skip", "INTERNATIONAL_BANK_ACCOUNT_NUMBER" => "keep" })
  end

  def test_a_failed_checksum_is_not_masked
    text = "Pay GB83WEST12345698765432, car 1M8GDM9A1KP042788."
    assert_equal text, mask(text, {})
  end

  def test_the_category_table_has_vehicle_and_the_iban_kind
    assert_equal ["VEHICLE_IDENTIFICATION_NUMBER"], C::CATEGORIES["vehicle"]
    assert_includes C::CATEGORIES["finance"], "INTERNATIONAL_BANK_ACCOUNT_NUMBER"
  end

  def test_the_redactor_entry_points_thread_categories
    out = Vicary.redact_batch_with_report(["jane@example.com", "x jane@example.com"], JANE,
                                          names: "identity", categories: { "contact" => "keep" })
    assert_equal ["jane@example.com", "x jane@example.com"], out[0]
  end

  # ---------------------------------------------------------------------------
  # The shared spec: conformance/primitives.json `detector_categories`
  # ---------------------------------------------------------------------------

  SPEC = Vicary::Conformance.load_primitives["detector_categories"]

  def test_the_spec_table_modes_defaults_and_env_var_equal_ours
    assert_equal SPEC["categories"], C::CATEGORIES
    assert_equal SPEC["modes"], C::MODES
    assert_equal SPEC["default_category_modes"], C::DEFAULT_CATEGORY_MODES
    assert_equal SPEC["env_var"], Vicary::CATEGORIES_ENV_VAR
  end

  def test_every_spec_refusal_raises
    refute_empty SPEC["refusals"]
    SPEC["refusals"].each do |settings|
      assert_raises(ArgumentError, settings) { C.resolve(settings) }
    end
  end

  def test_every_spec_case_reproduces
    identity = Person.new(first_name: SPEC["identity"]["first_name"], last_name: SPEC["identity"]["last_name"],
                          school_name: SPEC["identity"]["school_name"])
    refute_empty SPEC["cases"]
    SPEC["cases"].each do |kase|
      label = "#{kase['text'].inspect} under #{kase['settings'].inspect}"
      modes = C.resolve(kase["settings"])
      assert_equal kase["modes"], modes, label
      masked, n, map = with_no_oracles(kase["candidates"]) do
        Vicary.redact_with_report(kase["text"], identity, categories: modes)
      end
      assert_equal kase["masked"], masked, label
      assert_equal kase["n_masked"], n, label
      assert_equal kase["restore_map"], map, label
    end
  end
end
