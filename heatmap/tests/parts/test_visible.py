# -*- coding: utf-8 -*-
"""Part 'visible' of the offline test of mod_heatmap (see run_offline.py, which runs all the parts
at once). Maps on all the visible enemies (show_all_visible)."""
import os
TESTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
execfile(os.path.join(TESTS_DIR, 'harness.py'))
# as the core part leaves the camera
STATE.cam = look_at((0.0, 6.0, -12.0), (2.5, 1.5, 22.0))
STATE.target = enemy
frames(300)
# ---- all visible targets ----
EVENTS.onAvatarBecomeNonPlayer()
enemy2 = Vehicle(9, 2, (-3.0, 0.0, 25.0), math.radians(170.0))
enemy3 = Vehicle(10, 2, (4.0, 0.0, 20.0), math.radians(120.0))
ENTITIES[enemy2.id] = enemy2
ENTITIES[enemy3.id] = enemy3
check('show_all_visible' in hm.DEFAULTS and hm.DEFAULTS['show_all_visible'] is False,
      'show_all_visible default is False')
# with the feature off, only the primary
battle_with(show_all_visible=False, best_point=False, quality=5)
STATE.target = enemy
frames(600)
check(len(g.secondaries) == 0, 'no secondaries when show_all_visible is off')
# turn on: secondary overlays appear for the other visible enemies
g.apply_settings({'show_all_visible': True})
frames(2000)
check(len(g.secondaries) >= 2, 'secondaries created for visible enemies (%d)' % len(g.secondaries))
check(g.comp is not None and g.comp.visible, 'primary overlay still present')
sec_visible = sum(1 for ov in g.secondaries.values() if ov.comp is not None and ov.comp.visible)
check(sec_visible >= 2, 'secondary overlays visible (%d)' % sec_visible)
names = [name for ov in g.secondaries.values() for name in ov.files]
check(len(names) == len(set(names)) and all(os.path.isfile(os.path.join(CACHE, name))
                                           for name in names),
      'each secondary owns different texture files')
# secondary grids should use the reduced resolution
for ov in g.secondaries.values():
    if ov.pic_sig is not None:
        sec_gw, sec_gh = ov.pic_sig[:2]
        primary_max = g.res[1]
        check(sec_gw <= int(primary_max * hm.SECONDARY_SCALE) + 1,
              'secondary grid smaller: %dx%d vs primary max %d' % (sec_gw, sec_gh, primary_max))
        break
# the primary target still gets full quality
codes, gw, gh = PUBLISHED[-1][:3]
check(gw > sec_gw + 2, 'primary grid is bigger than secondary: %dx%d vs %dx%d' % (gw, gh, sec_gw, sec_gh))
# disable: secondaries go away
g.apply_settings({'show_all_visible': False})
frames(10)
check(len(g.secondaries) == 0, 'secondaries removed when feature disabled')
# an enemy goes off-screen: its overlay is removed
g.apply_settings({'show_all_visible': True})
frames(1500)
check(len(g.secondaries) >= 2, 'secondaries back after re-enabling')
view = hm.View()
check(not view.outside(enemy3.position) and not view.outside(Vector3(38., 1., 22.))
      and view.outside(Vector3(200., 1., 22.)) and view.outside(Vector3(0., 1., -150.)),
      'broad camera test rejects distant off-screen vehicles and keeps the edge')
old_pos = enemy3.matrix.translation
enemy3.matrix.translation = (100.0, 0.0, 0.0)
frames(10)
check(enemy3.id not in g.secondaries, 'off-screen enemy loses its overlay')
check(os.path.isfile(os.path.join(CACHE, g.secondaries[enemy2.id].files[-1])),
      'removing one overlay keeps the texture of the other')
enemy3.matrix.translation = (old_pos.x, old_pos.y, old_pos.z)
frames(600)
check(enemy3.id in g.secondaries, 'enemy back on screen gets an overlay again')
# battle end cleans up secondaries
EVENTS.onAvatarBecomeNonPlayer()
check(len(g.secondaries) == 0, 'battle end cleans up secondaries')
del ENTITIES[enemy2.id]
del ENTITIES[enemy3.id]
EVENTS.onAvatarReady()
STATE.target = enemy
frames(600)

# Reproducible contention: only simulated ray time advances the clock. All three map
# layers must progress while camera updates and texture uploads share a frame.
for i, x in enumerate((-13., -6., 6., 13.)):
    ENTITIES[20 + i] = Vehicle(20 + i, 2, (x, 0., 26.), 0.)
WALL['x'] = -1.
g.apply_settings(dict(quality=6, slice_ms=2.5, show_all_visible=True, xray='always', debug=True,
                      best_point=True, own_front=False, threat_marks=False, clip_marks=False))
RAY_COST[0] = g.cost = 15e-6
time.clock = lambda: _clock_extra[0]
samples, writes = [], []
start_passes = g.passes
for k in xrange(400):
    for e in ENTITIES.values():
        p = e.matrix.translation
        e.matrix.translation = (p.x + (.02 if k % 80 < 40 else -.02), p.y, p.z)
    start, serial = time.clock(), g.counter
    frames(1, dt=.005)
    samples.append((time.clock() - start) * 1000)
    writes.append(g.counter - serial)
time.clock = _mock_clock
check(g.prof is not None and not g.errors, 'profiling works when several layers are active')
check(0 < max(samples) < 3.0, 'shared 2.5 ms budget plus one ray batch: peak %.3f ms'
      % max(samples))
check(max(writes) == 1, 'no more than one map texture written per frame')
check(g.passes > start_passes and len(g.secondaries) == 4 and len(g.xrays) == 2
      and all(ov.last_key is not None for ov in g.secondaries.values())
      and all(ov.pic is not None for ov in g.xrays.values()),
      'moving primary, secondaries and both silhouettes make progress')
check(len(set(ov.comp.textureName for ov in g.xrays.values())) == 2,
      'each silhouette owns its texture')

finish()
