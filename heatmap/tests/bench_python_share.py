# -*- coding: utf-8 -*-
"""How much of a heatmap cell is the mod's own Python, with the engine's calls made free.

Run: C:\\Python27\\python.exe tests\\bench_python_share.py
The mock collision model's answers are computed once and then returned at once, so the cost a
pass logs ('a cell costs') is the interpreter's own work per cell: what native code could take
away. In the game a cell costs some 14 us in all (python.log). The mock's Vector3 and Matrix are
Python classes where the game's are C ones, so this overstates the Python share somewhat.
"""
import os

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
__file__ = os.path.join(TESTS_DIR, 'parts', 'test_bench.py')
execfile(os.path.join(TESTS_DIR, 'harness.py'))

real_collide = Collisions.collideAllWorld
answers = {}


def instant(self, a, b):
    key = (id(self), round(a.x, 2), round(a.y, 2), round(a.z, 2), round(b.x, 2), round(b.y, 2),
           round(b.z, 2))
    got = answers.get(key, answers)
    if got is answers:
        got = answers[key] = real_collide(self, a, b)
    return got


Collisions.collideAllWorld = instant
RAY_COST[0] = 0.0
STATE.target = enemy
for rnd in range(4):
    g.last_key = None
    g.job = None
    g.next_pass = 0.0
    frames(700)
print('cached answers: %d' % len(answers))
