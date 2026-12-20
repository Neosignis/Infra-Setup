# Two-person call demo

Video Call is the workbench’s main screen. It supports shared video, audio and typed messages. During a call, participants can record a single ASL letter and review the model’s suggestion before sharing it.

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

The launcher builds the call-only frontend, starts an isolated server on loopback port 8004 and opens a temporary HTTPS tunnel. The hosted page serves calls and their authenticated language routes. The development workbench, dataset folders and model weights stay local. Use `--with-language` to load the proprietary checkpoint and any approved playback catalog. The ML environment and API dependencies must be installed.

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

## Sign and reply during a call

1. Once both participants are connected, enable the sign-check checkbox in **Sign → text**.
2. Choose **Record a letter**, sign one letter with your hand in view and finish recording.
3. Check the suggested letter before sharing it. The proprietary checkpoint got 8 of 25 held-out recordings right. Those recordings do not establish accuracy for a new signer.
4. Type a reply in the same conversation. **Send as ASL** becomes available when the operator installs an approved matching-phrase catalog. Ordinary text can always be shared during a connected call.

The playback directory configured by `NEOSIGNIS_ASL_PLAYBACK_ROOT` must contain `catalog.json` with `schema_version` set to `neosignis.approved-asl-playback.v1`. Each entry under `assets` supplies an alphanumeric `id`, the English `text`, a local MP4 filename in `path`, its `sha256` and `approved_for_call_playback: true`. Include only reviewed videos with permission for participant-facing playback. A phrase match plays the approved recording. Full signed-utterance recognition and free-form English-to-ASL translation are pending.

Run the connected letter test with `NEOSIGNIS_CALL_TEST_LANGUAGE=1 npm --prefix apps/workbench run test:calls` after building the call-only frontend and installing the ML dependencies. The browser test uses a deterministic letter fixture to verify that guesses stay private until shared.
