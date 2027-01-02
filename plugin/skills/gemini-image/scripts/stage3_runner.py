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
import json, os, secrets, site, shutil, stat, subprocess, tempfile

# Grace period between SIGTERM and SIGKILL for a decode child that ignored SIGTERM.
DECODE_GRACE_SECONDS = 10
_REPARSE_POINT = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)


def _is_reparse(st):
    return bool(getattr(st, 'st_file_attributes', 0) & _REPARSE_POINT)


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
        rest = [a for a in sys.argv[2:] if not a.lower().startswith('--init-dir')]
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
    expect_invalid = False
    for arg in sys.argv[2:]:
        if arg.lower().startswith('--init-dir'):
            try:
                if not (arg == '--init-dir' or arg.startswith('--init-dir=')):
                    raise ValueError('unknown --init-dir option variant')
                raw_hex = arg.split('=', 1)[1] if '=' in arg else ''
                if not raw_hex:
                    raise ValueError('missing or empty --init-dir value')
                expect_dir = bytes.fromhex(raw_hex).decode('utf-8')
                if not expect_dir:
                    raise ValueError('empty decoded --init-dir value')
            except Exception:
                expect_dir = ''
                expect_invalid = True
    if expect_invalid:
        # A malformed --init-dir never silently disables the ownership binding (fail-open would let a swapped state
        # handle delete another run's private directory): refuse every mode without reading, using or deleting anything.
        sys.stderr.write('residual: invalid --init-dir argument (expected a non-empty hex-encoded UTF-8 path); refusing to use or delete any state file or private directory - check ' + tempfile.gettempdir() + ' for gemini_cover_* and remove it manually' + chr(10))
        return 6

    def _cfg_in_private(cand, expect=''):
        # The config file is only usable/removable when it is the fixed name run_config.json inside a verified private
        # gemini_cover_* temp directory (this run's --init-dir when given) holding the owner marker, and is itself a
        # regular single-link file. Anything else is preserved untouched and reported.
        try:
            if not cand or os.path.basename(cand) != 'run_config.json':
                return ''
            parent = os.path.dirname(os.path.abspath(cand))
            if not os.path.isdir(parent):
                return ''
            real_parent = os.path.realpath(parent)
            tmp_root = os.path.realpath(tempfile.gettempdir())
            if os.path.dirname(real_parent) != tmp_root or not os.path.basename(real_parent).startswith('gemini_cover_'):
                return ''
            if expect and real_parent != os.path.realpath(expect):
                return ''
            marker = os.path.join(real_parent, '.owner.json')
            if not os.path.isfile(marker):
                return ''
            try:
                with open(marker, encoding='utf-8') as f:
                    own = json.load(f)
                if not isinstance(own, dict) or not own.get('token'):
                    return ''
            except Exception:
                return ''
            full = os.path.join(real_parent, 'run_config.json')
            lst = os.lstat(full)
            if stat.S_ISLNK(lst.st_mode) or not stat.S_ISREG(lst.st_mode) or lst.st_nlink != 1:
                return ''
            return full
        except Exception:
            return ''

    def _trusted_rmtree(handle, expect_dir=''):
        # Never rmtree a path that merely came from a workspace-writable JSON file. A directory is ours only if it is a
        # direct child of the system temp dir, carries our prefix, holds an owner marker whose token matches the
        # handle AND (when the caller passed --init-dir) is the same normalized directory this run initialized. A valid
        # handle swapped in from another run therefore never deletes that run's directory; anything else is reported
        # and left alone.
        try:
            d = handle.get('tmpDir')
            tok = handle.get('token')
            if not d:
                return None
            if not tok:
                return 'owner token missing in the state file, so the private directory cannot be verified: ' + str(d)
            if expect_dir:
                if os.path.normpath(os.path.abspath(str(d))) != os.path.normpath(os.path.abspath(expect_dir)) or os.path.realpath(str(d)) != os.path.realpath(expect_dir):
                    return 'state handle directory does not match this run\'s initialized directory (handle: ' + str(d) + ', expected: ' + str(expect_dir) + '); refusing to delete either directory'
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
        if not os.path.lexists(state_path):
            if expect_dir:
                if not os.path.isdir(expect_dir):
                    return None, None
                return None, 'state file is missing after a successful --init; the private directory is preserved and must be removed manually: ' + expect_dir
            return None, None
        try:
            lst = os.lstat(state_path)
            if stat.S_ISLNK(lst.st_mode) or not stat.S_ISREG(lst.st_mode):
                return None, 'state file is not a regular file (symlink or special file refused): ' + state_path
            flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
            fd = os.open(state_path, flags)
            try:
                fst = os.fstat(fd)
                if (fst.st_dev, fst.st_ino) != (lst.st_dev, lst.st_ino) or not stat.S_ISREG(fst.st_mode):
                    return None, 'state file changed while being read: ' + state_path
                with os.fdopen(fd, encoding='utf-8') as f:
                    fd = -1
                    handle = json.load(f)
            finally:
                if fd >= 0:
                    os.close(fd)
        except Exception as e:
            return None, 'state file unreadable (' + str(e) + '); the private directory cannot be located: check ' + tempfile.gettempdir() + ' for gemini_cover_* and remove it manually'
        if not isinstance(handle, dict):
            return None, 'state file is not a JSON object; the private directory cannot be located: check ' + tempfile.gettempdir() + ' for gemini_cover_* and remove it manually'
        if not handle.get('tmpDir'):
            return None, 'state file has no tmpDir; the private directory cannot be located: check ' + tempfile.gettempdir() + ' for gemini_cover_* and remove it manually'
        return handle, None

    def _cleanup_plan_file(p, ident, must_be_empty):
        """Remove one journal-recorded path ONLY when it is still the very inode the journal recorded (regular,
        non-reparse, st_nlink == 1; placeholders must also still be 0 bytes). ENOENT means already gone. Returns None
        when cleaned/gone or a residual message when preserved."""
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            return None
        except OSError:
            return 'an uncommitted output could not be inspected and was preserved for manual inspection'
        if stat.S_ISLNK(st.st_mode) or _is_reparse(st) or not stat.S_ISREG(st.st_mode):
            return 'an uncommitted output is no longer a regular file and was preserved for manual inspection'
        if (st.st_dev, st.st_ino) != ident:
            return 'an uncommitted output was replaced by another file and the replacement was preserved for manual inspection'
        if st.st_nlink != 1:
            return 'an uncommitted output has hard links and was preserved for manual inspection'
        if must_be_empty and st.st_size != 0:
            return 'an uncommitted placeholder is no longer empty and was preserved for manual inspection'
        try:
            os.unlink(p)
        except FileNotFoundError:
            return None
        except OSError:
            return 'an uncommitted output could not be removed and was preserved for manual inspection'
        return None

    def _reconcile_output_plan(journal_path, out_hint):
        """Read the output plan journal (inside the verified private dir, after the child exited or was killed) and
        remove uncommitted placeholders and .part temp files strictly by (dev, ino) identity; never globs or deletes by
        name. Returns (files, residual) with committed files as [{'file': path}, ...]."""
        files = []
        residual = []
        try:
            jl = os.lstat(journal_path)
            if stat.S_ISLNK(jl.st_mode) or _is_reparse(jl) or not stat.S_ISREG(jl.st_mode) or jl.st_nlink != 1:
                raise ValueError('journal is not a regular single-link file')
            fd = os.open(journal_path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
            try:
                fst = os.fstat(fd)
                if (fst.st_dev, fst.st_ino) != (jl.st_dev, jl.st_ino) or not stat.S_ISREG(fst.st_mode):
                    raise ValueError('journal changed while being read')
                with os.fdopen(fd, encoding='utf-8') as jf:
                    fd = -1
                    data = json.load(jf)
            finally:
                if fd >= 0:
                    os.close(fd)
            if not isinstance(data, dict) or not isinstance(data.get('items'), list) or not isinstance(data.get('outDir'), str):
                raise ValueError('journal is not a valid output plan')
            out_real = os.path.realpath(data['outDir'])
            if out_hint and os.path.realpath(str(out_hint)) != out_real:
                raise ValueError('journal outDir does not match this run')
            items = data['items']
        except Exception:
            residual.append('the output plan journal of this decode run is missing or unreadable after the decode timed out; uncommitted placeholders and temporary files, if any, were preserved for manual inspection in the output directory')
            return files, residual

        def ident_of(obj):
            if not isinstance(obj, dict):
                return None
            try:
                return (int(obj.get('dev')), int(obj.get('ino')))
            except Exception:
                return None

        bad_entry = 'an unreadable output plan entry was ignored and any file it named was preserved for manual inspection'
        for item in items:
            if not isinstance(item, dict):
                residual.append(bad_entry)
                continue
            p = item.get('path')
            if not isinstance(p, str) or not p:
                residual.append(bad_entry)
                continue
            norm = os.path.abspath(p)
            if os.path.realpath(os.path.dirname(norm)) != out_real or os.path.basename(norm) in ('', '.', '..'):
                residual.append('an output plan entry outside this run' + chr(39) + 's output directory was ignored and preserved for manual inspection')
                continue
            if item.get('committed') is True:
                files.append({'file': p})
                continue
            placeholder = ident_of(item.get('placeholder'))
            if placeholder is not None:
                msg = _cleanup_plan_file(p, placeholder, True)
                if msg:
                    residual.append(msg + ': ' + p)
            temp = ident_of(item.get('temp'))
            if temp is not None:
                tp = item.get('temp', {}).get('path') if isinstance(item.get('temp'), dict) else None
                if isinstance(tp, str) and tp:
                    tnorm = os.path.abspath(tp)
                    if os.path.realpath(os.path.dirname(tnorm)) == out_real and os.path.basename(tnorm) not in ('', '.', '..'):
                        msg = _cleanup_plan_file(tnorm, temp, False)
                        if msg:
                            residual.append(msg + ': ' + tnorm)
                    else:
                        residual.append('a temporary file entry outside this run' + chr(39) + 's output directory was ignored and preserved for manual inspection')
                else:
                    residual.append('a temporary output file entry had no recorded path and was preserved for manual inspection')
        return files, residual

    def _cleanup_run_state():
        """Single cleanup path shared by --cleanup and --run's finally: return residual messages, never raise.

        The config is checked BEFORE the private directory is removed: an unverifiable run_config.json keeps both the
        directory and the state handle for manual inspection (rmtree first would destroy the evidence). On a failed
        rmtree the state file handle is KEPT (only the config is removed) so a retry can still locate and remove the
        private directory; otherwise the state file and any known config path are removed.
        """
        residual = []
        handle, problem = _load_state(expect_dir)
        if problem:
            residual.append(problem)
        cfg_files = ()
        cfg_unverified = False
        if cfg_path and os.path.lexists(cfg_path):
            safe_cfg = _cfg_in_private(cfg_path, expect_dir)
            if safe_cfg and (not expect_dir or os.path.realpath(os.path.dirname(safe_cfg)) == os.path.realpath(expect_dir)):
                cfg_files = (safe_cfg,)
            else:
                cfg_unverified = True
                residual.append('config path is not a verified run_config.json inside this run\'s private directory; preserved for manual inspection: ' + str(cfg_path))
        keep_state = False
        if handle:
            if cfg_unverified:
                keep_state = True
            else:
                err = _trusted_rmtree(handle, expect_dir)
                if err:
                    residual.append(err)
                    keep_state = True
        elif problem or os.path.lexists(state_path):
            # The state path could not be verified as this run's plain regular file (symlink, special file,
            # unreadable/invalid JSON, wrong directory binding): never delete an unverified workspace path.
            keep_state = True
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
        old_stat = None
        tmp_state = None
        if os.path.lexists(state_path):
            # Never open, truncate or chmod the old state path in place: it may be a symlink, hard link or special file
            # planted in the workspace. Only a plain regular file with one link may be atomically replaced below.
            try:
                old_stat = os.lstat(state_path)
            except OSError as e:
                sys.stderr.write('could not inspect the existing state file: ' + str(e) + '\n')
                return 4
            if stat.S_ISLNK(old_stat.st_mode) or not stat.S_ISREG(old_stat.st_mode) or (hasattr(stat, 'S_ISCHR') and stat.S_ISCHR(old_stat.st_mode)):
                sys.stderr.write('refusing to replace a state path that is not a regular file (symlink or special file): ' + state_path + '\n')
                return 4
            if old_stat.st_nlink != 1:
                sys.stderr.write('refusing to replace a state file that has ' + str(old_stat.st_nlink) + ' hard links: ' + state_path + '\n')
                return 4
            try:
                flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
                fd = os.open(state_path, flags)
                try:
                    fst = os.fstat(fd)
                    if (fst.st_dev, fst.st_ino) != (old_stat.st_dev, old_stat.st_ino):
                        raise OSError('state file changed while being inspected')
                    with os.fdopen(fd, encoding='utf-8') as f:
                        fd = -1
                        old = json.load(f)
                finally:
                    if fd >= 0:
                        os.close(fd)
                if isinstance(old, dict):
                    old_dir = str(old.get('tmpDir') or '')
            except Exception:
                old_dir = '(previous state file unreadable; check the temp dir for gemini_cover_* and remove it manually)'
            if not old_dir:
                old_dir = '(previous state file has no tmpDir; check the temp dir for gemini_cover_* and remove it manually)'
        try:
            d = tempfile.mkdtemp(prefix='gemini_cover_')
            tok = secrets.token_hex(16)
            # Private files are created 0600 with O_EXCL (never umask-dependent, never following a link): the state file
            # carries the owner token.
            fd = os.open(os.path.join(d, '.owner.json'), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump({'token': tok, 'pid': os.getpid()}, f)
            path = os.path.join(d, 'cover_b64.txt')
            # Write the workspace state file through an exclusive 0600 temp file in the same directory, then atomically
            # replace the checked regular file. A post-hoc chmod on the destination path is never used.
            state_dir = os.path.dirname(os.path.abspath(state_path)) or '.'
            fd, tmp_state = tempfile.mkstemp(dir=state_dir, prefix='.' + os.path.basename(state_path) + '.', suffix='.tmp')
            try:
                # POSIX: set the private mode on the open descriptor. Windows: os.fchmod does not exist; mkstemp
                # already creates the file inside the current user's temp directory, so skip fchmod (best-effort chmod).
                if hasattr(os, 'fchmod'):
                    os.fchmod(fd, 0o600)
                else:
                    try:
                        os.chmod(tmp_state, 0o600)
                    except OSError:
                        pass
                f = os.fdopen(fd, 'w', encoding='utf-8')
                fd = -1
                with f:
                    json.dump({'tmpB64': path, 'tmpDir': d, 'token': tok}, f)
                    f.flush()
                    os.fsync(f.fileno())
            finally:
                if fd >= 0:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            if os.path.lexists(state_path):
                cur = os.lstat(state_path)
                if stat.S_ISLNK(cur.st_mode) or not stat.S_ISREG(cur.st_mode):
                    raise RuntimeError('the state path changed into a symlink or non-regular file during --init')
                if old_stat is None or (cur.st_dev, cur.st_ino) != (old_stat.st_dev, old_stat.st_ino) or cur.st_nlink != 1:
                    raise RuntimeError('the state file was replaced by another file during --init')
            elif old_stat is not None:
                raise RuntimeError('the state file disappeared during --init')
            os.replace(tmp_state, state_path)
            tmp_state = None
            if old_dir:
                sys.stderr.write('residual: previous private directory replaced by a new --init: ' + old_dir + '\n')
        except Exception as e:
            if tmp_state:
                try:
                    os.remove(tmp_state)
                except OSError:
                    pass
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

    # The runner itself is not modified. Before reading or changing permissions, the config must be the fixed-name
    # regular file inside this run's private directory (verified through --init-dir), opened without following links.
    if not expect_dir:
        sys.stderr.write('runner --run refused: --init-dir of this run\'s private directory is required to verify the config file' + chr(10))
        return 5
    cfg_ok = _cfg_in_private(cfg_path, expect_dir)
    if not cfg_ok:
        sys.stderr.write('runner --run refused an unverified config path (expected run_config.json inside this run\'s private directory; the path was preserved): ' + str(cfg_path) + chr(10))
        return 5
    try:
        lst = os.lstat(cfg_ok)
        fd = os.open(cfg_ok, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        try:
            fst = os.fstat(fd)
            if (fst.st_dev, fst.st_ino) != (lst.st_dev, lst.st_ino) or not stat.S_ISREG(fst.st_mode) or fst.st_nlink != 1:
                raise RuntimeError('config file changed or is not a regular single-link file')
            try:
                if hasattr(os, 'fchmod'):
                    os.fchmod(fd, 0o600)
            except OSError:
                pass
            with os.fdopen(fd, encoding='utf-8') as f:
                fd = -1
                cfg = json.load(f)
        finally:
            if fd >= 0:
                os.close(fd)
        bootstrap = "import runpy, sys, site, os; us = site.getusersitepackages(); us and os.path.isdir(us) and us not in sys.path and sys.path.append(us); a = sys.argv[1:]; sys.argv = a; runpy.run_path(a[0], run_name='__main__')"
        # cover_tools.py is resolved relative to THIS trusted script, never from the config.
        # The output plan journal lives INSIDE the verified private directory (never in outDir) so cover_tools can record
        # output identities; the runner reads it after a timeout and before _cleanup_run_state removes the directory.
        journal_path = os.path.join(os.path.dirname(cfg_ok), 'out_plan.json')
        argv = [sys.executable, '-I', '-c', bootstrap, cover_tools, '--b64=' + cfg['tmpB64'], '--out-dir=' + cfg['outDir'], '--mode=' + cfg['mode'], '--prefix=' + cfg['prefix'], '--journal=' + journal_path]
        if cfg.get('overwrite'):
            argv.append('--overwrite')
        # Bounded decode: the timeout is well below the outer run_code budget. On timeout the child first gets SIGTERM
        # and a short grace period (cover_tools installs a SIGTERM handler that releases its own uncommitted outputs),
        # then is killed. ONLY after the child has exited is the journal read and uncommitted placeholders/.part temp
        # files removed by (dev, ino) identity; the private directory is removed later by this function's finally.
        try:
            proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e:
            sys.stderr.write('runner --run failed to start the decode subprocess: ' + str(e) + chr(10))
            return 5
        try:
            out, err = proc.communicate(timeout=240)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                out, err = proc.communicate(timeout=DECODE_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = proc.communicate()
            if err:
                try:
                    sys.stderr.buffer.write(err)
                    sys.stderr.buffer.flush()
                except Exception:
                    pass
            files, residual = _reconcile_output_plan(journal_path, cfg.get('outDir'))
            receipt = {'ok': False, 'error': 'decode timed out after 240s'}
            receipt['partial'] = bool(files)
            receipt['files'] = files
            receipt['residual'] = residual
            sys.stdout.write(json.dumps(receipt) + chr(10))
            sys.stdout.flush()
            return 7
        sys.stdout.buffer.write(out)
        sys.stderr.buffer.write(err)
        sys.stdout.buffer.flush()
        return proc.returncode
    except Exception as e:
        sys.stderr.write('runner --run failed before the decode started: ' + str(e) + chr(10))
        return 5
    finally:
        for r in _cleanup_run_state():
            sys.stderr.write('residual: ' + r + '\n')


sys.exit(main())
