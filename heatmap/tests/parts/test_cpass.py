# -*- coding: utf-8 -*-
"""Part 'cpass' of the offline test of mod_heatmap (see run_offline.py, which runs all the parts
at once). The cells of a pass cast in C (native pass_new / pass_run / pass_result): the very
same codes as the Python loop, slice by slice, under cover, with the target on the move, and
Python again when C fails."""
import os
TESTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
execfile(os.path.join(TESTS_DIR, 'harness.py'))

HOST_PYD = os.path.join(TESTS_DIR, '..', 'build', 'native', 'host', 'heatmap_native.pyd')
if not os.path.isfile(HOST_PYD):
    print('     no %s: python native/build_native.py builds it' % HOST_PYD)
    finish()
    raise SystemExit
FILES[hm.NATIVE_PACKAGED] = open(HOST_PYD, 'rb').read()
STATE.cam = look_at((0.0, 6.0, -12.0), (2.5, 1.5, 22.0))
STATE.target = enemy
battle_with(native=True, quality=8, hide_covered=True, best_point=True)
frames(300)
g.native.tried = False      # the harness's first battle tried it before the file was there
module = g.native.load()
check(module is not None and module.version() == 2 and g.native.pass_module() is module,
      'the helpers can cast a pass')


def run_pass(native, slices=False, move=None, level=8, sil=None):
    """One pass over the target as it stands, to the end; its published codes. slices: give
    it no time, so it yields after every cell it may; move: (dx, dz) the target drives at the
    first yield."""
    g.native.module = module if native else None
    g.job = None
    g.silhouette = sil
    view = hm.View()
    corners = hm.target_corners(enemy)
    box = view.box(corners)
    scene = g._scene(STATE.player, enemy, view, corners, box)
    g.pic_sig = None
    del PUBLISHED[:]
    g._start_pass(STATE.player, enemy, view, corners, box, scene, level)
    job, n, moved = g.job, 0, False
    while True:
        g.deadline = time.clock() + (-1.0 if slices else 100.0)
        try:
            next(job)
        except StopIteration:
            break
        n += 1
        if move and not moved:
            p = enemy.position
            enemy.matrix.translation = (p.x + move[0], p.y, p.z + move[1])
            moved = True
    g.job = None
    if move:
        p = enemy.position
        enemy.matrix.translation = (p.x - move[0], p.y, p.z - move[1])
    return (PUBLISHED[-1][:3] if PUBLISHED else None), n, list(g.probes.points)


def same(a, b):
    return a[0] is not None and a[0] == b[0]


calls = enemy.appearance.collisions.calls
py, n_py, probes_py = run_pass(False)
py_calls = enemy.appearance.collisions.calls - calls
calls = enemy.appearance.collisions.calls
t0 = time.clock()
c, n_c, probes_c = run_pass(True)
c_calls = enemy.appearance.collisions.calls - calls
codes, gw, gh = c
e = g.engine_times
check(e is not None and e[0] + e[6] == c_calls and e[0] > 0 and e[1] > 0.0 and e[2] > 0,
      'C times the engine: %d camera rays, %d shot rays, %d cover rays, %d rules'
      % (e[0], e[6], e[2], e[8]))
print('     grid %dx%d, %d cells drawn; engine calls: Python %d, C %d'
      % (gw, gh, sum(1 for x in codes if x != '\x00'), py_calls, c_calls))
check(same((py, 0), (c, 0)) and py_calls == c_calls,
      'C casts the same cells as Python, the same codes, the same engine calls')
check(len(probes_c) == len(probes_py) and all(
    abs(a.x - b.x) + abs(a.y - b.y) + abs(a.z - b.z) < 1e-6 for a, b in zip(probes_c, probes_py)),
    'and leaves the same %d points for the cover check' % len(probes_c))
c_sliced, n_sliced, _ = run_pass(True, slices=True)
check(c_sliced == c and n_sliced > 100,
      'given no time it yields after every cell (%d slices) and ends the same' % n_sliced)

# the silhouette of a coarse pass: a refining pass casts fewer rays and draws the same map
silhouettes = []
for native in (False, True):
    g.cost = 30e-6
    run_pass(native, level=0)
    sil = g.silhouette
    calls = enemy.appearance.collisions.calls
    narrowed, _, _ = run_pass(native, sil=sil)
    silhouettes.append((narrowed, enemy.appearance.collisions.calls - calls))
check(silhouettes[0][0] == silhouettes[1][0] == c and silhouettes[0][1] == silhouettes[1][1] < c_calls,
      'refining over the last silhouette: the same map, %d engine calls instead of %d (C as Python)'
      % (silhouettes[1][1], c_calls))
scene = g._scene(STATE.player, enemy, hm.View(), hm.target_corners(enemy),
                 hm.View().box(hm.target_corners(enemy)))
anchor = (0.0, 0.0, 1.0, 1.0)
mk = lambda tid, sc: hm.Silhouette(tid, bytearray(4), bytearray(4), (2, 2, 0.0, 0.0, 0.1, 0.1),
                                   anchor, sc)
