# -*- coding: utf-8 -*-
"""Part 'native' of the offline test of mod_heatmap (see run_offline.py, which runs all the parts
at once). The native helpers: loading them, going on without them, the probe."""
import os
TESTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
execfile(os.path.join(TESTS_DIR, 'harness.py'))

HOST_PYD = os.path.join(TESTS_DIR, '..', 'build', 'native', 'host', 'heatmap_native.pyd')
lines = []
real_log = hm.log
hm.log = lambda *a: (lines.append(' '.join(str(x) for x in a)), real_log(*a))


def fresh():
    del lines[:]
    return hm.Native(g)


check(hm.DEFAULTS['native'] is False and g.cfg['native'] is False,
      'native helpers are off by default')
del g.cfg['native']
n = fresh()
check(n.load() is None and any('off in the settings' in l for l in lines),
      'missing native flag skips loading')
n.module = type('Stub', (object,), {'pass_new': None})()
check(n.pass_module() is None, 'missing native flag disables C passes')
g.cfg['native'] = True

# no helpers in the package: the mod goes on without them
n = fresh()
check(n.load() is None and n.tried and any('no mods/heatmap/heatmap_native.pyd' in l for l in lines),
      'nothing in the package: no native, said so')
check(g.native.module is None, 'the battle started without them (the tests have no package)')
frames(30)
check(STATE.callbacks, 'and the mod runs')

# off in the settings
g.cfg['native'] = False
n = fresh()
check(n.load() is None and any('off in the settings' in l for l in lines), 'native: false: not loaded')
g.cfg['native'] = True

# a broken file: an import error, logged, no harm
FILES[hm.NATIVE_PACKAGED] = b'MZ this is no library'
n = fresh()
check(n.load() is None and any('not loaded' in l for l in lines),
      'a broken library: not loaded, the mod goes on (%r)' % lines[-1:])

if os.path.isfile(HOST_PYD):
    FILES[hm.NATIVE_PACKAGED] = open(HOST_PYD, 'rb').read()
    n = fresh()
    module = n.load()
    check(module is not None and module.version() == 2, 'the helpers load (built for this Python)')
    written = [os.path.join(d, f) for d, _, fs in os.walk(os.path.join(ROOT, 'mods', 'temp', 'heatmap'))
               for f in fs if f == 'heatmap_native.pyd']
    check(len([w for w in written if open(w, 'rb').read() == FILES[hm.NATIVE_PACKAGED]]) == 1,
          'written to mods/temp/heatmap/<hash>/ first, a folder for every build')
    check(n.load() is module and len([l for l in lines if 'loaded from' in l]) == 1,
          'loaded once a game session')
    # the probe: when the player's vehicle is in the world
    n.probe(STATE.player)
    check(not n.probed, 'no vehicle yet: the probe waits')
    me = Vehicle(1, 1, (0.0, 0.0, 0.0), 0.0)
    ENTITIES[me.id] = me
    calls = me.appearance.collisions.calls
    n.probe(STATE.player)
    probe = [l for l in lines if l.startswith('native probe:')]
    print('     ' + (probe[0] if probe else 'no probe line'))
    check(n.probed and probe and me.appearance.collisions.calls == calls + 2 * hm.NATIVE_PROBE_CALLS,
          'the probe times the collision call from C and from Python and logs it')
    n.probe(STATE.player)
    check(len([l for l in lines if l.startswith('native probe:')]) == 1, 'once')
    check(module.call_cost(max, [1, 2], 3) >= 0.0, 'call_cost takes any sequence of arguments')
    try:
        module.call_cost(5, (), 1)
        raise AssertionError('no error')
    except TypeError:
        check(True, 'call_cost of something not callable: TypeError')
    del ENTITIES[me.id]
else:
    print('     no %s: python native/build_native.py builds it' % HOST_PYD)
hm.log = real_log
finish()
