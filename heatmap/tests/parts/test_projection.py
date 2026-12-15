# -*- coding: utf-8 -*-
"""The opt-in projector. Simulate the client interface, not its material or depth buffer."""
import os
TESTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
execfile(os.path.join(TESTS_DIR, 'harness.py'))
import heatmap_3d as proj

module('gui')
module('gui.mods', heatmap_3d=proj)
module('constants', ARENA_PERIOD=Obj(AFTERBATTLE=3))
hm.Keys.KEY_J = 36
hm.Math.createIdentityMatrix = Matrix
shortcut = KeyEvent(hm.Keys.KEY_J, ctrl=True, shift=True)


class Node(Matrix):
    def __init__(self, transform):
        Matrix.__init__(self, transform)
        self.items = []

    def attach(self, s):
        assert not s.attached
        self.items.append(s)
        s.attached = True

    def detach(self, s):
        self.items.remove(s)
        s.attached = False


def geometry(vehicle):
    nodes = dict((p, Node(vehicle.part_matrix(p))) for p in (1, 2, 3))
    model = vehicle.appearance.compoundModel
    model.node = lambda name: nodes[{'hull': 1, 'turret': 2, 'gun': 3, 'Gun': 3}[name]]
    model.getPartGeometryLink = lambda p: p
    return nodes


class Sticker(object):
    fail = False
    uploads = 0

    def __init__(self, space):
        assert space == STATE.player.spaceID
        self.attached = False
        self.active = None

    def setLODDistance(self, distance):
        assert distance > 0

    def setupSuperModel(self, link, m):
        assert m.m == Matrix().m and link in (1, 2, 3)
        self.part = link

    def setAlpha(self, a):
        assert a == 1.0

    def setTextureData(self, data):
        assert self.attached and self.active is None
        assert data[:8] == b'\x89PNG\r\n\x1a\n'
        self.data = data
        Sticker.uploads += 1
        if self.fail:
            return False

    def addSticker(self, diffuse, bump, start, end, size, up, attributes):
        assert not diffuse and not bump and attributes == 32
        assert (end - start).length > .49 and size[0] == size[1] > 0
        assert abs(up.length - 1.) < 1e-5
        self.active = Sticker.uploads
        return self.active

    def delSticker(self, handle):
        assert handle == self.active and handle is not None
        self.active = None

    def clear(self):
        assert not self.attached
        self.active = None


def attached(nodes):
    return [s for node in nodes.values() for s in node.items]


hm.BigWorld.StickerModel = Sticker
nodes = geometry(enemy)
view = hm.View()
surface = proj.Surface(enemy, view, .01)
surface.hit(1, 0, 0., 0., 32.)
surface.hit(1, 1, 0., 0., 37.)
surface.hit(0, 1, 0., 0., 24.)
images = {}
list(surface.textures([hm.PEN, hm.NO_PEN], g.palette, hm.png_rgba, images))
check(images.keys() == [1], 'only parts with supported, visible samples are projected')
w, h, rgba = image_rgba(images[1][0])
check(w == h == 32 and rgba.count(g.palette[hm.PEN]) == 16 and g.palette[hm.NO_PEN] not in rgba
      and sum(1 for a in bytearray(rgba[3::4]) if a) == 16,
      'one 4x4 block after upsampling, closest hit wins, empty texels stay transparent')
