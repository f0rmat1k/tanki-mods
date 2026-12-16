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

# Split the original grid before any resampling. A covered sample must
# leave a true hole in the decal as well as a nonempty screen patch.
surface = proj.Surface(enemy, view, .01)
surface.hit(1, 0, 0., 0., 32.)
surface.hit(1, 1, .01, 0., 32., True)
surface.hit(1, 2, .02, 0., 32.)
test_codes = bytearray([hm.PEN, hm.NO_PEN, hm.PEN])
images = {}
list(surface.textures(test_codes, g.palette, hm.png_rgba, images, 3))
check(surface.patches(test_codes) == bytearray([0, hm.NO_PEN, 0]) and
      g.palette[hm.NO_PEN] not in image_rgba(images[1][0])[2] and
      image_rgba(images[1][0])[2].count(g.palette[hm.PEN]) == 32,
      'the same cell cannot be both a decal and a patch')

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
check(not g.comp.visible and g.pic is not None and g.pic_sig is None,
      'manual projection has no screen duplicate')
decals = g.projector.colours
check(all(sum(bytearray(decals[i][:3])) > sum(bytearray(g.palette[i][:3]))
          for i in (hm.PEN, hm.MARGINAL, hm.NO_PEN, hm.RICOCHET, hm.NO_DAMAGE))
      and decals[hm.GRAD_BASE] == decals[hm.PEN]
      and decals[hm.GRAD_BASE + hm.GRAD_COUNT - 1] == decals[hm.NO_PEN]
      and decals[hm.RICOCHET] != decals[hm.NO_PEN]
      and decals[hm.MISS] == b'\0' * 4 and decals[hm.SEAM][:3] == g.palette[hm.SEAM][:3]
      and g.palette[hm.NO_PEN][:3] == b'\xff\x00\x00'
      and g.palette[hm.RICOCHET][:3] == b'\x88\x00\x00',
      'brighter decals and gradient preserve the empty cells, dark seams and 2D palette')
stock = g.cfg['colors']
g.cfg['colors'] = dict(stock, pen='#123456', ricochet='#AA11EE')
g._projection_colours()
check(g.projector.colours[hm.GRAD_BASE] == g.projector.colours[hm.PEN] == b'\x12\x34\x56\xff'
      and g.projector.colours[hm.RICOCHET] == b'\xaa\x11\xee\xff',
      'custom endpoints and ricochet colour survive in the decal palette')
g.cfg['colors'] = stock
g._projection_colours()
for sticker in attached(nodes):
    w, h, rgba = image_rgba(sticker.data)
    check(32 <= w == h <= 128 and any(bytearray(rgba[3::4])) and 0 in bytearray(rgba[3::4]),
          'part %d has a bounded transparent PNG with visible samples' % sticker.part)
decal_palette = g.projector.colours[:]
old_alpha, old_pic, old_layers = g.cfg['alpha'], g.pic, attached(nodes)
g.apply_settings({'alpha': 0.})
check(g.pic is old_pic and attached(nodes) == old_layers and not g.comp.visible,
      'dragging the 2D opacity slider keeps the active 3D picture attached')
frames(100)
check(g.projector.colours == decal_palette and ord(decal_palette[hm.PEN][3]) == 255 and
      g.pic_sig is None and ord(g.palette[hm.PEN][3]) == 0,
      'fully transparent 2D does not change decals')
g.apply_settings({'alpha': old_alpha})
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
FENCE = dict(active=False, calls=0, broken=False, ridge=False)
def visible_scene(space, a, b, flags):
    if FENCE['active'] == 'prop' and a.z < 12. < b.z:
        u = (12. - a.z) / (b.z - a.z)
        return Obj(matKind=73, closestPoint=Vector3(a.x + u * (b.x - a.x),
                                                     a.y + u * (b.y - a.y), 12.))
    if FENCE['ridge'] and a.z < 12. < b.z:
        u = (12. - a.z) / (b.z - a.z)
        y = a.y + u * (b.y - a.y)
        if y < 1.56:
            return Obj(matKind=107, closestPoint=Vector3(a.x + u * (b.x - a.x), y, 12.))
    if flags == 0:
        FENCE['calls'] += 1
        if FENCE['broken']:
            raise RuntimeError('unsupported mask')
        if FENCE['active'] is True or (FENCE['active'] == 'left' and b.x < 0.):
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
check(g.projector.auto and not g.comp.visible and attached(nodes), 'no obstacle shows 3D')
check(g.mode_comp.visible and g.mode_comp.textureName == g.mode_textures['3D'],
      'published open target is labelled 3D')
check(g.pic_sig is None and not g.comp.visible, 'open target writes no screen cells')
calls = FENCE['calls']
frames(100)
check(0 < FENCE['calls'] - calls <= 54, 'periodic detection is bounded on a parked target')
FENCE['ridge'] = True
frames(450)
check(g.projector.probe_mask == 0 and [s.part for s in attached(nodes)] == [2]
      and g.published_mode == '3D' and not g.comp.visible and enemy.id not in g.xrays,
      'hill hides all six probes, exposed turret roof keeps only its 3D decal')
