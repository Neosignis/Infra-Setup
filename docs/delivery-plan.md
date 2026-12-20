# Delivery plan and team handoff

**24 November implementation update:** [call rooms, media and typed messages](remote-call-demo.md)
are implemented as a bounded prototype with a temporary HTTPS path. Synthetic
two-browser checks passed; actual Mac/iPhone cross-network acceptance remains
pending. The [expanded recognition baseline](data/popsign-expanded-baseline-2026-11-24.md)
scored 6/24 validation and was not promoted. A later opt-in three-sign adapter
now delivers explicit unverified suggestions and attributed reference playback
to both call participants. Reliable recognition, sentence translation and
production signing output remain unfinished gates.

The founder-confirmed [MVP acceptance baseline](mvp-acceptance.md), corrected 23 November 2026, takes precedence for release acceptance: two participants in different locations join a native Neosignis browser call, with live media and both ASL directions delivered to the remote participant. Native call transport and language-engine work can progress in parallel; actual Mac/iPhone cross-network evaluation is required.

Current sequencing, milestones and dependencies are in the [reviewed System Architecture and Delivery Plan v2.0](neosignis-system-architecture-and-delivery-plan.md), dated 16 November 2026. The original November 13–15 three-session target has elapsed without model/data/reviewer access and is not an active commitment. The outline below remains a work-package reference; the reviewed gates take precedence over its original schedule.

The architecture and foundation can be completed independently of a trained model. An actual sign-language engine and realistic avatar cannot be honestly promised for a fixed date without data, rights, suitable models and reviewer capacity.

## Corrected remote-call demo scope — 23–29 November 2026

The founder clarified on **23 November** that participants are in **different
locations**, joining a call through Neosignis. The previous shared-device/in-person
assumption was incorrect. The first product is a native Neosignis call with an
experience comparable to Meet/Zoom; integrating their external plugins is later
work.

The [remote scope v2](../ml/evaluation/weekly-demo-2026-11-23.remote-v2.scope.json)
and [paired-endpoint results template](../ml/evaluation/weekly-demo-2026-11-23.remote-v2.results.example.json)
are now current. The [v1 scope](../ml/evaluation/weekly-demo-2026-11-23.scope.json)
and its [v1 template](../ml/evaluation/weekly-demo-2026-11-23.results.example.json)
are retained unchanged as superseded records; v2 pins the original scope hash.
At the 23 November scope freeze, every revised test was **not run**. The prototype
checks documented above do not fill the paired physical-device acceptance template.

| Scope item | Current requirement |
|---|---|
| Participants | Two people in separate browser sessions, in different locations, joining one protected call room. |
| Browsers | Chrome on Mac and Chrome on iPhone; record exact hardware/OS/browser versions. Either endpoint can sign or type. |
| Call flow | Create room → share protected invite → remote participant joins → live video and conversation → leave/end cleanly. Microphone is optional. |
| Sign-to-text | Capture the signer's live camera, interpret supported signing, deliver attributed English text to the other participant without selecting the meaning. |
| Text-to-sign | The partner types English; text and approved ASL output reach the remote signer. A sender-only playback preview does not pass. |
| Accessible call | Visible join/leave/reconnecting/error states, readable remote hands/face, readable transcript, and controllable signing playback. |
| Language milestone | Hello/yes/no remains an initial engine smoke test. The full reviewed short-conversation phrase set is pending; three isolated signs do not complete the requested conversation demo. |
| Unsupported input | Withhold guessed labels; show clarification/scope state to the appropriate peer. Unsupported text does not trigger invented or stitched signing. |
| Hosting and networks | Reachable HTTPS, room signaling, live media transport and a tested authenticated relay path. Different locations/internet connections are required for the remote trial. |
| Schedule | Date, time and audience remain unconfirmed. No meeting, paid hosting or outreach was started. |

### Revised rehearsal script

Run the paired call on actual Mac/iPhone endpoints over separate networks. Swap
signer/typer roles so each recognition/playback direction reaches the other device.
A learner-only call can check connectivity and UI; fluent reviewed signing is
required for scored language trials.

