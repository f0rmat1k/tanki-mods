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
check(rgba.count(g.palette[hm.PEN]) == 1 and g.palette[hm.NO_PEN] not in rgba
      and sum(1 for a in bytearray(rgba[3::4]) if a) == 1,
      'the closest hit wins the texel, empty texels stay transparent')
start_world = nodes[1].applyPoint(images[1][1])
index = rgba.index(g.palette[hm.PEN]) // 4
offset_x = (index % w + .5 - .5 * w) * images[1][3] / w
offset_y = (.5 * h - index // w - .5) * images[1][3] / h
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
check(not g.comp.visible and g.pic is not None, 'no duplicate 2D map')
for sticker in attached(nodes):
    w, h, rgba = image_rgba(sticker.data)
    check(w == h <= 128 and any(bytearray(rgba[3::4])) and 0 in bytearray(rgba[3::4]),
          'part %d has a bounded transparent PNG with visible samples' % sticker.part)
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
finish()
