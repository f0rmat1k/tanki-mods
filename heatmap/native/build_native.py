"""Build heatmap_native.pyd twice from native/heatmap_native.c (Python 3 script, MinGW-w64 gcc).

    python native/build_native.py

build/native/game/heatmap_native.pyd  links to the bridge python27.dll the game loads (OpenWG's,
                                      from XFW.Native: its exports, read from the OpenWG package
                                      in the game folder, make the import library)
build/native/host/heatmap_native.pyd  links to C:\\Python27's python27, for the offline tests
"""
import glob
import os
import re
import struct
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
SOURCE = os.path.join(HERE, 'heatmap_native.c')
OUT = os.path.join(MOD, 'build', 'native')
PY27 = r'C:\Python27'
GAME = r'E:\Tanki'
BRIDGE_IN_PACKAGE = 'res/mods/openwg_packages/openwg_native/native_lesta/python27.dll'
FLAGS = ['-O2', '-shared', '-s', '-static-libgcc', '-DMS_WIN64', '-Wall',
         '-I', os.path.join(PY27, 'include')]


def pe_exports(data):
    """Names a PE file (bytes) exports."""
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    nsec = struct.unpack_from('<H', data, pe + 6)[0]
    opt = pe + 24
    magic = struct.unpack_from('<H', data, opt)[0]
    exp_rva = struct.unpack_from('<I', data, opt + (112 if magic == 0x20b else 96))[0]
    sh = opt + struct.unpack_from('<H', data, pe + 20)[0]
    secs = [struct.unpack_from('<8sIIII', data, sh + i * 40)[1:] for i in range(nsec)]

    def off(rva):
        for vsz, va, rsz, raw in secs:
            if va <= rva < va + max(vsz, rsz):
                return rva - va + raw
        raise ValueError('rva %x outside the sections' % rva)
    e = off(exp_rva)
    count, names_rva = struct.unpack_from('<I', data, e + 24)[0], struct.unpack_from('<I', data, e + 32)[0]
    out = []
    for i in range(count):
        o = off(struct.unpack_from('<I', data, off(names_rva) + 4 * i)[0])
        out.append(data[o:data.index(b'\0', o)].decode())
    return out


def bridge():
    """The bridge python27.dll of the newest OpenWG package in the game folder."""
    found = sorted(glob.glob(os.path.join(GAME, 'mods', '*', 'net.openwg', 'net.openwg.common_*.mtmod')))
    for path in reversed(found):
        with zipfile.ZipFile(path) as z:
            if BRIDGE_IN_PACKAGE in z.namelist():
                return path, z.read(BRIDGE_IN_PACKAGE)
    raise SystemExit('no OpenWG package with %s under %s\\mods: install XVM' % (BRIDGE_IN_PACKAGE, GAME))


def gcc(args):
    print('gcc', ' '.join(args))
    subprocess.check_call(['gcc'] + args)


def main():
    game_dir, host_dir = os.path.join(OUT, 'game'), os.path.join(OUT, 'host')
    os.makedirs(game_dir, exist_ok=True)
    os.makedirs(host_dir, exist_ok=True)
    package, dll = bridge()
    names = pe_exports(dll)
    print('bridge: %d exports, from %s' % (len(names), package))
    deffile = os.path.join(game_dir, 'python27.def')
    with open(deffile, 'w') as f:
        f.write('LIBRARY python27.dll\nEXPORTS\n')
        for n in names:
            f.write('    %s\n' % n)
    implib = os.path.join(game_dir, 'libpython27_bridge.a')
    subprocess.check_call(['dlltool', '-d', deffile, '-l', implib, '-D', 'python27.dll'])
    gcc(FLAGS + ['-o', os.path.join(game_dir, 'heatmap_native.pyd'), SOURCE, implib])
    gcc(FLAGS + ['-o', os.path.join(host_dir, 'heatmap_native.pyd'), SOURCE,
                 '-L', os.path.join(PY27, 'libs'), '-lpython27'])
    # what the game build needs from outside: the bridge, and nothing of gcc's own
    dump = subprocess.check_output(['objdump', '-p', os.path.join(game_dir, 'heatmap_native.pyd')])
    needs = sorted(set(m.decode().lower() for m in re.findall(rb'DLL Name: (\S+)', dump)))
    print('game build needs:', ', '.join(needs))
    bad = [n for n in needs if 'gcc' in n or 'stdc++' in n or 'winpthread' in n]
    if bad:
        raise SystemExit('the game build needs MinGW runtime DLLs: %s' % bad)


if __name__ == '__main__':
    main()
