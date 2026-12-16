# Neosignis engine foundation

**27 November 2026 — 15-word training completed:** three separate CPU CNN/GRU experiments used **120 training and 60 validation clips**, with no final-test videos used. The selected motion-difference candidate scored **7/60 (11.7%)**, macro F1 **0.1021**, versus **4/60 (6.7%)** for both the RGB64 baseline and same-task majority baseline. It fitted 120/120 training examples and remains unsuitable for a trustworthy user recognition demo. All checkpoints were reloaded and verified; the call model and interface are unchanged. The required 180 source clips were selectively restored for this run; bulk cloud storage remains intact. **39 focused PopSign tests and 10 migration tests passed.** [Comparison, per-word results, confusion matrices, timing and next steps](docs/data/popsign-vocabulary-experiments-2026-11-27.md).

**26 November 2026 — bulk datasets moved to private S3:** 5.996 GiB of unique dataset/research assets are verified in `neosignis-datasets-324793866495-us-east-1`; 1,176 local binary copies were removed. Small metadata and demo runtime assets remain local. The user-deleted How2Sign ZIP is excluded and has no cloud copy; the external ASL Citizen drive was not connected. Restore the selected dataset before training or reviewing video. [Cloud location, verification and restore instructions](docs/data/cloud-storage-migration-2026-11-26.md).

**26 November 2026 — broader vocabulary downloaded:** a separate **15-word PopSign starter corpus** covers hello, yes, no, bye, please, thank you, water, drink, food, wait, where, who, why, finish, happy. It contains **120 training and 60 validation clips** (8/4 per word), with publisher participant IDs separated across splits. New video storage at acquisition: **784.31 MiB**; existing three-word data, model and frozen test lock are unchanged. All fitting clips passed technical checks; ASL meaning/framing review remains pending. Separate training completed on 27 November, but **the new words are not enabled in the platform**. [Dataset and access](docs/data/popsign-vocabulary-15-2026-11-25.md).