| Case | Action | Required result |
|---|---|---|
| R01 | A creates a room; B follows the protected invitation from another location/network. | Two separate authorized participant sessions join one room. |
| R02 | Enable both cameras; test denial/retry and optional microphone mute. | Each sees the other live; permission and controls work independently. |
| R03 | A signs hello, yes and no in separate turns without choosing an answer. | B receives actual attributed English outputs, without duplicates or hidden expected labels. |
| R04 | B types hello, yes and no in separate replies. | A receives the text and matching approved ASL clips on A's device. |
| R05 | Swap roles and repeat R03–R04. | The reverse sender/recipient direction works too. |
| R06 | Try reviewed unsupported signing, empty camera and idle movement. | B gets the appropriate clarification/scope state; no fabricated supported labels. |
| R07 | Type a phrase without approved output, such as “Please repeat that” in the initial smoke vocabulary. | Unsupported state, without guessed or stitched signing; later reviewed conversation vocabulary is evaluated separately. |
| R08 | Remote recipient replays/pauses/stops output and rotates the iPhone. | Readable remote signing space and usable controls. |
| R09 | Disconnect one endpoint, reconnect, then repeat a turn. | Both see connection state; stale text/signing from an earlier stream epoch is rejected. |
| R10 | End the call during processing or playback. | Release media and discard later results for the ended session. |
| R11 | Try an expired/unauthorized invite and a third participant. | Reject access without leaking media, transcript or ASL events. |
| R12 | Run a separate room concurrently. | No cross-room media, text or signing delivery. |
| R13 | Test direct and forced relay paths over separate internet connections. | Connection works through the tested relay path; path and quality/latency are recorded. |
| R14 | Run frozen supported/unsupported trials, then approved complete exchanges when available. | Record actual accuracy and remote-recipient latency; do not equate three-word smoke success with conversation acceptance. |

### End-to-end targets and evidence

Retain the small three-sign smoke targets: per recipient/device, at least 30
supported trials (10 per meaning), two verified unseen signers, 90% overall and
80% per-meaning correctness; at least 60 unsupported trials with false acceptance
no greater than 5%. These are small-sample engineering targets, not broad language
or production evidence. The nine already-used PopSign validation clips remain
**development** data. The final unseen-signer corpus is not yet acquired/frozen.
A reviewed conversation scope and its evaluation remain a separate required gate.

Latency now includes **remote delivery**. Target P95 at most 2,000 ms from signing
completion at the sender to correct final English visible at the other endpoint,
and from typed submit at the sender to the first meaningful ASL frame visible at
the recipient. For playback, also verify complete natural-speed signing. Report
correct-output P50/P95 alongside every error, abstention, timeout and coverage
count. Wrong text is never a fast success.

Use a documented cross-endpoint clock-offset/uncertainty method or a synchronized
test harness. Do not subtract unrelated device `performance.now()` clocks. Record
sender/recipient roles, versions, networks, direct/relay path, cold/warm conditions
and reconnects. Neither desktop emulation, two local tabs nor local-only output
establishes remote call performance.

### Current readiness and next engineering work

Native call rooms, signaling, remote media, tested relay connectivity and
room-scoped ASL event delivery are **not implemented**. Current recognition remains
blocked at 2/9 validation, approved signing playback assets are absent, and fluent
ASL review is pending. Historical How2Sign/UniSign files remain retired from the
active model path. No remote call or language-quality pass is claimed.

The corrected sequence is:

1. Implement two-participant rooms, protected joining and reachable HTTPS; test
   remote media between Chrome/Mac and Chrome/iPhone, including relay fallback.
2. Add room-scoped typed text, attribution, visible call state, reconnect epochs,
   cancellation and end-call behaviour.
3. In parallel, expand permitted recognition data/features and source reviewed
   conversation references and playback assets with the needed permissions.
4. Connect actual sign recognition and approved ASL output to the remote call;
   verify both role assignments and separate rooms.
5. Rehearse and measure cross-location quality, recovery and end-to-end latency.

Owner inputs still needed: demo date/time and audience, a second remote tester,
reviewer/output-asset access, and a spending ceiling before choosing paid hosting
or relay resources. Connection tests can proceed without presenting learner
recordings as language ground truth. Scope changes remain versioned before a new
final evaluation; failed gates stay visible.

## Original three-session outline (historical planning example)

| Session | Owner role | Work and dependencies | Acceptance |
|---|---|---|---|
| 1 — foundation and scope | Technical lead + platform + Deaf ASL lead | agree domain/phrase set, rights, test split and targets; validate repository; select region/budget; set GitHub ownership | reproducible local boot, CI passing, frozen demo/evaluation plan, named model/data path |
| 2 — inbound engine | ML lead + web engineer | integrate approved ASL model; implement versioned capture and preprocessing; held-out signer collection | camera signing produces measured text; negatives abstain; no scripted labels; report errors/latency |
| 3 — response and demonstration | avatar/motion engineer + Deaf reviewers + ML/web | exact reviewed response set; consented clips first or validated rig if already available; run independent review | signer → text → typed response → comprehensible signed output; renderer honestly labelled; evidence and limitations recorded |