start_world = nodes[1].applyPoint(images[1][1])
index = rgba.index(g.palette[hm.PEN]) // 4
offset_x = (index % w + 2. - .5 * w) * images[1][3] / w
offset_y = (.5 * h - index // w - 2.) * images[1][3] / h
sample = Vector3(*[start_world[i] + offset_x * view.right[i] + offset_y * view.up[i]
                   for i in range(3)])
expected = Vector3(*[view.pos[i] + view.fwd[i] * (32. - proj.MARGIN) for i in range(3)])
check((sample - expected).length < 1e-5, 'part-local texel centre returns to camera ray')
projector = proj.Projector(hm.log)
projector.show(enemy, images)
projector.show(enemy, images)
check(Sticker.uploads == 1, 'identical images and projection planes skip uploads')
surface = proj.Surface(enemy, view, .001)
for j in range(4):
    for i in range(131):
        surface.hit(1, 0, .001 * i, .001 * j, 30.)
images = {}
list(surface.textures([hm.PEN], g.palette, hm.png_rgba, images))
w, h, rgba = image_rgba(images[1][0])
check(w == h == 128 and rgba.count(g.palette[hm.PEN]) == 125 * 4,
      'large regular grid fills rows without holes and respects the cap')
projector.show(enemy, images)
check(Sticker.uploads == 2 and len(attached(nodes)) == 1,
      'a changed PNG replaces the old sticker without adding a model')
projector.clear()

def gap_coverage(second_column):
    pair = proj.Surface(enemy, view, .01)
    pair.hit(1, 0, 0., 0., 30.)
    pair.hit(1, second_column, .02, 0., 30.)
    result = {}
    list(pair.textures([hm.NO_PEN] * 4, g.palette, hm.png_rgba, result, 4))
    return image_rgba(result[1][0])[2].count(g.palette[hm.NO_PEN])

check(gap_coverage(1) == 48 and gap_coverage(2) == 32,
      'adjacent originals can bridge a projection crack, an occluded sample stays transparent')

STATE.target = enemy
battle_with(quality=5, hide_covered=True, best_point=True, show_all_visible=False, xray='off')
check(g.projector is None and g.comp.visible, 'default 2D')
del hm.BigWorld.StickerModel
game.handleKeyEvent(shortcut)
frames(400)
check(g.projector is None and g.comp.visible, 'missing engine API preserves 2D')
hm.BigWorld.StickerModel = Sticker
check(game.handleKeyEvent(shortcut) and g.projector is not None, 'Ctrl+Shift+J starts 3D')
frames(600)
parts = sorted(s.part for s in attached(nodes))
check(1 in parts and 2 in parts and len(parts) == len(set(parts)),
      'one attachment per visible part across passes: %r' % parts)
check(g.comp.visible and g.pic is not None and
      0 < ord(g.projector.tint[hm.PEN][3]) < ord(g.palette[hm.PEN][3]),
      'unlit tint is weaker than an opaque duplicate')
check(PNGS[-1][0] == hm.map_from_codes(bytearray(PUBLISHED[-1][0]), PUBLISHED[-1][1],
                                       PUBLISHED[-1][2], g.projector.tint),
      'the tint covers exactly the calculated cells, including the tracks')
check(g.projector.tint[hm.NO_PEN][:3] == b'\xff\x00\x00'
      and g.projector.colours[hm.RICOCHET][:3] == b'\xff\x20\x48'
      and g.palette[hm.RICOCHET][:3] == b'\x88\x00\x00',
      'opaque red channel and vivid ricochet colour in 3D keep the 2D palette intact')
for sticker in attached(nodes):
    w, h, rgba = image_rgba(sticker.data)
    check(32 <= w == h <= 128 and any(bytearray(rgba[3::4])) and 0 in bytearray(rgba[3::4]),
          'part %d has a bounded transparent PNG with visible samples' % sticker.part)
decal_palette, tint_palette = g.projector.colours[:], g.projector.tint[:]
old_alpha, old_pic, old_layers = g.cfg['alpha'], g.pic, attached(nodes)
g.apply_settings({'alpha': 0.})
check(g.pic is old_pic and attached(nodes) == old_layers and g.comp.visible,
      'dragging the 2D opacity slider keeps the active 3D picture attached')
frames(100)
check(g.projector.colours == decal_palette and ord(decal_palette[hm.PEN][3]) == 255 and
      g.projector.tint == tint_palette and ord(g.palette[hm.PEN][3]) == 0,
      'fully transparent 2D does not change decals or their 3D tint')
g.apply_settings({'alpha': old_alpha})
g.apply_settings({'projection_boost': 0.})
frames(450)
check(attached(nodes) and not g.comp.visible, 'zero boost leaves decals alone')
g.apply_settings({'projection_boost': .65})
frames(450)
WALL['x'] = 100.
frames(400)
check(not attached(nodes) and g.projector is not None, 'a wall removes the projected map')
g.apply_settings({'hide_covered': False})
frames(500)
check(attached(nodes), 'cover off sends the texture even behind a wall for a client depth test')
WALL['x'] = None
g.apply_settings({'quality': 6, 'hide_covered': True})
frames(500)
check(attached(nodes), 'leaving cover restores the map')
other = Vehicle(70, 2, (0., 0., 14.), 0.)
ENTITIES[other.id] = other
other_nodes = geometry(other)
STATE.target = other
frames(500)
check(not attached(nodes) and attached(other_nodes), 'changing target detaches old layers')

STATE.cam = look_at((0., 1., -12.), (0., 1., 40.))
enemy.matrix.setRotateY(0.)
enemy.matrix.translation = (0., 0., 40.)
enemy.turret_yaw = 0.
nodes = geometry(enemy)
STATE.target = enemy
frames(600)
check(g.projector is not None and not attached(nodes) and not attached(other_nodes)
      and not any(bytearray(PUBLISHED[-1][0])), 'nearer vehicle fully hides the rear map')
other.matrix.translation = (1.7, 0., 14.)
frames(700)
check(attached(nodes) and hm.SEAM in bytearray(PUBLISHED[-1][0]),
      'partial overlap restores the visible surface with a seam')
previous_cost = g.projector.previous_cost
check(game.handleKeyEvent(shortcut) and not attached(nodes), 'manual 2D detaches immediately')
check((g.cost, g.cost_dirty) == previous_cost, '3D does not overwrite the 2D calibration')
frames(500)
check(g.comp.visible, 'the 2D texture is restored')
Sticker.fail = True
game.handleKeyEvent(shortcut)
frames(500)
check(g.projector is None and not attached(nodes) and g.comp.visible,
      'a rejected texture releases its attachment and falls back to 2D')
Sticker.fail = False
game.handleKeyEvent(shortcut)
frames(500)
check(attached(nodes), '3D can be retried after a failure')
g.on_arena_state(False, 3)
check(not attached(nodes) and g.projector is None, 'early cleanup at AFTERBATTLE')
EVENTS.onAvatarBecomeNonPlayer()
EVENTS.onAvatarReady()
check(g.projector is None, 'the next battle defaults to 2D')

# A fence can be visible to graphics while being skipped by the usual camera
# query. The physical mask and the automatic renderer must stay independent.
del ENTITIES[other.id]
FENCE = dict(active=False, calls=0, broken=False)
def visible_scene(space, a, b, flags):
    if flags == 0:
        FENCE['calls'] += 1
        if FENCE['broken']:
            raise RuntimeError('unsupported mask')
        if FENCE['active']:
            return Obj(closestPoint=Vector3(0., 1., 12.))
    return collide_segment(space, a, b, 128)

hm.BigWorld.collideSegment = visible_scene
g.apply_settings({'quality': 5, 'xray': 'always', 'debug': True})
frames(400)
check(g.comp.visible and not FENCE['calls'], 'manual 2D never probes visual obstacles')
game.handleKeyEvent(PANEL_KEY)
check(click(('render_mode', 'auto')) and saved()['render_mode'] == 'auto',
      'menu saves automatic mode')
panel_png('panel_auto.png')
g.panel.close()
frames(500)
check(g.projector.auto and not g.projector.flat and attached(nodes), 'no obstacle shows 3D')
check(g.mode_comp.visible and g.mode_comp.textureName == g.mode_textures['3D'],
      'published open target is labelled 3D')
auto_tint = g.projector.tint[:]
check(ord(auto_tint[hm.PEN][3]) == 166, 'custom 65% tint persists across battles')
calls = FENCE['calls']
frames(100)
check(0 < FENCE['calls'] - calls <= 54, 'periodic detection is bounded on a parked target')
FENCE['active'] = True
frames(450)
check(g.projector.flat and not attached(nodes) and g.comp.visible and g.pic
      and PNGS[-1][0] == PNGS[-1][1], 'a visual-only fence gets a full 2D map')
check(g.mode_comp.visible and g.mode_comp.textureName == g.mode_textures['2D'],
      'published fence fallback is labelled 2D')
g.apply_settings({'alpha': .25})
frames(450)
check(g.projector.flat and g.comp.visible and ord(g.palette[hm.PEN][3]) == 63 and
      PNGS[-1][0] == PNGS[-1][1], 'automatic fallback uses the 2D slider')
FENCE['active'] = False
frames(15)
check(g.projector.flat, 'no flicker through a short gap')
frames(500)
check(not g.projector.flat and attached(nodes), 'a clear view automatically restores decals')
check(ord(g.projector.colours[hm.PEN][3]) == 255 and g.projector.tint == auto_tint,
      'automatic return to 3D ignores the changed 2D slider')
store_hit = proj.Surface.hit
proj.Surface.hit = lambda *args: None   # no projectable surface (only tracks visible)
g._drop()
frames(450)
check(not attached(nodes) and g.published_mode == '2D' and PNGS[-1][0] == PNGS[-1][1],
      'a track-only view uses the full 2D palette and label')
proj.Surface.hit = store_hit
g.apply_settings({'alpha': old_alpha})
frames(450)
check(attached(nodes) and g.published_mode == '3D', 'projectable parts restore 3D')
WALL['x'] = -.1
frames(100)
check(not g.projector.flat and attached(nodes), 'one occluded hull corner keeps 3D')
WALL['x'] = .2
frames(450)
check(g.projector.flat and not attached(nodes) and g.comp.visible and g.pic is not None
      and enemy.id not in g.xrays, 'partial wall keeps the visible cells on the primary map')
WALL['x'] = 100.
frames(550)
check(g.projector.flat and not attached(nodes) and g.pic is None and not g.comp.visible
      and enemy.id in g.xrays and g.xrays[enemy.id].comp.visible,
      'solid cover leaves only the enabled 2D silhouette, even on the primary')
check(not g.mode_comp.visible, 'no label when the map itself is hidden')
WALL['x'] = None
frames(500)
check(attached(nodes) and enemy.id not in g.xrays, 'no stale silhouette after cover')
game.handleKeyEvent(shortcut)
check(g.projector is None and saved()['render_mode'] == 'auto',
      'hotkey temporarily overrides the menu')
check(not g.mode_comp.visible, 'manual mode hides the auto label')
EVENTS.onAvatarBecomeNonPlayer()
EVENTS.onAvatarReady()
frames(500)
check(g.projector.auto and attached(nodes), 'automatic selection persists across battles')
FENCE['broken'] = True
frames(500)
check(g.projector.flat and not attached(nodes) and g.comp.visible,
      'unsupported detection API falls back to 2D')
FENCE['broken'] = False
FENCE['active'] = True
game.handleKeyEvent(PANEL_KEY)
check(click(('render_mode', '3d')) and saved()['render_mode'] == '3d', 'menu saves 3D')
frames(500)
check(attached(nodes) and not g.projector.auto, 'manual 3D ignores a visual-only fence')
check(click(('render_mode', '2d')) and saved()['render_mode'] == '2d'
      and g.projector is None and not attached(nodes), 'menu returns to 2D immediately')
g.panel.close()
frames(500)
check(g.comp.visible and not g.errors, 'regular map after mode changes')

# A distant target should keep a real grid and 3D decals even if a camera
# angle changes. A disabled probe mode does not imply a forced flat map.
FENCE['active'] = False
enemy.matrix.translation = (0., 0., 375.)
nodes = geometry(enemy)
STATE.cam = look_at((0., 3., -12.), (0., 1., 375.))
g.apply_settings({'render_mode': 'auto', 'quality': 5})
frames(500)
check(g.projector and not g.projector.flat and attached(nodes)
      and PUBLISHED[-1][1] >= 24 and g.comp.visible,
      'distant 375 m target in auto gets 3D and a %dx%d grid' % PUBLISHED[-1][1:3])
enemy.matrix.translation = (0., 0., 40.)
g._drop()
nodes = geometry(enemy)
STATE.cam = look_at((0., 30., -12.), (0., 1., 40.))
frames(600)
check(g.projector and not g.projector.flat and attached(nodes) and g.comp.visible,
      'raising the camera preserves the map on an open target')
game.handleKeyEvent(PANEL_KEY)
check(click(('reset',)) and saved()['render_mode'] == '2d' and g.projector is None
      and not attached(nodes), 'reset returns to saved 2D and drops layers')
g.panel.close()
cfg = saved()
cfg.pop('auto_label')
cfg['projection_boost'] = .65
json.dump(cfg, open(CONFIG, 'w'))
check(hm._load_config(ROOT)['projection_boost'] == .20, 'migrate the 1.24 default tint once')
cfg['projection_boost'] = .35
json.dump(cfg, open(CONFIG, 'w'))
check(hm._load_config(ROOT)['projection_boost'] == .35, 'keep manually adjusted tint')
finish()