turned = list(scene[3])
turned[16:24] = [(p[0] + 0.5, p[1], p[2]) for p in scene[3][16:24]]
turned = scene[:3] + (turned,) + scene[4:]
moved = scene[:1] + ((scene[1][0] + 3.0, scene[1][1], scene[1][2]),) + scene[2:]
fits = [mk(enemy.id + 1, scene).fits(enemy.id, anchor, scene)[0],
        mk(enemy.id, scene).fits(enemy.id, (0.0, 0.0, 1.5, 1.0), scene)[0],
        mk(enemy.id, scene).fits(enemy.id, anchor, moved)[0],
        mk(enemy.id, scene).fits(enemy.id, anchor, turned),
        mk(enemy.id, scene).fits(enemy.id, anchor, scene)]
check(fits[:3] == [None, None, None] and fits[3][0] == (1,) and fits[4][0] == (1, 2),
      'a silhouette stands only for its own target seen the same, its hull about the same; with '
      'the turret turned only the hull is narrowed %r' % (fits,))

# the turret turned since the coarse pass: only the hull narrowed, the map is still the same
g.cost = 30e-6
run_pass(False, level=0)
sil = g.silhouette
calls = enemy.appearance.collisions.calls
real_fits = hm.Silhouette.fits
hm.Silhouette.fits = lambda self, *a: ((1,), 'the hull; the turret turned')
try:
    hull_only, _, _ = run_pass(False, sil=sil)
finally:
    hm.Silhouette.fits = real_fits
hull_calls = enemy.appearance.collisions.calls - calls
check(hull_only == c and silhouettes[0][1] <= hull_calls <= c_calls,
      'only the hull narrowed: the same map, %d engine calls' % hull_calls)

# timing on this computer (the engine here is the Python mock: C saves the rest of the loop)
hm_clock = time.clock
times = {}
for native in (False, True):
    t0 = hm_clock()
    for _ in xrange(3):
        run_pass(native)
    times[native] = (hm_clock() - t0) / 3
print('     a pass offline: Python %.1f ms, C %.1f ms' % (times[False] * 1e3, times[True] * 1e3))

# under cover: hidden cells, left out and dimmed
WALL['x'] = 0.9
py, _, probes_py = run_pass(False)
c, _, probes_c = run_pass(True)
check(same((py, 0), (c, 0)) and any(x == '\x00' for x in c[0]) and len(probes_c) == len(probes_py),
      'behind a wall: the same cells left out')
g.cfg['covered_alpha'] = 0.3
g.apply_settings({})
py, _, _ = run_pass(False)
c, _, _ = run_pass(True)
check(same((py, 0), (c, 0)) and any(ord(x) & hm.COVERED for x in c[0]),
      'covered_alpha: the same cells dimmed')
g.cfg['covered_alpha'] = 0.0
g.apply_settings({})
WALL['x'] = None

# the target drives during the pass: the rays move along with it
still, _, _ = run_pass(True)
moving, n_moving, _ = run_pass(True, slices=True, move=(0.6, 0.4))
diff = sum(1 for a, b in zip(still[0], moving[0]) if a != b)
check(n_moving > 10 and diff <= still[1], 'driving on mid-pass: the same map (%d cells differ)' % diff)
for _ in xrange(3):
    m = hm.Math.Matrix(enemy.matrix)
    aff = hm._affine(m)
    p = Vector3(1.5, -0.5, 2.0)
    q = m.applyPoint(p)
    check(abs(aff[0] + 1.5 * aff[3] - 0.5 * aff[6] + 2.0 * aff[9] - q.x) < 1e-9, '_affine moves as applyPoint')
    break

# modern HE shells: Python (their result is the game's own call on the hits)
calls = []
real_new = module.pass_new
class Spy(object):
    def __getattr__(self, name):
        if name == 'pass_new':
            return lambda *a: (calls.append(1), real_new(*a))[1]
        return getattr(module, name)
spy = Spy()
g.native.module = spy
STATE.player.shell.kind, STATE.player.shell.compactDescr = 'HIGH_EXPLOSIVE', 1003
STATE.player.shell.type.mechanics = 'MODERN'
g.last_key = None
del PUBLISHED[:]
frames(60)
he_calls, he_maps = len(calls), len(PUBLISHED)
STATE.player.shell.kind, STATE.player.shell.compactDescr = 'ARMOR_PIERCING', 1001
STATE.player.shell.type.mechanics = 'LEGACY'
g.last_key = None
frames(60)
check(he_calls == 0 and he_maps > 0 and len(calls) > 0,
      'modern HE shells are cast in Python, the others in C (%d, %d maps, %d)'
      % (he_calls, he_maps, len(calls)))

# C fails: logged, Python from then on, the map still drawn
class Broken(object):
    def __getattr__(self, name):
        if name == 'pass_run':
            def boom(*a):
                raise TypeError('a bug in C')
            return boom
        return getattr(module, name)
g.native.module = Broken()
g.last_key = None
del PUBLISHED[:]
frames(120)
check(g.native.pass_failed and g.native.pass_module() is None and PUBLISHED,
      'a failing C pass: turned off, Python draws the map')
g.native.pass_failed = False
g.native.module = module
g.apply_settings({'native': False})
check(g.native.pass_module() is None, 'native: false: no C passes')
finish()
