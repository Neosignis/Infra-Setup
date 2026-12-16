# Prepared training-data pilot

## 27 November: 15-word training completed, candidate not promoted

The [three-experiment cycle](popsign-vocabulary-experiments-2026-11-27.md)
restored and checked the 120 training / 60 validation originals, then trained
separate RGB64, RGB128 and motion-difference checkpoints. The selected motion
candidate scored **7/60 (11.7%)**, macro F1 **0.1021**, versus 4/60 for the
RGB64 and majority baselines. Its 120/120 fitting result shows severe overfitting.
Saved predictions reproduced after reload; no final-test videos were available
or used. Human meaning/framing review remains pending, the call interface/model
are unchanged, and the candidate is unsuitable for a trustworthy user demo.
This run used local CPU only. Counts below describe earlier dated milestones.

## 26 November: separate 15-word starter corpus

The [vocabulary expansion](popsign-vocabulary-15-2026-11-25.md) adds 12 labels
beyond hello/yes/no, with 120 training and 60 validation originals. A separate
test metadata reservation preserves publisher test identities without acquiring
test videos. The loader and `train_popsign_pilot.py --vocabulary` are ready;
no model had been trained at that acquisition milestone. Its checkpoint family cannot be
loaded by the current three-sign call backend. Human meaning/framing review
is pending. Earlier three-word corpus counts below remain historical and valid.

## Latest PopSign batch — 25 November 2026

[Training repetitions expanded](popsign-training-growth-2026-11-25.md): 465 training clips, 24 unchanged validation clips and 24 unchanged test reservations. The new directory has 489 technically checked fitting videos and no test video copies. New ASL/framing review is pending, and no retraining has occurred. The sections below are historical dated preparations.

## Commercially permitted PopSign acquisition

21 November 2026. A separate small [PopSign acquisition](popsign-training-subset-2026-11-21.json)
contains 36 original training videos and 9 original validation videos for `hello`,
`yes` and `no`, under the publisher's CC BY 4.0 licence. All 45 videos fully decoded,
local SHA256 hashes verified, and no exact video hashes overlap the two partitions.
Original video bytes and publisher splits are preserved. The approximately 254 MB
subset lives in `data/local/popsign-training-pilot-2026-11-21/`, outside Git.
Open `videos/train/` or `videos/val/` to play clips; `train.jsonl` and `val.jsonl`
list source filenames, labels and checksums. Attribution, licence snapshots and
access instructions accompany the private data.

The [bounded downloader](../../scripts/data/download_popsign_subset.py) selects
the first eligible members from each archive, with a 512 MiB transfer ceiling and
an 8 GiB local free-space reserve. This selection is a process pilot, not a random
or representative sample. Whole-archive integrity and signer independence remain
unverified; fluent ASL quality review is pending. No test partition, pose-feature
cache or newly trained model was produced. Validation videos must remain outside
fitting. This isolated-sign task does not establish complete-message translation.

The PopSign data licence does not change the existing How2Sign/UniSign permissions.
Commercial model work needs a separately verified compatible base checkpoint or
a recognizer trained from random initialization. Public signer playback and
likeness reuse are separate from this acquisition.

## Historical How2Sign research pilot

18 November 2026. **Real training inputs are prepared.** A subsequent [small adapter experiment](first-local-training.md) completed; it reduced training loss but did not improve validation predictions.

| Prepared item | Count |
|---|---:|
| Training utterances, from distinct source videos | 32 |
| Training pose frames, retained in full | 4,203 |
| Training numeric cache | 5.13 MB |
| Validation clips catalogued | 1,739 |
| Validation videos converted to pose features | 2 |
| Missing validation videos recorded separately | 2 |

## Where to find it

All data stays on this Mac, outside Git:

```text
data/local/prepared/how2sign-pilot-v1/
  train/index.csv        readable training examples and review status
  train/manifest.json    source revisions, English targets, hashes and splits
  train/*.npz            numeric pose sequences and observation masks
  val/index.csv          two validation feature examples
  val/manifest.json      validation source hashes and native timestamps
  val/catalogue.jsonl    all 1,739 matched validation clips
  val/quarantine.json    two annotation rows with missing video
  readiness.json         loader checks and quality-review flags
```

The original video archive remains in Downloads. It was not duplicated or assigned to training. Open `train/index.csv` to inspect the selected utterances; `.npz` files are numerical inputs, not playable signer videos.

## Source and limits

