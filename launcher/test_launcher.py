# -*- coding: utf-8 -*-
"""Install logic of the launcher on a fake game folder, downloads from file:// URLs.

Run: python launcher\\test_launcher.py
"""
import hashlib
import os
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tanki_mods_launcher as L  # noqa: E402

PATHS_XML = """<root><Paths>
  <Path cacheSubdirs="true">./res_mods/1.46.0.0</Path>
  <Path mask="*.mtmod" mode="recursive" root="res">./mods/1.46.0.0</Path>
  <Path>./res</Path>
</Paths></root>"""


def make_file(path, data):
    with open(path, 'wb') as f:
        f.write(data)
    return {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
            'url': pathlib.Path(path).as_uri(), 'file': os.path.basename(path)}


def crash_watch_test(tmp):
    """A report appears in win64/Reports, grows, is deleted: its copy stays in crash_dumps."""
    import crash_watch as W
    game = os.path.join(tmp, 'crash_game')
    report = os.path.join(game, 'win64', 'Reports', 'abc123')
    os.makedirs(report)
    t = [2000000000.0]
    events = []      # what happens at which look: the crash handler's doing
    def clock():
        return t[0]
    def sleep(dt):
        t[0] += dt
        look = round((t[0] - 2000000000.0) / W.POLL)
        if look == 10:
            with open(os.path.join(report, 'python.log'), 'w') as f:
                f.write('log')
            with open(os.path.join(report, 'Tanki.dmp'), 'wb') as f:
                f.write(b'MDMP')            # not a whole dump: the reading says so
        elif look == 12:
            with open(os.path.join(report, 'Tanki.dmp'), 'ab') as f:
                f.write(b'\0' * 100)       # still being written
        elif look == 30:
            shutil.rmtree(report)           # uploaded and deleted
        events.append(look)
    running = lambda: t[0] - 2000000000.0 < 5.0  # the game runs 5 s, then crashes
    W.run(game, running=running, sleep=sleep, clock=clock)
    keep = os.path.join(game, 'crash_dumps')
    dirs = [d for d in os.listdir(keep) if os.path.isdir(os.path.join(keep, d))]
    assert len(dirs) == 1 and dirs[0].endswith('_abc123'), dirs
    kept = os.path.join(keep, dirs[0])
    assert sorted(os.listdir(kept)) == ['Tanki.dmp', 'Tanki.dmp.txt', 'python.log'], os.listdir(kept)
    assert os.path.getsize(os.path.join(kept, 'Tanki.dmp')) == 104, 'copied before it was whole'
    assert 'modules outside Windows (0)' in open(os.path.join(kept, 'Tanki.dmp.txt')).read()
    log = open(os.path.join(keep, 'watch.log'), encoding='utf-8').read()
    assert 'the game has gone' in log and 'done, 1 dump(s) kept' in log, log
    # it stopped a minute after the game had gone, not before
    assert W.AFTER_EXIT <= t[0] - 2000000000.0 - 5.0 <= W.AFTER_EXIT + 2 * W.GAME_CHECK, t[0]
    # only the newest KEEP_CRASHES folders stay
    for k in range(7):
        os.makedirs(os.path.join(keep, '2026-01-0%d_00-00-00_x' % (k + 1)))
    W.prune(keep, log=lambda text: None)
    dirs = sorted(d for d in os.listdir(keep) if os.path.isdir(os.path.join(keep, d)))
    assert len(dirs) == W.KEEP_CRASHES and dirs[-1] == kept.split(os.sep)[-1], dirs
    # a game that never starts: it gives up
    t[0] = 2000000000.0
    W.run(game, running=lambda: False, sleep=lambda dt: t.__setitem__(0, t[0] + dt), clock=clock)
    assert W.START_WAIT <= t[0] - 2000000000.0 <= W.START_WAIT + 2 * W.GAME_CHECK, t[0]


