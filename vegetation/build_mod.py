"""Build vegetation mod into an .mtmod.

Extracts native files from the source .mtmod archive, compiles
the Python sources with Python 2.7, and packages everything.

Usage:
    python build_mod.py [--install]
"""
import argparse
import glob
import os
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'penmap'))
import build_mod as bm  # compile27, game_mods_dir

MOD_ID = 'vegetation'
MOD_NAME = 'Vegetation'
MOD_DESCRIPTION = 'Vegetation collision viewer'
ORIGINAL_MTMOD = os.path.join(os.path.expanduser('~'), 'Downloads',
                              'wotstat.vegetation_1.0.1.mtmod')

META = """\
<root>
\t<id>%s</id>
\t<version>%s</version>
\t<name>%s</name>
\t<description>%s</description>
</root>
"""

# (source path in original .mtmod, destination path in our .mtmod)
NATIVE_FILES = [
    ('res/mods/wotstat-vegetation-pyd/native/wotstat_vegetation_native.pyd',
     'res/mods/vegetation/native/vegetation_native.pyd'),
    ('res/mods/wotstat-vegetation-pyd/native/python27.dll',
     'res/mods/vegetation/native/veg_py27.dll'),
    ('res/mods/wotstat-vegetation-pyd/textures/green.dds',
     'res/mods/vegetation/textures/green.dds'),
    ('res/mods/wotstat-vegetation-pyd/textures/red.dds',
     'res/mods/vegetation/textures/red.dds'),
    ('res/mods/wotstat-vegetation-pyd/textures/yellow.dds',
     'res/mods/vegetation/textures/yellow.dds'),
    ('res/mods/wotstat-vegetation-pyd/licenses/XFW.Native-LICENSE.md',
     'res/mods/vegetation/licenses/XFW.Native-LICENSE.md'),
]


def version():
    with open(os.path.join(HERE, 'mod', 'mod_vegetation.py')) as f:
        for line in f:
            if 'VERSION' in line and '=' in line and not line.strip().startswith('#'):
                return line.split("'")[1]
    raise SystemExit('VERSION not found')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--install', action='store_true')
    ap.add_argument('--source', default=ORIGINAL_MTMOD,
                    help='path to the original .mtmod with native files')
    a = ap.parse_args()

    ver = version()
    build_dir = os.path.join(HERE, 'build')
    pyc_dir = os.path.join(build_dir, 'pyc')
    os.makedirs(pyc_dir, exist_ok=True)

    if not os.path.isfile(a.source):
        sys.exit('Original .mtmod not found: ' + a.source)

    target = os.path.join(build_dir, '%s_%s.mtmod' % (MOD_ID, ver))

    with zipfile.ZipFile(a.source, 'r') as src, \
         zipfile.ZipFile(target, 'w', zipfile.ZIP_STORED) as dst:

        dst.writestr('meta.xml', META % (MOD_ID, ver, MOD_NAME, MOD_DESCRIPTION))

        for src_path, dst_path in NATIVE_FILES:
            payload = src.read(src_path)
            if dst_path.endswith('.pyd'):
                payload = payload.replace(b'python27.dll\x00', b'veg_py27.dll\x00')
            dst.writestr(dst_path, payload)

        mod_dir = os.path.join(HERE, 'mod')
        py_base = 'scripts/client/gui/mods/'

        entry = os.path.join(mod_dir, 'mod_vegetation.py')
        entry_pyc = os.path.join(pyc_dir, 'mod_vegetation.pyc')
        bm.compile27(entry, entry_pyc, py_base + 'mod_vegetation.py')
        dst.write(entry_pyc, 'res/' + py_base + 'mod_vegetation.pyc')

        pkg_dir = os.path.join(mod_dir, 'vegetation_pyd')
        for py in sorted(glob.glob(os.path.join(pkg_dir, '*.py'))):
            name = os.path.basename(py)
            pyc = os.path.join(pyc_dir, name + 'c')
            fake_path = py_base + 'vegetation_pyd/' + name
            bm.compile27(py, pyc, fake_path)
            dst.write(pyc, 'res/' + fake_path + 'c')

        sources = os.path.join(pkg_dir, 'wsv')
        for path in sorted(glob.glob(os.path.join(sources, '**', '*.py'), recursive=True)):
            rel = os.path.relpath(path, pkg_dir).replace(os.sep, '/')
            resource = 'mods/vegetation/python/' + rel
            # Validate source with the same interpreter as the game.
            check = os.path.join(pyc_dir, rel + 'c')
            os.makedirs(os.path.dirname(check), exist_ok=True)
            bm.compile27(path, check, resource)
            dst.write(path, 'res/' + resource)

    size = os.path.getsize(target)
    print('built %s (%d bytes)' % (target, size))

    if a.install:
        mods = bm.game_mods_dir()
        for f in os.listdir(mods):
            if f.startswith(MOD_ID) and f.endswith('.mtmod'):
                os.remove(os.path.join(mods, f))
        shutil.copy(target, mods)
        print('installed into ' + mods)


if __name__ == '__main__':
    main()
