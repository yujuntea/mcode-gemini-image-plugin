import sys
# Trusted Stage 3 entry point: this file lives in the installed plugin's scripts/ directory NEXT TO cover_tools.py
# (located via this SKILL.md's Location). It is executed in place and is never copied into, chmodded or deleted from
# the workspace — no workspace-writable file can choose which Python code runs. The JSON config carries only data
# (tmpB64 / tmpDir / outDir / mode / prefix / overwrite) and lives in the private 0700 temp directory created by
# --init; only the small state file (0600) stays in the workspace so a later --cleanup can find the private dir.
#
# The interpreter is started with -I (isolated mode): PYTHONPATH, the script directory and the user site directory
# are ignored at start-up, so workspace files such as os.py / sitecustomize.py never run. A trusted user
# site-packages directory is added explicitly after start-up so a Pillow installed there still imports.
import json, os, secrets, site, shutil, subprocess, tempfile


def _add_trusted_user_site(here):
    try:
        us = site.getusersitepackages()
    except Exception:
        return
    try:
        if us and os.path.isdir(us) and os.path.realpath(us) != os.path.realpath(here) and us not in sys.path:
            sys.path.append(us)
    except Exception:
        pass


def _remove_workspace_files(paths):
    problems = []
    for p in paths:
        try:
            os.remove(p)
        except FileNotFoundError:
            continue
        except OSError as e:
            problems.append('could not remove workspace file ' + str(p) + ': ' + str(e))
    return problems


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    cover_tools = os.path.join(here, 'cover_tools.py')
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    cfg_path = ''
    state_path = ''
    if mode == '--init':
        if len(sys.argv) < 3:
            sys.stderr.write('usage: --init <statePath> | --run <cfgPath> <statePath> | --cleanup [<cfgPath>] <statePath> [--init-dir=<hex>]\n')
            return 2
        state_path = sys.argv[2]
    elif mode == '--cleanup':
        rest = [a for a in sys.argv[2:] if not a.startswith('--init-dir=')]
        if len(rest) == 1:
            state_path = rest[0]
        elif len(rest) == 2:
            cfg_path, state_path = rest[0], rest[1]
        else:
            sys.stderr.write('usage: --init <statePath> | --run <cfgPath> <statePath> | --cleanup [<cfgPath>] <statePath> [--init-dir=<hex>]\n')
            return 2
    else:
        if len(sys.argv) < 4:
            sys.stderr.write('usage: --init <statePath> | --run <cfgPath> <statePath> | --cleanup [<cfgPath>] <statePath> [--init-dir=<hex>]\n')
            return 2
        cfg_path = sys.argv[2]
        state_path = sys.argv[3]
    expect_dir = ''
    for arg in sys.argv[2:]:
        if arg.startswith('--init-dir='):
            try:
                expect_dir = bytes.fromhex(arg.split('=', 1)[1]).decode('utf-8')
            except Exception:
                expect_dir = ''

    def _trusted_rmtree(handle):
        # Never rmtree a path that merely came from a workspace-writable JSON file. A directory is ours only if it is a
        # direct child of the system temp dir, carries our prefix, and holds an owner marker whose token matches the
        # handle. Anything else is reported and left alone.
        try:
            d = handle.get('tmpDir')
            tok = handle.get('token')
            if not d:
                return None
            if not tok:
                return 'owner token missing in the state file, so the private directory cannot be verified: ' + str(d)
            d = os.path.realpath(d)
            parent = os.path.realpath(tempfile.gettempdir())
            if os.path.dirname(d) != parent or not os.path.basename(d).startswith('gemini_cover_'):
                return 'not a private temp dir: ' + d
            if not os.path.isdir(d):
                return None
            marker = os.path.join(d, '.owner.json')
            if not os.path.isfile(marker):
                return 'owner marker missing: ' + d
            with open(marker, encoding='utf-8') as f:
                own = json.load(f)
            if own.get('token') != tok:
                return 'owner token mismatch: ' + d
            try:
                shutil.rmtree(d)
            except Exception as e:
                return 'cleanup failed for ' + d + ': ' + str(e)
            if os.path.exists(d):
                return 'cleanup incomplete, directory still exists: ' + d
            return None
        except Exception as e:
            return 'cleanup error: ' + str(e)

    def _load_state(expect_dir=''):
        # Returns (handle, problem). A state file that exists but cannot be parsed, is not an object, or has no tmpDir is a
        # residual in its own right: the private directory cannot even be located, so the caller must hear about it (exit 6)
        # instead of a silent success. A MISSING state file with expect_dir given is a residual ONLY while that private
        # directory still exists: after --run's finally block removed both state and private directory there is nothing
        # left to report, so expect_dir not being a directory means "already cleaned" (no phantom residual).
        if not os.path.exists(state_path):
            if expect_dir:
                if not os.path.isdir(expect_dir):
                    return None, None
                return None, 'state file is missing after a successful --init; the private directory is preserved and must be removed manually: ' + expect_dir
            return None, None
        try:
            with open(state_path, encoding='utf-8') as f:
                handle = json.load(f)
        except Exception as e:
            return None, 'state file unreadable (' + str(e) + '); the private directory cannot be located: check ' + tempfile.gettempdir() + ' for gemini_cover_* and remove it manually'
        if not isinstance(handle, dict):
            return None, 'state file is not a JSON object; the private directory cannot be located: check ' + tempfile.gettempdir() + ' for gemini_cover_* and remove it manually'
        if not handle.get('tmpDir'):
            return None, 'state file has no tmpDir; the private directory cannot be located: check ' + tempfile.gettempdir() + ' for gemini_cover_* and remove it manually'
        return handle, None

    def _cleanup_run_state():
        """Single cleanup path shared by --cleanup and --run's finally: return residual messages, never raise.

        On a failed rmtree the state file handle is KEPT (only the config is removed) so a retry can still locate and
        remove the private directory; otherwise the state file and any known config path are removed.
        """
        residual = []
        handle, problem = _load_state(expect_dir)
        if problem:
            residual.append(problem)
        keep_state = False
        if handle:
            err = _trusted_rmtree(handle)
            if err:
                residual.append(err)
                keep_state = True
        cfg_files = (cfg_path,) if cfg_path else ()
        if keep_state:
            residual.extend(_remove_workspace_files(cfg_files))
        else:
            residual.extend(_remove_workspace_files(cfg_files + (state_path,)))
        return residual

    if mode == '--init':
        _add_trusted_user_site(here)
        try:
            import PIL  # noqa: F401
        except Exception as e:
            sys.stderr.write('Pillow is required by this runner: ' + str(e) + '\n')
            return 3
        d = None
        old_dir = ''
        if os.path.exists(state_path):
            try:
                with open(state_path, encoding='utf-8') as f:
                    old = json.load(f)
                if isinstance(old, dict):
                    old_dir = str(old.get('tmpDir') or '')
            except Exception:
                old_dir = '(previous state file unreadable; check the temp dir for gemini_cover_* and remove it manually)'
            if not old_dir:
                old_dir = '(previous state file has no tmpDir; check the temp dir for gemini_cover_* and remove it manually)'
        try:
            d = tempfile.mkdtemp(prefix='gemini_cover_')
            tok = secrets.token_hex(16)
            # Workspace-writable files are created 0600 (never umask-dependent): the state file carries the owner token.
            fd = os.open(os.path.join(d, '.owner.json'), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump({'token': tok, 'pid': os.getpid()}, f)
            path = os.path.join(d, 'cover_b64.txt')
            fd = os.open(state_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump({'tmpB64': path, 'tmpDir': d, 'token': tok}, f)
            if old_dir:
                sys.stderr.write('residual: previous private directory replaced by a new --init: ' + old_dir + '\n')
            # Tighten a state file left behind by an earlier run (best effort). The runner itself is never chmodded.
            for p3 in (os.path.join(d, '.owner.json'), state_path):
                try:
                    os.chmod(p3, 0o600)
                except OSError:
                    pass
        except Exception as e:
            left = ''
            if d:
                try:
                    shutil.rmtree(d)
                except Exception:
                    pass
                if os.path.exists(d):
                    left = d
            if left:
                sys.stderr.write('residual: private directory left behind after a failed --init: ' + left + '\n')
            if len(old_dir) > 0:
                sys.stderr.write('residual: previous private directory recorded before the failed --init rewrite (left intact, not removed by this failed run): ' + old_dir + '\n')
            sys.stderr.write('could not prepare the private temp directory: ' + str(e) + ('; residual directory left behind: ' + left if left else '') + '\n')
            return 4
        print(json.dumps({'ok': True, 'tmpB64': path, 'tmpDir': d}))
        return 0

    if mode == '--cleanup':
        residual = _cleanup_run_state()
        if residual:
            sys.stderr.write('residual: ' + '; '.join(residual) + '\n')
            return 6
        return 0

    if mode != '--run':
        sys.stderr.write('usage: --init <statePath> | --run <cfgPath> <statePath> | --cleanup <cfgPath> <statePath> [--init-dir=<hex>]\n')
        return 2

    # The host wrote the config with the umask: tighten it before anything is read (best effort). The runner itself
    # is not modified.
    try:
        os.chmod(cfg_path, 0o600)
    except OSError:
        pass
    try:
        with open(cfg_path, encoding='utf-8') as f:
            cfg = json.load(f)
        bootstrap = "import runpy, sys, site, os; us = site.getusersitepackages(); us and os.path.isdir(us) and us not in sys.path and sys.path.append(us); a = sys.argv[1:]; sys.argv = a; runpy.run_path(a[0], run_name='__main__')"
        # cover_tools.py is resolved relative to THIS trusted script, never from the config.
        argv = [sys.executable, '-I', '-c', bootstrap, cover_tools, '--b64=' + cfg['tmpB64'], '--out-dir=' + cfg['outDir'], '--mode=' + cfg['mode'], '--prefix=' + cfg['prefix']]
        if cfg.get('overwrite'):
            argv.append('--overwrite')
        p = subprocess.run(argv, capture_output=True)
        sys.stdout.buffer.write(p.stdout)
        sys.stderr.buffer.write(p.stderr)
        sys.stdout.buffer.flush()
        return p.returncode
    except Exception as e:
        sys.stderr.write('runner --run failed before the decode started: ' + str(e) + '\n')
        return 5
    finally:
        for r in _cleanup_run_state():
            sys.stderr.write('residual: ' + r + '\n')


sys.exit(main())
