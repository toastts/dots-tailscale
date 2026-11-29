"""Exercise real explicit-auth orchestration with delayed local API fixtures."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

SOURCE = (Path(__file__).resolve().parents[1] / 'tailscale-setup.sh').read_text()

def function(name):
    return re.search(r'^' + name + r'\(\) \{\n.*?^}\n', SOURCE, re.M | re.S).group()

class AuthReadinessTests(unittest.TestCase):
    def flow(self, mode, before, after='Running', up_exit=0, key=True, budget=2, set_exit=0, swap=False):
        with tempfile.TemporaryDirectory(prefix='codex-auth-ready-') as tmp:
            root = Path(tmp)
            (root / 'fixture.json').write_text(json.dumps({'before': before, 'after': after, 'up_exit': up_exit, 'set_exit': set_exit, 'swap': swap}))
            dummy = root / 'key'
            dummy.write_text('dummy-never-a-real-credential\n');dummy.chmod(0o600)
            program = root / 'cli.py'
            program.write_text('''import json,pathlib,sys
r=pathlib.Path(__file__).parent
f=json.loads((r/'fixture.json').read_text())
if sys.argv[2]=='status':
 n=int((r/'calls').read_text()) if (r/'calls').exists() else 0
 (r/'calls').write_text(str(n+1))
 value=f['after'] if (r/'up').exists() else f['before'][min(n,len(f['before'])-1)]
 if value=='unavailable':sys.exit(1)
 print(json.dumps({'BackendState':value,'AuthURL':'PRIVATE_AUTH_URL'}))
elif sys.argv[2]=='set':
 (r/'set').write_text(json.dumps(sys.argv[3:]))
 sys.exit(f['set_exit'])
else:
 assert sys.argv[2]=='up'
 (r/'up-args').write_text(json.dumps(sys.argv[3:]))
 if f['swap']:
  import os
  key=[a for a in sys.argv if a.startswith('--auth-key=file:')][0][len('--auth-key=file:'):]
  os.rename(key,key+'.moved');os.symlink(key+'.moved',key)
 assert (r/'calls').exists(), 'up raced the local API'
 n=int((r/'calls').read_text())
 assert n>=len(f['before']), 'up ran before successful status'
 (r/'up').write_text(str(n))
 sys.exit(f['up_exit'])
''')
            cli = root / 'tailscale'
            cli.write_text('#!/bin/sh\nexec '+shlex.quote(sys.executable)+' '+shlex.quote(str(program))+' "$@"\n');cli.chmod(0o700)
            # Only initialization and the outer timeout executable are fixtures.
            # The actual backend/auth functions and main auth/case flow execute.
            script='set -euo pipefail\n'
            script+='D='+shlex.quote(str(root))+'\nSOCK=fixture.sock\nNODE_HOSTNAME=fixture\nMODE='+mode+'\n'
            script+='fail() { printf "%s\\n" "$*" >&2; exit 1; }\nstart_all() { :; }\ntimeout() { shift; "$@"; }\n'
            script+=function('backend')+function('validate_auth_file')+function('authenticate_with_key')+function('remove_auth_key')
            script+=SOURCE[SOURCE.index('AUTH_COMMAND_STATUS=0\nstart_all\n'):]
            script=script.replace('backend 30','backend '+str(budget))
            env=dict(os.environ);env.pop('DOTS_TS_AUTH_KEY_FILE',None)
            if key:env['DOTS_TS_AUTH_KEY_FILE']=str(dummy)
            result=subprocess.run(['bash','-c',script],capture_output=True,text=True,env=env,timeout=8)
            self.assertNotIn('PRIVATE_AUTH_URL', result.stdout+result.stderr)
            result.key_removed=not dummy.exists()
            if not result.key_removed:
                self.assertEqual(dummy.read_text(),'dummy-never-a-real-credential\n')
            self.assertNotIn('dummy-never-a-real-credential', result.stdout+result.stderr)
            result.key_path=str(dummy)
            result.up_called=(root/'up').exists()
            result.up_args=json.loads((root/'up-args').read_text()) if (root/'up-args').exists() else None
            result.set_args=json.loads((root/'set').read_text()) if (root/'set').exists() else None
            result.authenticated=(root/'authenticated').exists()
            return result

    def test_login_waits_for_api_and_allows_no_state_before_up(self):
        result=self.flow('login',['unavailable','unavailable','NoState'])
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(result.up_called)
        self.assertTrue(result.authenticated)

    def test_failed_up_is_followed_by_machine_approval_mapping(self):
        for mode in ('login','auth'):
            for failure in (2,124):
                with self.subTest(mode=mode,failure=failure):
                    result=self.flow(mode,['NeedsLogin'],after='NeedsMachineAuth',up_exit=failure)
                    self.assertEqual(result.returncode,13,result.stderr)
                    self.assertIn('needs_machine_auth:',result.stdout)
                    self.assertTrue(result.up_called)
                    self.assertFalse(result.authenticated)

    def test_existing_approval_skips_up_and_key_read(self):
        for mode in ('login','auth'):
            with self.subTest(mode=mode):
                result=self.flow(mode,['NeedsMachineAuth'],key=False)
                self.assertEqual(result.returncode,13,result.stderr)
                self.assertFalse(result.up_called)

    def test_failed_up_with_running_backend_is_not_reported_successful(self):
        for mode in ('login','auth'):
            with self.subTest(mode=mode):
                result=self.flow(mode,['NoState'],after='Running',up_exit=42)
                self.assertEqual(result.returncode,42,result.stderr)
                self.assertIn('authentication_command_failed:',result.stderr)
                self.assertFalse(result.authenticated)

    def test_up_always_requests_shields_up(self):
        for mode in ('login','auth'):
            with self.subTest(mode=mode):
                result=self.flow(mode,['NeedsLogin'])
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertIn('--shields-up',result.up_args)
                self.assertEqual(result.set_args,['--shields-up=true'])

    def test_existing_running_node_is_kept_shields_up(self):
        for mode in ('start','login','auth'):
            with self.subTest(mode=mode):
                result=self.flow(mode,['Running'],key=False)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(result.set_args,['--shields-up=true'])
                self.assertIn('running: Tailscale and local SSH ready',result.stdout)

    def test_shields_up_failure_is_not_reported_ready(self):
        result=self.flow('start',['Running'],set_exit=3)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('shields-up',result.stderr)
        self.assertNotIn('running:',result.stdout)

    def test_unready_node_is_not_sent_set(self):
        result=self.flow('start',['NeedsLogin'])
        self.assertEqual(result.returncode,10,result.stderr)
        self.assertIsNone(result.set_args)

    def test_successful_auth_enrolment_removes_key_file(self):
        result=self.flow('auth',['NeedsLogin'])
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(result.key_removed)
        self.assertIn('auth_key_removed: '+result.key_path+'\n',result.stdout)
        self.assertTrue(result.authenticated)

    def test_key_file_is_kept_unless_auth_succeeds_and_backend_runs(self):
        for name,kwargs,code in (('up_failed_running',{'before':['NeedsLogin'],'up_exit':42},42),
                                 ('up_ok_needs_approval',{'before':['NeedsLogin'],'after':'NeedsMachineAuth'},13),
                                 ('up_failed_needs_login',{'before':['NeedsLogin'],'after':'NeedsLogin','up_exit':1},10),
                                 ('already_running_key_unused',{'before':['Running']},0)):
            with self.subTest(name):
                result=self.flow('auth',**kwargs)
                self.assertEqual(result.returncode,code,result.stderr)
                self.assertFalse(result.key_removed)
                self.assertNotIn('auth_key_removed',result.stdout)

    def test_key_replaced_by_symlink_after_use_is_not_followed_or_removed(self):
        result=self.flow('auth',['NeedsLogin'],swap=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse(result.key_removed)
        self.assertIn('Auth key symlink refused',result.stderr)
        self.assertIn('auth key file was not removed',result.stderr)
        self.assertNotIn('auth_key_removed',result.stdout)

    def test_login_and_start_never_remove_a_key_file(self):
        for mode in ('login','start'):
            with self.subTest(mode=mode):
                result=self.flow(mode,['NeedsLogin'] if mode=='login' else ['Running'])
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertFalse(result.key_removed)

    def test_inaccessible_api_does_not_start_interactive_up(self):
        result=self.flow('login',['unavailable'],budget=.4)
        self.assertEqual(result.returncode,12,result.stderr)
        self.assertFalse(result.up_called)

if __name__=='__main__':unittest.main()
