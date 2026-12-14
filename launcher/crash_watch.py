"""Keeps the game's crash reports that the Lesta crash handler would delete.

When Tanki.exe crashes, the Lesta monitor writes a minidump and copies of the logs into
win64\\Reports\\<id>\\, zips them, uploads the zip and deletes the folder, all within about five
seconds. The watcher looks at that folder every 50 ms and copies every file in it to
crash_dumps\\<time>_<id>\\ in the game folder as soon as the file stops growing, then reads the
dump: the exception, the module it happened in, and the code addresses on the crashing thread's
stack (which modules were calling). The reading goes next to the dump as <name>.dmp.txt.

The launcher starts it with the game ("Играть"): its own exe again, with --watch-crashes <game>,
in the background. It waits for the game to start, watches while the game runs and a minute
after, and exits. Only the newest KEEP_CRASHES crash folders are kept (a dump is ~60 MB).
What it did goes to crash_dumps\\watch.log.

By hand (python 3, nothing to install):
    python launcher\\crash_watch.py <game folder>     watch until Ctrl+C
    python launcher\\crash_watch.py some.dmp          only read a dump
"""
import os
import shutil
import struct
import subprocess
import sys
import time

POLL = 0.05             # seconds between looks at the Reports folder
STABLE = 0.15           # a file is copied once its size has not changed for this long
GAME_CHECK = 3.0        # seconds between checks whether the game still runs
START_WAIT = 300.0      # how long to wait for the game to appear
AFTER_EXIT = 60.0       # how long to go on watching once the game has gone
KEEP_CRASHES = 5        # crash folders kept in crash_dumps, the newest
LOG_LINES = 300         # watch.log is cut to this many lines at each start
GAME_EXES = ('Tanki.exe', 'WorldOfTanks.exe')

EXCEPTIONS = {
    0xC0000005: 'EXCEPTION_ACCESS_VIOLATION',
    0xC0000374: 'STATUS_HEAP_CORRUPTION',
    0xC00000FD: 'EXCEPTION_STACK_OVERFLOW',
    0xC0000409: 'STATUS_STACK_BUFFER_OVERRUN',
    0xC000001D: 'EXCEPTION_ILLEGAL_INSTRUCTION',
    0xC0000094: 'EXCEPTION_INT_DIVIDE_BY_ZERO',
    0x80000003: 'EXCEPTION_BREAKPOINT',
}


# ---- reading a minidump ----

def _streams(data):
    sig, ver, n, rva = struct.unpack_from('<4sIII', data, 0)
    if sig != b'MDMP':
        raise ValueError('not a minidump')
    out = {}
    for k in range(n):
        typ, size, at = struct.unpack_from('<III', data, rva + 12 * k)
        out.setdefault(typ, (at, size))
    return out


def _name(data, rva):
    length = struct.unpack_from('<I', data, rva)[0]
    return data[rva + 4:rva + 4 + length].decode('utf-16-le', 'replace')


def _modules(data, st):
    at, _ = st[4]
    n = struct.unpack_from('<I', data, at)[0]
    mods = []
    for k in range(n):
        base, size, _, _, name_rva = struct.unpack_from('<QIIII', data, at + 4 + 108 * k)
        mods.append((base, size, _name(data, name_rva)))
    return sorted(mods)


def _where(mods, addr):
    for base, size, name in mods:
        if base <= addr < base + size:
            return '%s+0x%x' % (os.path.basename(name), addr - base)
    return None


def _memory(data, st):
    """[(start, bytes)] of the memory the dump holds."""
    out = []
    if 9 in st:                                   # Memory64ListStream
        at, _ = st[9]
        n, base_rva = struct.unpack_from('<QQ', data, at)
        rva = base_rva
        for k in range(n):
            start, size = struct.unpack_from('<QQ', data, at + 16 + 16 * k)
            out.append((start, data[rva:rva + size]))
            rva += size
    if 5 in st:                                   # MemoryListStream
        at, _ = st[5]
        n = struct.unpack_from('<I', data, at)[0]
        for k in range(n):
            start, size, rva = struct.unpack_from('<QII', data, at + 4 + 16 * k)
            out.append((start, data[rva:rva + size]))
    return out


