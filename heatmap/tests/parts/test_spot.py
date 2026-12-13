# -*- coding: utf-8 -*-
"""Part 'spot' of the offline test of mod_heatmap (see run_offline.py, which runs all the parts
at once). The spot light: would a shot now get the player spotted."""
import os
TESTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
execfile(os.path.join(TESTS_DIR, 'harness.py'))
import struct  # noqa: E402
import zipfile  # noqa: E402

# ---- a map of our own: a space.bin with bushes where the checks want them ----
BUSH_SRT = 'vegetation/Shrubs/Bush_Test.srt'
TREE_SRT = 'vegetation/Trees/Tree_Test_20m.srt'


def srt_file(extents):
    return b'SRT 06.0.0' + b'\x00' * 10 + struct.pack('<6f', *extents) + b'\x00' * 64


def space_bin(bushes):
    """A space.bin with string table and SpeedTree instances: bushes [(srt path, x, y, z)]."""
    paths = sorted(set(b[0] for b in bushes))
    keys = dict((p, 1000 + i) for i, p in enumerate(paths))
    blob = b''.join(paths)
    table, at = b'', 0
    for p in paths:
        table += struct.pack('<III', keys[p], at, len(p))
        at += len(p)
    bwst = struct.pack('<II', 12, len(paths)) + table + struct.pack('<I', len(blob)) + blob
    sptr = struct.pack('<II', 80, len(bushes))
    for path, x, y, z in bushes:
        sptr += struct.pack('<16f', 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1)
        sptr += struct.pack('<I', keys[path]) + b'\x00' * 12
    sections = [(b'BWST', bwst), (b'SpTr', sptr)]
    head = b'BWTB' + struct.pack('<I', 1) + b'\x00' * 12 + struct.pack('<I', len(sections))
    off = len(head) + 24 * len(sections)
    table, body = b'', b''
    for magic, data in sections:
        table += magic + struct.pack('<IQQ', 1, off + len(body), len(data))
        body += data
    return head + table + body


FILES[BUSH_SRT] = srt_file((-4.0, -1.0, -3.0, 4.0, 5.0, 3.0))
FILES[TREE_SRT] = srt_file((-3.0, 0.0, -3.0, 3.0, 20.0, 3.0))


def use_map(name, bushes):
    FILES['spaces/%s/space.bin' % name] = space_bin(bushes)
    STATE.player.arena = Obj(arenaType=Obj(geometryName=name))


# ---- the player's vehicle and an enemy 250 m ahead ----
STATE.target = None
del ENTITIES[enemy.id]
me = Vehicle(1, 1, (0.0, 0.0, 0.0), 0.0)
ENTITIES[me.id] = me
STATE.player.vehicleTypeDescriptor = Obj(
    type=Obj(compactDescr=5001, invisibility=(0.2, 0.4)),
    miscAttrs={'invisibilityFactor': 1.0, 'invisibilityFactorAtShot': 0.3},
    gun=Obj(invisibilityFactorAtShot=0.3))
SPEED = [0.0]
STATE.player.getOwnVehicleSpeeds = lambda: (SPEED[0], 0.0)
spotter = Vehicle(70, 2, (0.0, 0.0, 250.0), math.radians(180.0))
spotter.typeDescriptor.turret = Obj(circularVisionRadius=400.0)
ENTITIES[spotter.id] = spotter
use_map('open_field', [])
g.cfg['debug'] = True
# the heatmap off: the light does without it, and the rays counted below are the light's
g.apply_settings({'spot_light': True, 'fire_count': True, 'enabled': False})


def light():
    """What the light shows: 2 red, 1 yellow, 0 green, None off; and its picture."""
    c = g.spot.comp
    check(c is not None and c.visible and c in ROOTS, 'the light is on screen')
    return g.spot.lit


def settle():
    g.spot.found.clear()
    frames(30)
    return light()


check(abs(g.spot.camo(STATE.player) - 0.12) < 1e-9,
      'concealment at a shot from the vehicle type: 40% still, a third of it at a shot')
check(settle() == 2, 'in the open, 250 m from an enemy that sees 400 m: red')
c = g.spot.comp
lamp = int(round(hm.LIGHT_LAMP))
check(abs(c.position[0] + c.width / 1920.0) < 0.01
      and abs((1.0 - c.position[1]) / 2.0 * 1080 + c.height - (1080 - 150)) < 1.0,
      'the light stands in the middle, its bottom 150 px over the bottom of the screen')
