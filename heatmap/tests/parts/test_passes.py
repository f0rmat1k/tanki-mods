# -*- coding: utf-8 -*-
"""Sliced passes, silhouette refinement, vehicle motion and cover."""
import os
TESTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
execfile(os.path.join(TESTS_DIR, 'harness.py'))

STATE.cam = look_at((0.0, 6.0, -12.0), (2.5, 1.5, 22.0))
STATE.target = enemy
battle_with(native=True, quality=8, hide_covered=True, best_point=True)
frames(300)
check('native' not in saved() and 'native' not in g.cfg and not hasattr(g, 'native'),
      'legacy native opt-in is removed even from a config that had enabled it')


def run_pass(slices=False, move=None, level=8, sil=None):
    """One pass over the target as it stands, to the end; its published codes. slices: give
    it no time, so it yields after every cell it may; move: (dx, dz) the target drives at the
    first yield."""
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


calls = enemy.appearance.collisions.calls
reference, _, probes = run_pass()
full_calls = enemy.appearance.collisions.calls - calls
sliced, n, sliced_probes = run_pass(slices=True)
check(reference and sliced == reference and n > 100, 'sliced and unsliced passes match')
check(len(probes) == len(sliced_probes) and all(
    abs(a.x - b.x) + abs(a.y - b.y) + abs(a.z - b.z) < 1e-6 for a, b in zip(probes, sliced_probes)),
    'the same points are tracked between frames')

g.cost = 30e-6
run_pass(level=0)
sil = g.silhouette
calls = enemy.appearance.collisions.calls
narrowed, _, _ = run_pass(sil=sil)
narrow_calls = enemy.appearance.collisions.calls - calls
check(narrowed == reference and narrow_calls < full_calls,
      'refining the silhouette costs %d calls instead of %d' % (narrow_calls, full_calls))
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
run_pass(level=0)
sil = g.silhouette
calls = enemy.appearance.collisions.calls
real_fits = hm.Silhouette.fits
hm.Silhouette.fits = lambda self, *a: ((1,), 'the hull; the turret turned')
try:
    hull_only, _, _ = run_pass(sil=sil)
finally:
    hm.Silhouette.fits = real_fits
hull_calls = enemy.appearance.collisions.calls - calls
check(hull_only == reference and narrow_calls <= hull_calls <= full_calls,
      'only the hull narrowed: the same map, %d engine calls' % hull_calls)

WALL['x'] = 0.9
covered, _, _ = run_pass()
check(covered == run_pass(slices=True)[0] and covered != reference, 'same cells hidden behind cover')
g.apply_settings({'covered_alpha': 0.3})
dim, _, _ = run_pass()
check(dim == run_pass(slices=True)[0] and any(ord(x) & hm.COVERED for x in dim[0]),
      'same cells dimmed behind cover')
g.apply_settings({'covered_alpha': 0.0})
WALL['x'] = None

# the target drives during the pass: the rays move along with it
still, _, _ = run_pass()
moving, n_moving, _ = run_pass(slices=True, move=(0.6, 0.4))
diff = sum(1 for a, b in zip(still[0], moving[0]) if a != b)
check(n_moving > 10 and diff <= still[1], 'driving on mid-pass: the same map (%d cells differ)' % diff)

# Observe the actual start points used by the pass for two views of the
# same vehicle, including parallax smaller than the old two-degree shortcut.
origin = STATE.player.gunRotator.getCurShotPosition()[0]
real_collide = enemy.appearance.collisions.collideAllWorld
def watch(a, b):
    if (a - origin).length < .0001:
        traces[0] += 1
    else:
        traces[1] += 1
    return real_collide(a, b)

enemy.appearance.collisions.collideAllWorld = watch
for height in (2.24, 29.):
    traces = [0, 0]
    STATE.cam = look_at((0., height, .5), (1., 1.5, 22.))
    result, _, _ = run_pass()
    check(traces[0] > 10 and traces[1] > 10 and any(bytearray(result[0])),
          'camera height %.2f uses %d actual gun rays after %d visibility rays' %
          (height, traces[0], traces[1]))
enemy.appearance.collisions.collideAllWorld = real_collide

rules = hm.Rules(STATE.player.shell, True)
def sample(hits):
    return hm._shot_at(enemy, lambda a, b: hits, origin, origin.x, origin.y, origin.z + 24.,
                       None, None, 0., 0., {}, enemy.getMatinfo, 200., rules, 90., 110., {})
check(sample([(24., 1., 14, 1)]) == hm.PEN and sample([(24., 1., 25, 2)]) == hm.NO_PEN,
      'the same shot path can yield both green and red from the material hit')
check(sample([(21., 1., 14, 1), (24., 1., 14, 1)]) == hm.NO_DAMAGE
      and sample(None) == hm.NO_DAMAGE,
      'a roof visible from above cannot inherit the colour of an earlier plate or a missed ray')
finish()