**25 November 2026 — retained three-word corpus:** [PopSign ASL v1.0](https://signdata.cc.gatech.edu/view/datasets/popsign_v1_0/), `game` category, original videos for **hello, yes and no**, published under CC BY 4.0. **372 additional training recordings are downloaded and technically checked; the running model has not been retrained.**

| Partition | Clips | Publisher participant IDs | Purpose |
|---|---:|---:|---|
| Training | 465 | 31 | 5 different recording groups per participant per sign |
| Validation | 24 | 8 | Unchanged development evaluation; excluded from fitting |
| Frozen test | 24 | 8 | Unchanged final holdout; originals remain in the parent directory |
| Total records | **513** | **47** | Original publisher partitions preserved |

Retained three-word data: `data/local/popsign-expanded-2026-11-25/`, outside Git. It contains 489 available train/validation videos plus the unchanged test reservation metadata. New download: **2,038.95 MiB**; 117 previous fitting originals are reused as hard links. All fitting clips passed source-hash, full-decode, timing and publisher-ID partition checks. New ASL meaning/framing review is pending; the earlier [user confirmation](ml/data/popsign-review-confirmation-2026-11-24.json) was not extended to the new recordings. See the [growth report](docs/data/popsign-training-growth-2026-11-25.md), [earlier 141-record version](docs/data/popsign-expanded-2026-11-23.md) and [unchanged test lock](ml/evaluation/popsign-three-sign-2026-11-23.test-lock.json).

**Retained three-word baseline:** a 38,603-parameter CNN/GRU trained from random weights on **93 training clips**, evaluated on **24 validation clips**, with **zero reserved test clips used**. It fitted 93/93 training examples but scored **6/24 (25%) on validation**, below the 8/24 majority baseline. This is overfitting: it has not been promoted as a validated recognizer. An explicit opt-in call preview can now run this failed checkpoint and returns unverified suggestions only; the approved recognition path stays disabled. See the [result and analysis](docs/data/popsign-expanded-baseline-2026-11-24.md) and [pinned summary](ml/popsign-expanded-baseline-2026-11-24.json). It uses no How2Sign, Uni-Sign, MediaPipe or RTMPose data/weights. The [earlier 36/9 model record](ml/popsign-recognition-selection.json) and its failed checkpoint remain unchanged; the new run has not replaced the service's default checkpoint.

**Current interface:** the default [Interpreter experiment](docs/interpreter-experiment.md) records video without asking users to select meanings. It connects to a separate loopback experiment service. Contributor Studio retains labelled collection, recording permissions and export. This remains buffered video processing; reliable sentence translation, signed replies and real-time conversation have not been demonstrated.

**Remote-call foundation implemented:** two-seat, expiring room invitations; live WebRTC video/audio; shared typed messages; microphone/camera controls; leave/rejoin and a responsive call screen. The [temporary HTTPS demo](docs/remote-call-demo.md) runs on this Mac with an isolated call-only server. **Experimental three-sign language integration is connected:** record one hello/yes/no sign (maximum five seconds), inspect its unverified suggestion, then explicitly share it. Typing one of those messages and choosing **Send as ASL** plays an attributed PopSign reference video at both peers. This is buffered isolated-sign recognition and reference lookup, not sentence translation or a production signing avatar. Start it with `.venv/bin/python scripts/run_call_demo.py --with-language`. No TURN relay is configured, and actual Mac/iPhone cross-network rehearsal is still required. Zoom/Meet integration and NSL remain separate future work. The complete bidirectional ASL goal remains defined in the [acceptance baseline](docs/mvp-acceptance.md).

**Retired research:** the earlier How2Sign/Uni-Sign prediction, pose-feature preparation and small adapter runs remain documented as historical experiments. Their files have not been deleted, but the current PopSign service and training path do not depend on them. Historical records: [baseline results](docs/data/local-baseline-results-2026-11-18.md), [adapter experiment](docs/data/first-local-training.md), [source/pose review](docs/data/source-video-review.md).

This repository contains an executable engineering foundation and bounded recognition experiments. **It does not contain a validated ASL interpreter or a signing avatar.** The original authenticated API/worker and the separate video experiment retain explicit unavailable states until their providers and quality gates are satisfied.

## Start here

The [reviewed System Architecture and Delivery Plan v2.0](docs/neosignis-system-architecture-and-delivery-plan.md) distinguishes verified implementation from proposals and gives the current engine/data milestones. The [comparison report](docs/reviews/2026-11-16-architecture-plan-review.md) records concerns and corrections.

0. [Run the local camera demo](docs/local-demo.md): setup, recording, export and acceptance checks.
1. [Architecture](docs/architecture.md): boundaries, diagrams, stack, AWS design, scaling and tradeoffs.
2. [First engine and model strategy](docs/engine.md): recognition, sign generation, realistic avatars, and evidence gates.
3. [Delivery plan](docs/delivery-plan.md): work packages, ownership and acceptance criteria.
4. [Infrastructure runbook](docs/infrastructure.md): Terraform, Docker, GitHub and AWS setup.
5. [Current implementation status](docs/status.md): tested work, planned work and unresolved decisions.
6. [Requirements and source review](docs/requirements.md): supplied references versus the current request.

## Repository

```text
apps/workbench/             Interpreter experiment and Contributor Studio
src/neosignis/              API gateway, worker, typed contracts and provider interfaces
contracts/                 generated OpenAPI and streaming design
db/migrations/             PostgreSQL foundation schema
infra/bootstrap/           state storage bootstrap
infra/environments/dev/    independently managed development environment
infra/modules/             network, storage, registry, identity, API, database and GPU
ml/                        language packs, artifact and evaluation specifications
tests/                     API, authentication, provider and contract tests
scripts/                   reproducible checks and OpenAPI export
.github/workflows/         CI and manual image publication
docs/                      architecture, security, operations and team delivery
```

## Run the camera workbench (no AWS or Docker)

Use Python 3.12, Node.js 24 and a recent Chrome/Edge browser. From the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
npm --prefix apps/workbench ci
.venv/bin/python scripts/run_local_demo.py
```

Open `http://127.0.0.1:5173`. The launcher starts the web app, API and worker on loopback and stops them on Ctrl+C. It does not use AWS credentials. Interpreter is the default screen; Contributor Studio records evaluation clips. To include the local experimental recognition service, use `.venv/bin/python scripts/run_local_demo.py --with-interpreter` after installing its ML dependencies. The existing PopSign checkpoint's failed validation gate still blocks recognition. Setup, limits and a short review checklist are in the [interpreter guide](docs/interpreter-experiment.md). Signed replies and real-time interpretation remain pending.

## Run a two-person HTTPS call demo

```sh
.venv/bin/python scripts/run_call_demo.py
```

The launcher builds the call-only frontend and starts the verified workspace-local Cloudflare tunnel client. It prints an HTTPS address; choose **Create a call**, then share the generated **invite link** with the other person. Camera and microphone permissions belong to each browser. The default session shuts down after 60 minutes or Ctrl+C; keep the Mac awake. No model/data or development API routes are forwarded. Setup, network limitations and test instructions are in the [call demo guide](docs/remote-call-demo.md).

For a local-only check, the regular workbench includes **Video call** at `http://127.0.0.1:5173/#call`.

## Run the API foundation separately

Use Python 3.12. Docker is optional for the Python-only path.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
# Set DEV_API_TOKEN to a random value of at least 32 characters.
# For example generate it with: python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
docker compose up --build
```

The API is bound to `127.0.0.1:8000`; the worker is not published to the host. Docker Compose reads `.env`. Without Docker, export the values from `.env` in your terminal, set `INFERENCE_URL=http://127.0.0.1:8001`, and run these in separate terminals:

```sh
.venv/bin/python -m uvicorn neosignis.worker:app --app-dir src --host 127.0.0.1 --port 8001
.venv/bin/python -m uvicorn neosignis.api:app --app-dir src --host 127.0.0.1 --port 8000
```

`GET /healthz` checks process health. `GET /readyz` checks whether approved engine providers are available and returns **503** in the default configuration. `GET /v1/capabilities` requires authentication and explains capability availability. OpenAPI is checked in at [contracts/openapi.json](contracts/openapi.json); interactive docs are available locally at `/docs`.

```sh
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
PYTHONPATH=src .venv/bin/python scripts/export_openapi.py --check
```

The local token is for the development workbench only. Cloud configuration requires Cognito access tokens; development token authentication cannot start with `APP_ENV=cloud`.

## Cloud and publication

Dataset collection has a separate storage-only Terraform root. Follow the [AWS collection setup](docs/data/aws-collection-setup.md) for local browser login, account checks and the storage plan. These resources are prepared locally, not deployed; upload/training pipelines remain pending.

Read the runbook before applying Terraform. The default development environment creates foundation resources only; API, database, GPU capacity and NAT are opt-in. This is cost containment, not a cost guarantee. No cloud deployment or GitHub repository creation occurs as part of a local test.

The source repository is [Neosignis/Infra-Setup](https://github.com/Neosignis/Infra-Setup). Keep raw recordings, confidential source documents, credentials and contributor identity records out of Git history. Local capture exports are private working files; they do not establish training, distribution or likeness rights.

All rights reserved pending the team's software license decision. Dataset, model, likeness and motion licenses are independent of the source-code license.

The [ASL model options](docs/model-options.md) identify concrete research, owned-data and licensed-provider paths and the evidence required before selection.
