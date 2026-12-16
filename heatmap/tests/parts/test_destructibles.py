# -*- coding: utf-8 -*-
"""The screen may cover both light scenery and hard occluders on one ray."""
import os
TESTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
execfile(os.path.join(TESTS_DIR, 'harness.py'))

PILLAR = 'content/Environment/hd_env409_AdvertisingPillar/normal/lod0/hd_env409_AdvertisingPillar.model'
objects = {PILLAR: {'health': 10}, 'wall': {'health': 35},
           'modules': {'modules': {73: {'health': 10}, 74: {'health': 50}}},
           'fence': {'health': 1}}
planes = [(10., 73, PILLAR)]
calls = [0, 0]
bad = [False]


def scene(space, a, b, flags):
    assert space == 77 and flags == 128
    calls[0] += 1
    for z, kind, name in planes:
        if a.z < z <= b.z:
            f = (z - a.z) / (b.z - a.z)
            return Obj(matKind=kind, closestPoint=Vector3(a.x + f * (b.x - a.x),
                                                         a.y + f * (b.y - a.y), z))
    return None


def lookup(space, a, b, p, callback):
    calls[1] += 1
    if bad[0]:
        raise RuntimeError('missing object')
    k, name = [(k, name) for z, k, name in planes if z == p.z][0]
    return (True, p, Vector3(0., 0., -1.), k, name)


module('helpers')
module('helpers.EffectMaterialCalculation', isDestructibleBroken=lambda *args: False)
module('AreaDestructibles', g_cache=Obj(getDescByFilename=objects.get))
hm.BigWorld.getMatInfoNearPoint = lookup
hm.BigWorld.collideSegment = scene
FILES['scripts/destructibles.xml'] = Obj(readFloat=lambda key, default: 19.,
                                         readVector2=lambda key: (0., 25.))
cover = hm.SceneCover()
cover.start()
a, b = Vector3(0., 1., 0.), Vector3(0., 1., 22.)


def trace(items, kinetic=True):
    planes[:] = items
    cover.cache.clear()
    return cover.trace(77, a, b, kinetic)


sign = (10., 73, PILLAR)
check(trace([]) == 0 and not calls[1], 'no lookup on clear rays')
check(trace([sign], False) == -1 and not calls[1], 'HEAT is blocked by the prop')
check(trace([sign]) == 1 and calls[1] == 1, 'light pillar is a single crossing')
check(cover.trace(77, a, b, True) == 1 and calls[1] == 1, 'repeated cell uses cached classification')
check(trace([sign, (10.4, 73, PILLAR)]) == 1, 'do not charge twice for the two faces')
check(trace([sign, (12., 73, 'fence')]) == 2, 'distinct light objects are counted separately')
check(trace([sign, (10.1, 107, 'rock')]) == -1, 'rock just beyond a prop blocks the same ray')
check(trace([(10., 73, 'wall')]) == -1 and trace([(10., 73, 'unknown')]) == -1,
      'a strong or unidentified object stays opaque')
check(trace([(10., 73, 'modules')]) == 1 and trace([(10., 74, 'modules')]) == -1,
      'structure modules use their individual health')
check(trace([(10., 87, PILLAR)]) == -1, 'damaged structure materials are not assumed light')
bad[0] = True
check(trace([sign]) == -1, 'failed lookup keeps cover')
bad[0] = False

# Auto probes use the broad scene first, then classify ONLY blocked rays.
import heatmap_3d as proj
hm.BigWorld.StickerModel = lambda space: None
projector = proj.Projector(hm.log)
masks = []
def both(space, origin, end, flags):
    masks.append(flags)
    return scene(space, origin, end, 128)
hm.BigWorld.collideSegment = both
planes[:] = []
check(projector.cell(cover, a, b, True) == (0, False) and masks == [0],
      'clear auto cell costs one scene query')
planes[:] = [sign]
check(projector.cell(cover, a, b, True) == (1, True),
      'confirmed light object requests a screen patch')
check(projector.cell(cover, a, b, False) == (-1, False),
      'same physical obstacle without passage produces no patch')
planes.append((16., 107, 'rock'))
check(projector.cell(cover, a, b, True) == (-1, False),
      'a second solid wall never gets a 2D patch')
planes.pop()
hm.BigWorld.collideSegment = scene
enemy.matrix.setRotateY(0.)
enemy.matrix.translation = (0., 0., 35.)
enemy.turret_yaw = 0.
STATE.cam = look_at((0., 1.8, -8.), (0., 1.2, 35.))
STATE.target = enemy
other = Vehicle(81, 2, (6., 0., 36.), 0.)
ENTITIES[other.id] = other
STATE.player.shell.kind = 'ARMOR_PIERCING'
battle_with(quality=5, xray='always', hide_covered=True, show_all_visible=True)
check(g.comp is not None and g.comp.visible and any(bytearray(PUBLISHED[-1][0])),
      'AP primary map visible behind a light sign')
check(g.secondaries[other.id].pic and not g.xrays, 'secondary, target selection and xray agree')
check(g.cover_drops == 0 and not g.cover_failed and g.probes.points,
      'frame-level cover checks leave the light sign alone')
check(not g._behind_wall(enemy.id, enemy, hm.View(), STATE.time), 'focus can still select this target')

STATE.player.shell.kind = 'HOLLOW_CHARGE'
frames(700)
check(g.pic is None and not g.comp.visible and g.secondaries[other.id].pic is None
      and enemy.id in g.xrays, 'same sight line with HEAT gets just the silhouette')
STATE.player.shell.kind = 'ARMOR_PIERCING_CR'
frames(700)
check(g.pic and g.comp.visible and not g.xrays and g.secondaries[other.id].pic,
      'APCR restores both maps without camera motion')
planes.append((16., 107, 'rock'))
frames(500)
check(g.pic is None and not g.comp.visible and enemy.id in g.xrays,
      'a real wall behind the sign still invalidates the visible map')
planes.pop()
g.apply_settings({'quality': 6})
frames(500)
check(g.pic and g.comp.visible, 'the remaining prop is passable')
front = Vehicle(82, 2, (0., 0., 16.), 0.)
ENTITIES[front.id] = front
frames(800)
check(g.pic is None and not any(bytearray(PUBLISHED[-1][0])),
      'the foreground vehicle is never skipped with the prop')
finish()
