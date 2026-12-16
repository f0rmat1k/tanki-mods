# -*- coding: utf-8 -*-
"""Part 'cover' of the offline test of mod_heatmap (see run_offline.py, which runs all the parts
at once). The cover check of every frame: a target that goes behind a house loses its map at
once, not when the next pass ends (CoverProbes)."""
import os
TESTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
execfile(os.path.join(TESTS_DIR, 'harness.py'))
STATE.cam = look_at((0.0, 6.0, -12.0), (2.5, 1.5, 22.0))
STATE.target = enemy
battle_with(quality=5, hide_covered=True)
frames(600)
check(g.comp is not None and g.comp.visible and g.pic is not None, 'the map is on the screen')
n = len(g.probes.points)
check(0 < n <= hm.COVER_PROBES and g.probes.target_id == enemy.id,
      'the pass left %d points of its open armor to follow' % n)
check(g.cover_drops == 0, 'in the open: the map is never dropped')

class CountTransforms(object):
    def __init__(self):
        self.calls = 0
        self.matrix = translate(2., -4., 7.)

    def applyPoint(self, point):
        self.calls += 1
        return self.matrix.applyPoint(point)


for count in (0, 1, hm.COVER_PROBES, hm.COVER_PROBES + 1, 2757):
    inv = CountTransforms()
    probes = hm.CoverProbes()
    points = [Vector3(i, i * .25, -i) for i in xrange(count)]
    probes.set(enemy.id, points, inv)
    keep = min(count, hm.COVER_PROBES)
    expected = [inv.matrix.applyPoint(points[k * count // keep]) for k in xrange(keep)]
    check(len(probes.points) == inv.calls == keep and
          all((a - b).length == 0 for a, b in zip(probes.points, expected)),
          'from %d open samples transform only the same %d probes' % (count, keep))

# the house now stands between the camera and all of the target
WALL['x'] = 100.0
calls = WALL['calls']
frames(1)
check(g.pic is not None or g.cover_drops == 1, 'a frame: half of the points looked at')
frames(1)
check(g.cover_drops == 1 and (g.comp is None or not g.comp.visible),
      'two frames after: the map is gone (%d drops)' % g.cover_drops)
frames(300)
check(g.cover_drops == 1 and (g.comp is None or not g.comp.visible) and not g.probes.points,
      'the passes after it see it all covered: no map, nothing to follow')

# out again (it drives a little, as one does to come out): the map comes back
WALL['x'] = None
p = enemy.position
enemy.matrix.translation = (p.x + 1.5, p.y, p.z)
frames(300)
check(g.comp is not None and g.comp.visible and g.probes.points, 'out of cover: the map is back')

# a frame with no pass to run costs only the points looked at
g.job, g.next_pass = None, STATE.time + 100.0
calls = WALL['calls']
frames(5)
check(WALL['calls'] - calls <= 5 * hm.COVER_PROBES_FRAME,
      'a frame looks at %d points at most (%d calls in 5 frames)'
      % (hm.COVER_PROBES_FRAME, WALL['calls'] - calls))
g.next_pass = STATE.time

# hide_covered off: the map shows through cover, as asked, and nothing is checked
g.apply_settings({'hide_covered': False})
frames(300)
WALL['x'] = 100.0
drops = g.cover_drops
frames(60)
check(g.cover_drops == drops and g.comp is not None and g.comp.visible,
      'hide_covered off: the map stays through cover')
WALL['x'] = None
g.apply_settings({'hide_covered': True})

# the engine call breaks: logged, the map goes on without the check
frames(300)
WALL['broken'] = True
frames(5)
check(g.cover_failed and not g.probes.points, 'a broken scene call: the check stops, no harm')
WALL['broken'] = False

# A moving foreground vehicle must invalidate a stationary map, including a secondary.
STATE.cam = look_at((0., 1., -12.), (0., 1., 40.))
enemy.matrix.setRotateY(0.)
enemy.matrix.translation = (0., 0., 40.)
enemy.turret_yaw = 0.
front = Vehicle(70, 2, (0., 0., 14.), 0.)
ENTITIES[front.id] = front
battle_with(quality=6, show_all_visible=True, covered_alpha=0.5, best_point=True)
check(not any(bytearray(PUBLISHED[-1][0])) and not g.probes.points,
      'a nearer vehicle hides the entire primary even with translucent cover')
check(g.secondaries[front.id].pic is not None, 'the foreground stays visible')
front.matrix.translation = (1.7, 0., 14.)
frames(1000)
data, w, h, rect, _ = PUBLISHED[-1]
view = hm.View()
leaks = edges = shown = 0
for k, code in enumerate(bytearray(data)):
    if not code:
        continue
    x = (rect[0] + (k % w + .5) * rect[2] / w) * view.tan_x
    y = (rect[1] - (k // w + .5) * rect[3] / h) * view.tan_y
    if front.appearance.collisions.collideAllWorld(Vector3(*view.pos),
                                                  Vector3(x * 45, 1 + y * 45, 33)):
        leaks += 1
    shown += 1
    edges += code == hm.SEAM
check(0 < edges < shown and not leaks, 'partial overlap: %d visible, %d seam, %d leaks'
      % (shown, edges, leaks))
STATE.target = front
frames(1000)
rear = g.secondaries[enemy.id]
check(rear.pic is not None and hm.SEAM in bytearray(rear.pic_sig[2]),
      'the secondary also separates the visible parts')
front.matrix.translation = (0., 0., 14.)
frames(1000)
check(rear.pic is None, 'moving into alignment hides the stationary secondary')
front.matrix.translation = (8., 0., 14.)
frames(1000)
check(rear.pic is not None and hm.SEAM not in bytearray(rear.pic_sig[2]),
      'moving clear restores the secondary without a seam')

# The seam is confined to the four neighbours, even at the edge of a map.
cut = hm.VehicleOverlap((), view, (4, 2, 0., 0., .1, .1))
cut.cut[1] = 8
codes = bytearray([hm.PEN, hm.PEN, hm.PEN, hm.MISS, hm.PEN, hm.PEN, hm.PEN, hm.PEN])
for _ in cut.separate(codes):
    pass
check([i for i, c in enumerate(codes) if c == hm.SEAM] == [2, 7],
      'a cut on the right edge never wraps to the left of the next row')

# Single-map mode, even with wall filtering off. A vehicle behind the target
# or to the side should receive no extra collision queries at all.
STATE.target = enemy
g.apply_settings(dict(show_all_visible=False, hide_covered=False, xray='off'))
frames(400)
for location in ((9., 0., 14.), (0., 0., 60.)):
    front.matrix.translation = location
    front.appearance.collisions.calls = 0
    g.last_key = None
    frames(400)
    check(front.appearance.collisions.calls == 0 and any(bytearray(PUBLISHED[-1][0])),
          'no extra rays for a vehicle at %r' % (location,))
front.matrix.translation = (0., 0., 14.)
frames(500)
check(not any(bytearray(PUBLISHED[-1][0])), 'single map: no show-through with wall filtering off')

# Stress a repeatedly moving foreground over a stationary target. Like test_visible,
# model 15 us per collision, excluding the mock's own Python overhead.
g.apply_settings(dict(show_all_visible=True, hide_covered=True, slice_ms=2.5))
RAY_COST[0] = g.cost = 15e-6
time.clock = lambda: _clock_extra[0]
samples = []
del PUBLISHED[:]
for k in xrange(400):
    front.matrix.translation = (1.7 + .8 * math.sin(k * .04), 0., 14.)
    start = time.clock()
    frames(1, dt=.005)
    samples.append((time.clock() - start) * 1000)
time.clock = _mock_clock
check(0 < max(samples) < 3.0 and len(PUBLISHED) > 5 and not g.errors,
      'moving overlap: %d maps, simulated peak %.3f ms' % (len(PUBLISHED), max(samples)))
finish()