FENCE['ridge'] = False
frames(450)
check(1 in g.projector.layers and g.published_mode == '3D',
      'lowering the hill restores the hull without a 2D transition')
FENCE['active'] = 'left'
frames(450)
check(g.published_mode == '3D+' and attached(nodes) and g.comp.visible,
      'partial fence keeps 3D with a local screen patch')
cells, width, height, rect, _ = PUBLISHED[-1]
screen = g.pic_sig[2]
check(0 < sum(bool(c) for c in bytearray(screen)) < sum(bool(c) for c in bytearray(cells)),
      'the screen patch covers only part of the target')
check(all((c == 0 or orig == c) for c, orig in zip(bytearray(screen), bytearray(cells))),
      'screen cells preserve the final grid and occlusion')
check(g.mode_comp.textureName == g.mode_textures['3D+'], 'mixed mode label')
check(PNGS[-1][0] == hm.map_from_codes(bytearray(screen), width, height, g.palette),
      'only the sparse screen mask is encoded')
g.apply_settings({'alpha': .25})
frames(450)
check(g.published_mode == '3D+' and ord(g.palette[hm.PEN][3]) == 63 and
      PNGS[-1][0] == hm.map_from_codes(bytearray(g.pic_sig[2]), width, height, g.palette) and
      ord(g.projector.colours[hm.PEN][3]) == 255, 'opacity affects only the patch')
FENCE['active'] = True
frames(450)
check(not attached(nodes) and g.comp.visible and g.pic and PNGS[-1][0] == PNGS[-1][1],
      'a visual-only fence over the whole target gets a full 2D map')
check(g.mode_comp.visible and g.mode_comp.textureName == g.mode_textures['2D'],
      'published fence fallback is labelled 2D')
g.apply_settings({'hide_covered': False})
frames(450)
check(g.probes.points and g.comp.visible, 'auto still tracks a fence with manual cover off')
WALL['x'] = 100.
frames(2)
check(not g.comp.visible, 'solid cover cancels the 2D fallback within two frames')
WALL['x'] = None
g.apply_settings({'hide_covered': True})
FENCE['active'] = False
frames(500)
check(attached(nodes) and not g.comp.visible and g.pic_sig is None,
      'a clear view automatically restores decals and removes the patch')
g.apply_settings({'alpha': old_alpha})
WALL['x'] = -.1
frames(100)
check(not g.comp.visible and attached(nodes), 'one occluded hull corner keeps 3D')
WALL['x'] = .2
frames(450)
check(attached(nodes) and not g.comp.visible and g.pic is not None
      and enemy.id not in g.xrays, 'partial wall keeps even a sliver of visible 3D')
