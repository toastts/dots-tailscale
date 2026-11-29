"""This fork refuses every network self-update entry point; read-only commands still run."""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader('fork_disabled_cli', str(ROOT / 'dots-ts'))
spec = importlib.util.spec_from_loader(loader.name, loader)
tool = importlib.util.module_from_spec(spec)
loader.exec_module(tool)

MESSAGE = 'disabled in this fork: deploy a reviewed commit of github.com/toastts/dots-tailscale instead'
UNREACHABLE = ('directories', 'update_apply', 'runtime_apply', 'runtime_ack', 'automatic_main', 'automatic_tick',
               'automatic_configure', 'notification_refresh', 'apply_worker', 'runtime_worker')

DISABLED = (
    ['runtime', 'apply'],
    ['runtime', 'apply', '--version', '1.104.7', '--confirm-recovery-terminal', '--json'],
    ['runtime', 'apply', '--version', '1.104.7', '--bundle', '/fixture', '--confirm-recovery-terminal'],
    ['update', 'apply', '--tag', 'v0.8.0', '--confirm-recovery-terminal', '--json'],
    ['update', 'apply', '--bundle', '/fixture', '--confirm-recovery-terminal', '--allow-unsigned-legacy'],
    ['update', 'migrate-baseline', '--bundle', '/fixture', '--confirm-recovery-terminal', '--json'],
    ['update', 'notifications', 'refresh', '--force', '--json'],
    ['update', 'automatic', 'enable', '--confirm-recovery-terminal', '--provenance-root', '/fixture'],
    ['update', 'automatic', 'configure', '--interval-hours', '1'],
    ['update', 'automatic', 'unhold'],
    ['update', 'automatic', 'tick', '--json'],
    ['update', 'automatic', 'watch', '--seconds', '60'],
    ['update', 'automatic', 'reset-failures', '--confirm-recovery-terminal'],
)


class Dispatched(BaseException):
    """Escapes the CLI's own Exception handlers, proving the command was dispatched."""


class ForkDisabledCommandTests(unittest.TestCase):
    def run_main(self, argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            for name in UNREACHABLE:
                stack.enter_context(mock.patch.object(tool, name, side_effect=AssertionError(name + ' reached')))
            stack.enter_context(contextlib.redirect_stdout(stdout))
            stack.enter_context(contextlib.redirect_stderr(stderr))
            code = tool.main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_self_update_entry_points_refuse_with_one_line(self):
        for argv in DISABLED:
            with self.subTest(argv=argv):
                code, stdout, stderr = self.run_main(argv)
                self.assertEqual(code, 1)
                self.assertEqual(stdout, '')
                self.assertEqual(stderr, 'dots-ts: ' + tool.fork_disabled_command(argv) + ' is ' + MESSAGE + '\n')

    def test_installed_script_refuses_before_reading_the_installation(self):
        with tempfile.TemporaryDirectory(prefix='fork-disabled-') as tmp:
            env = dict(os.environ, DOTS_TS_DIR=str(Path(tmp) / 'absent'))
            for argv in (['update', 'apply', '--tag', 'v0.8.0', '--confirm-recovery-terminal'],
                         ['runtime', 'apply', '--version', '1.104.7', '--confirm-recovery-terminal']):
                with self.subTest(argv=argv):
                    result = subprocess.run([sys.executable, '-I', str(ROOT / 'dots-ts')] + argv, env=env,
                                            capture_output=True, text=True, timeout=20)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stdout, '')
                    self.assertEqual(result.stderr.splitlines(), ['dots-ts: ' + ' '.join(argv[:2]) + ' is ' + MESSAGE])
                    self.assertFalse((Path(tmp) / 'absent').exists())

    def test_read_only_commands_and_off_switches_still_dispatch(self):
        runtime = Path('/nonexistent-runtime')
        for argv, target in ((['update', 'automatic', 'status', '--json'], 'automatic_main'),
                             (['update', 'automatic', 'disable'], 'automatic_main'),
                             (['update', 'automatic', 'hold'], 'automatic_main'),
                             (['update', 'automatic', 'abandon-preparation', '--confirm-recovery-terminal'], 'automatic_main'),
                             (['update', 'automatic', 'notify'], 'automatic_main'),
                             (['update', 'check', '--json'], 'update_check'),
                             (['update', 'status', '--id', 'a' * 32], 'apply_status'),
                             (['update', 'notifications', 'show'], 'notification_show'),
                             (['update', 'notifications', 'notify'], 'notification_notify'),
                             (['update', 'notifications', 'configure', '--disable'], 'notification_configure'),
                             (['runtime', 'check', '--json'], 'runtime_check'),
                             (['runtime', 'status', '--id', 'a' * 32], 'runtime_status'),
                             (['doctor', '--json'], 'doctor'),
                             (['version', '--json'], 'package_report')):
            with self.subTest(argv=argv):
                self.assertIsNone(tool.fork_disabled_command(argv))
                with mock.patch.object(tool, 'directories', return_value=(runtime, runtime)), \
                        mock.patch.object(tool, target, side_effect=Dispatched()) as called, \
                        contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(Dispatched):
                        tool.main(argv)
                called.assert_called_once()


if __name__ == '__main__':
    unittest.main()
