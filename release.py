"""Publish a built mod as a GitHub release and list it in manifest.json for the launcher.

Usage: python release.py <mod> [--notes "what is new"]
       python release.py launcher           (after launcher/build.py)
       python release.py xvm --url <the archive link from modxvm.com's download page>
       python release.py <library id> --url <the .mtmod link from its release page>
                                         (izeberg.modssettingsapi, net.openwg.gameface)
The mod must be built first (see its README). Uses the gh CLI and, on Windows, an optional
user-encrypted release profile in .git/tanki-release.dpapi.
The release is tagged <mod>-v<version>; the mod's folder and manifest.json are committed and
pushed, and the launcher reads the manifest from the main branch.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = 'f0rmat1k/tanki-mods'
MANIFEST = os.path.join(HERE, 'manifest.json')
PROFILE = os.path.join(HERE, '.git', 'tanki-release.dpapi')
GITHUB_URL = 'https://github.com/%s.git' % REPO
GH_WINDOWS = r'C:\Program Files\GitHub CLI\gh.exe'

# id -> where the version and the built file are, and what the launcher shows
MODS = {
    'penmap': {
        'version_file': 'penmap/mod/mod_penmap.py',
        'built': 'penmap/build/penmap_{version}.mtmod',
        'name': u'Карта пробития',
        'description': u'Схема брони цели, раскрашенная под ваш снаряд, и шпаргалка по своему '
                       u'танку перед боем. Ctrl+Shift+P — настройки в ангаре',
        # paths.xml mounts res_mods with cacheSubdirs: the picture folder must exist before start
        'dirs': ['res_mods/{client}/mods/penmap_cache'],
        'requires': ['penmap_data'],
    },
    # penmap's vehicle data in its own package: re-released only after a re-export, so a code fix
    # does not download it again; launchers since 1.5.0 install it with penmap and do not list it
    'penmap_data': {
        'version_file': 'penmap/data_version.py',
        'built': 'penmap/build/penmap_data_{version}.mtmod',
        'name': u'Карта пробития — данные',
        'description': u'Данные брони танков для «Карты пробития». Нужны вместе с ней',
        'dirs': [],
        'hidden': True,
    },
    'heatmap': {
        'version_file': 'heatmap/mod/mod_heatmap.py',
        'built': 'heatmap/build/heatmap_{version}.mtmod',
        'name': u'Тепловая карта пробития',
        'description': u'В бою поверх танка под прицелом — цветная сетка: где ваш снаряд пробивает, '
                       u'где на грани, где нет и где рикошет. Над врагами, которые сейчас '
                       u'пробивают вас, — «!»: зелёный — обычным снарядом, жёлтый — только '
                       u'голдой. Над барабанными — сколько осталось в барабане, по замеченным выстрелам (фиолетовое — у дозарядки, бледное — догадка). Светофор над панелью снарядов: засветят ли при выстреле, с учётом кустов на карте, и над ним — сколько врагов сейчас на линии огня. '
                       u'В отсчёте — карта пробития своего танка, вид спереди, в стороне от прицела. '
                       u'Ctrl+Shift+G — настройки, Ctrl+Shift+H — вкл/выкл',
        'dirs': ['res_mods/{client}/mods/heatmap_cache'],
    },
    'nearyou_ranks': {
        'version_file': 'nearyou_ranks/mod/mod_nearyou.py',
        'built': 'nearyou_ranks/build/nearyou_ranks_{version}.mtmod',
        'name': u'Ранги Near_You',
        'description': u'Ранг и сложность танка из тир-листа Near_You в карусели ангара; '
                       u'фильтр в поиске: #S, #A+, #лёгкий',
        'dirs': [],
    },
    'gun_marks': {
        'version_file': 'gun_marks/mod/mod_gun_marks.py',
        'built': 'gun_marks/build/gun_marks_{version}.mtmod',
        'name': u'Отметки на стволе',
        'description': u'В бою: процент отметки, сколько урона нужно до следующего процента и '
                       u'отметки, урон за бой. Расчёт появляется после двух боёв на танке',
        'dirs': ['res_mods/{client}/mods/gun_marks_cache'],
    },
    'shell_cost': {
        'version_file': 'shell_cost/mod/mod_shell_cost.py',
        'built': 'shell_cost/build/shell_cost_{version}.mtmod',
        'name': u'Серебро на снаряды',
        'description': u'В бою: сколько серебра ушло на выстрелы',
        'dirs': ['res_mods/{client}/mods/shell_cost_cache'],
    },
    'camera_zoom': {
        'version_file': 'camera_zoom/mod/mod_camera_zoom.py',
        'built': 'camera_zoom/build/camera_zoom_{version}.mtmod',
        'name': u'Отдаление камеры',
        'description': u'Камеру от третьего лица можно отодвинуть до 50 м вместо 25',
        'dirs': [],
    },
    'auto_style': {
        'version_file': 'auto_style/mod/mod_auto_style.py',
        'built': 'auto_style/build/auto_style_{version}.mtmod',
        'name': u'Автостиль «Благородный мрамор»',
        'description': u'Выбранный в ангаре танк сам надевает «Благородный мрамор» (золото за '
                       u'победы) последнего открытого уровня; танк, с которого стиль ушёл, '
                       u'получает свой внешний вид обратно. После недельного лимита золота танки '
                       u'со своим стилем или камуфляжем не трогаются',
        'dirs': [],
    },
    'bp_limit': {
        'version_file': 'bp_limit/mod/mod_bp_limit.py',
        'built': 'bp_limit/build/bp_limit_{version}.mtmod',
        'name': u'Лимит очков БП',
        'description': u'В ангаре показывает очки боевого пропуска для выбранного танка: '
                       u'набрано, лимит и сколько осталось',
        'dirs': ['res_mods/{client}/mods/bp_limit_cache'],
    },
    'sniper_zoom': {
        'version_file': 'sniper_zoom/mod/mod_sniper_zoom.py',
        'built': 'sniper_zoom/build/sniper_zoom_{version}.mtmod',
        'name': u'Снайперский зум x50',
        'description': u'Расширяет снайперский прицел: добавляет увеличение x30, x40, x50 '
                       u'к стандартным x2–x25',
        'dirs': [],
    },
    'vegetation': {
        'version_file': 'vegetation/mod/mod_vegetation.py',
        'built': 'vegetation/build/vegetation_{version}.mtmod',
        'name': u'Коллайдеры растительности',
        'description': u'Показывает коллайдеры деревьев и кустов: зелёные — маскируют, '
                       u'жёлтые — частично, красные — нет. F2 — вкл/выкл, F3 — показать/скрыть',
        'dirs': [],
    },
}
# third-party mods: the launcher downloads their official archive, nothing is re-uploaded here
EXTERNAL = {
    'xvm': {
        'name': u'XVM',
        'description': u'Оленемер, расширенные маркеры, карусель и многое другое.',
        'source': u'modxvm.com',
        'page': 'https://modxvm.com/ru/%D1%81%D0%BA%D0%B0%D1%87%D0%B0%D1%82%D1%8C-xvm/',
        'package': 'com.modxvm.xvm',
        'zip_root': 'lesta',     # the archive holds lesta/ and wg/ builds
    },
}
# third-party libraries other mods use: one .mtmod for Мир танков from the author's release page,
# downloaded by the launcher from there like a mod of ours (the key is the package id, the start
# of the file name <id>_<version>.mtmod, which the launcher finds installed copies by)
LIBS = {
    'izeberg.modssettingsapi': {
        'name': u'ModsSettingsAPI',
        'description': u'Окно настроек модов в ангаре (IzeBerg). Нужно многим модам: без него '
                       u'их настройки не открываются',
        'source': u'github.com/IzeBerg/modssettingsapi',
        'page': 'https://github.com/IzeBerg/modssettingsapi/releases',
    },
    'net.openwg.gameface': {
        'name': u'OpenWG Gameface',
        'description': u'Библиотека интерфейса для модов (OpenWG). Нужна модам, которые рисуют '
                       u'свои окна на новом интерфейсе игры',
        'source': u'gitlab.com/openwg/wot.gameface',
        'page': 'https://gitlab.com/openwg/wot.gameface/-/releases',
    },
}
LAUNCHER = {
    'version_file': 'launcher/tanki_mods_launcher.py',
    'built': 'launcher/dist/{version}/tanki-mods-launcher.exe',
}


def version_of(path):
    with open(os.path.join(HERE, path), encoding='utf-8') as f:
        m = re.search(r"^(?:__version__|VERSION) = '([^']+)'", f.read(), re.M)
    if m is None:
        raise SystemExit('no version in ' + path)
    return m.group(1)


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def load_manifest():
    if os.path.isfile(MANIFEST):
        with open(MANIFEST, encoding='utf-8') as f:
            return json.load(f)
    return {'schema': 1, 'mods': {}}


def local_profile():
    return os.name == 'nt' and os.path.isfile(PROFILE)


def release_token():
    """Decrypt only for the current Windows user. No tokens on command lines or in Git config."""
    import ctypes as ct
    from ctypes import wintypes as wt

    class Blob(ct.Structure):
        _fields_ = [('size', wt.DWORD), ('data', ct.c_void_p)]

    with open(PROFILE, 'rb') as f:
        encrypted = f.read()
    buf = ct.create_string_buffer(encrypted)
    src, dst = Blob(len(encrypted), ct.addressof(buf)), Blob()
    unprotect = ct.WinDLL('crypt32', use_last_error=True).CryptUnprotectData
    # CRYPTPROTECT_UI_FORBIDDEN: fail instead of prompting in an unattended release.
    if not unprotect(ct.byref(src), None, None, None, None, 1, ct.byref(dst)):
        raise ct.WinError(ct.get_last_error())
    try:
        return ct.string_at(dst.data, dst.size).decode('ascii')
    finally:
        ct.memset(dst.data, 0, dst.size)
        ct.windll.kernel32.LocalFree(ct.c_void_p(dst.data))


def gh_env():
    if local_profile():
        return dict(os.environ, GH_TOKEN=release_token(), GH_HOST='github.com',
                    GH_PROMPT_DISABLED='1')
    return None


def gh_exe():
    return GH_WINDOWS if local_profile() else 'gh'


def git(*args, **kwargs):
    """Use native Git for Windows when the default git is MSYS2."""
    exe = r'C:\Program Files\Git\cmd\git.exe'
    if not local_profile() or not os.path.isfile(exe):
        exe = 'git'
    return subprocess.run([exe] + list(args), cwd=HERE, check=True, **kwargs)


def push_manifest(dry_run=False):
    flags = ['--dry-run'] if dry_run else []
    if not local_profile():
        return git('push', '-q', *flags)
    # Scope the header to this remote and pass it only to the push process.
    remote = git('remote', 'get-url', '--push', '--all', 'origin',
                 stdout=subprocess.PIPE, text=True).stdout.splitlines()
    if remote != [GITHUB_URL]:
        raise SystemExit('Unexpected origin push URL. Check the release repository.')
    basic = base64.b64encode(('x-access-token:' + release_token()).encode('ascii')).decode('ascii')
    env = dict(os.environ, TANKI_AUTH='Authorization: Basic ' + basic, GIT_TERMINAL_PROMPT='0')
    return git('--config-env=http.%s.extraHeader=TANKI_AUTH' % GITHUB_URL,
               '-c', 'http.followRedirects=false', 'push', '-q', *flags,
               'origin', 'refs/heads/main:refs/heads/main', env=env)


def gh(*args):
    subprocess.check_call([gh_exe()] + list(args), cwd=HERE, env=gh_env())


def publish(tag, title, path, notes):
    exists = subprocess.call([gh_exe(), 'release', 'view', tag, '--repo', REPO],
                             cwd=HERE, env=gh_env(), stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL) == 0
    if exists:
        gh('release', 'upload', tag, path, '--clobber', '--repo', REPO)
    else:
        gh('release', 'create', tag, path, '--repo', REPO, '--title', title, '--notes', notes)
    return 'https://github.com/%s/releases/download/%s/%s' % (REPO, tag, os.path.basename(path))


def commit_code(folder, message):
    """Commit the mod's folder as it is released (new files too, what .gitignore lets in): the
    released code is in git together with its manifest entry. Nothing to commit: nothing done."""
    git('add', '-A', '--', folder)
    staged = git('diff', '--cached', '--name-only', '--', folder,
                 stdout=subprocess.PIPE, text=True).stdout.split()
    if staged:
        git('commit', '-q', '-m', message + '\n\nCo-Authored-By: Claude Opus 5.5 '
            '<noreply@anthropic.com>', '--', folder)
        print('committed %d files of %s' % (len(staged), folder))


def save_manifest(manifest, message):
    with open(MANIFEST, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write('\n')
    git('add', 'manifest.json')
    git('commit', '-q', '-m', message, '--only', '--', 'manifest.json')
    push_manifest()


def list_external(mod_id, url):
    """Download a third-party archive, read its version and list it in the manifest."""
    import tempfile
    import urllib.request
    import zipfile
    spec = EXTERNAL[mod_id]
    fd, path = tempfile.mkstemp(suffix='.zip')
    os.close(fd)
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'tanki-mods-release'})
        with urllib.request.urlopen(req, timeout=120) as r, open(path, 'wb') as f:
            f.write(r.read())
        with zipfile.ZipFile(path) as z:
            prefix = spec['zip_root'] + '/mods/'
            pattern = re.compile(r'^%s(\d+(?:\.\d+)+)/(?:.*/)?%s_(\d+(?:\.\d+)*)\.mtmod$'
                                 % (re.escape(prefix), re.escape(spec['package'])))
            found = [m.groups() for m in (pattern.match(n) for n in z.namelist()) if m]
        if not found:
            raise SystemExit('no %s .mtmod under %s<client>/ in the archive'
                             % (spec['package'], prefix))
        # the client version it is made for: the launcher does not put it into another one
        client, version = found[0]
        entry = dict(spec, kind='zip', version=version, client=client, url=url,
                     size=os.path.getsize(path), sha256=sha256(path), file=os.path.basename(url))
    finally:
        os.remove(path)
    manifest = load_manifest()
    manifest['mods'][mod_id] = entry
    save_manifest(manifest, 'List %s %s' % (mod_id, entry['version']))
    print('listed', mod_id, entry['version'], 'for client', entry['client'], entry['size'])


def list_lib(mod_id, url):
    """Download a library's .mtmod from its author's release page and list it in the manifest."""
    import tempfile
    import urllib.request
    import zipfile
    name = url.rstrip('/').rsplit('/', 1)[-1]
    m = re.match(r'^%s_(\d+(?:\.\d+)*)\.mtmod$' % re.escape(mod_id), name, re.I)
    if not m:
        raise SystemExit('the link must end in %s_<version>.mtmod: %s' % (mod_id, name))
    fd, path = tempfile.mkstemp(suffix='.mtmod')
    os.close(fd)
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'tanki-mods-release'})
        with urllib.request.urlopen(req, timeout=120) as r, open(path, 'wb') as f:
            f.write(r.read())
        with zipfile.ZipFile(path) as z:     # a package of the game: a zip with its meta.xml
            if 'meta.xml' not in z.namelist():
                raise SystemExit('%s is not a game package (no meta.xml)' % name)
        entry = dict(LIBS[mod_id], version=m.group(1), url=url, size=os.path.getsize(path),
                     sha256=sha256(path), file=name, dirs=[], library=True)
    finally:
        os.remove(path)
    manifest = load_manifest()
    manifest['mods'][mod_id] = entry
    save_manifest(manifest, 'List %s %s' % (mod_id, entry['version']))
    print('listed', mod_id, entry['version'], entry['size'])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mod', choices=sorted(MODS) + sorted(EXTERNAL) + sorted(LIBS) + ['launcher'])
    ap.add_argument('--notes', default='')
    ap.add_argument('--url', help='third-party mods: the official archive link')
    a = ap.parse_args()
    if local_profile():
        branch = git('branch', '--show-current', stdout=subprocess.PIPE, text=True).stdout.strip()
        if branch != 'main':
            raise SystemExit('Release from the main branch only.')
        push_manifest(dry_run=True)
    if a.mod in EXTERNAL or a.mod in LIBS:
        if not a.url:
            raise SystemExit('--url is needed for %s' % a.mod)
        return (list_external if a.mod in EXTERNAL else list_lib)(a.mod, a.url)
    spec = LAUNCHER if a.mod == 'launcher' else MODS[a.mod]
    version = version_of(spec['version_file'])
    path = os.path.join(HERE, spec['built'].format(version=version))
    if not os.path.isfile(path):
        raise SystemExit('not built: %s' % path)
    tag = '%s-v%s' % (a.mod, version)
    url = publish(tag, '%s %s' % (a.mod, version), path, a.notes or tag)
    # the code of the version goes into git with it (pushed with the manifest below)
    commit_code(spec['version_file'].split('/')[0],
                '%s %s%s' % (a.mod, version, ('\n\n' + a.notes) if a.notes else ''))
    entry = {'version': version, 'url': url, 'file': os.path.basename(path),
             'size': os.path.getsize(path), 'sha256': sha256(path)}
    manifest = load_manifest()
    if a.mod == 'launcher':
        entry['page'] = 'https://github.com/%s/releases/tag/%s' % (REPO, tag)
        manifest['launcher'] = entry
    else:
        entry.update(name=spec['name'], description=spec['description'], dirs=spec['dirs'])
        for key in ('requires', 'hidden'):
            if key in spec:
                entry[key] = spec[key]
        manifest['mods'][a.mod] = entry
    save_manifest(manifest, 'Release %s' % tag)
    print('released', tag, url)


if __name__ == '__main__':
    main()
