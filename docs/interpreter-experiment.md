# Local recognition experiment

**Remote-call requirement, corrected 23 November:** the product must connect two participants in different locations and deliver both ASL directions to the other participant. This local recognition workbench has no room joining, signaling or remote media yet; it is a development component of that call experience.

23 November 2026. The active service uses a small **PopSign-only isolated-sign
experiment** for `hello`, `yes` and `no`. How2Sign/UniSign is retired from the
active inference configuration. Historical research files and reports remain on
disk; no old weights are loaded or used as a fallback.

The [corrected remote-call demo scope and test script](delivery-plan.md#corrected-remote-call-demo-scope--2329-november-2026) are recorded separately; freezing that plan does not mark this model ready.

The first scratch run learned 35/36 fitting videos but classified only 2/9
validation videos correctly, below the majority baseline of 3/9. **Recognition
is disabled by the validation gate.** The app reports “Training complete;
recognition needs improvement.” No sentence translation or signed playback is
available. See the [selection and results](../ml/popsign-recognition-selection.json).

## Start the local app

```sh
.venv/bin/python scripts/run_local_demo.py --with-interpreter --open
```

The web app is at `http://127.0.0.1:5173/#interpreter`; Contributor Studio is at
`/#studio`. The model service listens on loopback port 8002 behind `/research`.
Only compatible PopSign services can be reused. Stop any older service in its
original terminal before restarting; the browser also rejects retired model
identities. No AWS account or internet connection is needed for this local run
once dependencies and data are installed.

Studio still collects labelled recordings for review; those labels are not sent
to the recognition model. Camera preview and recording remain available. Model
submission is disabled while the validation gate fails. Typed replies remain
text only.

## Repeat the training process

Use a **new output directory** so the previous run remains auditable:

```sh
PYTHONPATH=src:.venv/lib/python3.12/site-packages .venv-ml/bin/python scripts/data/train_popsign_pilot.py --output data/local/models/popsign-pilot-new --epochs 30
```

Training defaults to the downloaded 36 training and 9 validation originals under
`data/local/popsign-training-pilot-2026-11-21/`. Inputs must match their recorded
hashes, PopSign identity and publisher partitions; exact cross-partition duplicates
are rejected. Validation examples do not enter optimization or checkpoint
selection. The final checkpoint and its source-manifest hash are recorded with
predictions, loss, confusion matrices and a restore check.

The model is a small CNN followed by a GRU, initialized with random weights.
It uses 16 uniformly sampled RGB frames spanning each whole clip, resized with
aspect ratio preserved to a 64×64 canvas. These low-resolution inputs lose hand
detail and can learn recording backgrounds. It uses **no MediaPipe, RTMPose,
UniSign, How2Sign or third-party pretrained weights**. This is a training-process
baseline, not a selected production architecture.

## Scope and evaluation

- Three isolated signs do not establish sentence translation. ASL grammar,
  coarticulation, facial expression and discourse need continuous paired data.
- Nine validation clips and unresolved signer overlap do not establish
  generalization. Expand licensed isolated-sign recordings across verified
  signer groups and include unsupported input before making quality claims.
- A validation score above the majority baseline is only an elementary admission
  gate, not evidence of production quality or calibrated confidence.
- Camera output, when a later model is eligible, remains an unverified candidate
  or abstention; no percentage semantic confidence is exposed. Pixel motion is
  an engineering heuristic, not signer/framing detection or ASL identification.
- Video requests remain bounded to 30 seconds and 16 MiB and are processed in
  memory. They are not saved or used for training by the service. One job runs
  at a time; cancellation hides its result while admission remains occupied
  until processing finishes. No internet-facing deployment was started.

## Next work

Train and evaluate isolated signs first while **collecting and reviewing full
sentence recordings in parallel**. Do not wait for a large isolated vocabulary
before starting sentence data collection. Sentence translation requires its own
continuous-video/English supervision and independent evaluation; concatenating
word predictions is not ASL translation. Reviewed text-to-sign playback is a
separate data and implementation track.

PopSign is published under CC BY 4.0; attribution and licence snapshots accompany
the private subset. This does not change licences of the retired model or confer
public signer playback/likeness rights. The [earlier How2Sign baseline](data/local-baseline-results-2026-11-18.md)
is retained as historical research evidence, not the current product model.