def read_dump(path):
    """Lines saying where the crash was."""
    with open(path, 'rb') as f:
        data = f.read()
    st = _streams(data)
    mods = _modules(data, st) if 4 in st else []
    lines = []
    rsp = None
    if 6 in st:                                   # ExceptionStream
        at, _ = st[6]
        tid = struct.unpack_from('<I', data, at)[0]
        code, flags, rec, addr, nparams = struct.unpack_from('<IIQQI', data, at + 8)
        params = struct.unpack_from('<15Q', data, at + 8 + 32)
        lines.append('exception %s (0x%08X) at 0x%x = %s, thread %d'
                     % (EXCEPTIONS.get(code, '?'), code, addr, _where(mods, addr) or '?', tid))
        if code == 0xC0000005 and nparams >= 2:
            lines.append('  it tried to %s address 0x%x'
                         % ({0: 'read', 1: 'write', 8: 'execute'}.get(params[0], '?'), params[1]))
        ctx_size, ctx_rva = struct.unpack_from('<II', data, at + 8 + 152)
        if ctx_size >= 0x100:                     # x64 CONTEXT: Rsp at 0x98, Rip at 0xF8
            rsp = struct.unpack_from('<Q', data, ctx_rva + 0x98)[0]
            rip = struct.unpack_from('<Q', data, ctx_rva + 0xF8)[0]
            lines.append('  rip 0x%x = %s, rsp 0x%x' % (rip, _where(mods, rip) or '?', rsp))
    if rsp is not None:
        # the stack from rsp up: any value pointing into a module's code is likely a return
        # address, so the modules that were calling (in order, the nearest first)
        found = []
        for start, mem in _memory(data, st):
            if start <= rsp < start + len(mem):
                off = rsp - start
                off -= off % 8
                for k in range(off, min(len(mem) - 7, off + 64 * 1024), 8):
                    w = _where(mods, struct.unpack_from('<Q', mem, k)[0])
                    if w:
                        found.append(w)
                break
        seen = []
        for w in found:
            m = w.split('+')[0]
            if m not in seen:
                seen.append(m)
        lines.append('  modules on the stack: ' + ', '.join(seen))
        lines.append('  code addresses on its stack (nearest first), %d:' % len(found))
        lines += ['    ' + w for w in found[:60]]
    third = [n for b, s, n in mods if '\\windows\\' not in n.lower()]
    lines.append('modules outside Windows (%d):' % len(third))
    lines += ['  ' + n for n in third]
    return lines


# ---- watching ----

def reports_dirs(game):
    """Where the Lesta crash handler writes its reports."""
    return [os.path.join(game, 'win64', 'Reports'), os.path.join(game, 'Reports')]


def keep_dir(game):
    return os.path.join(game, 'crash_dumps')


def game_running():
    try:
        out = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True, text=True,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
    except OSError:
        return False
    names = set(line.split(',')[0].strip('"').lower() for line in out.splitlines() if line)
    return any(exe.lower() in names for exe in GAME_EXES)


