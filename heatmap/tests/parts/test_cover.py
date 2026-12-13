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
finish()
