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
| `common_word_filter` | `VICARY_GLINER_COMMON_WORD_FILTER` (`on`/`off`) | `on` |
| `vocabulary_filter` | `VICARY_GLINER_VOCABULARY_FILTER` (`on`/`off`) | `on` |
| `cue_pass` | `VICARY_GLINER_CUE_PASS` (`on`/`off`) | `on` |

**Threshold.** A span needs this confidence on its first word, its last word and every word between. Lower catches more names and masks more ordinary words.

**Common-word filter.** vicary's own filters keep a common word a source contributes, so the model would otherwise mask "she", "mother" or "library". With the filter on, a span is dropped when every word in it is on vicary's `common_lower_case_words` list or is a kinship word ("my dad", "great-grandpa").

**Vocabulary filter.** This also drops a span when every word in it is a dictionary word, such as "simple library", unless the word, or its singular, is a surname at least 2,000 Americans carry ("baker", "Bakers", "hill"). A word capitalised mid-sentence ("we met Dawn") counts as a name and skips the dictionary check. A word at the start of a sentence or line, or in all caps, does not. A kinship word that is also a common surname ("son", "cousin", "parent") is kept only when it is capitalised mid-sentence ("Mr. Son"). A trailing possessive `'s` is stripped before any of these checks. The two lists ship in `src/vicary_gliner/data`, and `scripts/build_vocabulary.py` rebuilds them byte for byte from macOS's copy of Webster's Second International (public domain, pinned by SHA-256) and vicary's Census 2010 surname counts (public domain).

**Cue pass.** The model reads six sentences per call, which is enough context to miss a name that the sentence alone shows. A mother's maiden name is the usual case. The cue pass re-runs the model on each sentence that mentions a mother (stepmom and mommy included, singular or plural), a marriage, a maiden or family name, or "née". When that sentence ends in a colon, a question mark, or a bare line break, the next one is included. A span is added if it overlaps nothing the window found, or if it contains the window's spans, which it then replaces ("Mary" becomes "Mary Okafor"). Expect about one extra model call per cued sentence.

## Tests

`pytest python/plugins/gliner/tests` runs the decode and configuration tests, which need no model.

The parity test runs this port beside the reference `gliner` package. It requires each span and score to match exactly. It runs when `VICARY_GLINER_MODEL_DIR` is set and the `parity` extra is installed.
