# Fifteen-word PopSign training and evaluation — 27 November 2026

Completed three fixed local experiments on the same 120/60 train/validation
split. **The motion-difference candidate scored 7/60 (11.7%) with macro F1
0.1021**, compared with 4/60 (6.7%), macro F1 0.0635 for the existing RGB
architecture at 64 pixels. The same-task majority baseline scores 4/60 (6.7%),
macro F1 0.0083. This observed improvement is only three additional validation
clips; it does not establish reliable generalization.

**Keep this candidate for offline engineering experiments. It is unsuitable for
a trustworthy user recognition demo.** It fits 120/120 training examples but
misses 53/60 validation examples. The existing three-sign call model, interface
and frozen evaluation reservations were preserved. No model was promoted.
This work concerns isolated signs, not ASL sentence translation or text-to-sign.

## Data restored and audited

- PopSign ASL v1.0, `game`, original publisher labels; CC BY 4.0. Attribution:
  Starner et al., NeurIPS 2023; Georgia Tech and Deaf Professional Arts Network.
  See the [source and acquisition record](popsign-vocabulary-15-2026-11-25.md).
- Labels: hello, yes, no, bye, please, thankyou, water, drink, food, wait, where,
  who, why, finish, happy. The display spelling “thank you” retains `thankyou`
  as its publisher label. No labels or difficult examples were removed.
- 120 training clips (8 per label); 60 development validation clips (4 per
  label). Publisher participant ID unions: 31 train and 8 validation. Publisher
  participant IDs and recording groups do not overlap fitting and validation;
  publisher test IDs are also separate. Biological identities are not independently
  verified. Archive-order selection is not a representative sample.
- All 180 original files match their source hashes. The pinned technical QA
  covers 18,037 fully decoded frames, valid timestamps, zero exact duplicates,
  zero repeated thumbnail hashes and zero near-duplicate candidates. The
  thumbnail screen is uncalibrated and cannot prove semantic independence.
  Both RGB caches repeated full decoding and timing checks before fitting.
- **2,192 test filenames are metadata reservations only.** No independent
  15-word final-test videos were available, downloaded or evaluated. No test
  examples were fitted. Validation was used to choose between configurations
  and must not be described as independent final-test evidence.
- Independent ASL meaning, complete signing and framing review remain pending.
  Earlier user confirmation for the three-sign corpus does not cover these clips.

The restore first reused verified local copies and fetched available S3 objects.
After S3 reads failed and the AWS session expired, missing originals were
recovered from their recorded official publisher TAR byte ranges: 104 clips,
569.08 MiB of clip payload, exact original hashes. No complete archives or test
video bodies were downloaded. The source manifest, labels, metadata and cloud
originals were preserved. The bounded fallback requires no AWS login.

Local restored corpus: `data/local/popsign-vocabulary-15-2026-11-25/`.
Training cache/model directory:
`data/local/models/popsign-vocabulary-experiments-2026-11-26/`.
The directory date is the run's start date; completion is 27 November locally.
The 8 GiB disk reserve was preserved; approximately 12.1 GiB remained at the completion check.
Raw data and weights remain outside Git. No paid cloud compute was started.

Dataset manifest SHA256:
`03862fd0a95cf40c286fb3ffee8e7b3600a872ec3b5ff126d66ed41c1ca4bc5c`.

## Fixed comparison

Apple M1, 8 GiB RAM, macOS 27.0.1 arm64; Python 3.12.4, PyTorch 2.9.0,
NumPy 1.26.4, PyAV 19.0.2. MPS was available, but actual optimizer probes at
both sizes failed because the existing adaptive pooling input sizes were not
divisible by its 3×3 output. All experiments therefore used CPU, two threads,
and the same architecture. This is a measured incompatibility of this model
and runtime, not a claim that MPS cannot train ASL models.

The 39,191-parameter model uses three strided 2D convolutions, 3×3 adaptive
pooling, a 48-dimensional frame projection, a 48-dimensional GRU and 15 outputs.
All runs started from random weights: seed 20261123, 30 fixed epochs, batches of
6, AdamW learning rate 0.003 and weight decay 0.001. Deterministic operations
were requested on the same CPU runtime. No pretrained code/weights, MediaPipe,
How2Sign or Uni-Sign assets were introduced. A six-clip training-only gradient
and checkpoint smoke test passed before the three full experiments; it was
not a fourth model-selection run.

All inputs retain 16 uniformly spaced frames over the whole clip, in chronological
order, with aspect-preserving letterboxing and no crop. Pixel values are scaled
to [-1,1]. `rgb128` changes resolution alone versus `baseline-rgb64`.
`motion128` changes representation alone versus `rgb128`: the first frame is
zero, followed by differences between consecutive sampled frames divided by two.
It is an input representation, not synthetic training data. No augmentation was
used, avoiding unreviewed transformations that could change a sign's meaning.
The architecture capacity and regularization remained fixed to bound the comparison.
No validation early stopping or best-epoch search was performed.

