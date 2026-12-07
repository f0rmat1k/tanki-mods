# -*- coding: utf-8 -*-
"""Part 'front' of the offline test of mod_heatmap (see run_offline.py): the map of the player's
own tank seen from the front during the countdown, beside the crosshair."""
import os
TESTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
execfile(os.path.join(TESTS_DIR, 'harness.py'))

# the player's own vehicle in the world, its front to +z; nothing aimed at, as the threat part
# leaves the camera
STATE.target = None
del ENTITIES[enemy.id]      # no enemy: only the own-tank map runs
me = Vehicle(1, 1, (0.0, 0.0, 0.0), 0.0)
ENTITIES[me.id] = me
STATE.cam = look_at((0.0, 6.0, -12.0), (0.0, 1.5, 22.0))

check(g.front.comp is None, 'no picture before the first frames')
frames(600)
c = g.front.comp
check(c is not None and c.visible, 'the map of the own tank is on screen during the countdown')
check(g.front.codes is not None and any(g.front.codes[0]),
      'the grid has cells (%dx%d)' % tuple(g.front.codes[1:3]))
check(abs(c.position[0] - hm.FRONT_X) < 1e-6 and abs(c.position[1] - hm.FRONT_TOP) < 1e-6
      and c.position[0] > 0.0,
      'it stands beside the crosshair, not on it (%r)' % (c.position,))
check(c.width > 60 and c.height > 40, 'its size in pixels (%dx%d)' % (c.width, c.height))
shutil.copy(os.path.join(CACHE, g.front.files[-1]), os.path.join(OUT, 'front_preview.png'))

# it keeps its own detail and its own opacity: the quality slider and the transparency setting
# belong to the main map and leave this picture alone
before = g.front.codes
g.apply_settings({'quality': 2, 'alpha': 0.2})
frames(120)
check(g.front.codes is before and g.front.sig is not None,
      'the quality and the transparency change the main map, not the own-tank picture')
check(ord(g.front.palette()[hm.GRAD_BASE][3]) == 255 and g.cfg['alpha'] == 0.2,
      'its colours stay solid whatever the transparency setting')
check(abs(int(ord(g.palette[hm.GRAD_BASE][3])) - 0.2 * 255) <= 1,
      'the main map does follow the transparency (%r)' % g.palette[hm.GRAD_BASE][3])

# rays over the own tank, and a re-cast when it turns
calls = me.appearance.collisions.calls
me.matrix.setRotateY(math.radians(30.0))
frames(200)
check(me.appearance.collisions.calls > calls,
      'the tank turned: the cast runs again (%d rays)'
      % (me.appearance.collisions.calls - calls))

# the settings panel has the toggle, and it works
g.panel.toggle()
check([a for r, a in g.panel.hits if a == ('toggle', 'own_front')],
      'a toggle in the settings panel')
click(('toggle', 'own_front'))
check(saved()['own_front'] is False and not g.front.comp.visible,
      'the toggle switches own_front off: the map goes')
click(('toggle', 'own_front'))
check(saved()['own_front'] is True, '... and back on')
frames(600)
check(g.front.comp.visible, 'it is back on')
g.panel.toggle()

# the countdown is over: the map goes
STATE.time += float(g.cfg['own_front_sec']) + 1.0
frames(30)
check(not g.front.comp.visible, 'the countdown is over: the map goes')

# a new battle: the map is back, and the player's own shot ends it
EVENTS.onAvatarBecomeNonPlayer()
EVENTS.onAvatarReady()
frames(600)
check(g.front.comp is not None and g.front.comp.visible and not g.front.stopped,
      'a new battle: the map is back')
g.on_shooting(me, 1)
frames(30)
check(g.front.stopped and not g.front.comp.visible,
      'the player fired: the countdown is over, the map goes')

finish()