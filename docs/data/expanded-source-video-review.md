# Expanded How2Sign source-video review

20 November 2026. **All 32 prepared training examples now have matching original RGB videos and side-by-side pose review videos.** This completes technical review-batch preparation. English meaning and full temporal alignment still require fluent ASL review.

| Item | Result |
|---|---:|
| New source videos acquired | 24 |
| Verified original source copies reused | 8 |
| Total review examples | 32 |
| Source video frames | 4,203 |
| Matching pose counts and complete source-frame index coverage | 32/32 |
| Derived videos preserving source frame counts and timestamps | 32/32 |
| Sampled frames compared with our current pose extractor | 160 |
| Large sampled spatial-disagreement flags | 0 |
| Original video size | 14.4 MB |
| Archive-range transfer | 29.3 MB, within a 64 MiB cap |
| Shareable review ZIP | 87.2 MB |

These pose comparisons use another automated estimate and an uncalibrated engineering threshold. They do not measure human-labelled pose accuracy or establish ASL comprehension. Original pose timestamps remain unavailable; source-frame ordering is known. The packet marks all English references as unreviewed publisher annotations.

## Open or share

Open `data/local/reviews/how2sign-training-32-2026-11-20/review.html` in Chrome or Edge. It works offline. The packet contains original source clips, synchronized review videos, a contact sheet, an editable CSV worksheet and acquisition/hash manifests. Watch the signing before revealing the reference, enter notes and export the review JSON before closing or refreshing.

Share `data/local/reviews/how2sign-training-32-2026-11-20-review.zip`; extract the entire ZIP before opening its HTML. Keep the media and packet outside GitHub. Browser QA fixtures are stored separately and are not human review or part of the ZIP.

Two examples have priority flags: `cwXQVmfKj48_4-5-rgb_front` has only nine frames, and `1UE7-4mORi0_8-5-rgb_front` has the previously flagged English caption. Neither was automatically corrected or approved. The manifest distinguishes the eight examples used in the initial adapter experiment from the additional 24 prepared examples.

## Reproduce

The completed packet is protected from overwrite. To build another copy, choose a new output directory:

```sh
PYTHONPATH=src:.venv/lib/python3.12/site-packages .venv-ml/bin/python scripts/data/prepare_alignment_review.py \
  --selection all-prepared \
  --reuse-review data/local/reviews/how2sign-training-32-2026-11-20 \
  --transfer-limit-mib 64 \
  --output data/local/reviews/how2sign-training-32-another-review
```

Existing source copies are checked against their receipts and the pinned archive's member size/CRC. Only missing original clips are acquired through bounded HTTP ranges; complete multipart archives are not downloaded. Partial reads do not verify whole-part publisher hashes. Prepared annotations, numeric poses, original source copies and the original adapter were hash-checked and preserved. Validation/test examples were not added to fitting, and no training, model promotion or AWS job ran.

All **192 Python tests passed**, including 15 alignment/review tests. Chrome decoded metadata for all 32 review videos and played four representative examples, including the wide source and nine-frame clip. Reference reveal, exact 32-record notes export, a 390-pixel mobile layout and absence of external requests passed. [Aggregate measurements](expanded-source-video-review-2026-11-20.json).

Source: [pinned Uni-Sign publisher files](https://huggingface.co/ZechengLi19/Uni-Sign/tree/eab251b7fe7e8521afc0e67be98add670ea40a0d). Next: a fluent Deaf ASL reviewer assesses meanings and temporal alignment, then we curate usable training/evaluation examples.
