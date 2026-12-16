"""Serve only the call frontend/signaling through a temporary HTTPS tunnel.

Dataset directories, /engine and /research are never proxied by this server.
The demo shuts down after 60 minutes by default, or immediately on Ctrl+C.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time

from run_local_demo import check_ports, stop_process, wait_for_http

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8004)
    parser.add_argument('--lifetime-minutes', type=int, default=60)
    parser.add_argument('--skip-build', action='store_true')
    parser.add_argument('--local-only', action='store_true', help='Run on this Mac without a public tunnel')
    parser.add_argument('--with-language', action='store_true', help='Enable the proprietary letter model and configured ASL playback')
    parser.add_argument('--static-dir', type=Path, default=ROOT / 'apps/workbench/dist-call')
    parser.add_argument('--python', type=Path, help='Python executable with the call dependencies installed')
    args = parser.parse_args()
    if not 1 <= args.lifetime_minutes <= 180:
        parser.error('Choose a temporary lifetime of 1 to 180 minutes')
    processes = []
    if os.name == 'posix':
        def terminate(*_):
            raise KeyboardInterrupt
        signal.signal(signal.SIGTERM, terminate)
    folder = ROOT / 'data/local/calls'
    folder.mkdir(parents=True, exist_ok=True)
    cloudflared = ROOT / 'data/local/tools/cloudflared/cloudflared'
    if not args.local_only and not cloudflared.is_file():
        fallback = shutil.which('cloudflared')
        if not fallback:
            parser.error('Install the official cloudflared client or restore the verified workspace-local client; see docs/remote-call-demo.md')
        cloudflared = Path(fallback)
    try:
        check_ports([args.port])
        if not args.skip_build:
            subprocess.run(['npm', '--prefix', str(ROOT / 'apps/workbench'), 'run', 'build', '--', '--outDir', str(args.static_dir.resolve())],
                           cwd=ROOT, env=os.environ | {'VITE_CALL_ONLY': '1'}, check=True)
        static = args.static_dir.resolve()
        if not (static / 'index.html').is_file():
            raise RuntimeError('The call-only frontend build is missing')
        log_path = folder / f'tunnel-{int(time.time())}.log'
        with log_path.open('w') as log:
            public = f'http://127.0.0.1:{args.port}'
            if not args.local_only:
                tunnel = subprocess.Popen([str(cloudflared), '--no-autoupdate', 'tunnel', '--config', '/dev/null',
                                           '--url', f'http://127.0.0.1:{args.port}', '--protocol', 'http2'],
                                          stdout=log, stderr=subprocess.STDOUT, cwd=ROOT, start_new_session=os.name == 'posix')
                processes.append(tunnel)
                deadline = time.monotonic() + 120
                public = None
                while time.monotonic() < deadline:
                    if tunnel.poll() is not None:
                        raise RuntimeError(f'Tunnel exited; inspect {log_path}')
                    match = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', log_path.read_text())
                    if match:
                        public = match.group(); break
                    time.sleep(.25)
                if not public:
                    raise RuntimeError(f'Tunnel URL not ready; inspect {log_path}')
            python = args.python or ROOT / ('.venv-ml/bin/python' if args.with_language else '.venv/bin/python')
            api_packages = sorted((ROOT / '.venv/lib').glob('python*/site-packages'))
            paths = [str(ROOT / 'src')] + ([str(p) for p in api_packages] if args.with_language and args.python is None else [])
            env = os.environ | {'PYTHONPATH': os.pathsep.join(paths), 'PYTHONDONTWRITEBYTECODE': '1',
                                'NEOSIGNIS_CALL_LANGUAGE_ENABLED': '1' if args.with_language else '0',
                                'NEOSIGNIS_CALL_ORIGINS': public,
                                'NEOSIGNIS_CALL_STATIC_DIR': str(static)}
            api = subprocess.Popen([str(python), '-m', 'uvicorn', 'neosignis.calls:app',
                                    '--host', '127.0.0.1', '--port', str(args.port), '--no-access-log'],
                                   cwd=ROOT, env=env, start_new_session=os.name == 'posix')
            processes.append(api)
            wait_for_http(f'http://127.0.0.1:{args.port}/healthz', processes, service='Call-only server')
            active = {'url': public + '/#call', 'started_at_unix': time.time(),
                      'lifetime_minutes': args.lifetime_minutes, 'local_port': args.port,
                      'launcher_pid': os.getpid(), 'scope': 'proprietary_language_call' if args.with_language else 'call_ui_and_signaling_only'}
            (folder / 'active-demo.json').write_text(json.dumps(active, indent=2) + '\n')
            print(f'\nNeosignis call demo: {public}/#call', flush=True)
            print(f'Create a call, then copy its invitation to your partner. Automatic shutdown in {args.lifetime_minutes} minutes. Ctrl+C stops it sooner.', flush=True)
            # Wall-clock expiry includes Mac sleep; a resumed laptop must not
            # leave a stale tunnel running beyond its promised temporary window.
            expires = active['started_at_unix'] + args.lifetime_minutes * 60
            while time.time() < expires and all(p.poll() is None for p in processes):
                if not args.local_only and 'Unauthorized: Tunnel not found' in log_path.read_text():
                    raise RuntimeError('The temporary tunnel expired; rerun this command for a fresh HTTPS address')
                time.sleep(.5)
    except KeyboardInterrupt:
        print('\nStopping the temporary call demo.', flush=True)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f'Call demo could not start: {exc}', flush=True)
        return 1
    finally:
        for process in reversed(processes):
            stop_process(process)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
