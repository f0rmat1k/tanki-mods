# -*- coding: utf-8 -*-
"""First sightings, delayed resource callbacks, cancellation and synchronous fallback."""
import os
TESTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
execfile(os.path.join(TESTS_DIR, 'harness.py'))

# The countdown with no enemies. Only one common icon per idle tick, never added as a root.
del ENTITIES[enemy.id]
STATE.target = None
me = Vehicle(1, 1, (0., 0., 0.), 0.)
ENTITIES[me.id] = me
g.apply_settings(dict(own_front=False, threat_marks=True, fire_count=True, clip_marks=True,
                      show_all_visible=True, xray='always', quality=6))
EVENTS.onAvatarBecomeNonPlayer()
EVENTS.onAvatarReady()
bursts = []
for k in xrange(370):
    n = len(g._icons)
    frames(1)
    bursts.append(len(g._icons) - n)
warm = [c.textureName for c in g._icons]
check(warm and max(bursts) == 1 and not any(c in ROOTS for c in g._icons),
      'warmup is spread across quiet ticks and leaves no visible icons')
check(g.spot._number_texture(1, 1.)[0] in warm and g.spot._line_texture(hm.count_rgb(1)) in warm
      and g.threats._texture('gold') in warm,
      'the first count, line and threat marker are resident before spotting')

pending = []
ready = set()
bound = []
def defer(names, callback):
    tex, = names
    pending.append((tex, callback))


def complete(item, failed=False):
    tex, callback = item
    if not failed:
        ready.add(tex)
    callback(Obj(failedIDs=[tex] if failed else []))


hm.BigWorld.loadResourceListBG = defer
original = hm.target_corners
measured = []
def measure(entity):
    measured.append(entity.id)
    return original(entity)


hm.target_corners = measure
STATE.target = enemy
ENTITIES[enemy.id] = enemy
for i, x in enumerate((-11., -6., 6., 11.)):
    ENTITIES[80+i] = Vehicle(80+i, 2, (x, 0., 26.), 0.)
WALL['x'] = -2.
peak = 0
for k in xrange(600):
    del measured[:]
    for item in pending[:]:
        pending.remove(item)
        complete(item)
    frames(1)
    peak = max(peak, max([measured.count(e) for e in measured] or [0]))
    for ov in [g] + g.secondaries.values() + g.xrays.values():
        if ov.comp is not None and ov.comp.visible:
            bound.append(ov.comp.textureName)
hm.target_corners = original
check(peak == 1, 'five simultaneous sightings: each vehicle measured at most once per tick')
check(bound and set(bound) <= ready and not g._bg_failed and not g.errors,
      'all published textures completed their background read before display')
check(g.pic and len(g.secondaries) == 4 and len(g.xrays) == 2 and
      all(o.pic is not None for o in g.xrays.values()), 'three map layers still progress')

# A switch while a request is pending must discard the result. Calling the old
# callback, even after the next battle starts, cannot manipulate GUI objects.
WALL['x'] = None
g.apply_settings(dict(show_all_visible=False, xray='off', best_point=False))
pending[:] = []
def wait_request():
    for _ in xrange(400):
        frames(1)
        if pending:
            return pending.pop(0)
    raise AssertionError('no request')


first = wait_request()
STATE.target = ENTITIES[82]
other = wait_request()
complete(other)
frames(1)
check(g.comp is not None and g.comp.textureName == other[0], 'new target published first')
complete(first)
frames(1)
check(g.comp.textureName != first[0], 'late reply for old target discarded')
g.apply_settings(dict(quality=5))
pending[:] = []
late = wait_request()
EVENTS.onAvatarBecomeNonPlayer()
check(not ROOTS and not g._icons, 'icons and overlays released on leaving battle')
EVENTS.onAvatarReady()
complete(late)
g._reap_loads()
check(not ROOTS and not os.path.exists(os.path.join(CACHE, late[0].split('/')[-1])),
      'retired resource cannot attach to the next battle and is cleaned up')

# Unsupported resources, missing callbacks, and an unavailable loader must not break maps.
failed = wait_request()
complete(failed, True)
frames(150)
check(g._bg_failed and g.pic is not None and not pending, 'failed preload falls back once')
EVENTS.onAvatarBecomeNonPlayer()
EVENTS.onAvatarReady()
lost = wait_request()
_clock_extra[0] += hm.TEXTURE_WAIT + 0.1
frames(90)
check(g._bg_failed and g.pic and g.comp.textureName != lost[0],
      'no callback: use a different file for direct loading')
complete(lost)
g._reap_loads()
check(not g._loading, 'no resource handles left after a timeout')

# Even rapid cancellations with no callbacks cannot grow the queue without bound.
EVENTS.onAvatarBecomeNonPlayer()
EVENTS.onAvatarReady()
abandoned = []
for _ in xrange(hm.TEXTURE_LIMIT):
    job = g._display_map(g, '', 'test', 3)
    next(job)
    job.close()
    abandoned.append(pending.pop(0))
job = g._display_map(g, '', 'fallback', 3)
next(job)
check(not pending and len(g._loading) == hm.TEXTURE_LIMIT, 'background requests are bounded')
_clock_extra[0] += hm.TEXTURE_WAIT + 0.1
list(job)
check(g._bg_failed and g.comp is not None, 'full queue cannot stall the map indefinitely')
for item in abandoned:
    complete(item)
g._reap_loads()
check(not g._loading, 'cancelled jobs release every completed request')
EVENTS.onAvatarBecomeNonPlayer()
EVENTS.onAvatarReady()
g.apply_settings(dict(async_maps=False))
frames(300)
check(g.pic is not None and not pending, 'manual direct loading bypasses the background queue')
del hm.BigWorld.loadResourceListBG
finish()
