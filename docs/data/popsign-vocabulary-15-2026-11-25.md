# PopSign vocabulary expansion — acquired 25 November 2026

Technical checks and training-entry-point verification completed 26 November 2026.

**27 November update:** [three separate training experiments completed](popsign-vocabulary-experiments-2026-11-27.md).
The selected candidate scored 7/60 (11.7%) validation, macro F1 0.1021, and
remains unsuitable for a trustworthy user recognition demo. The 180 fitting
originals were selectively restored after cloud migration; cloud originals,
source hashes and test reservations remain intact. The acquisition JSON records
the earlier state; the linked experiment report records current model results.

The new isolated-sign starter corpus covers **15 words**: hello, yes, no, bye, please, thank you, water, drink, food, wait, where, who, why, finish, happy.
Source: [PopSign ASL v1.0](https://signdata.cc.gatech.edu/view/datasets/popsign_v1_0/),
`game` category, published under CC BY 4.0. Attribution: Starner et al., NeurIPS
2023; Georgia Tech and Deaf Professional Arts Network. Original clips retain
their original timing; website previews are not used.

| Partition | Clips | Per word | Publisher participant IDs across vocabulary |
|---|---:|---:|---:|
| Training | 120 | 8 | 31 |
| Validation | 60 | 4 | 8 |
| Test | 0 downloaded | Metadata only | Reserved separately |

Each word has a different publisher participant for each example within its
split. Publisher train/validation/test participant IDs are disjoint across all
15 labels. IDs are publisher groups; biological identity has not been verified.
Selection follows archive order, making this a bounded development sample,
not a representative evaluation set.

## Storage and access

Local directory: `data/local/popsign-vocabulary-15-2026-11-25/` (ignored by Git).
New originals occupy **784.31 MiB**. 36 existing training/validation
clips are reused as hard links; originals are unchanged. Keep linked originals
immutable. Acquisition caps new videos at 1 GiB, reserved range transfer at
1.5 GiB, and preserves an 8 GiB free-space reserve. No AWS resources or uploads.

Open `review-train-val/review.html` within that directory to review original
training/validation clips. It supports review-note export and does not upload.

## Verification and reservations

All 180 fitting clips passed source hashes, full decoding and timestamp
checks (18,037 frames). Exact byte duplicates: 0.
Repeated decoded-thumbnail hashes: 0.
Near-duplicate candidates: 0; this is a diagnostic,
uncalibrated image screen, not proof of semantic independence.

The new test lock reserves **2192 publisher filenames** as
metadata only; **no test videos were downloaded or opened**. This is not yet
a ready-to-run final test corpus. The old three-sign test lock and failed
checkpoint retain their original hashes. Existing evaluation results do not
transfer to this new corpus. Neither the old user confirmation nor technical
checks validate the ASL meanings/framing of these new recordings.

The publisher's `thankyou` metadata includes a `-done` filename suffix. The
parser explicitly accepts this documented export suffix while preserving
participant, timestamp and segment identity; unknown naming forms still fail.

## Training and platform status

Separate 15-word checkpoints have now been trained; none is enabled. The running call experiment
still has three labels and unverified suggestions. The old 465-clip three-word
training corpus remains available unchanged.

The separate `checked_vocabulary_records` loader in
`src/neosignis/training/popsign_vocabulary.py` validates this versioned manifest
and test metadata reservation, and returns train/validation only. Training now
accepts `--vocabulary`, creates 15 output classes and a separate checkpoint
family, and checks restored predictions against the saved model. The existing
call backend rejects this new family, even if a diagnostic accuracy gate passes.
Per-word validation and model selection are complete in the linked training
report. Language review, better generalization and live-camera evaluation are
required before connecting the new vocabulary to callers.
Use the review packet to check complete visible signing and label meaning.
This data supports isolated signs; it does not supply sentence translations.

## Reproduce

```sh
PYTHONPATH=src .venv/bin/python scripts/data/download_popsign_vocabulary.py
PYTHONPATH=src .venv-ml/bin/python scripts/data/check_popsign_quality.py --data data/local/popsign-vocabulary-15-2026-11-25 --fitting-only
```

Original standalone baseline command (the completed controlled run uses the
separate runner and output directory documented in the experiment report):

```sh
PYTHONPATH=src .venv-ml/bin/python scripts/data/train_popsign_pilot.py --vocabulary --data data/local/popsign-vocabulary-15-2026-11-25 --output data/local/models/popsign-vocabulary-15-first-run --epochs 30 --max-clips 180
```

This is a small RGB baseline with 64×64 inputs, which lose hand detail. More
classes do not guarantee better accuracy, and any experiment must report all
15 per-class results and retain unverified/rejection behaviour. Linguistic
review stays pending when using publisher labels without independent review.

Acquisition is resumable and rechecks source entity tags and stored hashes.
The quality command creates a new review packet; do not rerun over the existing
packet without first choosing how to preserve review notes. Videos are local;
only the [summary and hashes](popsign-vocabulary-15-2026-11-25.json) belong in Git.