with open(os.path.join(CACHE, c.textureName.split('/')[-1]), 'rb') as f:
    open(os.path.join(OUT, 'spot_red.png'), 'wb').write(f.read())
# a bush 150 m from the player on the sight line: hidden
use_map('one_bush', [(BUSH_SRT, 0.0, 0.0, 100.0)])
check(settle() == 0, 'a bush far ahead on the line: green')
check(g.spot.flora is not None and len(g.spot.flora.items) == 1 and g.spot.flora_map == 'one_bush',
      'the trees and bushes of the map are read when it changes')
with open(os.path.join(CACHE, g.spot.comp.textureName.split('/')[-1]), 'rb') as f:
    open(os.path.join(OUT, 'spot_green.png'), 'wb').write(f.read())
# the same bush right in front of the player: a shot gives it away
use_map('near_bush', [(BUSH_SRT, 0.0, 0.0, 8.0)])
check(settle() == 2, 'a bush within 15 m of the player does not hide a shot: red')
# a bush beside the line does not count
use_map('bush_aside', [(BUSH_SRT, 30.0, 0.0, 100.0)])
check(settle() == 2, 'a bush 30 m beside the line: red')
# a crown high over the line does not count either
use_map('tree', [(TREE_SRT, 0.0, 0.0, 100.0)])
check(settle() == 2, 'under the crown of a tall tree the line is open: red')
# nearer: the answer depends on the enemy's crew
use_map('one_bush_2', [(BUSH_SRT, 0.0, 0.0, 100.0)])
spotter.matrix.translation = (0.0, 0.0, 192.0)
check(settle() == 1, 'nearer, only an enemy with a good crew and equipment sees: yellow')
with open(os.path.join(CACHE, g.spot.comp.textureName.split('/')[-1]), 'rb') as f:
    open(os.path.join(OUT, 'spot_yellow.png'), 'wb').write(f.read())
g.apply_settings({'spot_view_max': 1.0})
check(settle() == 0, 'with spot_view_max 1.0 that is green')
g.apply_settings({'spot_view_max': 1.3})
# two bushes: hidden even close
use_map('two_bushes', [(BUSH_SRT, 0.0, 0.0, 100.0), (BUSH_SRT, 0.0, 0.0, 60.0)])
spotter.matrix.translation = (0.0, 0.0, 120.0)
check(settle() == 0, 'two bushes on the line: hidden 120 m away')
# 50 m: always seen
spotter.matrix.translation = (0.0, 0.0, 45.0)
check(settle() == 2, 'nearer than 50 m: red whatever is between')
spotter.matrix.translation = (0.0, 0.0, 250.0)
# a building between: hidden
use_map('open_field_2', [])
WALL['x'] = 5.0
check(settle() == 0, 'a building between: green')
WALL['x'] = None
check(settle() == 2, 'red again in the open')


# ---- over the light: how many enemies the gun has a clear line to ----
def in_line():
    n = g.spot.count_comp
    check(n is not None and n.visible and n in ROOTS, 'the number is on screen')
    return int(n.textureName.split('/')[-1].split('_')[2])


check(in_line() == 1, 'one enemy in the open: 1 over the light')
n, c = g.spot.count_comp, g.spot.comp
check(abs(n.position[0] + n.width / 1920.0 - (c.position[0] + c.width / 1920.0)) < 0.01
      and n.position[1] - n.height * 2.0 / 1080 > c.position[1]
      and abs(n.position[1] - n.height * 2.0 / 1080 - c.position[1] - 30 * 2.0 / 1080) < 0.01,
      'it stands over the middle of the light, 30 px above it')
check([hm.count_rgb(k) for k in (0, 1, 2, 3, 7)] ==
      [(150, 150, 150), (70, 230, 80), (70, 230, 80), (235, 60, 50), (235, 60, 50)],
      'grey for none, green for one or two, red for three and more')


