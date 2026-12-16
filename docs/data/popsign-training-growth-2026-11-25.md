# PopSign training repetitions expanded

25 November 2026. **372 additional original training clips acquired and technically checked. No model was retrained or enabled.**

| Partition | Before | After | Publisher participant IDs |
|---|---:|---:|---:|
| Training | 93 | 465 | 31 |
| Validation | 24 | 24, unchanged | 8 |
| Frozen test | 24 | 24, unchanged | 8 |

The three labels remain **hello, yes and no**. Each training participant/label now has 5 different recording groups, compared with one in the parent set. Selection keeps every parent fitting example, then uses a pinned hash ordering to choose extra recordings. This adds repetitions across the existing 31 training IDs; it does not add newly recruited signers or sentence examples. Filename IDs are publisher groups, not independently verified identities.

## Source and storage

Data: `data/local/popsign-expanded-2026-11-25/`, excluded from Git. New original-video bytes: **2,137,991,930 (2,038.95 MiB)**, within the 2 GiB cap. The 117 parent train/validation files are reused as hard links; treat originals as immutable. The 489 available fitting files retain original source bytes, audio and timing. The training loader ignores source audio. Test video files remain only in the parent directory; the new directory carries their reservation metadata, not copied videos.

Only the three official **training** archives were accessed, using bounded HTTPS ranges with exact range/ETag checks. No full TAR or preview-video download was used. Indexed source members above 16 MiB were excluded before sampling: {"hello": 3, "yes": 3, "no": 7}. Transfer reservations, including interrupted attempts, remain below 3 GiB. Full remote archive hashes were not verified. At least 8 GiB free was enforced during acquisition; final observed free space was 10.87 GiB.

Publisher: [PopSign ASL v1.0](https://signdata.cc.gatech.edu/view/datasets/popsign_v1_0/), Georgia Institute of Technology / Deaf Professional Arts Network, Starner et al. (2023), CC BY 4.0. Parent licence/data-card and official filename-metadata snapshots are retained in `provenance/`. This acquisition makes no new production-renderer or likeness-clearance claim.

## Technical checks and review

All **489 train/validation videos** fully decoded: **50,410 frames**, with bounded dimensions/duration and monotonic finite timestamps. Source hashes, publisher filename/label consistency and partition separation passed. Exact byte duplicates: zero. Repeated decoded-thumbnail sequence hashes: 0. Perceptual near-duplicate candidates: 0 (0 across train/validation); these are diagnostics, not proven duplicates, and were not silently removed. Technical flags: `{}`.

The full-clip review packet is `review-train-val/review.html`, with contact sheets and JSONL note export. New recordings retain publisher labels but **ASL meaning and complete-sign framing review remain pending**. Pixel/timing checks do not certify those properties. The earlier user confirmation covers only its earlier pinned dataset and was not extended to these new clips.

## Frozen evaluation and model continuity

Validation and test record objects remain exactly equal to the parent. The local, parent and versioned test locks all retain SHA256 `730871780c92b0d320a3d0fe359d4283faecd33534fd320156f1e67df8f0708b`. **Zero reserved test videos were opened, copied, downloaded or used for model evaluation in this expansion.** They must stay outside fitting, tuning and qualitative demos.

The existing model still uses the earlier 93 training clips and remains at **6/24 validation correct (25%)**. Its checkpoint hash is unchanged. More data has been prepared; improved accuracy has not yet been demonstrated.

The CPU training entry point now supports an explicit `--max-clips 512` ceiling for a later run on these 489 fitting records; the default remains 256 and test records remain excluded. Use a fresh model output directory and preserve the same validation set for comparison. No training command was run here.

## Reproduction and evidence

Acquisition/resume: `PYTHONPATH=src .venv/bin/python scripts/data/grow_popsign_training.py --resume`. Resume verifies existing bytes and preserves transfer reservations. Technical QA was run with `.venv-ml/bin/python scripts/data/check_popsign_quality.py --data data/local/popsign-expanded-2026-11-25 --fitting-only` and `PYTHONPATH=src`. QA creates a new review directory and does not overwrite an existing packet.

[Machine-readable result](popsign-training-growth-2026-11-25.json) pins manifest and QA hashes. [Execution plan](../../ml/data/popsign-training-growth-2026-11-25.plan.json) records bounds and selection rules. Verification: 24 PopSign checks and 15 experiment regressions passed, including changed-parent rejection, persistent transfer budgets, safe retry cache handling, deterministic balanced selection and fitting-only QA with deliberately absent test files.