WALL['x'] = 100.
frames(550)
check(not attached(nodes) and g.pic is None and not g.comp.visible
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
check(g.projector.probe_failed and attached(nodes) and g.comp is None,
      'unsupported visual check keeps physical cover and 3D')
g.scene_cover.lookup = lambda s, a, b, p, cb: (True, p, Vector3(0., 0., -1.), 73, 'prop')
g.scene_cover.descriptors = Obj(g_cache=Obj(getDescByFilename=lambda name: {'health': 10}))
FENCE['active'] = 'prop'
frames(450)
check(g.published_mode == '2D' and g.comp.visible and not attached(nodes),
      'a confirmed destructible can request 2D with just the physical trace')
FENCE['active'] = False
frames(450)
check(g.published_mode == '3D' and attached(nodes) and not g.comp.visible,
      'removing the destructible restores 3D without camera motion or visual probes')
Sticker.fail = True
g.apply_settings({'quality': 6})
frames(140)
check(g.projector.auto and g.projector.failed_id == enemy.id and
      g.published_mode == '2D' and g.comp.visible and not attached(nodes),
      'rejected decal in auto temporarily shows a 2D map')
Sticker.fail = False
frames(450)
check(g.projector.failed_id is None and g.published_mode == '3D' and
      attached(nodes) and not g.comp.visible, 'auto retries decals after the cooldown')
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
check(g.projector and not g.comp.visible and attached(nodes)
      and PUBLISHED[-1][1] >= 24,
      'distant 375 m target in auto gets 3D and a %dx%d grid' % PUBLISHED[-1][1:3])
enemy.matrix.translation = (0., 0., 40.)
g._drop()
nodes = geometry(enemy)
STATE.cam = look_at((0., 30., -12.), (0., 1., 40.))
frames(600)
check(g.projector and not g.comp.visible and attached(nodes),
      'raising the camera preserves the map on an open target')
# The current and off-centre vehicles keep their nodes when focus switches.
STATE.cam = look_at((0., 1.8, -8.), (0., 1., 40.))
side = Vehicle(81, 2, (7., 0., 40.), 0.)
left = Vehicle(82, 2, (-7., 0., 40.), 0.)
ENTITIES[side.id], ENTITIES[left.id] = side, left
right_nodes, left_nodes = geometry(side), geometry(left)
g.apply_settings(dict(show_all_visible=True, debug=False, best_point=False, own_front=False,
                      threat_marks=False, clip_marks=False))
frames(800)
check(all(attached(group) for group in (nodes, right_nodes, left_nodes)),
      'primary and both off-centre vehicles have 3D surfaces')
check(all(ov.comp is None and ov.pic and not ov.files for ov in g.secondaries.values()),
      'secondary open targets allocate no GUI maps or files')
before = [attached(group) for group in (nodes, right_nodes, left_nodes)]
STATE.target = side
frames(1)
check(g.target is side and enemy.id in g.secondaries and
      before == [attached(group) for group in (nodes, right_nodes, left_nodes)],
      'focus handoff preserves exact live attachments')
frames(300)
STATE.target = enemy
frames(300)
check(all(len(set(s.part for s in attached(group))) == len(attached(group)) > 0
          for group in (nodes, right_nodes, left_nodes)), 'focus never duplicates stickers')
FENCE['active'] = 'left'
frames(550)
check(g.published_mode == '3D+' and not attached(left_nodes)
      and g.secondaries[left.id].comp.visible and attached(right_nodes),
      'independent 3D, partial fence, and full fence on the same frame')
WALL['x'] = -1.
frames(550)
check(not attached(left_nodes) and not g.secondaries[left.id].comp.visible
      and left.id in g.xrays and attached(right_nodes), 'wall behind fence hides just one vehicle')
WALL['x'] = None
FENCE['active'] = False
frames(600)
check(attached(left_nodes) and left.id not in g.xrays and not g.secondaries[left.id].comp.visible,
      'secondary parked behind removed cover returns to 3D')
side.matrix.translation = (350., 0., 40.)
frames(3)
check(not attached(right_nodes) and side.id not in g.secondaries,
      'offscreen secondary releases its nodes')
side.matrix.translation = (7., 0., 40.)
frames(400)
check(attached(right_nodes), 'returning secondary receives decals again')
g._toggle_projection()
check(not any(attached(group) for group in (nodes, right_nodes, left_nodes)),
      'hotkey clears all vehicles together')
g._toggle_projection()
frames(650)
check(all(attached(group) for group in (nodes, right_nodes, left_nodes)), 'hotkey restores all')

# Ten targets are in the same frustum. Cost a ray, hold the rest of the mock
# clock still, and count actual model commits per tick rather than texture files.
extra = []
for k, x in enumerate((-28., -21., -14., 14., 21., 28., 35.)):
    obj = Vehicle(100 + k, 2, (x, 0., 40.), 0.)
    ENTITIES[obj.id] = obj
    extra.append(geometry(obj))
g.apply_settings(dict(quality=5, slice_ms=2.5, xray='off', show_all_visible=True))
RAY_COST[0] = g.cost = 15e-6
time.clock = lambda: _clock_extra[0]
original_show = proj.Projector.show
writes, samples = [], []
def measured_show(self, vehicle, images):
    writes[-1] += 1
    original_show(self, vehicle, images)
proj.Projector.show = measured_show
for tick in xrange(550):
    start = time.clock()
    writes.append(0)
    frames(1, dt=.005)
    samples.append((time.clock() - start) * 1000)
proj.Projector.show = original_show
time.clock = _mock_clock
RAY_COST[0] = 60e-6
check(len(g.secondaries) == 9 and all(attached(n) for n in extra + [nodes, left_nodes, right_nodes]),
      'ten vehicles including the ninth secondary have decals (%d side maps)' % len(g.secondaries))
check(max(writes) == 1, 'at most one vehicle commits 3D surfaces per frame')
check(max(samples) < 3., 'ten vehicles share a simulated 2.5 ms ray budget: peak %.3f ms' % max(samples))
check(not g.errors and all(not ov.files for ov in g.secondaries.values()),
      'no secondary screen textures on open terrain')
EVENTS.onAvatarBecomeNonPlayer()
check(not g.secondaries and not any(attached(group) for group in (nodes, right_nodes, left_nodes)),
      'battle cleanup releases every live projector')
check(not any(attached(n) for n in extra), 'all additional vehicles released')
for eid in range(100, 107):
    del ENTITIES[eid]
EVENTS.onAvatarReady()
frames(200)
game.handleKeyEvent(PANEL_KEY)
check(click(('reset',)) and saved()['render_mode'] == '2d' and g.projector is None
      and not attached(nodes), 'reset returns to saved 2D and drops layers')
g.panel.close()
cfg = saved()
cfg.pop('auto_label')
cfg['projection_boost'] = .65
json.dump(cfg, open(CONFIG, 'w'))
check('projection_boost' not in hm._load_config(ROOT) and 'projection_boost' not in saved(),
      'remove obsolete tint setting on migration')
finish()