Do not let AWS setup block local inference. Provision cloud only when a measured local model needs shared or GPU execution. Do not let avatar asset production block inbound recognition.

## Work packages

| ID | Accountable role | Components / tasks | Dependencies | Done when |
|---|---|---|---|---|
| WP01 | Technical lead | architecture, ADRs, requirements, boundaries, review decisions | current materials | team review resolves key decisions and records exceptions |
| WP02 | Platform engineer | Terraform bootstrap, identity, ECR/S3, private network, cost alerts | AWS account/region/budget | fmt/validate/plan and approved apply; security checks; no unexpected running GPU |
| WP03 | Platform + backend | CI, image build, digest release, Cognito auth | GitHub auth/owner; WP02 | reviewed repository access, branch protection, build and auth smoke test |
| WP04 | Deaf ASL lead + data steward | paid reviewers, scope, data collection/consent/provenance, holdout | contributors and rights | approved scope and auditable signer-independent splits |
| WP05 | ML lead | model selection, adapter, calibration, quality/error evaluation | WP04 + checkpoint | G1 report and capability only enabled for approved scope |
| WP06 | Web engineer | local camera/feature path and remote recognition display in the call; capture quality and accessibility | input contract + WP05; call shell can proceed earlier | actual signer produces attributed text on the remote endpoint; orientation handled correctly |
| WP07 | Motion/rendering engineer | reviewed response mapping, asset retrieval, signer output | consented assets + Deaf review | G2 comprehension report; unsupported text rejected |
| WP08 | Backend engineer | durable sessions, streaming epochs, quotas, authorization, registry enforcement | WP05/WP06 + DB migrations | reconnect/order/backpressure/ownership tests pass |
| WP09 | Data steward + backend | opt-in, withdrawal, deletion jobs, lineage and royalties | rights schema + policies | withdrawal reaches artifacts, caches and dependent releases |
| WP10 | ML + Deaf NSL lead | NSL corpus and language-specific model/evaluation | independent local partnership | separate NSL gate passes; no ASL substitution |
| WP11 | Rendering engineer | realistic rig or neural human backend | G2, rights, suitable motion | G3 passes before a realism claim |
| WP12 | Platform + QA | load, recovery, observability, cost and security controls | implemented engine | bounded internal pilot passes G4 |
| WP13 | Integration engineer | external Zoom/Meet/Teams/LMS feasibility then adapter | engine gates first | current policies checked and G5 passes |
| WP14 | Web/backend + platform | first-party two-person room, protected invite/signaling, WebRTC media, TURN path, room events and reconnect | hosting/access/budget choices; develops alongside engine/data | actual Mac/iPhone peers connect across networks; isolate rooms and measure remote delivery; language gates remain separate |

Roles are assignments to fill, not claims of available staff. Initial parallel ownership can be combined in a small team; language review remains a distinct paid competency.

## GitHub work structure

Use the existing `Neosignis/Infra-Setup` repository; its access/visibility and branch protections require deliberate settings review, not a new assumed repository. Protect `main` with required CI, PR review and no force pushes. Assign CODEOWNERS only after actual GitHub handles are known. Create labels `architecture`, `platform`, `backend`, `web`, `ml`, `data-rights`, `asl`, `nsl`, `rendering`, `evaluation`, `blocked`. Convert work packages into issues with owner, dependency, acceptance and evidence links. Keep raw data, model weights, personal information and supplied confidential screenshots outside GitHub.

Use small PRs and explicit schema/API version changes. Model and language-pack promotions are independent from application releases; each pins a digest and evaluation report. Development deployments use a protected GitHub environment. Production is not enabled by a directory name or CI success alone.

## Review decisions

ASL first is confirmed. The following remain required before cloud deployment or model release: AWS account, region and budget; publication/deployment role and environment settings; selected model and all rights; bounded demo vocabulary/domain; reviewer availability and acceptance thresholds; first signer assets and renderer choice. The local engineering foundation proceeds while these are pending.

## Migration strategy

No legacy implementation is present locally. Do not perform any destructive cloud migration on that basis. If old repositories or services are supplied, inventory resources/data/credentials, take a verified backup, map the old API and schema, and run the new service alongside it. Use additive migrations and versioned adapters, compare outputs on consented test traffic, then switch a limited cohort. Retain rollback until quality, data integrity and recovery checks pass. No production data import is part of this foundation.
