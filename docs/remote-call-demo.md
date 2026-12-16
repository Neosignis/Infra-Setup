# Two-person call demo

24 November 2026. The call foundation supports two browser sessions with live video/audio and bidirectional typed messages. An optional language-enabled mode connects buffered, unverified hello/yes/no recognition and attributed reference-video playback at both peers. It does not provide continuous signing or sentence translation.

## Use the temporary HTTPS demo

The current demo address is written to `data/local/calls/active-demo.json`. It is temporary, not a permanent hosted deployment. Keep this Mac awake and the launcher running. The default launcher shuts down both its server and tunnel after 60 minutes; Ctrl+C stops them sooner. An expired/revoked Quick Tunnel also stops the demo and requires a fresh launch; the address is not guaranteed to remain available.

1. Open the HTTPS address in Chrome on the Mac and choose **Create a call**. Allow camera/microphone access; microphone use is optional.
2. Choose **Copy invite link** and send that invitation to the second participant. The address in the creator's address bar is their host capability; share the generated guest invitation instead.
3. Open the invitation in Chrome on the iPhone or another browser and choose **Join call**.
4. Wait for **Connected**. Both video and the shared text composer are then available. If autoplay is blocked, choose **Play partner audio/video**.
5. Test typed messages in both directions, microphone mute, camera off/on, leaving and joining again. Leaving stops local camera/audio tracks and notifies the partner.

The call link has two seats, a one-hour expiry and no account signup. Someone holding the guest invitation can occupy its guest seat, so share it privately. A third guest is rejected while that seat is occupied. Reloads/disconnects can leave a seat leased briefly; use Leave before opening the same invitation in another tab, or allow up to 60 seconds for an interrupted session to expire.

## Start it again on this Mac

```sh
.venv/bin/python scripts/run_call_demo.py --with-language
```

This builds a call-only frontend in `apps/workbench/dist-call/`, starts a separate loopback server on port 8004 and opens a temporary Cloudflare HTTPS tunnel. It does not expose Vite's development proxy, `/engine`, `/research`, dataset directories, model weights or API docs. With `--with-language`, authenticated room members can fetch exactly three whitelisted, hash-checked reference videos and submit bounded opt-in sign previews. Without the flag the server exposes call transport only. Creating a room does not grant access to any of those services. Use `--skip-build` only when the call-only build already matches source, and `--lifetime-minutes N` for a different duration from 1 to 180 minutes.

