# Decision retrieval benchmark

Given a coding task, how often does the retrieved text contain the current
decision, and how much text does the next agent have to read?

The [core fixture](../benchmarks/memory_cases.json) models one synthetic
commerce project with 30 notes in chronological order. Six decisions were corrected,
leaving 24 current keys. The fixture contains 24 answerable tasks, including
seven that need two decisions, plus four questions with no answer in memory.
The [holdout](../benchmarks/memory_holdout.json) adds nine answerable tasks
and three unsupported questions about the same project. These include partial
wording, overlapping concepts and line-numbered paths.

## Run it

Use a Python 3.11+ environment from the source checkout. The benchmark only
needs the SDK source and an optional tokenizer. The first tokenizer load may
download its vocabulary. Populate the cache once before running offline.

```sh
python -m pip install 'tiktoken==0.14.0'
python -c 'import tiktoken; tiktoken.get_encoding("cl100k_base")'
python benchmarks/memory_bench.py --json core.json --markdown core.md --check
python benchmarks/memory_bench.py --holdout --json holdout.json --markdown holdout.md
python benchmarks/memory_bench.py --budget 512
python benchmarks/memory_bench.py --holdout --budget 512
```

No model, live project, bucket or account is required. The JSON includes
query text, file hints, expected keys, matched and missing keys, token counts
and zero-based positions in the chronological notes. Each report records
the Python and tokenizer versions and hashes the fixture, benchmark and
retrieval source. Run `python -m pytest benchmarks/test_memory_bench.py`
to check the scoring logic without a tokenizer.

## What gets counted

Each prompt is evaluated independently. The retriever receives the query,
file hints and current records. Case IDs and expected keys stay in the scorer.

- **Full history** supplies every note in order with its source and paths.
  It includes obsolete decisions. It uses no chat boilerplate or filler.
- **Keyword search** ranks notes by distinct shared terms from the prompt
  and paths. Common English words are excluded. Ties favor newer notes.
  One run searches the history, another uses only the latest note per key.
- **Tracecraft** calls the SDK on the current record for each key. The exact
  run gives the SDK the benchmark tokenizer. The default run uses the SDK's
  conservative UTF-8 byte estimate. All bounded methods return at most three
  whole notes. The requested budget defaults to 320 in this benchmark.

Recall divides the number of current decisions recovered by the number of
expected decisions across answerable tasks. A key receives credit only if its
current value appears in full in the rendered context. A separate measure
counts tasks with every required decision and no obsolete text. Unsupported
questions are scored separately by counting nonempty results.

The benchmark uses `cl100k_base` to count each rendered context, including
metadata. Token reduction is one minus the sum of context tokens divided by
the full history total on the same answerable tasks. The shared user prompt,
tool envelopes and generated answer are outside this measure. The script
checks for stale text and budget overruns on every task, including unsupported
ones. The optional `--check` flag fails if the exact run misses 90% recall or
30% reduction, includes a stale note or exceeds the requested budget.

## Recorded result

The core labels were fixed before the first run. At 320 tokens that first
exact run recovered 31 of 31 decisions, returned material for two of four
unsupported questions and averaged 114.6 tokens per answerable task. The
retriever then tightened matching on directory names and shortened its
rendering. The holdout prompts were authored and scored separately after
the retriever was frozen. Both splits use the same synthetic project, so
these results cannot establish performance on new projects.

| Method | Core recall | Holdout recall | Complete tasks without stale notes | Unsupported returns | Context tokens across 33 answerable tasks |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full history | 31/31 | 12/12 | 0/33 | 7/7 | 33,594 |
| Keyword search over history | 31/31 | 12/12 | 20/33 | 5/7 | 3,306 |
| Keyword search over current notes | 31/31 | 12/12 | 33/33 | 5/7 | 3,256 |
| Tracecraft exact, 320 tokens | 31/31 | 10/12 | 31/33 | 2/7 | 3,001 |
| Tracecraft default estimate, 320 bytes | 23/31 | 5/12 | 19/33 | 2/7 | 1,222 |
| Tracecraft default estimate, 512 bytes | 31/31 | 9/12 | 30/33 | 2/7 | 2,270 |

The exact run recovered 41/43 decisions overall (95.3%) and used 91.1%
less context than full replay. Compared with keyword search on current
notes, it used 7.8% less context and missed two decisions that keyword
search found. The conservative estimator at 320 bytes often fit just one
decision. Increasing it to 512 bytes recovered 40/43 decisions overall.

**The holdout fell below 90% recall.** The exact run missed both the CSV
encoding decision and the inventory sequence rule. It also offered related
material for two questions about a tax rate and a backup drill whose answers
were absent. Agents should verify the evidence and report uncertainty.

These measurements evaluate selection from an already reconciled set.
The absence of stale text in that set follows from supplying only current
versions. This experiment does not measure automatic extraction, concurrent
updates, model correctness, network latency or billed tokens.
