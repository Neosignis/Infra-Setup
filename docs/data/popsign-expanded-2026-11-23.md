# PopSign recognition sample expansion

23 November 2026. **141 original videos are downloaded and technically checked. No model was retrained or enabled during this expansion.**

## Data and selection

The active recognition experiment uses [PopSign ASL v1.0](https://signdata.cc.gatech.edu/view/datasets/popsign_v1_0/), `game` category, for `hello`, `yes` and `no`. The publisher lists this release under CC BY 4.0. Attribution, the existing licence/data-card snapshots and newly fetched filename-metadata pages accompany the data. No website preview videos were downloaded or used as training inputs.

| Partition | Earlier pilot clips | Expanded clips | Expanded publisher participant IDs |
|---|---:|---:|---:|
| Training | 36 | 93 | 31 |
| Validation | 9 | 24 | 8 |
| Test | 0 | 24 | 8 |
| Total | 45 | **141** | **47** |

Selection retains one original clip for each participant ID for each of the three labels, preserving publisher partitions. The earlier fitting sample represented 21 filename-based participant groups overall; the expanded fitting set represents 31. Each label now has all 31 training IDs, rather than the nine to eleven IDs represented per label in the earlier archive-order pilot.

The official sign pages contain an `orig_name` map for each partition. We parsed that data without executing its JavaScript and checked selected names against archive members. Participant prefixes such as `gtsignstudy4a.8041` and `4a.8041` are normalized to the same publisher group. Filename labels, IDs and recording groups are checked consistently. The [publisher paper](https://papers.neurips.cc/paper_files/paper/2023/file/00dada608b8db212ea7d9d92b24c68de-Paper-Datasets_and_Benchmarks.pdf) describes 31 training, eight validation and eight test signers, consistent with these metadata groups. This is publisher-ID separation, not independent verification of people's identities or demographic coverage.

## Storage and provenance

Local directory: `data/local/popsign-expanded-2026-11-23/`. Videos and review media remain outside Git.

- Original video bytes: **777,913,392**, approximately 742 MiB.
- HTTP range bytes transferred: **557,183,723**, approximately 531 MiB; 38 verified existing clips were reused.
- Independent network and local-video caps: 1,024 MiB each, preserving at least 8 GiB free plus temporary-file allowance at preflight.
- Originals were not re-encoded or speed-adjusted. Partial archive reads preserve exact member bytes, ETags, offsets and local SHA256 values. Whole remote TAR hashes were not verified because full archives were not downloaded.
- This expansion fit locally. No S3 upload, cloud resources, package installation or personal recording collection was required. A larger expansion must pass the same disk check or use a separately confirmed external/cloud destination.

[The machine-readable summary](popsign-expanded-2026-11-23.json) pins the dataset manifest, test reservation and QA report hashes. Historical model selection and its original dataset hash remain in [the existing model record](../../ml/popsign-recognition-selection.json); that record was not rewritten to claim the expanded data trained its checkpoint.

## Quality checks and remaining review

All 141 original videos fully decoded: **13,244 frames**, with 123 videos at 1944×2592 and 18 at 1080×1920. Observed first-to-last-frame spans range from approximately 1.07 to 3.50 seconds. Monotonic finite timestamps, bounded duration/frame count, consistent dimensions and local source hashes passed. Audio, where present, was ignored. Review thumbnails preserve aspect ratio.

No exact byte duplicates, repeated decoded-thumbnail sequence hashes, publisher-ID overlaps or recording-group overlaps were found across partitions. The bounded perceptual fingerprint screen found no near-duplicate candidates at its configured threshold. This screen is a diagnostic and cannot establish that every possible re-encoded/cropped duplicate has been eliminated.

Filename/label consistency does not verify English meaning. Technical decoding does not prove the full sign is visible. A spot check of the first contact sheet covered 12 training examples and identified **two framing-review candidates** where a hand approaches/crosses the image edge. These were flagged in `framing-review-flags.json`; they were not silently relabelled or discarded. Full-video review must decide whether either clip is unsuitable and needs a replacement from the same training participant/label.

Independent ASL meaning and complete-sign framing approval remain pending for the sample. The publisher's smartphone recording setup includes one-handed signing, so two visible hands must not be assumed. This data alone does not validate two-handed desktop signing, continuous sentences, unfamiliar signs or real-time calls.

## Separate validation and test data

The acquisition manifest and `train.jsonl`, `val.jsonl`, `test.jsonl` preserve original partitions. A local `test-lock.json` reserves all 24 test identities, content hashes, participant IDs and recording groups. The same reservation is retained as [a versioned metadata file](../../ml/evaluation/popsign-three-sign-2026-11-23.test-lock.json). Do not edit it to accommodate a model result.

For the expanded schema, `checked_records()` verifies reservation metadata and returns **117 records: 93 training and 24 validation**. It never opens test videos. Tests exercise changed locks, participant/content leakage, filename tampering and exclusion of test files even when they are absent from the fitting machine. The CPU pilot's fitting/validation limit was increased to 256 videos to accommodate this dataset; no training command was executed.

All test videos received deterministic technical QA only. No test model predictions, tuning, checkpoint selection, qualitative demos or developer contact sheets were produced. Test content stays out of the train/validation review packet. Validation remains development data and must not later be represented as untouched final-test evidence.

## Review and reproduction

Open `data/local/popsign-expanded-2026-11-23/review-train-val/review.html` locally to review the 117 training/validation originals. The page provides meaning, completeness and framing fields and exports notes as JSONL. Download notes before closing. Pending notes do not automatically approve training or change source labels. Ten contact sheets support initial framing checks; complete original clips are needed for final review.

The acquisition script is [expand_popsign.py](../../scripts/data/expand_popsign.py); the video checker is [check_popsign_quality.py](../../scripts/data/check_popsign_quality.py). Acquisition requires the saved official metadata pages and existing pilot provenance, refuses an existing output directory, and preserves partial results on failure. It does not silently resume or fall back to full archive downloads. QA writes a new review directory; preserve/relocate a prior generated packet before repeating it.

```sh
PYTHONPATH=src:.venv/lib/python3.12/site-packages .venv-ml/bin/python \
  -m unittest discover -s tests -p 'test_popsign_*.py' -v
```

Verification completed: 17 existing/new PopSign tests, one additional real-video aspect-ratio QA test, and 15 experiment regression tests passed (**33 tests total**). Real-data checks additionally confirmed all 141 clips, source partition separation, zero detected duplicates and the fitting loader's 117-record output. CI and the Mac setup script now explicitly select PopSign tests as well as historical research tests.

Next: review the flagged full clips and the training/validation label/framing packet, replace unsuitable examples within their original participant/label/partition, and version a new manifest if content changes. Then run a fresh baseline against the validation set. Keep the reserved test set unused until the evaluation procedure and model choice are fixed. An improved result must be measured; this preparation does not establish improved recognition accuracy.
