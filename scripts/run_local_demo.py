"""Run the loopback-only camera workbench, API and worker without Docker/AWS."""
import argparse
import errno
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
WORKBENCH = ROOT / 'apps' / 'workbench'


def validate_ports(ports):
    if len(set(ports)) != len(ports):
        raise ValueError('Web, API and worker ports must be different')
    if any(type(port) is not int or not 1024 <= port <= 65535 for port in ports):
        raise ValueError('Use local ports between 1024 and 65535')


def check_ports(ports):
    validate_ports(ports)
    # Match the servers' restart behaviour: recently closed TCP connections must
    # not look like a running listener. Listen as well, to detect actual owners.
    with ExitStack() as stack:
        for port in ports:
            connection = stack.enter_context(socket.socket())
            try:
                if os.name == 'posix':
                    connection.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                connection.bind(('127.0.0.1', port))
                connection.listen(1)
            except OSError as exc:
                if exc.errno in (errno.EPERM, errno.EACCES):
                    raise RuntimeError(f'Permission to open local port {port} was denied; allow local network access for the runner.') from None
                raise RuntimeError(
                    f'Local port {port} is already in use. If your workbench is already open, use that session. '
                    'Otherwise press Ctrl+C in its original terminal before restarting, or select different ports.'
                ) from None


def interpreter_is_reusable(port, web_port):
    """Reuse only the experiment contract accessible from this web origin."""
    opener = build_opener(ProxyHandler({}))
    request = Request(f'http://127.0.0.1:{port}/status', headers={
        'X-Neosignis-Request': '1', 'Origin': f'http://127.0.0.1:{web_port}',
    })
    try:
        with opener.open(request, timeout=2) as response:
            status = json.loads(response.read(4096))
            return (response.status == 200 and isinstance(status, dict)
                    and status.get('mode') == 'experimental_buffered_video'
                    and status.get('model_family') == 'popsign_rgb_pilot_v1'
                    and type(status.get('available')) is bool
                    and type(status.get('busy')) is bool
                    and status.get('quality_validated') is False
                    and status.get('confidence_calibrated') is False
                    and status.get('max_duration_ms') == 30000
                    and status.get('max_bytes') == 16 * 1024**2)
    except (URLError, OSError, TimeoutError, ValueError):
        return False


def stop_process(process):
    # A terminated npm/shell leader can leave descendants in its owned group.
    if os.name != 'posix' and process.poll() is not None:
        return
    try:
        if os.name == 'posix':
            os.killpg(process.pid, signal.SIGTERM)
        else:
            process.terminate()
        process.wait(timeout=5)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        if os.name == 'posix':
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
        process.wait(timeout=5)


