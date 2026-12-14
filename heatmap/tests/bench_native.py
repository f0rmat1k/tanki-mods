# -*- coding: utf-8 -*-
"""What casting a pass in C saves a cell, with the engine's calls made nearly free.

Run: C:\\Python27\\python.exe tests\\bench_native.py  (after python native/build_native.py)
The mock collision answers are computed once and then looked up, so what is left of a pass is
the loop around the engine. Both ways make the same calls and the same (mock, Python) Vector3s,
so the difference of the two per cell is what C takes away; the game's cell (python.log, 'a cell
costs') goes down by about that much.
"""
import os

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
__file__ = os.path.join(TESTS_DIR, 'parts', 'test_bench.py')
execfile(os.path.join(TESTS_DIR, 'harness.py'))

real_collide = Collisions.collideAllWorld
answers = {}


def instant(self, a, b):
    key = (id(self), a.x, a.y, a.z, b.x, b.y, b.z)
    got = answers.get(key, answers)
    if got is answers:
        got = answers[key] = real_collide(self, a, b)
    return got


Collisions.collideAllWorld = instant
RAY_COST[0] = 0.0
FILES[hm.NATIVE_PACKAGED] = open(os.path.join(TESTS_DIR, '..', 'build', 'native', 'host',
                                              'heatmap_native.pyd'), 'rb').read()
STATE.cam = look_at((0.0, 6.0, -12.0), (2.5, 1.5, 22.0))
STATE.target = enemy
battle_with(native=True, quality=8, hide_covered=True, best_point=False)
frames(100)
g.native.tried = False
module = g.native.load()


def one_pass(native):
    g.native.module = module if native else None
    g.job = None
    view = hm.View()
    corners = hm.target_corners(enemy)
    box = view.box(corners)
    g.pic_sig = None
    g._start_pass(STATE.player, enemy, view, corners, box,
                  g._scene(STATE.player, enemy, view, corners, box), 8)
    t0 = time.clock()
    g.deadline = t0 + 100.0
    for _ in g.job:
        pass
    return time.clock() - t0, PUBLISHED[-1][1] * PUBLISHED[-1][2]


one_pass(False)
one_pass(True)
for native in (False, True, False, True):
    best = min(one_pass(native)[0] for _ in xrange(5))
    cells = one_pass(native)[1]
    print('%-6s %.1f ms a pass of %d cells: %.2f us a cell'
          % ('C' if native else 'Python', best * 1e3, cells, best / cells * 1e6))
