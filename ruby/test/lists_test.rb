# frozen_string_literal: true

# Swappable word lists (0.4.0 D3): extend or replace each of the ten, scoped per call,
# then the shared `swappable_lists` cases in conformance/primitives.json.

require "minitest/autorun"
require "json"
require "tmpdir"
require "fileutils"

require "vicary"

class ListsTest < Minitest::Test
  Person = Struct.new(:first_name, :last_name, :school_name, keyword_init: true)

  L = Vicary::Lists
  SPEC = Vicary::Conformance.load_primitives["swappable_lists"]
  JANE = Person.new(first_name: "Jane", last_name: "Smith", school_name: "Lincoln High").freeze
  WORK = "I loved Crimson Zorblax so much."
  POTTER = "Harry Potter taught me about friendship."

  def setup
    @saved_env = ENV.delete(Vicary::LISTS_ENV_VAR)
  end

  def teardown
    @saved_env.nil? ? ENV.delete(Vicary::LISTS_ENV_VAR) : ENV[Vicary::LISTS_ENV_VAR] = @saved_env
  end

  def inbound(text, settings = nil)
    Vicary.redact(text, JANE, lists: settings)
  end

  def report(text, settings = nil)
    Vicary.redact_with_report(text, JANE, lists: settings)
  end

  def test_the_twelve_names_are_the_approved_ones
    expected = %w[given_names honorifics works notable_people literary places demonyms settlements
                  stop_words_never_capitalised stop_words_sometimes_capitalised words_beside_a_name
                  words_before_a_landmark]
    assert_equal expected.sort, L::NAMES.sort
    assert_equal SPEC["names"], L::NAMES
    assert_equal SPEC["operations"], L::OPERATIONS
    assert_equal SPEC["env_var"], Vicary::LISTS_ENV_VAR
  end

  def test_no_setting_is_the_bundled_lists
    assert_nil L.resolve(nil)
    assert_nil L.resolve({})
    assert_nil L.active
  end

  def test_every_spec_case_reproduces_byte_for_byte
    refute_empty SPEC["cases"]
    SPEC["cases"].each do |kase|
      label = "#{kase['text'].inspect} under #{kase['lists'].inspect}"
      masked, _n, map = report(kase["text"], kase["lists"])
      assert_equal kase["masked"], masked, label
      assert_equal kase["restore_map"], map, label
    end
  end

  def test_every_case_but_the_no_ops_moves_the_output
    cases = SPEC["cases"]
    unmoved = cases.each_index.select { |i| inbound(cases[i]["text"], cases[i]["lists"]) == inbound(cases[i]["text"]) }
    assert_equal [0, 1, cases.length - 1], unmoved
    assert_equal L::NAMES.sort, cases.flat_map { |c| c["lists"].keys }.uniq.sort
  end

  def test_extend_keeps_a_work_and_replace_drops_the_bundled_one
    assert_equal "I loved {NAME_1} so much.", inbound(WORK)
    assert_equal WORK, inbound(WORK, "works" => ["Crimson Zorblax"])
    assert_equal POTTER, inbound(POTTER)
    assert_equal "{NAME_1} taught me about friendship.", inbound(POTTER, "works" => { "replace" => [] })
    refute_equal POTTER, inbound(POTTER, "works" => { "replace" => ["Crimson Zorblax"] })
  end

  def test_symbol_keys_are_accepted
    assert_equal WORK, inbound(WORK, works: ["Crimson Zorblax"])
    assert_equal "{NAME_1} taught me about friendship.", inbound(POTTER, works: { replace: [] })
  end

  def test_replacing_given_names_drops_the_corroboration_increment_too
    # "aadam" is in the corroboration increment only, so only the swap can drop it.
    refute Vicary::Gazetteer.common_given_name?("aadam")
    assert Vicary::Gazetteer.vouches_for_a_given_name_in_corroboration?("aadam")
    L.use(L.resolve("given_names" => ["zorblax"])) do
      assert Vicary::Gazetteer.vouches_for_a_given_name_in_corroboration?("aadam")
    end
    L.use(L.resolve("given_names" => { "replace" => ["zorblax"] })) do
      assert Vicary::Gazetteer.common_given_name?("zorblax")
      refute Vicary::Gazetteer.common_given_name?("terrence")
      refute Vicary::Gazetteer.vouches_for_a_given_name_in_corroboration?("aadam")
    end
  end

  def test_a_works_swap_rederives_title_heads_and_prefixes
    swapped = L.resolve("works" => { "replace" => ["Qwertyuiop Zorblax"] })
    L.use(swapped) do
      assert Vicary::Gazetteer.title_head?("qwertyuiop")
      refute Vicary::Gazetteer.title_head?("harry")
      assert Vicary::Gazetteer.title_prefix?("qwertyuiop")
    end
    assert Vicary::Gazetteer.title_head?("harry")
    refute Vicary::Gazetteer.title_head?("qwertyuiop")
  end

  def test_notable_people_split_into_short_and_full_tiers
    index = L.resolve("notable_people" => { "replace" => ["Zorblax", "van Quentaro", "Zorblax Quentaro"] }).gazetteer
    assert_equal Set.new(["zorblax", "van quentaro"]), index.short
    assert_equal Set.new(["zorblax quentaro"]), index.full
  end

  def test_every_spec_refusal_raises
    refute_empty SPEC["refusals"]
    SPEC["refusals"].each do |settings|
      assert_raises(ArgumentError, settings.inspect) { L.resolve(settings) }
      assert_raises(ArgumentError, settings.inspect) { Vicary.redact("Hello.", JANE, lists: settings) }
    end
  end

  def test_other_bad_settings_raise
    ["x", 7].each { |bad| assert_raises(ArgumentError) { L.resolve(bad) } }
    assert_raises(ArgumentError) { L.resolve(1 => ["x"]) }
    assert_raises(ArgumentError) { L.resolve("works" => { "replace" => 7 }) }
    assert_raises(ArgumentError) { L.resolve("works" => { "replace" => { "replace" => [] } }) }
  end

  def test_identical_settings_share_one_compiled_set
    a = L.resolve("works" => ["Crimson Zorblax", "Blue Quentaro"])
    b = L.resolve(works: ["blue quentaro", "Crimson Zorblax", "Crimson Zorblax"])
    assert_same a, b
    refute_same a, L.resolve("works" => { "replace" => ["Crimson Zorblax", "Blue Quentaro"] })
  end

  def test_nothing_leaks_past_a_call
    assert_equal WORK, inbound(WORK, "works" => ["Crimson Zorblax"])
    assert_nil L.active
    refute Vicary::Gazetteer.title?("Crimson Zorblax")
    assert_equal "I loved {NAME_1} so much.", inbound(WORK)
    assert_raises(RuntimeError) { L.use(L.resolve("works" => ["Crimson Zorblax"])) { raise "boom" } }
    assert_nil L.active
  end

  def test_use_restores_the_previous_set
    outer = L.resolve("works" => ["Crimson Zorblax"])
    inner = L.resolve("literary" => ["Zorblax"])
    L.use(outer) do
      L.use(inner) { assert_same inner, L.active }
      assert_same outer, L.active
      L.use(nil) { assert_nil L.active }
      assert_same outer, L.active
    end
    assert_nil L.active
  end

  def test_threads_do_not_see_each_others_lists
    barrier = Queue.new
    results = { swapped: [], plain: [] }
    runs = { swapped: { "works" => ["Crimson Zorblax"] }, plain: nil }.map do |name, settings|
      Thread.new do
        barrier.pop
        50.times { results[name] << inbound(WORK, settings) }
      end
    end
    2.times { barrier << true }
    runs.each(&:join)
    assert_equal [WORK], results[:swapped].uniq
    assert_equal ["I loved {NAME_1} so much."], results[:plain].uniq
  end

  def test_batch_reads_the_lists
    masked, _n, maps, _batched = Vicary.redact_batch_with_report([WORK, "Hi."], JANE,
                                                                lists: { "works" => ["Crimson Zorblax"] })
    assert_equal [WORK, "Hi."], masked
    assert_equal [{}, {}], maps
  end

  def test_adlib_never_invents_a_swapped_stop_word
    seen = []
    real = Vicary::Adlib.method(:invent)
    Vicary::Adlib.define_singleton_method(:invent) do |*args, **kwargs|
      seen << kwargs[:stop_words]
      real.call(*args, **kwargs)
    end
    begin
      Vicary.redact("My friend Okafor came over.", JANE, render: "adlib",
                                                         lists: { "stop_words_never_capitalised" => ["zorblax"] })
    ensure
      Vicary::Adlib.define_singleton_method(:invent, real)
    end
    refute_empty seen
    assert_includes seen.first, "zorblax"
  end

  def render(text, lists = :unset)
    masked, _, map = Vicary.redact_with_report(text, JANE)
    opts = lists == :unset ? {} : { lists: lists }
    Vicary.render_adlib(masked, map, text, **opts).text
  end

  def stand_in(rendered)
    rendered[/\AMy friend (.+) came over\.\z/, 1] or flunk(rendered)
  end

  def test_render_adlib_on_its_own_reads_its_lists_option_then_the_variable
    text = "My friend Okafor came over."
    bundled = render(text)
    # Make the bundled stand-in a stop word: any reader of the swap must pick another.
    swap = { "stop_words_never_capitalised" => [stand_in(bundled).downcase] }
    refute_equal bundled, render(text, swap)
    refute_equal bundled, render(text, L.resolve(swap))
    Dir.mktmpdir do |dir|
      settings = File.join(dir, "lists.json")
      File.write(settings, JSON.generate(swap))
      ENV[Vicary::LISTS_ENV_VAR] = settings
      refute_equal bundled, render(text)
      # lists: {} beats the variable, called on its own or through redact.
      assert_equal bundled, render(text, {})
      assert_equal bundled, Vicary.redact(text, JANE, render: "adlib", lists: {})
    end
  end

  def test_swapped_given_names_and_notable_people_decide_the_stand_in
    # A lone name the given-name tier lacks is a surname; listed, it draws a given name.
    lone = "My friend Okafor came over."
    refute_equal render(lone), render(lone, "given_names" => ["okafor"])
    # A stand-in pair the notable list names is re-drawn.
    pair = "My friend Maria Okafor came over."
    bundled = render(pair)
    refute_equal bundled, render(pair, "notable_people" => [stand_in(bundled)])
  end

  def test_render_adlib_with_lists_unset_reads_the_callers_use_scope
    pair = "My friend Maria Okafor came over."
    bundled = render(pair)
    L.use(L.resolve("notable_people" => [stand_in(bundled)])) do
      refute_equal bundled, render(pair)
      assert_equal bundled, render(pair, {})
    end
  end

  def test_a_path_extends_and_replace_takes_a_path
    Dir.mktmpdir do |dir|
      works = File.join(dir, "works.txt")
      File.write(works, "# a class's reading list\n\nCrimson Zorblax\n")
      assert_equal WORK, inbound(WORK, "works" => works)
      assert_equal WORK, inbound(WORK, "works" => Pathname.new(works))
      assert_equal "{NAME_1} taught me about friendship.", inbound(POTTER, "works" => { "replace" => works })
      error = assert_raises(ArgumentError) { L.resolve("works" => File.join(dir, "missing.txt")) }
      assert_match(/cannot read/, error.message)
    end
  end

  def test_env_names_a_json_file_and_the_call_site_wins
    Dir.mktmpdir do |dir|
      File.write(File.join(dir, "works.txt"), "Crimson Zorblax\n")
      settings = File.join(dir, "lists.json")
      # A relative path inside the file resolves beside it, not against the cwd.
      File.write(settings, JSON.generate("works" => "works.txt"))
      ENV[Vicary::LISTS_ENV_VAR] = settings
      assert_equal WORK, inbound(WORK)
      refute_equal WORK, inbound(WORK, "literary" => ["Zorblax"])
      # An empty mapping is a setting that changes nothing, so it does not read the file.
      assert_equal "I loved {NAME_1} so much.", inbound(WORK, {})
      ENV[Vicary::LISTS_ENV_VAR] = File.join(dir, "absent.json")
      error = assert_raises(ArgumentError) { inbound(WORK) }
      assert_includes error.message, Vicary::LISTS_ENV_VAR
    end
  end

  def test_an_empty_honorific_list_still_finds_names
    swapped = L.resolve("honorifics" => { "replace" => [] })
    refute_equal Vicary::Candidates::CANDIDATE_RE.source, swapped.candidate_re.source
    assert_equal "I asked Dr. {NAME_1} for help.",
                 inbound("I asked Dr. Okafor for help.", "honorifics" => { "replace" => [] })
  end

  def test_honorifics_are_escaped_into_the_pattern
    swapped = L.resolve("honorifics" => ["Hon"])
    assert_equal Vicary::Candidates::HONORIFICS + ["Hon"], swapped.honorifics
    assert_match(/Hon/, swapped.candidate_re.source)
  end

  def test_an_honorific_keys_capitalised_whatever_its_case_or_stop
    ["hon", "Hon.", "HON", " hon. "].each do |entry|
      assert_equal ["Hon"], L.resolve("honorifics" => { "replace" => [entry] }).honorifics
      masked = inbound("I asked Hon. Okafor and then hon Okafor left.", "honorifics" => [entry])
      assert_match(/\AI asked \{NAME_\d\} and then hon \{NAME_\d\} left\.\z/, masked)
    end
  end

  def test_env_path_relative_follows_the_cwd_and_a_symlink_reads_beside_the_link
    Dir.mktmpdir do |dir|
      { "a" => "Crimson Zorblax", "b" => "Azure Quuxlebox" }.each do |name, work|
        FileUtils.mkdir_p(File.join(dir, name))
        File.write(File.join(dir, name, "works.txt"), "#{work}\n")
        File.write(File.join(dir, name, "lists.json"), JSON.generate("works" => "works.txt"))
        # Same sizes and mtimes in both dirs, so only the path can tell them apart.
        File.utime(Time.at(1_700_000_000), Time.at(1_700_000_000), *Dir[File.join(dir, name, "*")])
      end
      crimson = L.resolve("works" => ["Crimson Zorblax"]).key
      azure = L.resolve("works" => ["Azure Quuxlebox"]).key
      # A relative variable is read against the cwd at each call, never a memo of the first one.
      ENV[Vicary::LISTS_ENV_VAR] = "lists.json"
      Dir.chdir(File.join(dir, "a")) { assert_equal crimson, L.resolve.key }
      Dir.chdir(File.join(dir, "b")) { assert_equal azure, L.resolve.key }
      # A symlinked JSON names its list files beside the link, as in Python and TypeScript.
      FileUtils.mkdir_p(File.join(dir, "link"))
      File.write(File.join(dir, "link", "works.txt"), "Azure Quuxlebox\n")
      File.symlink(File.join(dir, "a", "lists.json"), File.join(dir, "link", "lists.json"))
      ENV[Vicary::LISTS_ENV_VAR] = File.join(dir, "link", "lists.json")
      assert_equal azure, L.resolve.key
    end
  end

  def test_entries_sort_by_code_point_so_an_astral_letter_follows_a_fullwidth_one
    # The TS port once sorted by UTF-16 code unit; the canonical key must match across ports.
    assert_equal [["stop_words_never_capitalised", "extend", ["\uFF5A", "\u{1D433}"]]],
                 L.parse("stop_words_never_capitalised" => ["\u{1D433}", "\uFF5A"])
  end

  def test_a_swapped_honorific_list_decides_what_trim_keeps
    # "Mrs." is a stop word kept only as an honorific; "My" is a stop word that isn't one.
    assert_equal [["Mrs.", "Okonkwo"]], Vicary::Candidates.trim(["Mrs.", "Okonkwo"])
    assert_equal [["Okonkwo"]], Vicary::Candidates.trim(["My", "Okonkwo"])
    L.use(L.resolve("honorifics" => { "replace" => [] })) do
      assert_equal [["Okonkwo"]], Vicary::Candidates.trim(["Mrs.", "Okonkwo"])
    end
    L.use(L.resolve("honorifics" => ["My"])) do
      assert_equal [["My", "Okonkwo"]], Vicary::Candidates.trim(["My", "Okonkwo"])
    end
  end

  def test_comment_lines_are_skipped_not_read_as_entries
    # Read as an entry, "# Harry Potter" would fold to "harry potter".
    Dir.mktmpdir do |dir|
      works = File.join(dir, "works.txt")
      File.write(works, "# Harry Potter\n#\n\nCrimson Zorblax\n")
      assert_equal [["works", "extend", ["crimson zorblax"]]], L.parse("works" => works)
    end
  end

  def test_a_list_file_saved_with_a_bom_reads_as_without
    Dir.mktmpdir do |dir|
      File.write(File.join(dir, "plain.txt"), "# reading list\nCrimson Zorblax\n")
      File.write(File.join(dir, "bom.txt"), "\uFEFF# reading list\nCrimson Zorblax\n")
      assert_equal L.parse("works" => File.join(dir, "plain.txt")), L.parse("works" => File.join(dir, "bom.txt"))
      File.write(File.join(dir, "titles.txt"), "\uFEFFHon\n")
      assert_equal ["Hon"], L.resolve("honorifics" => { "replace" => File.join(dir, "titles.txt") }).honorifics
      File.write(File.join(dir, "lists.json"), "\uFEFF#{JSON.generate('works' => ['Crimson Zorblax'])}")
      ENV[Vicary::LISTS_ENV_VAR] = File.join(dir, "lists.json")
      assert_equal WORK, inbound(WORK)
    end
  end

  def test_the_env_file_is_read_once_until_it_changes_and_a_resolved_set_passes_through
    Dir.mktmpdir do |dir|
      file = File.join(dir, "lists.json")
      File.write(file, JSON.generate("works" => ["Crimson Zorblax"]))
      ENV[Vicary::LISTS_ENV_VAR] = file
      first = L.resolve
      assert_same first, L.resolve
      File.write(file, JSON.generate("works" => ["Zorblax Prime Two"]))
      refute_same first, L.resolve
    end
    set = L.resolve("works" => ["Crimson Zorblax"])
    assert_same set, L.resolve(set)
    assert_equal WORK, inbound(WORK, set)
  end

  def test_the_cache_keeps_only_the_most_recent_settings
    first = L.resolve("works" => ["Zorblax Prime 0"])
    (1..16).each { |n| L.resolve("works" => ["Zorblax Prime #{n}"]) }
    refute_same first, L.resolve("works" => ["Zorblax Prime 0"])
  end

  def test_a_mixed_case_honorific_keeps_its_case
    assert_equal ["PhD"], L.resolve("honorifics" => { "replace" => ["PhD"] }).honorifics
    assert_equal "I asked {NAME_1} today.", inbound("I asked PhD. Okafor today.", "honorifics" => ["PhD"])
  end

  def test_the_env_memo_skips_an_unchanged_stamp_and_sees_an_edited_list_file_it_names
    Dir.mktmpdir do |dir|
      file = File.join(dir, "lists.json")
      File.write(File.join(dir, "works.txt"), "Crimson Zorblax\n")
      File.write(file, JSON.generate("works" => "works.txt"))
      ENV[Vicary::LISTS_ENV_VAR] = file
      first = L.resolve
      # Same size and mtime: the memo answers without reading, so the new content is not seen.
      stat = File.stat(file)
      File.write(file, JSON.generate("works" => "works.zzz"))
      File.utime(stat.atime, stat.mtime, file)
      assert_same first, L.resolve
      File.write(file, JSON.generate("works" => "works.txt"))
      File.utime(stat.atime, stat.mtime, file)
      File.write(File.join(dir, "works.txt"), "Crimson Zorblax\nZorblax Prime Two\n")
      refute_same first, L.resolve
      assert_equal "I loved Zorblax Prime Two.", inbound("I loved Zorblax Prime Two.")
    end
  end

  def test_a_redact_call_that_resolved_bundled_lists_keeps_them_for_its_adlib_render
    text = "My friend Okafor came over."
    bundled = Vicary.redact(text, JANE, render: "adlib")
    swap = JSON.generate("stop_words_never_capitalised" => [stand_in(bundled).downcase])
    Dir.mktmpdir do |dir|
      file = File.join(dir, "lists.json")
      File.write(file, "{}")
      ENV[Vicary::LISTS_ENV_VAR] = file
      # The variable swaps the stand-in out only after the call has resolved it as bundled.
      read = File.method(:binread)
      pending = true
      File.define_singleton_method(:binread) do |path, *args, **kwargs|
        content = read.call(path, *args, **kwargs)
        if pending && path.to_s == file
          pending = false
          File.write(file, swap)
          File.utime(1_700_000_100, 1_700_000_100, file)
        end
        content
      end
      begin
        assert_equal bundled, Vicary.redact(text, JANE, render: "adlib")
        refute pending
      ensure
        File.singleton_class.send(:remove_method, :binread)
      end
      refute_equal bundled, Vicary.redact(text, JANE, render: "adlib")
    end
  end

  def test_an_edit_that_lands_while_the_env_file_is_being_read_is_seen_on_the_next_call
    Dir.mktmpdir do |dir|
      file = File.join(dir, "lists.json")
      File.write(file, JSON.generate("works" => ["Crimson Zorblax"]))
      File.utime(1_700_000_000, 1_700_000_000, file)
      ENV[Vicary::LISTS_ENV_VAR] = file
      # The file is rewritten just after its old content is read, before resolve returns.
      read = File.method(:binread)
      pending = true
      File.define_singleton_method(:binread) do |path, *args, **kwargs|
        content = read.call(path, *args, **kwargs)
        if pending && path.to_s == file
          pending = false
          File.write(file, JSON.generate("works" => ["Zorblax Prime Two"]))
          File.utime(1_700_000_100, 1_700_000_100, file)
        end
        content
      end
      begin
        first = L.resolve
        refute pending
        refute_same first, L.resolve
      ensure
        File.singleton_class.send(:remove_method, :binread)
      end
      assert_equal "I loved Zorblax Prime Two.", inbound("I loved Zorblax Prime Two.")
    end
  end

  def test_invalid_utf8_names_the_variable_the_file_and_the_byte
    rows = Vicary::Conformance.load_primitives["swappable_lists"]["utf8_files"]
    rows.each do |row|
      raw = [row["hex"]].pack("H*")
      got = L.send(:invalid_utf8_offset, raw)
      row["bad_byte"].nil? ? assert_nil(got, row["hex"]) : assert_equal(row["bad_byte"], got, row["hex"])
    end
    Dir.mktmpdir do |dir|
      works = File.join(dir, "works.txt")
      File.binwrite(works, "\xEF\xBB\xBFCrimson Zorblax\n\xFF\n")
      error = assert_raises(ArgumentError) { L.resolve("works" => works) }
      assert_equal "list works: cannot read word list #{works}: invalid UTF-8 at byte 19", error.message
      settings = File.join(dir, "lists.json")
      File.write(settings, JSON.generate("works" => "works.txt"))
      ENV[Vicary::LISTS_ENV_VAR] = settings
      error = assert_raises(ArgumentError) { L.resolve }
      assert error.message.start_with?("#{Vicary::LISTS_ENV_VAR}=#{settings}: list works: ")
      assert error.message.end_with?("byte 19")
      File.binwrite(settings, "{\"works\": [\"\xFF\"]}")
      error = assert_raises(ArgumentError) { L.resolve }
      assert_equal "#{Vicary::LISTS_ENV_VAR}=#{settings}: invalid UTF-8 at byte 12", error.message
    end
  end
end