| Experiment | Train accuracy | Validation correct / accuracy | Validation macro F1 | Warm model median / p95 ms | Process peak MiB |
|---|---:|---:|---:|---:|---:|
| `baseline-rgb64` | 93.3% | 4/60 (6.7%) | 0.0635 | 8.7 / 22.5 | 447.0 |
| `rgb128` | 94.2% | 2/60 (3.3%) | 0.0267 | 21.0 / 23.1 | 324.5 |
| `motion128` | 100.0% | 7/60 (11.7%) | 0.1021 | 17.6 / 19.4 | 324.5 |
| Majority, same 15-word split | 6.7% | 4/60 (6.7%) | 0.0083 | — | — |

The balanced training class counts tie; majority uses the first label, `hello`.
The selected final checkpoint maximizes development macro F1, then accuracy,
then lower warm model latency. Training/validation cross-entropies for the
motion candidate are 0.0476 / 4.4843.
Higher resolution alone reduced validation performance. Motion differences
improved the observed score but still overfit severely. This is one seed and
three fixed configurations; it establishes neither statistical significance
nor an optimal architecture. The old three-word 25% score is a different task
and was not used as the improvement comparison.

Peak memory is measured process RSS, not total system use or model weights.
The RGB64 number is its own subprocess peak including decoding/cache/training;
the 128-pixel numbers are the cumulative parent process peak including smoke,
cache preparation and training. Memory-mapped uint8 frames and batch-wise
normalization bound the high-resolution training working set. Timings are
5 warmups + 30 batch-one CPU model forwards on one preprocessed training clip.
They exclude capture, camera buffering, decoding, network and sign segmentation.

The selected candidate's source decode and preprocessing alone took median
1,682.4 ms, p95 1,700.2 ms over three repeats of one 1,671.3 ms training clip.
This small timing probe is not a workload latency distribution. The entire clip
must also be captured before this path runs. **The 17.6 ms model forward time
does not demonstrate real-time conversation.**

## Per-word validation — selected motion candidate

| Word | Precision | Recall | F1 | Correct / support |
|---|---:|---:|---:|---:|
| hello | 0.000 | 0.000 | 0.000 | 0 / 4 |
| yes | 0.333 | 0.250 | 0.286 | 1 / 4 |
| no | 0.250 | 0.250 | 0.250 | 1 / 4 |
| bye | 0.000 | 0.000 | 0.000 | 0 / 4 |
| please | 0.000 | 0.000 | 0.000 | 0 / 4 |
| thankyou | 0.000 | 0.000 | 0.000 | 0 / 4 |
| water | 0.250 | 0.250 | 0.250 | 1 / 4 |
| drink | 0.000 | 0.000 | 0.000 | 0 / 4 |
| food | 0.111 | 0.250 | 0.154 | 1 / 4 |
| wait | 0.000 | 0.000 | 0.000 | 0 / 4 |
| where | 0.000 | 0.000 | 0.000 | 0 / 4 |
| who | 0.000 | 0.000 | 0.000 | 0 / 4 |
| why | 0.083 | 0.250 | 0.125 | 1 / 4 |
| finish | 0.143 | 0.250 | 0.182 | 1 / 4 |
| happy | 0.333 | 0.250 | 0.286 | 1 / 4 |

Undefined precision/recall/F1 is reported as zero, and all 15 labels count in
macro F1, including labels never predicted. Four examples per label are too few
for stable per-word estimates. Eight labels have zero correct predictions;
`drink` and `wait` are never emitted. These results do not identify any word
as reliably supported. Softmax maxima are uncalibrated; no unsupported-sign,
idle-motion, OOD or rejection evaluation was performed.

Labelled confusion matrices (actual labels in rows, predictions in columns)
and per-word CSVs for **all three experiments** are saved next to each local
`report.json`. The selected pair is:

- [Selected labelled confusion CSV](../../data/local/models/popsign-vocabulary-experiments-2026-11-26/motion128/validation-confusion.csv)
- [Selected per-word CSV](../../data/local/models/popsign-vocabulary-experiments-2026-11-26/motion128/validation-per-word.csv)

All three complete matrices, prediction indices, per-word metrics and
training/validation totals also appear in the
[versioned machine-readable report](../../ml/popsign-vocabulary-experiments-2026-11-27.json).

## Artifact and software verification

Separate candidate:
`data/local/models/popsign-vocabulary-experiments-2026-11-26/motion128/model.pt`
with `model.json` beside it. SHA256:
`01ef0840e40bdb21afdd3f72af5818ed345473b6616c432eb88b23dd4894a5cc`.
`selection.json` pins the chosen artifact and source manifest.