def png_colours(path):
    """The colours of the solid pixels of one of the mod's PNGs (RGBA rows, no filter)."""
    import struct as _s
    import zlib as _z
    data = open(path, 'rb').read()
    p, idat, w = 8, b'', 0
    while p < len(data):
        n = _s.unpack('>I', data[p:p + 4])[0]
        tag, body = data[p + 4:p + 8], data[p + 8:p + 8 + n]
        if tag == b'IHDR':
            w = _s.unpack('>I', body[:4])[0]
        elif tag == b'IDAT':
            idat += body
        p += 12 + n
    raw = bytearray(_z.decompress(idat))
    row = 1 + 4 * w
    out = set()
    for r in xrange(len(raw) // row):
        for i in xrange(w):
            o = r * row + 1 + 4 * i
            if raw[o + 3] == 255:
                out.add((raw[o], raw[o + 1], raw[o + 2]))
    return out


# the pictures themselves have those colours: the number of 1 is green, of 3 red, of 0 grey
for k, rgb in ((1, (70, 230, 80)), (3, (235, 60, 50)), (0, (150, 150, 150))):
    tex = g.spot._picture(g.spot.count_tex, k, 'hm_count_%d_%d.png' % (k, os.getpid()),
                          lambda k=k: hm.number_png(str(k), 72, hm.count_rgb(k)))[0]
    colours = png_colours(os.path.join(CACHE, tex.split('/')[-1]))
    check(colours == set([rgb]), 'the picture of %d is drawn in %r (%r)' % (k, rgb, colours))
with open(os.path.join(CACHE, n.textureName.split('/')[-1]), 'rb') as f:
    open(os.path.join(OUT, 'spot_count_1.png'), 'wb').write(f.read())
WALL['x'] = 5.0
settle()
check(in_line() == 0, 'behind a building: 0')
WALL['x'] = None
blocker = Vehicle(71, 1, (0.0, 0.0, 125.0), 0.0)     # an ally right on the line
ENTITIES[blocker.id] = blocker
settle()
check(in_line() == 0, 'an ally on the line: 0')
del ENTITIES[blocker.id]
behind = Vehicle(72, 2, (20.0, 0.0, -150.0), 0.0)     # off the screen, behind the player
behind.typeDescriptor.turret = Obj(circularVisionRadius=400.0)
ENTITIES[behind.id] = behind
settle()
check(in_line() == 2, 'an enemy behind the player, off the screen, counts too: 2')
del ENTITIES[behind.id]
settle()
check(in_line() == 1, 'back to 1')


# ---- the arrow: none of them near the crosshair, which way to turn ----
def arrow():
    a = g.spot.arrow_comp
    if a is None or not a.visible:
        return None
    return a.textureName.split('/')[-1].split('_')[2]


check(arrow() is None, 'the enemy in the line of fire is ahead: no arrow')
STATE.cam = look_at((0.0, 6.0, -12.0), (-200.0, 1.5, 22.0))     # the camera turned left
frames(5)
check(in_line() == 1 and arrow() == 'right', 'looking away to the left: an arrow to the right')
a, n = g.spot.arrow_comp, g.spot.count_comp
check(a.position[0] > n.position[0] + n.width * 2.0 / 1920
      and abs((a.position[1] - a.height * 2.0 / 1080) - (n.position[1] - n.height * 2.0 / 1080))
      < 1e-6 and a.height == n.height,
      'it stands right of the number, as high as it, on one line')
check(png_colours(os.path.join(CACHE, a.textureName.split('/')[-1])) == set([hm.count_rgb(1)]),
      'in the colour of the number')
with open(os.path.join(CACHE, a.textureName.split('/')[-1]), 'rb') as f:
    open(os.path.join(OUT, 'spot_arrow_right.png'), 'wb').write(f.read())
STATE.cam = look_at((0.0, 6.0, -12.0), (200.0, 1.5, 22.0))      # turned right
frames(5)
check(arrow() == 'left' and g.spot.arrow_comp.position[0] < g.spot.count_comp.position[0],
      'looking away to the right: an arrow to the left, left of the number')
g.apply_settings({'fire_area': 100000})
frames(30)
check(arrow() is None, 'with the area as wide as the world: no arrow')
g.apply_settings({'fire_area': 1600})
STATE.cam = look_at((0.0, 6.0, -12.0), (0.0, 1.5, 22.0))
frames(30)
check(arrow() is None, 'facing it again: no arrow')


# ---- lines remain with or without the turn arrow ----
def lines():
    """(x, top, w, h) in pixels of the lines on the screen."""
    out = []
    for c in g.spot.line_comps:
        if c.visible:
            out.append(((c.position[0] + 1.0) / 2.0 * 1920, (1.0 - c.position[1]) / 2.0 * 1080,
                        c.width, c.height))
    return out


check(lines() and g.spot.lines_on and arrow() is None, 'in the central area: lines without arrow')
STATE.cam = look_at((0.0, 6.0, -12.0), (0.0, 1.5, 250.0))
frames(5)
ls = lines()
check(len(ls) == 1 and abs(ls[0][0] + ls[0][2] * 0.5 - 960) < 1 and
      abs(ls[0][1] - 540) < 1 and abs(ls[0][1] + ls[0][3] - g.spot.count_top[1]) < 3,
      'exactly on the crosshair: one vertical line to the top of the number')
other = Vehicle(73, 2, (-30.0, 0.0, 250.0), 0.0)
other.typeDescriptor.turret = Obj(circularVisionRadius=400.0)
ENTITIES[other.id] = other
spotter.matrix.translation = (30.0, 0.0, 250.0)
settle()
ls = lines()
check(in_line() == 2 and arrow() is None and len(ls) == 3 and
      min(ls[1][0], ls[2][0]) < 960 < max(ls[1][0], ls[2][0]),
      'targets either side of the crosshair: two stems and one shared horizontal line')
ENTITIES[behind.id] = behind
settle()
check(in_line() == 3 and arrow() is None and lines()[0][0] + lines()[0][2] >= 1920
      and all('hm_line_2_' in c.textureName for c in g.spot.line_comps if c.visible),
      'a third target behind the camera: red lines including one to the edge')
del ENTITIES[other.id], ENTITIES[behind.id]
spotter.matrix.translation = (0.0, 0.0, 250.0)
WALL['x'] = 5.0
settle()
check(not lines() and not g.spot.lines_on, 'no clear line of fire: no lines')
WALL['x'] = None
settle()
STATE.cam = look_at((0.0, 6.0, -12.0), (-200.0, 1.5, 22.0))     # the enemy off the screen, right
frames(10)
ls = lines()
tip = g.spot.arrow_tip
check(arrow() == 'right' and len(ls) == 1 and abs(ls[0][0] - tip[0]) < 2
      and abs(ls[0][0] + ls[0][2] - 1920) < 4 and abs(ls[0][1] + ls[0][3] / 2.0 - tip[1]) < 2,
      'the enemy off the screen: a line from the arrow to the edge of the screen (%r)' % (ls,))
g.apply_settings({'fire_area': 0})
STATE.cam = look_at((0.0, 6.0, -12.0), (-20.0, 1.5, 22.0))      # on the screen, a little right
frames(30)
at = hm.View().point((0.0, 1.5, 250.0))
ex, ey = (at[0] + 1.0) / 2.0 * 1920, (1.0 - at[1]) / 2.0 * 1080
ls = lines()
print('     lines %r, the enemy at %.0f, %.0f' % (ls, ex, ey))
check(arrow() == 'right' and -1.0 < at[0] < 1.0 and len(ls) == 2, 'on the screen: two lines')
horiz, vert = ls
check(abs(horiz[0] + horiz[2] - ex) < 4, 'the line to the side ends under the enemy')
check(abs(vert[0] + vert[2] / 2.0 - ex) < 2 and abs(vert[1] - min(ey, g.spot.arrow_tip[1])) < 2
      and abs(vert[3] - abs(g.spot.arrow_tip[1] - ey)) < 3,
      'and a line from it up to the enemy')
check(g._frame() == 0.0, 'while the lines are on the screen the mod looks every frame')
g.apply_settings({'fire_area': 1600})
STATE.cam = look_at((0.0, 6.0, -12.0), (0.0, 1.5, 22.0))
frames(30)
check(lines() and g.spot.lines_on and arrow() is None, 'facing it: the line stays, arrow goes')
eye_view = hm.View()
check(hm.turn_side(eye_view, [(5.0, 1.0, -100.0), (-30.0, 1.0, 0.0)], 0.8) == 'left'
      and hm.turn_side(eye_view, [(5.0, 1.0, -100.0)], 0.8) == 'right'
      and hm.turn_side(eye_view, [(3.0, 1.0, 100.0), (5.0, 1.0, -100.0)], 0.8) is None,
      'the side of the one the camera turns least to, behind it too; none if one is in the area')
# beyond the view range
spotter.matrix.translation = (0.0, 0.0, 600.0)
check(settle() == 0, '600 m away: green')
spotter.matrix.translation = (0.0, 0.0, 250.0)
# the hangar's figures (crew, equipment, camouflage) replace the vehicle type's
hangar_params = {}


class VehicleParams(object):
    def __init__(self, vehicle):
        self.invisibilityMovingFactor = hangar_params['moving']
        self.invisibilityStillFactor = hangar_params['still']


module('gui')
module('gui.shared')
module('gui.shared.items_parameters')
module('gui.shared.items_parameters.params', VehicleParams=VehicleParams)
hangar_params.update(moving=(0.3, 0.09), still=(0.6, 0.6))
HANGAR.item = Obj(intCD=5001)
HANGAR.onChanged()
check(saved()['_camo'] == {'5001': [0.3, 0.6, 0.09, 0.6]} and g.cfg['_camo']['5001'][3] == 0.6,
      'the hangar vehicle\'s concealment is kept in the settings file')
check(abs(g.spot.camo(STATE.player) - 0.6) < 1e-9 and settle() == 0,
      'with it, 60% at a shot: green at 250 m in the open')
SPEED[0] = 5.0
check(abs(g.spot.camo(STATE.player) - 0.09) < 1e-9 and settle() == 2,
      'moving: its moving figure, red')
SPEED[0] = 0.0
hangar_params.update(moving=(30.0, 9.0), still=(60.0, 60.0))
HANGAR.onChanged()
check(saved()['_camo']['5001'] == [0.3, 0.6, 0.09, 0.6], 'percent figures are taken as shares')
g.apply_settings({'_camo': {}})
frames(30)        # the light is worked out again with that
# nothing more is cast while nothing moves
calls = WALL['calls']
frames(50)
check(WALL['calls'] == calls, 'nothing moved: no new rays (%d)' % (WALL['calls'] - calls))
frames(100)
check(WALL['calls'] > calls, 'but again after a second')
# the light and the count each on and off by itself
check(light() == 2 and in_line() == 1, 'red and 1 before turning the light off')
count_at = tuple(g.spot.count_comp.position)
g.apply_settings({'spot_light': False})
frames(30)
check(not g.spot.comp.visible and in_line() == 1
      and tuple(g.spot.count_comp.position) == count_at,
      'the light off: the count stays where it was')
check(g.spot.found and all(f[0] == 0 for f in g.spot.found.values()),
      'and nothing of the light is worked out')
g.apply_settings({'fire_count': False})
frames(30)
check(not g.spot.comp.visible and not g.spot.count_comp.visible and not g.spot.found
      and not lines() and not g.spot.lines_on,
      'both off: nothing shown, no looks')
g.apply_settings({'spot_light': True})
frames(30)
check(light() == 2 and not g.spot.count_comp.visible, 'the light alone: red, no count')
g.apply_settings({'fire_count': True})
frames(30)
check(light() == 2 and in_line() == 1, 'both again')
game.handleKeyEvent(PANEL_KEY)
check(not [a for r, a in g.panel.hits if a == ('toggle', 'spot_light')],
      'the light is gone from the panel')
check(click(('toggle', 'fire_count')) is True and g.cfg['fire_count'] is False
      and saved()['fire_count'] is False, 'the panel turns the count off')
check(click(('toggle', 'aim_compass')) is True and g.cfg['aim_compass'] is True
      and saved()['aim_compass'] is True, 'and the compass on')
panel_png('panel_spot.png')
check(click(('toggle', 'fire_count')) is True and g.cfg['fire_count'] is True, 'the count on')
game.handleKeyEvent(KeyEvent(1))

# ---- the compass: a red line to every enemy whose gun points at the player ----
g.apply_settings({'spot_light': False})
frames(30)
comp_c = g.spot.compass_comp
check(comp_c is not None and comp_c.visible and not g.spot.comp.visible,
      'the compass in the place of the light, the light gone')
check(g.spot.placed[6] == (0,), 'the enemy ahead aims at the player: a line straight up (%r)'
      % (g.spot.placed[6],))
nc = g.spot.count_comp
check(abs((nc.position[0] + nc.width / 1920.0) - (comp_c.position[0] + comp_c.width / 1920.0))
      < 0.01 and nc.position[1] - nc.height * 2.0 / 1080 > comp_c.position[1],
      'the count stands over the compass')
with open(os.path.join(CACHE, comp_c.textureName.split('/')[-1]), 'rb') as f:
    open(os.path.join(OUT, 'compass_ahead.png'), 'wb').write(f.read())
check(hm.COMPASS_RGB in png_colours(os.path.join(CACHE, comp_c.textureName.split('/')[-1])),
      'the line is red')
spotter.turret_yaw = math.radians(20.0)       # its gun turned away
frames(10)
check(g.spot.placed[6] == (), 'its gun turned 20 degrees off: no line')
spotter.turret_yaw = 0.0
STATE.cam = look_at((0.0, 6.0, -12.0), (-200.0, 1.5, 22.0))     # the camera turned left
frames(10)
check(len(g.spot.placed[6]) == 1 and g.spot.placed[6][0] > 10,
      'the camera turned left: the line points right (%r steps)' % (g.spot.placed[6],))
with open(os.path.join(CACHE, g.spot.compass_comp.textureName.split('/')[-1]), 'rb') as f:
    open(os.path.join(OUT, 'compass_right.png'), 'wb').write(f.read())
STATE.cam = look_at((0.0, 6.0, -12.0), (0.0, 1.5, 22.0))
frames(10)
check(len([f for f in os.listdir(CACHE) if f.startswith('hm_compass_')]) <= 3,
      'the old compass pictures are removed')
check(hm.aims_at((0.0, 2.0, 248.0), (0.0, 0.0, -1.0), (2.5, 1.2, 0.0))
      and not hm.aims_at((0.0, 2.0, 248.0), (0.0, 0.0, -1.0), (8.0, 1.2, 0.0))
      and not hm.aims_at((0.0, 2.0, 248.0), (0.0, 0.0, 1.0), (0.0, 1.2, 0.0)),
      'aims_at: a line past the vehicle within 3 m, not 8 m, not away from it')
del ENTITIES[spotter.id]
frames(10)
check(g.spot.compass_comp.visible and g.spot.placed[6] == (),
      'no enemy in sight: the compass without lines')
STATE.player.isVehicleAlive = False
frames(40)        # with nothing to show the mod looks every 0.3 s
check(not g.spot.compass_comp.visible and not g.spot.count_comp.visible,
      'the player dies: no compass, no count')
STATE.player.isVehicleAlive = True
ENTITIES[spotter.id] = spotter

# ---- one budget a frame: the light and the marks get what the heatmap left ----
now_c = time.clock()
check(g._left(now_c - 0.001, hm.SPOT_FLOOR, hm.SPOT_SLICE) == hm.SPOT_FLOOR
      and g._left(now_c - 0.001, hm.THREAT_FLOOR, 0.0015) == hm.THREAT_FLOOR,
      'the heatmap used the frame up: the light and the marks get their least')
check(g._left(now_c + 0.01, hm.SPOT_FLOOR, hm.SPOT_SLICE) == hm.SPOT_SLICE,
      'it left plenty: they get their most')
left = g._left(time.clock() + 0.0005, hm.SPOT_FLOOR, hm.SPOT_SLICE)
check(hm.SPOT_FLOOR < left < 0.0005, 'in between: what is left (%.2f ms)' % (left * 1e3))

# ---- a real map of the game: reading it, and what a look there costs ----
PKG = os.path.join(TESTS_DIR, '..', '..', '..', 'res', 'packages', '05_prohorovka_bin.pkg')
if os.path.isfile(PKG):
    space = zipfile.ZipFile(PKG).read('spaces/05_prohorovka/space.bin')
    asked = set()

    def any_srt(path):
        asked.add(path)
        return (-4.0, -1.0, -3.0, 4.0, 5.0, 3.0)
    t0 = time.clock()
    items = hm.read_flora(space, any_srt)
    took = time.clock() - t0
    flora = hm.Flora(items)
    print('     Prohorovka: %d trees and bushes of %d kinds, read in %.2f s'
          % (len(items), len(asked), took))
    check(len(items) > 5000 and any('Bush_Wild_5m' in p for p in asked)
          and all(-1000 < x < 1000 and -1000 < z < 1000 for x, z, _, _, _ in items),
          'the trees and bushes of a real map are read, all on the map')
    # the costliest look: a full 445 m line across the map, five points
    eye = (-300.0, 30.0, -300.0)
    pts = [(10.0 + k, 2.0, 10.0) for k in range(5)]
    t0 = time.clock()
    for _ in range(20):
        hm.spot_level(eye, pts, 0.12, 400.0, 445.0, 0.5, flora, lambda a, b: False)
    per = (time.clock() - t0) / 20
    print('     a look at one enemy 440 m away: %.2f ms' % (per * 1e3))
    check(per < 0.010, 'a look at one enemy takes well under a frame (%.2f ms)' % (per * 1e3))
else:
    print('     no game files at %s: the real map is not read' % PKG)
del ENTITIES[spotter.id]
del ENTITIES[me.id]
finish()
