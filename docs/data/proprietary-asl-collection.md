# Neosignis proprietary ASL collection

Collect original ASL videos for a first release that recognizes isolated letters, isolated signs and complete messages in one meeting scenario. The collection starts with a 320-clip pilot. Use it to check prompt clarity, framing, acceptance rates and reviewer time before scheduling the rest.

## Clip targets

| Recording | Training | Development | Final test | Total |
|---|---:|---:|---:|---:|
| 26 isolated letters A–Z | 1,248 | 208 | 312 | 1,768 |
| 12 standalone signs | 864 | 192 | 288 | 1,344 |
| 12 complete messages | 1,152 | 192 | 288 | 1,632 |
| Idle, ordinary movement and unsupported signing | 96 | 60 | 120 | 276 |
| **Recognition clips** | **3,360** | **652** | **1,008** | **5,020** |
| Distinct recognition signers | 12 | 4 | 6 | 22 |

The targets count accepted clips. The 12 training signers each contribute 280, the four development signers each contribute 163, and the six final-test signers each contribute 168. Assign one code and one split per person before recording. Keep that person's recordings in the same split for every category, session and device. The separate playback performer uses `PB01`. Budget 100 playback takes and select 50 approved clips, one for every supported letter, sign and message. Confirm playback permission separately.

These are planning targets for bounded recognition. Continuous fingerspelling needs separately labeled letter sequences, and open-ended ASL translation needs its own corpus and evaluation. Decide whether to expand based on performance on new signers and errors on critical meanings. [ASL Citizen collection and signer splits](https://www.microsoft.com/en-us/research/project/asl-citizen/datasheet/) · [Gallaudet fingerspelling standards](https://gallaudet.edu/wp-content/uploads/gcloud/gal-media/Documents/ASL-Standards/7_Fingerspelling_Fingerreading_Standards_3-5.pdf)

## Start with four signers and one reviewer

Give signers `S01` through `S04` their 80 pilot assignments each. The pilot is part of the 5,020 clips.

| Per signer | Accepted clips |
|---|---:|
| One separate video per letter | 26 |
| Two separate takes of each standalone sign | 24 |
| Two natural takes of each complete message | 24 |
| Two idle, two ordinary movement and two out-of-scope signing clips | 6 |
| **Total** | **80** |

The Deaf ASL reviewer confirms the intended meanings and the signs to elicit, including variants and details that can change the meaning. Use reviewer-approved ASL demonstration prompts for the standalone signs, supported by the English meaning as context. Make corrections to the draft catalog before locking assignments. The coordinator confirms permissions, issues assignments and private upload access, and checks a calibration clip from each signer before the signer records a batch. The reviewer records the actual meaning, visibility and decision for each submission.

Use short sessions. Begin with the same framing and lighting instructions. For later sessions, distribute camera devices and reasonable variation in backgrounds and lighting across labels. Place the complete movement for J and Z within one clip. For signs and sentences, leave a short pause before and after signing. Keep the face, upper body, elbows and hands visible. Use a private room, front lighting and a stable eye-level phone or webcam. Save a video-only original where possible, with the assigned filename and original extension. Film each prompt as a separate take.

A single reviewer would need about 64–107 hours to watch 5,120 clips at an assumed 45–75 seconds per clip. This excludes retakes and disputes. Measure turnaround on the pilot before booking all signers.

## Reviewer and coordinator workflow

1. Approve the catalog and assign signer codes. Use the coordinator's private upload route for originals and keep names and permission documents in a separate restricted register. Give each signer only their assignments.
2. Copy originals into the appropriate split and signer folder. Use the assigned slot as the base name, such as `S01_L-J_T01.mp4`, or `S01_L-J_T01_R02.mp4` for a retake. For an agreed correction to prompt wording, create a fresh catalog and initialize a fresh pack before collecting against it.
3. Close the tracker before running registration. Registration fills in the file and checksum when it finds a unique match. If multiple files match, enter the chosen relative path in the tracker and run registration again. For a retake, return the slot to `pending`, clear its checksum and register the new file. Keep the previous review and original in the restricted collection record.
4. In the split's `review.csv`, enter the session code, device, permission reference, reviewer code and actual meaning. Use `pending`, `retake`, `rejected` or `accepted` in the decision column. Enter `yes` for `use_authorized` only after checking the permissions required for that split. For playback, use `playback_selected=yes` on one accepted take per prompt. Review the selected clips for comprehension on a phone.
5. Use the audit to check accepted clips for file consistency, timing, decodability and exact duplicate media. Reviewers still check language and framing. The steward audits the final test separately and shares only what the evaluation needs. Compare split reports for overlapping codes and exact hashes, and check the participant register and near-duplicates before training. Preserve the final test for the frozen model.

## Local commands

The pack generator uses the [prompt catalog](../../ml/data/proprietary-asl-collection-v1.json). The [collection command](../../scripts/data/proprietary_asl_collection.py) reads one split at a time during registration and audit. Use the data environment with PyAV for video audits.

```sh
.venv-data/bin/python scripts/data/proprietary_asl_collection.py init data/local/proprietary-asl-v1
.venv-data/bin/python scripts/data/proprietary_asl_collection.py register data/local/proprietary-asl-v1 train
.venv-data/bin/python scripts/data/proprietary_asl_collection.py audit data/local/proprietary-asl-v1 train --pilot
.venv-data/bin/python scripts/data/proprietary_asl_collection.py check-overlap train-report.json development-report.json test-report.json
```

The initialized pack contains empty original folders and prefilled review trackers. The coordinator sets `decision` to `approved` in `prompt-approval.json` after review and adds the reviewer code and date (YYYY-MM-DD). Preserve the catalog digest in that file. Once recordings arrive, save audit output in the matching split's restricted workspace. An empty audit reports zero accepted clips. Keep `data/local` private and configure real storage permissions before team upload.

## Decide when to expand

Check all three recognition tasks separately on development signers. For utterances, score whether the output preserves the day, time, negation and question. Measure false accepts for unsupported inputs. After freezing the candidate, run the final test with unseen signers, then verify the reviewed playback and both directions in the actual call. Use errors and learning curves to choose where to collect more.

## First A–Z training run

Keep the verified originals in private letter folders named `A` through `Z`.
The experimental trainer reads MP4, MOV and WebM clips and saves a checkpoint,
source checksums and per-letter results in a new private output directory.

```sh
PYTHONPATH=src .venv-ml/bin/python scripts/data/train_asl_alphabet.py \
  --videos data/local/reviewed-alphabet --output data/local/models/alphabet-baseline-v1
```

With four takes per letter, the default makes a 78-clip training group and a
26-clip evaluation group. This tests separate takes. For an unseen-signer check,
provide `--signers` with a JSON map of relative filenames to signer codes and
`--holdout-signer` with the code to reserve. The report identifies which letters
the reserved signer covers. Keep evaluation recordings outside fitting for all
letters, and collect missing coverage before claiming full A–Z generalization.
