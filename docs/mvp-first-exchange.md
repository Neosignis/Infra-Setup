# First ASL exchange review and call rehearsal

This packet prepares a first Neosignis exchange between a person signing into a browser call and a partner typing replies. The team can rehearse the video call now. A fluent Deaf ASL reviewer should approve the proposed meanings and assess the signing before the language trial. [MVP acceptance criteria](mvp-acceptance.md)

## Draft conversation about arranging a meeting

The two people already know where they will meet. Use the times and day below for the first rehearsal. The English examples describe intended meanings. The reviewer chooses natural ASL phrasing and can simplify or replace any turn. Once both participants finish the exchange, swap roles and repeat it in the same room.

| Turn | Input | English example | Meaning the recipient needs |
|---|---|---|---|
| 1 | Camera signing | Can we meet tomorrow? | A question proposing a meeting tomorrow |
| 2 | Typed English | Yes. Can we meet at 2 p.m.? | Agreement to meet and a proposed time of 2 p.m. |
| 3 | Camera signing | I can’t meet at two. | The signer is unavailable at 2 p.m. |
| 4 | Typed English | How about 3 p.m.? | A proposed alternative of 3 p.m. |
| 5 | Camera signing | Three works for me. | The signer accepts 3 p.m. |
| 6 | Typed English | See you tomorrow at 3 p.m. | Confirmation of tomorrow at 3 p.m. |

Ask the reviewer which turns can rely on the previous message and which need explicit context in the recording. A changed day, time, or negation changes the meaning. Preserve both the question and the proposed time when scoring a question.

## Deaf ASL reviewer worksheet

Review the six proposed meanings for scope. Present clips in mixed order. Have the reviewer watch each clip on a phone and write what they understood before seeing the turn and reference. Review both camera inputs and playback replies. Add one row per clip when multiple people record the same turn. Record consent status and permitted use in the private recording register, referenced by clip ID.

Reviewer code and date ____________________

| Turn | Clip ID | Meaning understood before seeing reference | Context or suggested wording | Complete and readable on a phone | Decision and notes |
|---|---|---|---|---|---|
| 1 | | | | | |
| 2 | | | | | |
| 3 | | | | | |
| 4 | | | | | |
| 5 | | | | | |
| 6 | | | | | |

Use **Approve**, **Revise meaning**, or **Record again**. Check that the visible hands, face, and relevant body movement convey the full utterance at natural speed. Record acceptable variations and any meaning that relies on the previous turn. Keep recordings and personal details in consented private storage. Use signer codes in evaluation results.

## Mac and iPhone call rehearsal

Use Chrome on the Mac and Chrome on the iPhone from different locations and internet connections. Schedule a short session before starting the temporary call-only launcher so its address stays live for both testers. The host creates the room and shares only the guest invitation privately. Record connection outcomes using the table below. [Call launcher and access instructions](remote-call-demo.md)

| Check | Procedure and expected result | Outcome and evidence |
|---|---|---|
| Reachability and join | Host opens the HTTPS page and creates a room. Guest opens the invite on the iPhone. Both see **Connected** and the other person’s live video. | |
| Camera and microphone | Check each camera in turn. Check mute and unmute if audio is used. Confirm hands and face stay visible in both orientations you intend to support. | |
| Repeated turns | Type the draft exchange in both directions. Check that both peers see the expected sender and order. Swap roles in the same room and repeat. | |
| Interrupted connection | Briefly disconnect the iPhone network and restore it. Record whether reconnect or rejoin recovers media and messaging, and how long it takes. | |
| Seat and room isolation | With the guest already connected, try a third seat from another browser session. Confirm rejection. Open a separate test room and confirm the first conversation remains private to its room. | |
| Leave and rejoin | Leave on each device in turn. Confirm capture stops and the partner sees the leave state. Rejoin and confirm a fresh exchange. | |
| TURN relay | Once TURN is configured, use a test harness or diagnostic build that forces relay-only ICE. Confirm the selected candidate pair uses a relay, then repeat the media, messaging and recovery checks. Mark this **Blocked** while the relay setup is pending. | |
| End call | Both participants leave. Confirm camera and microphone are released. The host stops the temporary launcher. | |

Record date and time, build revision, device and OS versions, browser versions, network types, direct or relayed path, role assignment and any exact error. Use **Pass**, **Fail**, **Blocked**, or **Not run** for each row. Record the failing step and observable behavior when a check fails. Keep invites, tokens and private participant details out of logs.

## Evidence for the language trial

Run the reviewed six-turn exchange over the same call in both role assignments when camera recognition and reviewed playback are available. Freeze the scope, accepted meaning variants, thresholds and held-out signer split before final testing. Include separately reviewed unsupported ASL and idle or ordinary motion. Check that unclear inputs elicit clarification and that unsupported typed requests receive clear feedback. [Existing camera and negative-input protocol](../ml/evaluation/popsign-camera-negative-protocol-2026-11-27.json)

For each turn, record direction, sender and recipient devices, expected meaning, delivered output, result and timing uncertainty. For signing, measure from utterance completion to correct text appearing for the other caller. For typing, measure from submit to the first meaningful signing frame at the recipient and verify the complete reply. Use synchronized endpoint timing and report P50 and P95 alongside counts for correct, incorrect, abstained and timed-out turns. The two-second P95 is the current engineering proposal. [Latency definitions](mvp-acceptance.md#what-real-time-means)