def wait_for_http(url, processes, timeout=90, service='Local service'):
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for process in processes:
            code = process.poll()
            if code is not None:
                raise RuntimeError(f'{service} startup failed: a child process exited with code {code}; see its terminal output above')
        try:
            with opener.open(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (URLError, OSError, TimeoutError):
            pass
        time.sleep(.15)
    raise RuntimeError(f'{service} at {url} was not ready after {timeout:g} seconds; see terminal output above. '
                       'For a slow first start, retry with --startup-timeout 180.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--web-port', type=int, default=5173)
    parser.add_argument('--api-port', type=int, default=8000)
    parser.add_argument('--worker-port', type=int, default=8001)
    parser.add_argument('--call-port', type=int, help='Call signaling port (default: API port + 3)')
    parser.add_argument('--with-interpreter', action='store_true', help='Start the archived research API on loopback')
    parser.add_argument('--interpreter-port', type=int, default=8002)
    parser.add_argument('--startup-timeout', type=int, default=90, help='Seconds allowed for each service to start (default: 90)')
    parser.add_argument('--open', action='store_true', help='Open the workbench in the default browser')
    args = parser.parse_args()
    processes = []
    # Test runners and terminal shutdown use SIGTERM; still clean up child process groups.
    if os.name == 'posix':
        def terminate(signum, frame):
            raise KeyboardInterrupt
        signal.signal(signal.SIGTERM, terminate)
    try:
        call_port = args.call_port if args.call_port is not None else args.api_port + 3
        ports = [args.web_port, args.api_port, args.worker_port, call_port] + ([args.interpreter_port] if args.with_interpreter else [])
        validate_ports(ports)
        if not 1 <= args.startup_timeout <= 600:
            raise ValueError('--startup-timeout must be between 1 and 600 seconds')
        reuse_interpreter = args.with_interpreter and interpreter_is_reusable(args.interpreter_port, args.web_port)
        check_ports([port for port in ports if not (reuse_interpreter and port == args.interpreter_port)])
        print('Checking local dependencies...', flush=True)
        node, npm = shutil.which('node'), shutil.which('npm')
        if not node or not npm:
            raise RuntimeError('Install Node.js 24, then run npm ci inside apps/workbench')
        version = subprocess.check_output([node, '--version'], text=True).strip()
        if int(version.lstrip('v').split('.')[0]) != 24:
            raise RuntimeError('This workbench is tested with Node.js 24; select Node 24 before running')
        if not (WORKBENCH / 'node_modules' / 'vite').exists():
            raise RuntimeError('Frontend dependencies are missing. Run: npm --prefix apps/workbench ci')
        venv_python = ROOT / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        python = str(venv_python) if venv_python.exists() else sys.executable
        checked = subprocess.run([python, '-c', 'import sys, fastapi, uvicorn, jwt; assert sys.version_info[:2] == (3, 12)'], capture_output=True)
        if checked.returncode:
            raise RuntimeError('Use Python 3.12 and install requirements.txt in .venv before running the demo')
        environment = os.environ | {
            'APP_ENV': 'local', 'AUTH_MODE': 'dev_token',
            'DEV_API_TOKEN': secrets.token_urlsafe(32),
            'INFERENCE_URL': f'http://127.0.0.1:{args.worker_port}',
            'NEOSIGNIS_API_PORT': str(args.api_port), 'NEOSIGNIS_WEB_PORT': str(args.web_port),
            'NEOSIGNIS_EXPERIMENT_PORT': str(args.interpreter_port),
            'NEOSIGNIS_CALL_PORT': str(call_port),
            'NEOSIGNIS_CALL_ORIGINS': f'http://127.0.0.1:{args.web_port},http://localhost:{args.web_port}',
            'PYTHONPATH': str(ROOT / 'src'), 'PYTHONDONTWRITEBYTECODE': '1',
            # A camera demo never enables an ambient/unreviewed provider by accident.
            'ENGINE_PROVIDER': '',
        }
        ml_python = ROOT / '.venv-ml/bin/python'
        call_python = str(ml_python) if ml_python.is_file() and os.name == 'posix' else python
        api_packages = sorted((ROOT / '.venv/lib').glob('python*/site-packages'))
        call_environment = environment | {
            'PYTHONPATH': os.pathsep.join([environment['PYTHONPATH'], *(str(path) for path in api_packages)]),
        } if call_python != python else environment
        for module, port in [('worker', args.worker_port), ('api', args.api_port), ('calls', call_port)]:
            print(f'Starting {module} on port {port} (up to {args.startup_timeout}s)...', flush=True)
            processes.append(subprocess.Popen(
                [call_python if module == 'calls' else python, '-m', 'uvicorn', f'neosignis.{module}:app', '--host', '127.0.0.1', '--port', str(port), '--no-access-log'],
                cwd=ROOT, env=call_environment if module == 'calls' else environment, start_new_session=os.name == 'posix',
            ))
            wait_for_http(f'http://127.0.0.1:{port}/healthz', processes, args.startup_timeout, module)
        if reuse_interpreter:
            print(f'Reusing the existing experimental model service on port {args.interpreter_port}; it will remain running when this launcher stops.', flush=True)
        elif args.with_interpreter:
            print(f'Starting experimental model service on port {args.interpreter_port} (up to {args.startup_timeout}s)...', flush=True)
            processes.append(subprocess.Popen([sys.executable, str(ROOT / 'scripts/run_interpreter.py'), '--port', str(args.interpreter_port), '--web-port', str(args.web_port)], cwd=ROOT, env=environment, start_new_session=os.name == 'posix'))
            wait_for_http(f'http://127.0.0.1:{args.interpreter_port}/healthz', processes, args.startup_timeout, 'Experimental model service')
        print(f'Starting web app on port {args.web_port} (up to {args.startup_timeout}s)...', flush=True)
        processes.append(subprocess.Popen([npm, 'run', 'dev'], cwd=WORKBENCH, env=environment, start_new_session=os.name == 'posix'))
        url = f'http://127.0.0.1:{args.web_port}'
        wait_for_http(url, processes, args.startup_timeout, 'Web app')
        print(f'\nNeosignis camera workbench: {url}', flush=True)
        print(f'Two-person call preview: {url}/#call', flush=True)
        print('Video call and Contributor Studio are available. Press Ctrl+C to stop the local workbench.\n', flush=True)
        if args.open:
            webbrowser.open(url)
        while all(process.poll() is None for process in processes):
            time.sleep(.3)
        raise RuntimeError('A local service stopped; see its terminal output above')
    except KeyboardInterrupt:
        print('\nStopping the local workbench.', flush=True)
        return 0
    except (ValueError, RuntimeError, OSError) as exc:
        print(f'Local demo: {exc}', file=sys.stderr)
        return 1
    finally:
        for process in reversed(processes):
            stop_process(process)


if __name__ == '__main__':
    raise SystemExit(main())