class Watcher(object):
    """Copies what appears under the Reports folders into crash_dumps; step() is one look."""

    def __init__(self, game, log=print, clock=time.time):
        self.game = game
        self.keep = keep_dir(game)
        self.log = log
        self.clock = clock
        self.sizes = {}       # source -> (size, when it was last seen to change)
        self.copied = {}      # source -> the size copied
        self.target = {}      # (reports folder, top entry) -> its folder in crash_dumps
        self.kept = []        # dumps copied, for the caller

    def _dst_dir(self, reports, rel):
        parts = rel.split(os.sep)
        top = parts[0] if rel != '.' else ''
        key = (reports, top)
        if key not in self.target:
            stamp = time.strftime('%Y-%m-%d_%H-%M-%S', time.localtime(self.clock()))
            self.target[key] = os.path.join(self.keep, stamp + ('_' + top if top else ''))
        return os.path.join(self.target[key], *parts[1:]) if len(parts) > 1 else self.target[key]

    def step(self):
        for reports in reports_dirs(self.game):
            if not os.path.isdir(reports):
                continue
            for root, dirs, files in os.walk(reports):
                rel = os.path.relpath(root, reports)
                for f in files:
                    self._look(reports, rel, root, f)

    def _look(self, reports, rel, root, f):
        src = os.path.join(root, f)
        try:
            size = os.path.getsize(src)
        except OSError:
            return
        now = self.clock()
        last = self.sizes.get(src)
        if last is None or last[0] != size:
            self.sizes[src] = (size, now)
            return
        if now - last[1] < STABLE or self.copied.get(src) == size:
            return
        dst_dir = self._dst_dir(reports, rel)
        try:
            os.makedirs(dst_dir, exist_ok=True)
            dst = os.path.join(dst_dir, f)
            shutil.copyfile(src, dst)
        except OSError:
            return
        self.copied[src] = size
        self.log('kept %s (%d bytes)' % (dst, size))
        if f.lower().endswith('.dmp'):
            self.kept.append(dst)
            try:
                lines = read_dump(dst)
            except Exception as e:
                lines = ['could not read the dump: %r' % (e,)]
            with open(dst + '.txt', 'w', encoding='utf-8') as out:
                out.write('\n'.join(lines) + '\n')
            for line in lines[:3]:
                self.log('  ' + line)
            prune(self.keep, self.log)


def prune(keep, log=print, n=KEEP_CRASHES):
    """Only the newest n crash folders stay."""
    try:
        dirs = sorted(d for d in os.listdir(keep) if os.path.isdir(os.path.join(keep, d)))
    except OSError:
        return
    for d in dirs[:-n] if len(dirs) > n else []:
        shutil.rmtree(os.path.join(keep, d), ignore_errors=True)
        log('removed the old crash folder %s' % d)


def _lock(keep):
    """One watcher at a time: an open, locked file in crash_dumps. None if another one holds it."""
    path = os.path.join(keep, '.watching')
    try:
        f = open(path, 'a+')
    except OSError:
        return None
    try:
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except ImportError:
        pass
    except OSError:
        f.close()
        return None
    return f


def _file_log(keep):
    path = os.path.join(keep, 'watch.log')
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            old = f.read().splitlines()[-LOG_LINES:]
        with open(path, 'w', encoding='utf-8') as f:
            f.write(''.join(line + '\n' for line in old))
    except OSError:
        pass

    def log(text):
        try:
            with open(path, 'a', encoding='utf-8') as f:
                f.write('%s %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), text))
        except OSError:
            pass
    return log


def run(game, running=game_running, sleep=time.sleep, clock=time.time, forever=False):
    """Watch while the game runs (or until Ctrl+C with forever), then return."""
    keep = keep_dir(game)
    os.makedirs(keep, exist_ok=True)
    lock = _lock(keep)
    if lock is None:
        return               # another watcher is at it
    log = print if forever else _file_log(keep)
    try:
        w = Watcher(game, log=log, clock=clock)
        log('watching %s' % ', '.join(reports_dirs(game)))
        started = clock()
        seen_game = False
        gone_at = None
        next_check = 0.0
        while True:
            w.step()
            now = clock()
            if not forever and now >= next_check:
                next_check = now + GAME_CHECK
                if running():
                    if not seen_game:
                        log('the game is running')
                    seen_game, gone_at = True, None
                elif not seen_game:
                    if now - started > START_WAIT:
                        log('the game did not start; done')
                        return
                elif gone_at is None:
                    gone_at = now
                    log('the game has gone; watching %d s more' % AFTER_EXIT)
                elif now - gone_at > AFTER_EXIT:
                    log('done, %d dump(s) kept' % len(w.kept))
                    return
            sleep(POLL)
    finally:
        lock.close()


def main(argv):
    if argv and argv[0].lower().endswith('.dmp'):
        print('\n'.join(read_dump(argv[0])))
        return
    game = argv[0] if argv else os.getcwd()
    try:
        run(game, forever=True)
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main(sys.argv[1:])
