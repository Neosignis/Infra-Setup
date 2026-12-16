import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError, URLError

spec = importlib.util.spec_from_file_location('local_demo_under_test', Path(__file__).resolve().parents[1] / 'scripts/run_local_demo.py')
local = importlib.util.module_from_spec(spec)
spec.loader.exec_module(local)


class LocalDemoTests(unittest.TestCase):
    def interpreter_status(self, **changes):
        return dict(available=True, busy=False, mode='experimental_buffered_video',
                    model_family='popsign_rgb_pilot_v1',
                    quality_validated=False, confidence_calibrated=False,
                    max_duration_ms=30000, max_bytes=16 * 1024**2) | changes

    def probe(self, status):
        response = Mock(status=200)
        response.read.return_value = json.dumps(status).encode()
        opener = Mock()
        opener.open.return_value.__enter__ = Mock(return_value=response)
        opener.open.return_value.__exit__ = Mock(return_value=False)
        with patch.object(local, 'build_opener', return_value=opener):
            result = local.interpreter_is_reusable(8002, 5173)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, 'http://127.0.0.1:8002/status')
        self.assertEqual(request.get_header('Origin'), 'http://127.0.0.1:5173')
        self.assertEqual(request.get_header('X-neosignis-request'), '1')
        return result

    def test_healthy_or_busy_compatible_interpreter_can_be_reused(self):
        self.assertTrue(self.probe(self.interpreter_status()))
        self.assertTrue(self.probe(self.interpreter_status(busy=True)))

    def test_unrelated_or_incompatible_service_is_not_reused(self):
        for status in ({'status': 'alive'}, [], self.interpreter_status(mode='other'),
                       self.interpreter_status(model_family='unisign_how2sign'),
                       self.interpreter_status(max_duration_ms=10000),
                       self.interpreter_status(available='yes')):
            with self.subTest(status=status):
                self.assertFalse(self.probe(status))

    def test_missing_service_and_rejected_web_origin_are_not_reused(self):
        for error in (URLError('refused'), HTTPError('http://127.0.0.1:8002/status', 403, 'Forbidden', {}, None)):
            opener = Mock()
            opener.open.side_effect = error
            with self.subTest(error=error), patch.object(local, 'build_opener', return_value=opener):
                self.assertFalse(local.interpreter_is_reusable(8002, 5174))

    def test_launcher_only_cleans_up_services_it_started(self):
        for reuse, child_count in ((True, 4), (False, 5)):
            children = [Mock() for _ in range(child_count)]
            for child in children:
                child.poll.return_value = None
            with self.subTest(reuse=reuse), \
                    patch.object(local.sys, 'argv', ['run_local_demo.py', '--with-interpreter']), \
                    patch.object(local.signal, 'signal'), \
                    patch.object(local, 'interpreter_is_reusable', return_value=reuse), \
                    patch.object(local, 'check_ports') as ports, \
                    patch.object(local.shutil, 'which', return_value='/bin/tool'), \
                    patch.object(local.Path, 'exists', return_value=True), \
                    patch.object(local.subprocess, 'check_output', return_value='v24.15.0'), \
                    patch.object(local.subprocess, 'run', return_value=Mock(returncode=0)), \
                    patch.object(local.subprocess, 'Popen', side_effect=children) as spawn, \
                    patch.object(local, 'wait_for_http'), \
                    patch.object(local.time, 'sleep', side_effect=KeyboardInterrupt), \
                    patch.object(local, 'stop_process') as stop:
                self.assertEqual(local.main(), 0)
            ports.assert_called_once_with([5173, 8000, 8001, 8003] + ([] if reuse else [8002]))
            self.assertEqual(spawn.call_count, child_count)
            self.assertEqual([call.args[0] for call in stop.call_args_list], list(reversed(children)))

    def test_startup_failure_identifies_exit_code(self):
        child = Mock()
        child.poll.return_value = 1
        with self.assertRaisesRegex(RuntimeError, 'Web app startup failed.*code 1'):
            local.wait_for_http('http://127.0.0.1:5173', [child], service='Web app')

    def test_startup_timeout_identifies_service_and_recovery_option(self):
        with patch.object(local.time, 'monotonic', side_effect=[0, 91]):
            with self.assertRaisesRegex(RuntimeError, 'Web app.*90 seconds.*--startup-timeout 180'):
                local.wait_for_http('http://127.0.0.1:5173', [], service='Web app')

    def test_distinct_unprivileged_ports(self):
        local.validate_ports([5173, 8000, 8001])

    def test_port_check_allows_recently_closed_connections_on_posix(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        with patch.object(local.socket, 'socket', return_value=connection), patch.object(local.os, 'name', 'posix'):
            local.check_ports([5173])
        connection.setsockopt.assert_called_once_with(local.socket.SOL_SOCKET, local.socket.SO_REUSEADDR, 1)
        connection.bind.assert_called_once_with(('127.0.0.1', 5173))
        connection.listen.assert_called_once_with(1)

    def test_actual_listener_is_rejected_even_if_binding_succeeds(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.listen.side_effect = OSError('Address in use')
        with patch.object(local.socket, 'socket', return_value=connection):
            with self.assertRaisesRegex(RuntimeError, 'Local port 5173 is already in use'):
                local.check_ports([5173])

    def test_conflicting_ports_rejected(self):
        with self.assertRaises(ValueError):
            local.validate_ports([5173, 5173, 8001])

    def test_privileged_or_invalid_ports_rejected(self):
        for port in (80, 0, 65536):
            with self.subTest(port=port), self.assertRaises(ValueError):
                local.validate_ports([5173, port, 8001])

    def test_cleanup_signals_owned_group_even_if_leader_has_exited(self):
        process = Mock(pid=12345)
        process.poll.return_value = 0
        with patch.object(local.os, 'name', 'posix'), patch.object(local.os, 'killpg') as kill_group:
            local.stop_process(process)
        kill_group.assert_called_once_with(12345, local.signal.SIGTERM)
        process.wait.assert_called_once_with(timeout=5)
