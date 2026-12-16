# MVP acceptance baseline

Corrected by the founder on **23 November 2026**: **phone and web, ASL, a live call between people in different locations, real-time text-to-sign and sign-to-text**. The earlier shared-device/in-person interpretation was incorrect and is superseded. Phone delivery is through **mobile browsers**, alongside desktop browsers. Both directions are required in one release. This is the acceptance baseline, not a claim of implemented functionality.

## The successful conversation

Two people in different locations open separate browser sessions and join the same Neosignis call room through a protected invite. Each can see the other participant live. One participant signs into their camera; the application interprets the supported utterance and delivers attributed English text to the other participant. The partner types a reply; the signer receives the text and understandable ASL signing on their own device. They can repeat the exchange and swap roles in the same call. Microphone use is optional.

Google Meet and Zoom describe the expected call experience; a plugin for either service is not required for this first-party Neosignis call. Hearing status does not dictate input mode: either participant can sign or type. Typed text and visual call/connection indicators remain available.

Publish the supported everyday-conversation scope and have fluent Deaf ASL reviewers approve it before evaluation. Include complete utterances, not only letters or isolated signs. The hearing participant supplies the response; generating chatbot replies is a separate feature.

## Required review checklist

| Check | Pass evidence |
|---|---|
| Mobile and desktop browsers | Complete conversation passes on actual supported phones and desktop browsers |
| Live sign-to-text | New camera signing produces meaning-preserving English text from actual inference |
| Text-to-sign | Submitted text produces complete, reviewed ASL output for supported meanings |
| Remote call session | Two separately authorized participants join the same room from different locations/networks, see remote video, and exchange repeated turns without manual clip export |
| Remote recipient delivery | Recognized text and signing output reach the other participant with correct attribution, order and room/turn identity |
| Call access and network recovery | Unauthorized/expired joins and a third participant are rejected; room isolation, tested relay connectivity, reconnect and clean end-call behaviour pass |
| Interactive response | Both directions pass agreed latency thresholds on declared devices and networks |
| Language quality | Independent ASL review and signer-disjoint evaluation pass thresholds frozen before final testing |
| Unsupported input | Unclear signing or unsupported text prompts clarification rather than invented text or unrelated signing |
| Phone-readable signing | Hands, face and relevant body motion remain visible; output can be replayed, paused and stopped |
| Session reliability | Permission denial, interruption, connection loss, cancellation and stale results recover predictably |
| Rights and privacy | Explicit camera permission, no default retention for training, and approved model/output assets |

## What real-time means

The camera path processes signing during the remote live call and handles utterance completion. Remote delivery and live media are core acceptance requirements. Some temporal buffering is necessary. An active preview or manual clip-export workflow alone does not satisfy the interaction.

Record P50 and P95 for both directions on each supported device/network:

- **Sign-to-text:** end of signing at the sender to correct final English text visible at the remote participant, including capture, transport, inference, event delivery and display.
- **Text-to-sign:** typed submit action at the sender to meaningful signing visible at the remote recipient, including planning, rendering/retrieval, transport and playback startup. Check that the entire output completes correctly too.

Use documented cross-endpoint timing with clock-offset/uncertainty bounds or a synchronized test harness; do not subtract unrelated device-monotonic clocks. Report sender/receiver devices, networks, direct/relayed media paths, connection events, failures and coverage.

Initial engineering proposal: **P95 within two seconds in each direction for the declared short-utterance scope and tested conditions**. This is a proposed target, not a founder-approved threshold or measured result. Do not accelerate signing to meet it. Quality, sample counts, coverage and false-acceptance thresholds still need agreement before final evaluation; values remain null in the [acceptance template](../ml/evaluation/acceptance.example.json).

## Signing output and scope

The existing decision remains: consented, reviewed recordings of complete ASL utterances can establish the first response milestone, followed by a validated realistic-avatar backend. Submitted text must drive the appropriate output within the declared scope. A limited clip library must not be described as unrestricted translation; stitching isolated word clips does not establish grammatical ASL.

Realistic-avatar claims require separate likeness/motion rights and comprehension evidence. Speech recognition, NSL, external Zoom/Meet/Teams adapters and native installed phone applications remain later scope. The first-party browser call is part of the initial MVP.

## Build and data implications

1. Establish the ASL model/data/rights path and reviewed full utterances, including confusing and unsupported examples. Preserve independent held-out signers.
2. Build the live camera/extractor/temporal inference/text path. Public isolated-sign datasets support diagnostics; they cannot alone establish conversational interpretation.
3. Build text handling, reviewed response assets/planning, authorized media delivery and phone-readable playback.
4. Implement first-party two-participant call rooms, protected joining/signaling, live remote video with optional audio, typed text, tested STUN/TURN connectivity, room isolation and reconnect/leave handling. Call transport can progress in parallel with model/data work.
5. Join both ASL directions inside the call with remote-recipient delivery, participant/turn attribution, cancellation, uncertainty and bounded processing.
6. Provide a reachable HTTPS test deployment and verify the full exchange between actual phone/desktop participants in different locations on separate internet connections, including a forced relay path. Desktop localhost or two local tabs alone do not pass.
7. Run unit, integration, call-isolation/network and browser tests alongside separate linguistic evaluation. Software tests check mechanics; real-signing holdouts and Deaf comprehension review check language quality.

Current implementation includes a local capture/review/export workbench, API/provider foundations and a small PopSign scratch model that failed validation and remains disabled. First-party call rooms, remote media, remote ASL event delivery and approved signing playback are not implemented. The three-sign pilot does not establish conversational translation. The MVP is not complete. See [implementation status](status.md) and [dataset access](data/dataset-access-and-mvp-guide.md).
