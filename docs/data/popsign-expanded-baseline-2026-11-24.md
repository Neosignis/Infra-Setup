# Expanded PopSign baseline result

24 November 2026. A fresh baseline was trained on the expanded sample. **It failed validation and was not promoted or connected to the call.**

| Measure | Result |
|---|---:|
| Training clips | 93 from 31 publisher participant IDs |
| Validation clips | 24 from eight separate publisher participant IDs |
| Reserved test clips used | **0** |
| Training correct | 93/93 (100%) |
| Validation correct | **6/24 (25%)** |
| Majority-class validation baseline | **8/24 (33.3%)** |
| Trainable parameters | 38,603 |
| Epochs / elapsed time | 30 / 302.79 seconds, CPU |

Validation confusion matrix, actual labels in rows and predicted labels in columns:

| Actual → predicted | hello | yes | no |
|---|---:|---:|---:|
| hello | 1 | 5 | 2 |
| yes | 4 | 3 | 1 |
| no | 1 | 5 | 2 |

The run retained the three-sign CNN/GRU architecture, 16 sampled RGB frames at 64×64, random initialization, seed 20261123 and 30 epochs. It used no pretrained encoder, How2Sign, Uni-Sign, MediaPipe or RTMPose. Validation examples were not used for gradient updates or checkpoint selection. Checkpoint reload produced identical validation predictions.

The [user review confirmation](../../ml/data/popsign-review-confirmation-2026-11-24.json) records the instruction to treat meaning/framing review as complete and correct, including the two previously flagged training clips. It is an attributed user confirmation for this experiment; no independent reviewer identity or review export was fabricated. Original media and labels were unchanged.

The fitting loader returned only 93 training and 24 validation records. The [24-record test reservation](../../ml/evaluation/popsign-three-sign-2026-11-23.test-lock.json) is unchanged. No test video was loaded or predicted by this training run. The earlier 2/9 validation result used a different, smaller set and is not a directly comparable accuracy benchmark.

Fitting all training examples while performing below the majority baseline is evidence of poor generalization. More participant coverage alone did not make this small RGB representation a reliable recognizer. Hand detail lost at 64×64 and learned appearance/background cues are plausible explanations, not proven causes. The next recognition experiment should inspect validation errors and compare a representation that preserves hand detail, using validation only; keep the final test set unused during those choices.

Artifacts remain outside Git at `data/local/models/popsign-expanded-baseline-2026-11-24/`: checkpoint, configuration, sampled RGB cache and complete training report. The [versioned result summary](../../ml/popsign-expanded-baseline-2026-11-24.json) pins their identities. The original failed checkpoint and its [selection record](../../ml/popsign-recognition-selection.json) are retained unchanged. Neither result establishes sentence translation, unknown-sign rejection, real-time signing accuracy or release readiness.

Reproduction command:

```sh
PYTHONPATH=src:.venv/lib/python3.12/site-packages .venv-ml/bin/python \
  scripts/data/train_popsign_pilot.py \
  --data data/local/popsign-expanded-2026-11-23 \
  --output data/local/models/popsign-expanded-baseline-2026-11-24 \
  --epochs 30 --review-record ml/data/popsign-review-confirmation-2026-11-24.json
```

The output must not already exist. Use a separate output directory for a later deliberately versioned experiment; do not overwrite this evidence or repeatedly inspect the test set.