def main():
    tmp = tempfile.mkdtemp(prefix='launcher_test_')
    try:
        game = os.path.join(tmp, u'Танки')   # a Cyrillic game folder, like a friend's
        os.makedirs(os.path.join(game, 'mods', '1.46.0.0'))
        with open(os.path.join(game, 'paths.xml'), 'w') as f:
            f.write(PATHS_XML)
        open(os.path.join(game, 'Tanki.exe'), 'w').close()
        assert L.is_game_dir(game)
        mods_dir = os.path.join(game, 'mods', '1.46.0.0')
        # an older penmap installed by hand from a zip, and someone else's mod
        open(os.path.join(mods_dir, 'penmap_0.4.4.mtmod'), 'w').close()
        open(os.path.join(mods_dir, 'penmap_extra_other.mtmod'), 'w').close()
        open(os.path.join(mods_dir, 'xvm.mtmod'), 'w').close()

        src = os.path.join(tmp, 'release')
        os.makedirs(src)
        penmap = make_file(os.path.join(src, 'penmap_0.5.3.mtmod'), b'P' * 100000)
        ranks = make_file(os.path.join(src, 'nearyou_ranks_0.3.0.mtmod'), b'R' * 5000)
        penmap.update(name='Карта пробития', version='0.5.3', description='',
                      dirs=['res_mods/{client}/mods/penmap_cache'])
        ranks.update(name='Ранги', version='0.3.0', description='', dirs=[])
        manifest = {'schema': 1, 'mods': {'penmap': penmap, 'nearyou_ranks': ranks}}
        log, progress = [], []

        L.apply_changes(game, manifest, {'penmap': True, 'nearyou_ranks': True},
                        log.append, lambda *a: progress.append(a))
        files = sorted(os.listdir(mods_dir))
        assert files == ['nearyou_ranks_0.3.0.mtmod', 'penmap_0.5.3.mtmod', 'penmap_extra_other.mtmod',
                         'xvm.mtmod'], files   # other mods with a similar name stay
        assert os.path.isdir(os.path.join(game, 'res_mods', '1.46.0.0', 'mods', 'penmap_cache'))
        state = L.load_json(L.installed_path(game), {})
        assert state['penmap']['version'] == '0.5.3' and progress[-1][1] == progress[-1][2]

        # nothing to download when up to date; unchecked mods are removed
        del log[:]
        L.apply_changes(game, manifest, {'penmap': True, 'nearyou_ranks': False}, log.append,
                        lambda *a: None)
        assert not any(u'Скачиваю' in m for m in log), log
        assert sorted(os.listdir(mods_dir)) == ['penmap_0.5.3.mtmod', 'penmap_extra_other.mtmod', 'xvm.mtmod']
        assert 'nearyou_ranks' not in L.load_json(L.installed_path(game), {})

        # a file put there by hand with the same content is kept, not downloaded again
        os.remove(L.installed_path(game))
        del log[:]
        L.apply_changes(game, manifest, {'penmap': True, 'nearyou_ranks': False}, log.append,
                        lambda *a: None)
        assert not any(u'Скачиваю' in m for m in log), log

        # a broken download leaves the installed version and no partial file
        broken = dict(penmap, version='0.5.4', file='penmap_0.5.4.mtmod', sha256='0' * 64)
        try:
            L.apply_changes(game, {'mods': {'penmap': broken}}, {'penmap': True}, log.append,
                            lambda *a: None)
        except RuntimeError:
            pass
        else:
            raise AssertionError('bad checksum accepted')
        assert sorted(os.listdir(mods_dir)) == ['penmap_0.5.3.mtmod', 'penmap_extra_other.mtmod', 'xvm.mtmod']

        # penmap's data is a hidden package: it comes with penmap and is not downloaded again
        # when only the code changes
        data = make_file(os.path.join(src, 'penmap_data_1.mtmod'), b'D' * 300000)
        data.update(name='Карта пробития — данные', version='1', description='', dirs=[],
                    hidden=True)
        code = make_file(os.path.join(src, 'penmap_0.8.0.mtmod'), b'C' * 1000)
        code.update(penmap, **code)
        code.update(version='0.8.0', requires=['penmap_data'])
        split = {'schema': 1, 'mods': {'penmap': code, 'penmap_data': data}}
        assert L.with_requirements(split, {'penmap': True}) == {'penmap': True, 'penmap_data': True}
        assert L.with_requirements(split, {'penmap': False, 'penmap_data': True}) == \
            {'penmap': False, 'penmap_data': False}
        del log[:]
        L.apply_changes(game, split, {'penmap': True}, log.append, lambda *a: None)
        assert sorted(os.listdir(mods_dir)) == ['penmap_0.8.0.mtmod', 'penmap_data_1.mtmod',
                                                'penmap_extra_other.mtmod', 'xvm.mtmod']
        code2 = make_file(os.path.join(src, 'penmap_0.8.1.mtmod'), b'c' * 1000)
        code2.update(dict(code, **code2), version='0.8.1')
        split['mods']['penmap'] = code2
        del log[:]
        L.apply_changes(game, split, {'penmap': True}, log.append, lambda *a: None)
        assert [m for m in log if u'Скачиваю' in m] == [u'Скачиваю Карта пробития 0.8.1…'], log
        assert sorted(os.listdir(mods_dir)) == ['penmap_0.8.1.mtmod', 'penmap_data_1.mtmod',
                                                'penmap_extra_other.mtmod', 'xvm.mtmod']
        L.apply_changes(game, split, {'penmap': False}, log.append, lambda *a: None)
        assert sorted(os.listdir(mods_dir)) == ['penmap_extra_other.mtmod', 'xvm.mtmod']
        state = L.load_json(L.installed_path(game), {})
        assert 'penmap' not in state and 'penmap_data' not in state, state
        L.apply_changes(game, manifest, {'penmap': True}, log.append, lambda *a: None)

        # "Играть" starts Tanki.exe from the game folder, like the Game Center
        started = []
        os.environ['_PYI_APPLICATION_HOME_DIR'] = 'C:/Temp/_MEI123'   # what a frozen launcher has
        exe = L.start_game(game, popen=lambda args, cwd, env, close_fds: started.append((args, cwd, env)))
        assert started[0][:2] == ([os.path.join(game, 'Tanki.exe')], game) and exe.endswith('Tanki.exe')
        assert not any(k.startswith('_PYI') for k in started[0][2]), 'launcher env leaked into the game'
        del os.environ['_PYI_APPLICATION_HOME_DIR']

        # ... and the crash watcher beside it: the launcher again with --watch-crashes
        spawned = []
        L.start_crash_watch(game, popen=lambda args, **kw: spawned.append((args, kw)))
        args, kw = spawned[0]
        assert args[-2:] == ['--watch-crashes', game] and kw['cwd'] == game, spawned
        assert args[-3].endswith('tanki_mods_launcher.py'), args
        crash_watch_test(tmp)

        # self-update: the running exe goes aside as .old, the new one takes its place
        own = os.path.join(tmp, 'tanki-mods-launcher.exe')
        with open(own, 'wb') as f:
            f.write(b'old')
        with open(own + '.new', 'wb') as f:
            f.write(b'new')
        L.replace_exe(own, own + '.new')
        assert open(own, 'rb').read() == b'new' and open(own + '.old', 'rb').read() == b'old'
        L.remove_old_exe(own)
        assert not os.path.exists(own + '.old') and not os.path.exists(own + '.new')

        # installing itself: a copy in %LOCALAPPDATA%/Programs/tanki-mods and a desktop shortcut
        os.environ['LOCALAPPDATA'] = os.path.join(tmp, 'local')
        os.environ['TANKI_MODS_DESKTOP'] = desktop = os.path.join(tmp, 'desktop')
        os.makedirs(desktop)
        target = L.install_self(own)
        assert L.same_path(target, os.path.join(tmp, 'local', 'Programs', 'tanki-mods', L.EXE_NAME))
        assert open(target, 'rb').read() == b'new'
        lnk = os.path.join(desktop, L.SHORTCUT_NAME)
        assert os.path.isfile(lnk) and os.path.getsize(lnk) > 0, os.listdir(desktop)
        L.install_self(own)   # again over an existing copy
        assert open(target, 'rb').read() == b'new'

        # a third-party mod from its official archive: XVM's layout, lesta/mods/<v>/...
        import zipfile
        xvm_zip = os.path.join(src, 'xvm.zip')
        with zipfile.ZipFile(xvm_zip, 'w') as z:
            z.writestr('lesta/mods/1.45.0.0/com.modxvm.xvm_14.0.0.0004.mtmod', b'xvm4')
            z.writestr('lesta/mods/1.45.0.0/net.openwg/net.openwg.common_2.8.5.0000.mtmod', b'owg5')
            z.writestr('lesta/res_mods/configs/xvm/default/carousel.xc', b'new default')
            z.writestr('lesta/res_mods/configs/xvm/xvm.xc.sample', b'sample')
            z.writestr('lesta/res_mods/mods/shared_resources/xvm/l10n/ru.xc', b'ru')
            z.writestr('lesta/../evil.txt', b'outside')
            z.writestr('wg/mods/2.4.1.1/com.modxvm.xvm_14.0.0.0004.mtmod', b'wg build')
        with open(xvm_zip, 'rb') as f:
            data = f.read()
        xvm = {'kind': 'zip', 'zip_root': 'lesta', 'package': 'com.modxvm.xvm', 'name': 'XVM',
               'version': '14.0.0.0004', 'description': '', 'url': pathlib.Path(xvm_zip).as_uri(),
               'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        os.makedirs(os.path.join(mods_dir, 'net.openwg'))
        for rel in ('com.modxvm.xvm_14.0.0.0001.mtmod', 'net.openwg/net.openwg.common_2.8.4.0000.mtmod',
                    'wotstat.positions_2.1.1.mtmod', 'wotstat.positions_2.1.3.mtmod'):
            open(os.path.join(mods_dir, rel), 'w').close()
        cfg = os.path.join(game, 'res_mods', 'configs', 'xvm')
        os.makedirs(os.path.join(cfg, 'default'))
        with open(os.path.join(cfg, 'xvm.xc'), 'w') as f:
            f.write('my boot file')
        assert L.package_version(mods_dir, 'com.modxvm.xvm') == '14.0.0.0001'
        del log[:]
        L.apply_changes(game, {'mods': {'xvm': xvm}}, {'xvm': True}, log.append, lambda *a: None)
        assert L.package_version(mods_dir, 'com.modxvm.xvm') == '14.0.0.0004'
        assert open(os.path.join(mods_dir, 'com.modxvm.xvm_14.0.0.0004.mtmod'), 'rb').read() == b'xvm4'
        names = sorted(os.listdir(mods_dir))
        assert 'com.modxvm.xvm_14.0.0.0001.mtmod' not in names, names   # moved aside with the update
        assert os.listdir(os.path.join(mods_dir, 'net.openwg')) == ['net.openwg.common_2.8.5.0000.mtmod']
        assert 'wotstat.positions_2.1.1.mtmod' in names, 'not the archive own: only with clean_old'
        assert open(os.path.join(cfg, 'xvm.xc')).read() == 'my boot file'
        assert open(os.path.join(cfg, 'default', 'carousel.xc'), 'rb').read() == b'new default'
        assert not os.path.exists(os.path.join(tmp, 'evil.txt')) and not os.path.exists(os.path.join(game, '..', 'evil.txt'))
        aside = os.path.join(game, 'mods', 'configs', 'tanki-mods', 'old_versions')
        moved = [os.path.join(d, f) for d, _, fs in os.walk(aside) for f in fs]
        assert len(moved) == 2, moved
        # installed: nothing downloaded again; unchecked: left in place
        del log[:]
        L.apply_changes(game, {'mods': {'xvm': xvm}}, {'xvm': True}, log.append, lambda *a: None)
        assert not log, log
        L.apply_changes(game, {'mods': {'xvm': xvm}}, {'xvm': False}, log.append, lambda *a: None)
        assert L.package_version(mods_dir, 'com.modxvm.xvm') == '14.0.0.0004'
        # cleaning old versions of any mod
        L.apply_changes(game, {'mods': {}}, {}, log.append, lambda *a: None, clean_old=True)
        names = sorted(os.listdir(mods_dir))
        assert 'wotstat.positions_2.1.1.mtmod' not in names and 'wotstat.positions_2.1.3.mtmod' in names

        # the storage of moved-aside versions: folders older than OLD_KEEP_DAYS go on a clean-up,
        # the newest one stays whatever its age; a folder not named <time> is judged by its mtime
        aside = os.path.join(game, 'mods', 'configs', 'tanki-mods', 'old_versions')
        for stamp in ('2001-01-01_00-00-00', '2010-06-01_00-00-00'):
            os.makedirs(os.path.join(aside, stamp))
            open(os.path.join(aside, stamp, 'a.mtmod'), 'wb').write(b'x' * 2048)
        os.makedirs(os.path.join(aside, 'junk'))
        open(os.path.join(aside, 'junk', 'b.mtmod'), 'wb').write(b'y' * 1024)
        del log[:]
        L.prune_old(game, log.append)
        kept = sorted(os.listdir(aside))
        assert '2001-01-01_00-00-00' not in kept and '2010-06-01_00-00-00' not in kept, kept
        assert 'junk' in kept, kept
        # the button empties everything
        count, freed = L.empty_aside(game, log.append)
        assert count == 2 and freed == 1024, (count, freed)
        assert os.listdir(aside) == []
        # the newest is kept whatever its age: a single folder survives a prune
        os.makedirs(os.path.join(aside, '1999-01-01_00-00-00'))
        open(os.path.join(aside, '1999-01-01_00-00-00', 'c.mtmod'), 'wb').write(b'z')
        L.prune_old(game, log.append)
        assert os.listdir(aside) == ['1999-01-01_00-00-00']

        # ---- the game is updated: a new client version, a new and empty mods folder ----
        with open(os.path.join(game, 'paths.xml'), 'w') as f:
            f.write(PATHS_XML.replace('1.46.0.0', '1.47.0.0'))
        new_dir = os.path.join(game, 'mods', '1.47.0.0')
        state = L.load_json(L.installed_path(game), {})
        assert state['penmap']['version'] == '0.5.3'
        assert L.installed_version(state, new_dir, 'penmap') is None, \
            'installed.json alone must not say installed: the new folder is empty'
        assert L.installed_version(state, mods_dir, 'penmap') == '0.5.3'
        # our mods: the same file is taken from the old client's folder, not downloaded again
        offline = dict(penmap, url=pathlib.Path(os.path.join(tmp, 'gone.mtmod')).as_uri())
        del log[:]
        L.apply_changes(game, {'mods': {'penmap': offline}}, {'penmap': True}, log.append,
                        lambda *a: None)
        assert os.path.isfile(os.path.join(new_dir, 'penmap_0.5.3.mtmod'))
        assert any(u'взят из папки игры 1.46.0.0' in m for m in log), log
        assert not any(u'Скачиваю' in m for m in log), log
        state = L.load_json(L.installed_path(game), {})
        assert state['_client'] == '1.47.0.0'
        assert L.installed_version(state, new_dir, 'penmap') == '0.5.3'
        # a third-party archive made for the old client is not put into the new one (XVM for
        # 1.46 in 1.47 takes the game down) ...
        del log[:]
        L.apply_changes(game, {'mods': {'xvm': dict(xvm, client='1.46.0.0')}}, {'xvm': True},
                        log.append, lambda *a: None)
        assert L.package_version(new_dir, 'com.modxvm.xvm') is None
        assert any(u'не ставлю' in m for m in log), log
        # ... one made for it is, and one of unknown client too
        assert L.fits_client(xvm, '1.47.0.0') and not L.fits_client(dict(xvm, client='1.46.0.0'),
                                                                    '1.47.0.0')
        L.apply_changes(game, {'mods': {'xvm': dict(xvm, client='1.47.0.0')}}, {'xvm': True},
                        log.append, lambda *a: None)
        assert L.package_version(new_dir, 'com.modxvm.xvm') == '14.0.0.0004'

        # a library other mods use, from its author's release page: a package id with dots,
        # an older copy put there by hand is replaced
        open(os.path.join(new_dir, 'izeberg.modssettingsapi_1.7.0.mtmod'), 'w').close()
        lib = make_file(os.path.join(src, 'izeberg.modssettingsapi_1.7.1.mtmod'), b'L' * 500)
        lib.update(name='ModsSettingsAPI', version='1.7.1', description='', dirs=[], library=True,
                   source='github.com/IzeBerg/modssettingsapi')
        state = L.load_json(L.installed_path(game), {})
        assert L.installed_version(state, new_dir, 'izeberg.modssettingsapi') == '1.7.0'
        L.apply_changes(game, {'mods': {'izeberg.modssettingsapi': lib}},
                        {'izeberg.modssettingsapi': True}, log.append, lambda *a: None)
        assert L.files_of(new_dir, 'izeberg.modssettingsapi') == ['izeberg.modssettingsapi_1.7.1.mtmod']
        state = L.load_json(L.installed_path(game), {})
        assert L.installed_version(state, new_dir, 'izeberg.modssettingsapi') == '1.7.1'
        print('ok')
    finally:
        shutil.rmtree(tmp)


if __name__ == '__main__':
    main()
