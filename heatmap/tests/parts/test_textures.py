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
check(not g.spot.count_tex and g.spot.count_comp is None
      and not any(name.startswith('hm_count_') for name in os.listdir(CACHE)),
      'default warmup and zero enemies allocate no counter digit or texture')
check(g.spot._line_texture() in warm and g.spot._line_texture(aimed=True) in warm
      and g.threats._texture('gold') in warm and len(g.spot.arrow_tex) == 4,
      'arrows, both line colours and the threat marker are resident before spotting')
g.apply_settings({'fire_number': True})
number_warm = set(g._icon_textures())
check(all(g.spot._number_texture(n, 1.)[0] in number_warm for n in range(1, 6)),
      'the optional numbers can still be warmed when enabled')
g.apply_settings({'fire_number': False})
g.apply_settings({'fire_line_aim': False})
green_only = set(g._icon_textures())
check(g.spot._line_texture() in green_only and g.spot._line_texture(32) in green_only
      and not any(tex in green_only for (_, _, aimed, _), (tex, _, _) in g.spot.line_tex.items()
                  if aimed), 'disabling red lines skips all red line textures during warmup')
g.apply_settings({'fire_line_aim': True})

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
_clock_extra[0] += hm.TEXTURE_RETRY[0] + 0.1
check(not list(g._display_map(g, '', 'direct', 3)) and not pending and not g._bg_tries
      and os.path.exists(os.path.join(CACHE, lost[0].split('/')[-1])),
      'a missing callback keeps its file and blocks new probes without waiting again')
complete(lost)
g._reap_loads()
check(not g._loading, 'no resource handles left after a timeout')


def begin_read():
    job = g._display_map(g, '', 'probe', 3)
    next(job)
    return job, pending.pop(0)


# A temporary failure used to force synchronous loading for the rest of the battle.
probe, reply = begin_read()
check(g._bg_failed and not list(g._display_map(g, 'xr', 'direct', 2)) and
      not pending and len(g._loading) == 1, 'one probe at a time, other images do not queue')
complete(reply)
list(probe)
check(not g._bg_failed and g.comp.textureName == reply[0] and g._bg_tries == 1,
      'the next real picture restores preloading after the queue recovers')
job, failed = begin_read()
complete(failed, True)
list(job)
check(g._bg_failed and not list(g._display_map(g, '', 'direct', 3)) and not pending,
      'a rejected image falls back immediately and starts a cooldown')
_clock_extra[0] += hm.TEXTURE_RETRY[1] + 0.1
probe, reply = begin_read()
complete(reply, True)
list(probe)
_clock_extra[0] += 60.
check(g._bg_failed and g._bg_tries == len(hm.TEXTURE_RETRY) and
      not list(g._display_map(g, '', 'direct', 3)) and not pending,
      'even intermittent failures cannot exceed the recovery limit per battle')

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
_clock_extra[0] += hm.TEXTURE_RETRY[0] + 0.1
probe, reply = begin_read()
probe.close()
old_tex = g.comp.textureName
complete(reply)
g._reap_loads()
check(g._bg_failed and g._bg_tries == 1 and not g._loading and g.comp.textureName == old_tex
      and not os.path.exists(os.path.join(CACHE, reply[0].split('/')[-1])),
      'a cancelled recovery attempt cannot bind its picture or change loading mode')


# A single event must identify the offending picture, even outside the 5 s profile.
def slow_component(tex):
    _clock_val[0] += 0.226
    overlay.comp = tex


def unavailable(names, callback):
    raise TypeError('unsupported loader')


EVENTS.onAvatarBecomeNonPlayer()
EVENTS.onAvatarReady()
record = []
overlay = Obj(comp=None, files=[], _component=slow_component)
old_log, old_debug = hm.log, g.cfg['debug']
hm.log = record.append
g.cfg['debug'] = True
_clock_val[0] = time.clock()
_clock_step[0] = 1e-6
try:
    job = g._display_map(overlay, 'xr', 'data', 2)
    next(job)
    complete(pending.pop(0))
    list(job)
    hm.BigWorld.loadResourceListBG = unavailable
    list(g._display_map(overlay, 's', 'image', 2))
    g.cfg['debug'] = False
    list(g._display_map(overlay, '', 'direct', 2))
finally:
    _clock_step[0] = 0.0
    _clock_extra[0] += max(0., _clock_val[0] - time.clock())
    hm.log, g.cfg['debug'] = old_log, old_debug
    hm.BigWorld.loadResourceListBG = defer
slow = [s for s in record if s.startswith('slow texture bind:')]
check(len(slow) == 2 and 'xray create preloaded, hm_xr' in slow[0]
      and 'secondary replace direct, hm_s' in slow[1] and '226.' in slow[0]
      and len(slow[0].split()[3]) == len('00:00:00.000-00:00:00.000,'),
      'long binds report the interval, layer, file and mode only in debug')
check(g._bg_failed and not g._loading and any('TypeError' in s for s in record),
      'an exception from the loader keeps maps working and logs the cause')
EVENTS.onAvatarBecomeNonPlayer()
EVENTS.onAvatarReady()
g.apply_settings(dict(async_maps=False))
frames(300)
check(g.pic is not None and not pending, 'manual direct loading bypasses the background queue')
del hm.BigWorld.loadResourceListBG
g.apply_settings(dict(async_maps=True))
frames(300)
check(g.pic is not None and not pending and not g.errors,
      'a client without the background loader uses the direct path')

# A long gap in the client log alone cannot tell us where the time went.
record = []
old_debug, old_log = g.cfg['debug'], hm.log
g.cfg['debug'], hm.log = True, record.append
_clock_val[0] = time.clock()
_clock_step[0] = 1e-6
try:
    g._frame = lambda: .5
    frames(1, 1.)
    _clock_val[0] += .5
    frames(1, .5)
    check(not record, 'an intentional half-second idle wait is excluded')
    _clock_val[0] += .5 + 3.68
    frames(1, .5)
    check(len(record) == 1 and 'callback late 3680.' in record[0]
          and 'inside heatmap 0.' in record[0], 'late delivery is separate from work in the mod')
    def stalled_frame():
        _clock_val[0] += .226
        return 0.
    g._frame = stalled_frame
    _clock_val[0] += .5
    frames(1, .5)
    g.cfg['debug'] = False
    frames(1)
    check(len(record) == 2 and 'callback late 0.' in record[1]
          and 'inside heatmap 226.' in record[1], 'slow work logged separately in debug only')
finally:
    del g._frame
    _clock_step[0] = 0.0
    _clock_extra[0] += max(0., _clock_val[0] - time.clock())
    g.cfg['debug'], hm.log = old_debug, old_log
EVENTS.onAvatarBecomeNonPlayer()
check(g._tick_due is None, 'a battle transition cannot appear as a long tick')
finish()
