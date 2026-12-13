"""List the newest XVM build in manifest.json if it is newer than the one listed there.

Run: python tools/check_xvm.py [--dry-run]
The GitHub workflow .github/workflows/check-xvm.yml runs it every day, so the launcher offers a
new XVM without anyone listing it by hand. It reads the build page (nightly.modxvm.com, the same
place release.py xvm --url takes its links from) and, for a newer build, calls
release.list_external: download, read the version and the client version from the archive,
write the manifest, commit and push. The launcher installs a build only into the client it is
made for, so a build for a newer game than the one installed just waits there.
"""
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import release  # noqa: E402

PAGE = 'https://nightly.modxvm.com/'
LINK = re.compile(r'https://nightly\.modxvm\.com/download/master/'
                  r'xvm_(\d+)\.(\d+)\.(\d+)_(\d+)_master_[0-9a-f]+\.zip')


def version_key(v):
    return tuple(int(x) for x in v.split('.'))


def newest_build():
    """(version, url) of the newest master build on the page, or None."""
    req = urllib.request.Request(PAGE, headers={'User-Agent': 'tanki-mods-release'})
    with urllib.request.urlopen(req, timeout=60) as r:
        html = r.read().decode('utf-8', 'replace')
    builds = [('.'.join(m.groups()), m.group(0)) for m in LINK.finditer(html)]
    return max(builds, key=lambda b: version_key(b[0])) if builds else None


def main():
    dry = '--dry-run' in sys.argv
    found = newest_build()
    if found is None:
        raise SystemExit('no XVM build link on %s: the page changed?' % PAGE)
    version, url = found
    listed = release.load_manifest()['mods'].get('xvm', {}).get('version', '0')
    print('newest build', version, 'listed', listed)
    if version_key(version) <= version_key(listed):
        print('up to date')
        return
    if dry:
        print('would list', url)
        return
    release.list_external('xvm', url)


if __name__ == '__main__':
    main()