Training poses come from the [Uni-Sign publisher's How2Sign pose release](https://huggingface.co/ZechengLi19/Uni-Sign/tree/eab251b7fe7e8521afc0e67be98add670ea40a0d), using [pinned model-maintainer training annotations](https://github.com/ZechengLi19/Uni-Sign/blob/eed438bcb49e30405cd6ccdfcccca330c134e830/data/How2Sign/labels.train). These are derived annotations, including some joined sentence IDs. The attempted original training CSV download was quota-limited. The upstream label file contains 31,086 entries; **we prepared 32, not the whole training set**.

Only 26,010,639 bytes were transferred from the multipart pose archive, below the 64 MiB limit. Range requests avoided downloading/combining the roughly 8.5 GB archive. Each selected ZIP member passed CRC, then source and numeric hashes were recorded. Whole archive-part SHA256 values are recorded as publisher metadata, **not claimed verified** from partial reads.

Training files preserve every declared source frame, with full English targets and raw pose scores. The publisher's pose files lack timestamps: their frame order is retained and timing is explicitly unknown. Validation features use the existing video loader and preserve real timestamps. No fixed FPS or clip duration is invented, and no targets are truncated at 50 tokens.

No source-video IDs overlap between the 31,086 training labels and our validation annotations. This does **not** prove different signers; signer IDs are unavailable. This pretrained model has already used How2Sign, so this pilot cannot establish performance on new signers or independent everyday conversations.

One nine-frame training clip is flagged for extra completeness/alignment review. Pose visibility is a technical check, not a judgement of ASL correctness. All language/alignment review remains pending. This how-to-domain process pilot is insufficient for the everyday MVP, realistic avatars or text-to-sign.

## Reproduce and consume

From the repository root, with the installed ML environment and checked local validation references:

```sh
PYTHONPATH=src .venv-ml/bin/python scripts/data/prepare_training_pilot.py
PYTHONPATH=src .venv-ml/bin/python scripts/data/prepare_validation_pilot.py
PYTHONPATH=src .venv-ml/bin/python scripts/data/check_prepared_training.py
```

The first command acquires missing small pinned source metadata/labels and resumes verified per-example caches. It refuses to merge a different selection into the same output. Validation preparation refuses an existing completed output; keep the current files and use the checker to revalidate them. Alternate paths/counts are available through `--help`.

`PreparedPoseDataset` loads hash-checked numeric arrays with pickle disabled. It supplies the existing `torch_unisign_collate` and PyTorch `DataLoader`; no extra packages or cloud resources were required. Publisher training splits are required for training usage. Source pickle conversion is restricted to pinned publisher data and a small NumPy allowlist; it is not a general-purpose upload service or security sandbox.

## Next step

The data now supports a small training-process experiment. Before claiming a useful model, expand the training sample, inspect matching source video/text alignment, obtain fluent Deaf ASL review and collect independent everyday messages for evaluation. Keep validation/test examples outside fitting and run a separate evaluation after any training. [Technical results](training-preparation-2026-11-18.json).

## Frozen evaluation reservation

20 November 2026. **Twenty publisher-validation recordings from twenty source-video groups are now reserved for a fixed technical evaluation.** Their 3,248 original frames occupy 22.7 MB. The existing two development clips remain available for development feedback and are not part of this reservation. Meaning review is pending; no model has been scored on the newly reserved recordings.

The [declared selection policy](../../ml/evaluation/how2sign-holdout-v1.policy.json) uses a fixed hash order, one recording per source video, a reference duration of 2 to 20 seconds, an 8 MiB per-video limit and a 48 MiB total limit. It excludes known training identities, source groups, available media hashes and known signer matches, as well as previously inspected clips and their source-video groups. This reserves existing validation inputs without reshuffling publisher training data. Selection does not use model predictions or translation scores.

Thirty-six previously inspected clip IDs from thirty-one source-video groups were recorded. The audit checked all 32 prepared training examples and the 31,086 publisher training annotation identities. Five further candidates failed the declared duration-agreement check. The decision ledger accounts for all 1,741 annotation rows, including the two missing source videos; reason counts can overlap. Eligible recordings not chosen by the fixed capacity are not labelled bad data.

Frozen private files, excluded from Git:

```text
data/local/evaluation/how2sign-holdout-v1/
  manifest.json                 selected identities and per-file hashes
  videos/                       20 byte-preserved original sentence clips
  references.private.jsonl      unchanged English annotations in a separate file
  exclusions.private.jsonl      selected and excluded IDs with reasons
  prior-exposure.json           known inspection/development evidence
  selection-policy.json         exact policy used for this version
  README.txt
```

The [tracked reservation lock](../../ml/evaluation/how2sign-holdout-v1.lock.json) pins the private manifest hash and reserves all selected IDs, source groups and video hashes. Before loading model weights, the adapter trainer checks both its fitting records and its development records against the reservation. It rejects ID/group/hash/known-signer collisions. The fitting guard never opens evaluation reference text. Other training entry points must use the same guard; the lock is an auditable software control, not filesystem immutability or an absolute barrier against deliberately relabelled data.

Verify the snapshot without training or inference:

```sh
PYTHONPATH=src .venv-ml/bin/python scripts/data/freeze_evaluation_set.py --verify
```

`FrozenEvaluationSet` in the training evaluation module provides evaluation-only access and rechecks each video's size/hash at consumption. It rejects training and tuning usage. No pose-feature cache or model-scoring run was created for this set yet. Put future derived features and results outside the frozen directory, tied to its manifest hash. Keep tuning on development data; record the model/configuration before any comparison on the reserved set.

All twenty signer IDs are explicitly null. Source-video separation does not establish signer separation; signer overlap remains unresolved. The pretrained model already used How2Sign, and its upstream model-selection exposure is not fully auditable. This is not an independent final test or evidence of everyday-MVP accuracy. New independently collected signers and reviewed everyday meanings remain necessary. Reviewed reference corrections require a separately versioned snapshot and lock; do not edit this version in place.

All 209 local Python tests passed, including 17 evaluation-reservation tests. These cover deterministic ordering, source/hash/signer collisions, modified media and references, training/tuning rejection, and stopping a rejected training run before weights load. [Freeze results and exclusion counts](frozen-evaluation-2026-11-20.json).
