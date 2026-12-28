# vicary-gliner

An opt-in name and place detector for vicary. It runs a token-level GLiNER ONNX export, by default `knowledgator/gliner-pii-edge-v1.0` (quint8, 46 MB, Apache-2.0), on onnxruntime and `tokenizers`. It needs no torch and no network.

It plugs into vicary's candidate-source hook. Its spans then pass through every keep, source and notability filter that guard-native applies to its own candidates:

```python
from vicary import build_redactor_if_enabled
from vicary_gliner import GlinerSource

source = GlinerSource("/path/to/gliner-pii-edge-v1.0")  # or set VICARY_GLINER_MODEL_DIR
redactor = build_redactor_if_enabled("guard-native", candidate_source=source)
```

Build one source and reuse it. Loading the model reads it from disk.

## Configuration

Precedence: the constructor argument, then the environment variable, then the default.

| setting | variable | default |
|---|---|---|
| `model_dir` | `VICARY_GLINER_MODEL_DIR` | required |
| `threshold` | `VICARY_GLINER_THRESHOLD` | `0.4` |
| `lowercase_threshold` | `VICARY_GLINER_LOWERCASE_THRESHOLD` | `0.3` |
| `common_word_filter` | `VICARY_GLINER_COMMON_WORD_FILTER` (`on`/`off`) | `on` |
| `vocabulary_filter` | `VICARY_GLINER_VOCABULARY_FILTER` (`on`/`off`) | `on` |
| `cue_pass` | `VICARY_GLINER_CUE_PASS` (`on`/`off`) | `on` |

**Threshold.** A span needs this confidence on its first word, its last word and every word between. Lower catches more names and masks more ordinary words.

**Lower-case text.** Text typed all in lower case gives the model no capitals to go on. The source reads it one sentence at a time at `lowercase_threshold` instead of `threshold`. Masks vicary already wrote, such as `{USERNAME_1}`, don't count as capitals; any other capital letter does, and the text is then read as usual. On 1,680 lower-case held-out cases this cut leaks from 62 to 29 and added none. On 480 lowercased essays it hid 1.21 ordinary words an essay, up from 0.38. To turn it off, set `lowercase_threshold` to the value of `threshold` and pass `lowercase_window_sentences=6`.

**Common-word filter.** vicary's own filters keep a common word a source contributes, so the model would otherwise mask "she", "mother" or "library". With the filter on, a span is dropped when every word in it is on vicary's `common_lower_case_words` list or is a kinship word ("my dad", "great-grandpa").

**Vocabulary filter.** This also drops a span when every word in it is a dictionary word, such as "simple library", unless the word, or its singular, is a surname at least 2,000 Americans carry ("baker", "Bakers", "hill"). A word capitalised mid-sentence ("we met Dawn") counts as a name and skips the dictionary check. A word at the start of a sentence or line, or in all caps, does not. A kinship word that is also a common surname ("son", "cousin", "parent") is kept only when it is capitalised mid-sentence ("Mr. Son"). A trailing possessive `'s` is stripped before any of these checks. The two lists ship in `src/vicary_gliner/data`, and `scripts/build_vocabulary.py` rebuilds them byte for byte from macOS's copy of Webster's Second International (public domain, pinned by SHA-256) and vicary's Census 2010 surname counts (public domain).

**Cue pass.** The model reads six sentences per call, which is enough context to miss a name that the sentence alone shows. A mother's maiden name is the usual case. The cue pass re-runs the model on each sentence that mentions a mother (stepmom and mommy included, singular or plural), a marriage, a maiden or family name, or "née". When that sentence ends in a colon, a question mark, or a bare line break, the next one is included. A span is added if it overlaps nothing the window found, or if it contains the window's spans, which it then replaces ("Mary" becomes "Mary Okafor"). Expect about one extra model call per cued sentence. A sentence the first pass already read on its own is not read again.

**Skipped reads.** The model never reads a window in which every word would be dropped by the filters above, since no span there could survive them. This changes no result.

## Tests

`pytest python/plugins/gliner/tests` runs the decode and configuration tests, which need no model.

The parity test runs this port beside the reference `gliner` package. It requires each span and score to match exactly. It runs when `VICARY_GLINER_MODEL_DIR` is set and the `parity` extra is installed.

## Speed

`python tools/gliner_latency_pair.py`, from the repo root, times this plugin beside its benchmark on the same machine, on 20 essays in lowercase and as typed. It exits 1 when the plugin is more than 8% slower on either. The benchmark is the plugin's code at the newest release that has the lowercase setting; `--ref` names another commit. Until a release has it, the tool only records the timing.
