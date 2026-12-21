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

**Threshold.** A span needs this confidence on its first word, its last word and every word between. Lower catches more names and masks more ordinary words.

**Common-word filter.** vicary's own filters keep a common word a source contributes, so the model would otherwise mask "she", "mother" or "library". With the filter on, a span is dropped when every word in it is on vicary's `common_lower_case_words` list.

## Tests

`pytest python/plugins/gliner/tests` runs the decode and configuration tests, which need no model.

The parity test runs this port beside the reference `gliner` package. It requires each span and score to match exactly. It runs when `VICARY_GLINER_MODEL_DIR` is set and the `parity` extra is installed.