The workspace-local `cloudflared` client is under `data/local/tools/cloudflared/`, version 2026.11.2. Its archive SHA256 was checked against the [official release](https://github.com/cloudflare/cloudflared/releases/tag/2026.11.2) before execution. Installation receipt: `data/local/tools/cloudflared/verified.json`. The launcher also accepts an already installed official `cloudflared` executable on PATH. It disables automatic updates for this temporary run and uses no account credentials. See [Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) for the development-tunnel service.

The regular workbench launcher also starts call signaling on API-port + 3:

```sh
.venv/bin/python scripts/run_local_demo.py
# Open http://127.0.0.1:5173/#call
```

That loopback address is for this Mac. Use the separate HTTPS launcher for another device; forwarding the entire development workbench is not the selected public path.

## Media, text and network boundaries

The backend in `src/neosignis/calls.py` exchanges WebRTC offers, answers and ICE candidates through authenticated HTTP polling. Browser media and ordered text messages use the peer connection/data channel. The call server persists no captured clips or chat transcript. The explicit sign-check action uploads a video-only clip (at most five seconds and 8 MiB) to the host Mac, processes it in memory, then releases the clip. Microphone audio is excluded from this upload and audio-bearing files are rejected. Reference videos come from the host through room-authorized requests; they are fetched in bounded authenticated byte ranges and played as browser blob URLs, so a large single transfer is not required. Call media and shared transcript events continue over WebRTC. Transcript entries live only in the two tabs. Capability tokens are in URL fragments, then Authorization headers; they are not put into query strings or access logs.

Rooms are in memory in one server process, with two capability roles, unique connection leases, expiry, bounded queues/messages and creation limits. Restarting the process discards them. This is a bounded demo foundation, not durable meeting infrastructure, an identity-verified service or multi-worker room storage.

Default ICE configuration uses the STUN endpoint shown in the [WebRTC getting-started guide](https://webrtc.org/getting-started/peer-connections). **No TURN relay is currently configured.** The HTTPS tunnel carries signaling, not a WebRTC media relay. Some Wi-Fi/cellular or restrictive networks need TURN before a media connection can form. Configure `NEOSIGNIS_CALL_ICE_SERVERS` with an operator-managed ICE-server JSON array, using short-lived TURN credentials, when that becomes available. These settings are delivered only to an authenticated room participant and do not belong in the static bundle.

The UI reports a connection failure rather than claiming a successful call when ICE cannot connect. Cross-location Mac/iPhone testing and TURN coverage remain unverified by the same-Mac browser test. iPhone behavior, actual audio quality, lighting, signing visibility and differing NAT/firewall conditions still need device rehearsal.

## Verification

- Eight backend tests cover role separation, room isolation, rejected third seats, token/origin checks, bounded signaling, expired/stale leases and excluded private routes.
- The two-context Chrome test exercises actual WebRTC video, messages in both directions, microphone/camera controls, a third-seat rejection, leave/rejoin and a 390-pixel guest layout. It uses synthetic camera/microphone inputs on this Mac, not physical iPhone hardware.
- Public HTTPS checks exercise room creation, both authenticated seats, signaling and leaving, and assert 404 responses for private API/data routes.

Run the browser call test after building the call-only frontend:

```sh
VITE_CALL_ONLY=1 npm --prefix apps/workbench run build -- --outDir dist-call
npm --prefix apps/workbench run test:calls
```

`PLAYWRIGHT_CHROMIUM_EXECUTABLE` may point to an installed Chrome executable. The isolated call suite uses its own static server; the original workbench suite remains `npm --prefix apps/workbench run test:e2e`. In a restricted runner, local sockets and browser startup need the runner's normal permission mechanism. Permission denial is reported separately from an occupied port.

## Try the connected language preview

1. Connect both participants as above. Type **hello**, **yes** or **no**, then select **Send as ASL**. Both participants receive the canonical text and matching controllable reference video. Other messages remain available as ordinary typed text; unsupported ASL messages are rejected without substituting synonyms or assembling sentences.
2. Under **Sign → text**, acknowledge the experimental result and video-only upload. Choose **Record one sign**, sign with both hands/face visible, then **Finish sign**. A recording stops automatically at approximately five seconds. The decoder separately rejects clips over six seconds, allowing a small browser timing margin.
3. Review the private suggestion. Choose **Share unverified suggestion** to deliver it to the partner, or discard it. Abstentions expose no guessed text. Leaving stops capture, cancels pending client requests and clears local call history.

The model is the pinned 24 November expanded PopSign checkpoint, **6/24 validation correct (25%)**, below the 8/24 majority baseline. Its approved-provider gate stays false. This opt-in adapter is deliberately separate: no calibrated confidence or verified translation is exposed. It allows one inference at a time across rooms and at most 30 checks per connection. This is not continuous streaming recognition; first-load processing can take several seconds.

The text-to-sign side is exact reference lookup from three **training** clips, all from one publisher participant ID. It uses the [PopSign CC BY 4.0 release](https://signdata.cc.gatech.edu/view/datasets/popsign_v1_0/) with attribution, source links and modification notes displayed beneath every video. Audio was removed; original video packets were remuxed and all decoded RGB frames/timestamps compared to the source. No test clip was used. These are attributed dataset examples, not an endorsed signing actor or production avatar; production renderer/likeness clearance remains unclaimed.

Pinned metadata: `ml/data/popsign-call-reference-catalog-2026-11-24.json`. Local assets: `data/local/call-language/`. Reproduce/verify from the existing expanded training data with `.venv-ml/bin/python scripts/data/prepare_call_references.py`. If Quick Tunnels expire/revoke the address or fail DNS, use `.venv/bin/python scripts/run_call_demo.py --local-only --with-language --port 8017` for this Mac. This does not provide iPhone/cross-location access. The language launcher uses `.venv-ml` plus the installed `.venv` API packages; run the existing ML setup if that environment is missing.

Run the local language browser test with `NEOSIGNIS_CALL_TEST_LANGUAGE=1 npm --prefix apps/workbench run test:calls`. It tests real reference playback; its deterministic recognition UI fixture is separate from the real-model HTTP wiring check (`data/local/calls/language-wiring-check.json`). That wiring check uses training examples and is not an independent evaluation. Ordinary typed messages, unverified sign suggestions and ASL references remain visibly distinct.

Next work is recognition generalization, a reviewed everyday-message set and physical Mac/iPhone cross-network rehearsal. This preview does not meet the complete conversational ASL acceptance criteria.

The 24–25 November public tunnel attempts were not accepted as a working remote deployment: addresses were revoked/failed DNS and one large transfer was interrupted. The local language integration is independently verified. Recheck any fresh public address with `.venv/bin/python scripts/check_call_demo.py` before sharing it.