Each saved model was reloaded with strict weights-only loading and reproduced
all 60 saved validation predictions. Model/source hashes, all metric row/column
totals, and original artifact preservation were checked again after completion.
A fresh-process selected-checkpoint check additionally decodes a training and a
validation original and compares their predictions to the saved evaluation.
See `selected-source-roundtrip.json` in the local experiment directory. Its fresh
inference process peaked at **192.0 MiB RSS**, including Python/PyTorch imports,
source hash audit and two full video decodes; this is not model-only memory.

The active 24 November checkpoint retains hash
`28af2b318167e83a3440dcc8724b4758e59973d1e21751136f8eeca7cdb52210`.
Both the old three-sign test lock and the new 15-word manifest/test metadata
lock retain their original hashes. The current call backend rejects the new
experiment family. No interface/provider default or model quality gate changed.

**39 focused PopSign tests and 10 migration tests passed.** Coverage includes
hand-checked macro F1/confusion totals, missing predicted classes, motion ordering
without unsigned wrap, letterboxing/whole-clip sampling, real encoded MP4 input,
short controlled fitting, checkpoint roundtrips, backend family rejection, and
safe interrupted restore/source-hash failure handling. This was not a rerun of
the full repository suite or a live browser/linguistic acceptance test.

## Reproduce and inspect

From the repository root, use the existing `.venv-ml` environment. Exact executed
full-run command (the caffeinate wrapper only kept the Mac awake):

```sh
PYTHONPATH=src /usr/bin/caffeinate -i .venv-ml/bin/python scripts/data/run_popsign_vocabulary_experiments.py --epochs 30
```

The runner invokes `train_popsign_pilot.py --vocabulary --deterministic` for the
baseline. It writes separate checkpoints, full metrics, environment/package
versions, source-code hashes, source/cache receipts, publisher-ID validation
breakdowns, timings, comparison and selection JSON. The
[pinned plan](../../ml/popsign-vocabulary-experiment-plan-2026-11-26.json) records
all three configurations. Completed output is never overwritten. A future
reproduction requires a distinct `--output` directory; it would rerun training
and is not needed to view the results.

If data is offloaded again, use the
[selective S3 restore instructions](cloud-storage-migration-2026-11-26.md)
with `--workers 3 --min-free-gib 8`. This run's bounded fallback was:

```sh
PYTHONPATH=src .venv/bin/python scripts/data/restore_popsign_vocabulary_sources.py --max-transfer-mib 1024
```

The fallback restores only missing manifest-pinned fitting originals, verifies
their full hashes, preserves test reservations and refuses changed files. It
never fetches full TARs as a fallback. The test commands used were:

```sh
PYTHONPATH=src:.venv/lib/python3.12/site-packages .venv-ml/bin/python -m unittest discover -s tests -p 'test_popsign*.py'
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -p 'test_dataset_cloud_migration.py'
```

Reproducibility is scoped to the recorded runtime and code. PyTorch does not
promise exact results across platforms/releases; see its
[reproducibility guidance](https://docs.pytorch.org/docs/2.9/notes/randomness.html).
The local MPS probe record is retained alongside the
[backend guidance](https://docs.pytorch.org/docs/2.9/notes/mps.html).

## Next highest-value work

First obtain fluent ASL review of meaning and complete visible signing. Then
expand the **same 15 labels** across more publisher training participants and
recording conditions, keeping validation and test partitions separate. A bounded
next proposal is one eligible clip per available training participant per word:
up to 31 × 15 = **465 training clips**, or **345 additional clips** beyond this
starter. Audit eligibility, duplicates, framing, timing and storage budget before
acquisition. Reuse matching originals already in S3 before fetching missing clips.
This expansion was proposed, not downloaded or trained here, and
is not a promise of sufficient accuracy.

Acquire a small predeclared final-test sample only after freezing the development
choice, retaining the reserved participant boundaries. Add idle/unsupported-sign
negatives, and evaluate Mac/iPhone camera recordings and actual latency before
connecting the new vocabulary to callers. More epochs on these 120 recordings
are unlikely to resolve the demonstrated training/validation gap. Appearance
shortcuts, 16-frame temporal detail loss, hand/face resolution and the isolated
phone-recorded game domain are plausible failure causes, not confirmed linguistic
diagnoses. Consider a separately bounded capacity/regularization or denser-temporal
experiment after better data and reviewed error analysis. Dropout and stronger
weight decay are candidates for a small predeclared comparison; validation-based
early stopping can prevent continued memorization. None guarantees improvement,
and repeated validation tuning still requires an untouched final test. No fourth full run was
started in this cycle.
