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
fresh_root = os.path.join(TEMP, 'fresh')
fresh = hm._load_config(fresh_root)
with open(os.path.join(fresh_root, hm.CONFIG_PATH)) as f:
    first_save = json.load(f)
check(all(cfg['fire_count'] is True and cfg['fire_line_alpha'] > 0
          and cfg['fire_number'] is False for cfg in (fresh, first_save)),
      'a fresh installation starts with visible lines and no number')
check(g.cfg['fire_count'] is False and saved()['fire_count'] is False,
      'an existing preference to hide the lines survives the update')
check(hm.DEFAULTS['fire_number'] is False and g.cfg['fire_number'] is False
      and saved()['fire_number'] is False, 'old settings gain a separate number toggle, off by default')
# the heatmap off: the light does without it, and the rays counted below are the light's
g.apply_settings({'spot_light': True, 'fire_count': True, 'enabled': False})
for bad in ('not a number', None, {}, 'NaN', 'Infinity', 10 ** 400):
    with open(CONFIG, 'w') as f:
        json.dump(dict(g.cfg, fire_line_alpha=bad, aim_compass=True), f)
    repaired = hm._load_config(ROOT)
    assert repaired['fire_line_alpha'] == saved()['fire_line_alpha'] == hm.DEFAULTS['fire_line_alpha']
    assert hm.transparency({'fire_line_alpha': bad}, 'fire_line_alpha') == 35
check(hm.render_panel(repaired, g.res, g.panel.font())[0],
      'invalid counter opacity in the file is repaired and the panel stays usable')
check('aim_compass' not in repaired and 'aim_compass' not in saved(),
      'loading an old profile removes even an enabled compass setting')


def light():
    """What the light shows: 2 red, 1 yellow, 0 green, None off; and its picture."""
    c = g.spot.comp
    check(c is not None and c.visible and c in ROOTS, 'the light is on screen')
    return g.spot.lit


def settle():
    g.spot.found.clear()
    frames(30)
    return light()


def arrow():
    a = g.spot.arrow_comp
    if a is None or not a.visible:
        return None
    return a.textureName.split('/')[-1].split('_')[2]


def lines():
    return [c for c in g.spot.line_comps if c.visible]


def no_number_created():
    return (g.spot.count_comp is None and not g.spot.count_tex and
            not any(f.startswith('hm_count_') for f in os.listdir(CACHE)))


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
check(not g.spot.found[spotter.id][4] and not lines() and arrow() is None and no_number_created(),
      'zero clear targets: no zero, number component or number textures by default')
WALL['x'] = None
check(settle() == 2, 'red again in the open')


# ---- over the light: how many enemies the gun has a clear line to ----
def in_line():
    n = g.spot.count_comp
    check(n is not None and n.visible and n in ROOTS, 'the number is on screen')
    return int(n.textureName.split('/')[-1].split('_')[2])


def fire_layout():
    sprites = lines()
    if arrow() is not None:
        sprites.append(g.spot.arrow_comp)
    return [(c, tuple(c.position), c.width, c.height, c.textureName) for c in sprites]


def check_number_toggle():
    """The panel changes only the digit, even with a stationary camera and target."""
    before, origin, state = fire_layout(), g.spot.count_center, g.spot.line_state
    initial = g.cfg['fire_number']
    game.handleKeyEvent(PANEL_KEY)
    try:
        for show in (not initial, initial):
            look = g.spot.found[spotter.id]
            check(click(('toggle', 'fire_number')) and g.cfg['fire_number'] is show
                  and saved()['fire_number'] is show and saved()['fire_count'] is True
                  and g.spot.found.get(spotter.id) is look and fire_layout() == before,
                  'changing number visibility to %s keeps the target checks and sprites' % show)
            frames(3)
            n = g.spot.count_comp
            check((in_line() == 1 if show else n is None or not n.visible)
                  and g.spot.lines_on and g.spot.line_state is state
                  and g.spot.count_center == origin and fire_layout() == before,
                  'number %s: same line origin, textures, positions and arrow' % show)
    finally:
        game.handleKeyEvent(KeyEvent(1))


def check_number_resize():
    """The digit was shown, then hidden at 1080p. Resize before showing it again."""
    original = hm.GUI.screenResolution
    old_layout, old_center = fire_layout(), g.spot.count_center
    old_arrow = g.spot.arrow_comp.textureName
    old_texture, old_cache = g.spot.count_comp.textureName, dict(g.spot.count_tex)
    try:
        hm.GUI.screenResolution = lambda: (5120., 1440.)
        frames(5)
        before, origin, state = fire_layout(), g.spot.count_center, g.spot.line_state
        a = g.spot.arrow_comp
        check(arrow() == 'right' and a.height == 96 and a.textureName != old_arrow
              and not g.spot.count_comp.visible and g.spot.count_tex == old_cache,
              'resizing to 1440p scales the arrow without loading the hidden number')
        g.apply_settings({'fire_number': True})
        frames(3)
        n = g.spot.count_comp
        check(in_line() == 1 and n.textureName != old_texture and n.height == a.height == 96
              and origin[0] == 2560. and abs(origin[1] - ((1. - n.position[1])*720 + n.height*.5)) < .01
              and g.spot.count_center == origin and g.spot.line_state is state
              and fire_layout() == before,
              'the new 1440p number fits the existing line origin and arrow exactly')
    finally:
        hm.GUI.screenResolution = original
    frames(3)
    check(in_line() == 1 and g.spot.count_comp.textureName == old_texture
          and g.spot.count_center == old_center and fire_layout() == old_layout,
          'back at 1080p the digit, arrow and lines use their original textures and positions')


ahead = STATE.cam
STATE.cam = look_at((0.0, 6.0, -12.0), (-200.0, 1.5, 22.0))
frames(5)
check(arrow() == 'right' and len(lines()) == 1 and g.spot.lines_on and no_number_created(),
      'a clear target off screen has a line and turn arrow without creating the digit')
g.apply_settings({'fire_count': False})
frames(30)
check(not lines() and arrow() is None and no_number_created(),
      'the master switch hides both lines and arrows while the number is disabled')
g.apply_settings({'fire_count': True})
frames(30)
check(arrow() == 'right' and len(lines()) == 1 and no_number_created(),
      'turning fire indicators back on keeps the number disabled')
check_number_toggle()
check_number_resize()
STATE.cam = ahead
frames(5)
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
    """The colours of the solid pixels of one of the mod's pictures (PNG or DDS)."""
    w, h, raw = image_rgba(open(path, 'rb').read())
    raw = bytearray(raw)
    return set((raw[o], raw[o + 1], raw[o + 2]) for o in xrange(0, len(raw), 4)
               if raw[o + 3] == 255)


# the pictures themselves have those colours: the number of 1 is green, of 3 red, of 0 grey
for k, rgb in ((1, (70, 230, 80)), (3, (235, 60, 50)), (0, (150, 150, 150))):
    tex = g.spot._number_texture(k, 1.)[0]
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
def sprite_pixels(c):
    return image_rgba(open(os.path.join(CACHE, c.textureName.split('/')[-1]), 'rb').read())


def has_line(c, start, end, alpha=166, width=6, aimed=False):
    """Sample the actual PNG stretched to the GUI rectangle, no custom UVs or tint."""
    x, y = (c.position[0] + 1.) * 960, (1. - c.position[1]) * 540
    x0, y0 = start
    x1, y1 = end
    mx, my = (x0 + x1) * .5, (y0 + y1) * .5
    if abs(x + c.width * .5 - mx) > .01 or abs(y + c.height * .5 - my) > .01:
        return False
    tw, th, rgba = sprite_pixels(c)
    expected = ((255, 55, 45) if aimed else (45, 255, 65)) + (alpha,)

    def coloured(px, py):
        i = int(math.floor((px - x) * tw / c.width))
        j = int(math.floor((py - y) * th / c.height))
        if not (0 <= i < tw and 0 <= j < th):
            return False
        at = (j * tw + i) * 4
        return tuple(bytearray(rgba[at:at+4])) == expected

    dx, dy = x1 - x0, y1 - y0
    r = width / math.hypot(dx, dy)
    return (all(coloured(x0+dx*t, y0+dy*t) for t in (.01, .25, .5, .75, .99)) and
            all(not coloured(mx+dy*r*s, my-dx*r*s) for s in (-1, 1)))


def diagonal_pixels(aimed):
    expected = (255, 55, 45, 166) if aimed else (45, 255, 65, 166)
    for slope in (-1, 1):
        for size in (3, 5, 16, 48, 96, 256):
            w, h, rgba = image_rgba(hm.line_png(slope * size, 166, aimed)[0])
            if w != h or w > hm.LINE_TILE:
                return False
            for j in xrange(h):
                i = j if slope > 0 else w-1-j
                if (struct.unpack_from('4B', rgba, (j*w+i)*4) != expected or
                        (j == 0 and ord(rgba[(w-1-i)*4+3]))):
                    return False
    return True


def check_aim_toggle(end):
    """Change only the colour option with the target and camera stationary."""
    original = hm.gun_line
    reads = []

    def trace_gun(vehicle):
        reads.append(vehicle.id)
        return original(vehicle)

    before = lines()
    side, count_tex = arrow(), g.spot.count_comp.textureName
    action = ('toggle', 'fire_line_aim')
    game.handleKeyEvent(PANEL_KEY)
    hm.gun_line = trace_gun
    try:
        check(click(action) and g.cfg['fire_line_aim'] is False
              and saved()['fire_line_aim'] is False, 'the panel saves the aim colour toggle off')
        frames(3)
        check(not reads and lines() == before and has_line(before[0], center, end),
              'the same line turns green without any gun node reads')
        settings = saved()
        check(in_line() == 1 and g.spot.count_comp.textureName == count_tex and arrow() == side
              and settings['fire_count'] and settings['fire_line_width'] == 6
              and settings['fire_line_alpha'] == 0.65,
              'the count, arrow, width and transparency are unchanged')
        check(click(action) and g.cfg['fire_line_aim'] is True
              and saved()['fire_line_aim'] is True, 'the panel saves the aim colour toggle on')
        frames(3)
        check(spotter.id in reads and lines() == before and has_line(before[0], center, end, aimed=True)
              and in_line() == 1 and arrow() == side, 'the same stationary line turns red again')
    finally:
        hm.gun_line = original
        game.handleKeyEvent(KeyEvent(1))


check(diagonal_pixels(False) and diagonal_pixels(True),
      'green and red diagonals have the requested opacity and transparent corners')
check(lines() and g.spot.lines_on and arrow() is None, 'in the central area: lines without arrow')
STATE.cam = look_at((0.0, 6.0, -12.0), (0.0, 1.5, 250.0))
frames(5)
ls = lines()
number = g.spot.count_comp
center = ((1. + number.position[0])*960 + number.width*.5,
          (1. - number.position[1])*540 + number.height*.5)
check(len(ls) == 1 and ls[0].width == 6 and has_line(ls[0], center, (960., 540.), aimed=True)
      and ls[0].position[2] > number.position[2],
      'the aiming enemy gets a red 6 px line from behind the centre of the number')
check(hm.DEFAULTS['fire_line_aim'] is True and g.cfg['fire_line_aim'] is True
      and saved()['fire_line_aim'] is True, 'aim colour defaults to on for existing settings')
check_aim_toggle((960., 540.))


def green_or_red(x, y):
    """Sample the counter line components in screen pixels, independent of the scene."""
    for c in lines():
        left, top = (1 + c.position[0]) * 960, (1 - c.position[1]) * 540
        if left <= x < left + c.width and top <= y < top + c.height:
            w, h, rgba = sprite_pixels(c)
            i = int((x-left) * w / c.width)
            j = int((y-top) * h / c.height)
            k = 4 * (j * w + i)
            if ord(rgba[k+3]):
                return tuple(bytearray(rgba[k:k+4]))
    return (0, 0, 0, 0)


plain_tex = ls[0].textureName
g.apply_settings({'fire_line_clear': True})
frames(2)
sample_offsets = (0, 40, 65, 80, 95, 105, 130)
red_pixels = [green_or_red(960, 540 + d) for d in sample_offsets]
check([p[3] for p in red_pixels[:2]] == [0, 0] and
      0 < red_pixels[2][3] < red_pixels[3][3] < red_pixels[4][3] < 166 and
      red_pixels[-2:] == [(255, 55, 45, 166)]*2 and in_line() == 1 and number.visible,
      'the centre is clear, the red stroke fades smoothly to its original opacity outside')
check_number_toggle()
check(g.cfg['fire_line_clear'] and g.cfg['fire_line_aim'] and
      [green_or_red(960, 540 + d) for d in sample_offsets] == red_pixels,
      'hiding and restoring the number preserves the red line and the clear zone fade')
g.apply_settings({'fire_line_aim': False})
frames(2)
check(green_or_red(960, 620) == (45, 255, 65, red_pixels[3][3]),
      'the same fade applies to green lines')
g.apply_settings({'fire_line_radius': 150})
frames(2)
check(green_or_red(960, 620)[3] == 0 and green_or_red(960, 700)[3] == 166,
      'changing the radius updates a stationary stroke without touching the camera')
g.apply_settings({'fire_line_radius': 100})
cross = [960., 540.]
STATE.player.guiSessionProvider = Obj(shared=Obj(crosshair=Obj(getPosition=lambda: tuple(cross))))
try:
    cross[:] = (1200., 540.)
    frames(2)
    check(has_line(lines()[0], center, (960., 540.)),
          'moving the actual reticle away restores the whole stationary line')
    cross[:] = (960., 540.)
    frames(2)
    check(green_or_red(960, 550)[3] == 0,
          'the cache follows reticle movement even with fixed endpoints')
    g.spot._show_lines([(0., .6, True)], 166)
    check(len(lines()) == 2 and green_or_red(960, 540)[3] == 0 and
          0 < green_or_red(960, 460)[3] < 166 and
          green_or_red(960, 400) == green_or_red(960, 660) == (255, 55, 45, 166),
          'a crossing line comes back at full opacity on the other side of the circle')
    cross[:] = (center[0]+300., center[1])
    g.spot._show_lines([(1., None, False)], 166)
    check(len(lines()) == 2 and green_or_red(1260, center[1])[3] == 0 and
          0 < green_or_red(1340, center[1])[3] < 166 and
          green_or_red(1900, center[1]) == (45, 255, 65, 166),
          'the horizontal off-screen indicator has a gap and remains visible at the edge')
    cross[:] = center
    g.spot._show_lines([(.01, 1.-center[1]/540., True)], 166)
    check(not lines() and number.visible, 'a whole line inside the centre disappears without the count')
    cross[:] = (0., 0.)
    check(hm.clear_zone(g.cfg, 5120, 1440) == (2560., 720., 100.*1440/1080.),
          'invalid crosshair coordinates fall back to the middle, radius follows height only')
finally:
    del STATE.player.guiSessionProvider
g.apply_settings({'fire_line_clear': False, 'fire_line_aim': True})
frames(3)
check(lines() == ls and ls[0].textureName == plain_tex,
      'disabling the clear zone reuses the original unmodified texture')
previous_state = g.spot.line_state
frames(5)
check(g.spot.line_state is previous_state, 'the GUI is untouched while line endpoints stand still')
red_texture = ls[0].textureName
spotter.turret_yaw = math.radians(20.0)
frames(1)
check(lines() == ls and has_line(ls[0], center, (960., 540.)) and ls[0].textureName != red_texture,
      'turning the turret away in place changes the same stationary line to green')
spotter.turret_yaw = 0.0
frames(1)
check(lines() == ls and ls[0].textureName == red_texture and
      has_line(ls[0], center, (960., 540.), aimed=True),
      'turning back reuses the red texture on the next frame')
spotter.typeDescriptor.type.tags = ('SPG',)
frames(2)
check(lines() == ls and has_line(ls[0], center, (960., 540.)),
      'an SPG in the count keeps its green line even when pointed at the player')
del spotter.typeDescriptor.type.tags
model = spotter.appearance.compoundModel
away = Matrix()
away.translation = model.node('gun').translation
nodes = {'Gun': model.node('gun'), 'gun': away}


def gun_nodes(name):
    return nodes[name] if name in ('Gun', 'gun') else model.node(name)


try:
    spotter.appearance.compoundModel = Obj(node=gun_nodes)
    frames(2)
    check(hm.gun_line(spotter)[1][2] < -.99 and has_line(ls[0], center, (960., 540.), aimed=True),
          'the current Gun node wins over the legacy gun node pointing the other way')
    del nodes['Gun']
    frames(2)
    check(hm.gun_line(spotter)[1][2] > .99 and has_line(ls[0], center, (960., 540.)),
          'an absent Gun node falls back to the legacy gun node')
    nodes['Gun'] = None
    nodes['gun'] = model.node('gun')
    frames(2)
    check(has_line(ls[0], center, (960., 540.), aimed=True),
          'a null Gun node also falls back to the legacy gun node')
    nodes.clear()
    frames(2)
    check(hm.gun_line(spotter) is None and in_line() == 1 and lines() == ls
          and has_line(ls[0], center, (960., 540.)) and not g.errors,
          'neither node is available: the counted line stays visible and green')
    nodes.update(Gun=None, gun=None)
    check(hm.gun_line(spotter) is None, 'two null nodes never produce an identity transform')
    spotter.appearance.compoundModel = None
    frames(3)
    check(in_line() == 1 and lines() == ls and has_line(ls[0], center, (960., 540.))
          and not g.errors, 'an unavailable gun node keeps the counted target green')
finally:
    spotter.appearance.compoundModel = model
frames(2)
check(has_line(ls[0], center, (960., 540.), aimed=True), 'a recovered model can turn the line red')
check(not list(hm.line_layout((960, 540), 960, 540, 1920, 1080, 3)) and
      next(hm.line_layout((960, 540), 960, 2080, 1920, 1080, 3))[3] == 540 and
      next(hm.line_layout((960, 540), 960, -2000, 1920, 1080, 3))[3] == 540,
      'zero length is skipped and vertical lines clip at the top and bottom')
tiles = list(hm.line_layout((2560, 952), 5120, 0, 5120, 1440, 1))
check(len(tiles) > 1 and all(-256 <= s < 0 for x, y, w, h, s, _, _ in tiles) and
      all(abs((x-2560)*952 - (952-y-h)*2560) < .01 and
          abs((x+w-2560)*952 - (952-y)*2560) < .01 for x, y, w, h, s, _, _ in tiles) and
      all(a[0]+a[2] > b[0] for a, b in zip(tiles, tiles[1:])),
      'thin ultrawide line uses bounded, collinear, overlapping diagonal sprites')
g.apply_settings({'fire_line_width': 10})
frames(5)
check(lines() == ls and ls[0].width == 10 and has_line(ls[0], center, (960., 540.), width=10,
                                                      aimed=True),
      'changing width updates the stationary red line in place')
g.apply_settings({'fire_line_width': 6})
old_resolution = hm.GUI.screenResolution
try:
    hm.GUI.screenResolution = lambda: (5120., 1440.)
    frames(5)
    check(len(lines()) == 1 and ls[0].width == 8 and
          abs((ls[0].position[0]+1.)*2560 + 4 - 2560) < .01 and
          abs((1. - ls[0].position[1])*720 + ls[0].height - g.spot.count_center[1]) < .01,
          '5120x1440: the central stroke is 8 px and reaches the centre of the counter')
finally:
    hm.GUI.screenResolution = old_resolution
other = Vehicle(73, 2, (-30.0, 0.0, 250.0), 0.0)
other.typeDescriptor.turret = Obj(circularVisionRadius=400.0)
ENTITIES[other.id] = other
spotter.matrix.translation = (30.0, 0.0, 250.0)
settle()
ls = lines()
at = [hm.View().point((x, 1.5, 250.0)) for x in (-30., 30.)]
check(in_line() == 2 and arrow() is None and len(ls) == 2 and
      all(any(has_line(c, center, ((px + 1) * 960, (1 - py) * 540)) for c in ls)
          for px, py in at) and ls[0].textureName != ls[1].textureName,
      'one green diagonal to each target, both from the counter, with 35% transparency')
left, right = [((px + 1) * 960, (1 - py) * 540) for px, py in at]
spotter.turret_yaw = math.atan2(30., 250.)
frames(2)
check(len(lines()) == 2 and any(has_line(c, center, left) for c in lines())
      and any(has_line(c, center, right, aimed=True) for c in lines()) and in_line() == 2,
      'only the right target aims at the player, only its diagonal is red')
spotter.turret_yaw = 0.0
other.turret_yaw = math.pi - math.atan2(30., 250.)
frames(2)
check(len(lines()) == 2 and any(has_line(c, center, left, aimed=True) for c in lines())
      and any(has_line(c, center, right) for c in lines()),
      'the two stationary lines swap colours independently of their screen position')
WALL['x'] = 0.
settle()
check(in_line() == 1 and len(lines()) == 1 and has_line(lines()[0], center, right),
      'an aiming enemy behind a wall adds no line outside the count')
WALL['x'] = None
other.turret_yaw = 0.0
ENTITIES[behind.id] = behind
settle()
check(in_line() == 3 and arrow() is None and len(lines()) == 3 and
      any(has_line(c, center, (1920., center[1])) for c in lines())
      and all(set(bytearray(sprite_pixels(c)[2][1::4])) == {255} for c in lines()),
      'a third target behind the camera: lines stay green even when the digit turns red')
rear = Vehicle(74, 2, (65., 0., -120.), 0.)
rear.typeDescriptor.turret = Obj(circularVisionRadius=400.0)
ENTITIES[rear.id] = rear
rear.turret_yaw = -math.atan2(65., 120.)
settle()
check(in_line() == 4 and len(lines()) == 3 and
      any(has_line(c, center, (1920., center[1]), aimed=True) for c in lines()),
      'two enemies on the same rear side share one line with red taking priority')
rear.turret_yaw = 0.
behind.turret_yaw = -math.atan2(20., 150.)
frames(2)
check(len(lines()) == 3 and any(has_line(c, center, (1920., center[1]), aimed=True)
                                for c in lines()), 'priority also works in reverse target order')
behind.turret_yaw = 0.
frames(2)
check(len(lines()) == 3 and any(has_line(c, center, (1920., center[1])) for c in lines()),
      'the shared rear line turns green when both guns turn away')
del ENTITIES[rear.id]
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
px, py = hm.View().point((0., 1.5, 250.))
ox, oy = center
edge_y = oy + ((1. - py) * 540 - oy) * (1920. - ox) / ((1. + px) * 960 - ox)
check(arrow() == 'right' and len(ls) == 1 and has_line(ls[0], (ox, oy), (1920., edge_y), aimed=True),
      'an aiming target beyond the right edge keeps its red diagonal up to the screen edge')
check_aim_toggle((1920., edge_y))
g.apply_settings({'fire_area': 0})
STATE.cam = look_at((0.0, 6.0, -12.0), (-20.0, 1.5, 22.0))      # on the screen, a little right
frames(30)
at = hm.View().point((0.0, 1.5, 250.0))
ex, ey = (at[0] + 1.0) / 2.0 * 1920, (1.0 - at[1]) / 2.0 * 1080
ls = lines()
check(arrow() == 'right' and -1.0 < at[0] < 1.0 and len(ls) == 1 and
      has_line(ls[0], center, (ex, ey), aimed=True), 'the arrow leaves the direct line in place')
check(g._frame() == 0.0, 'while the lines are on the screen the mod looks every frame')
game.handleKeyEvent(PANEL_KEY)
slider = next(a for r, a in g.panel.hits if a[:2] == ('slider', 'fire_line_alpha'))
look = g.spot.found[spotter.id]
click(slider, at=0.99)
check(saved()['fire_line_alpha'] == 0.0 and g.spot.found.get(spotter.id) is look,
      'setting line transparency keeps the counters and visibility checks intact')
frames(20)
check(not lines() and not g.spot.lines_on and in_line() == 1 and arrow() == 'right',
      'fully transparent lines: keep the counter and turn arrow')
click(slider, at=0.01)
frames(20)
check(lines() == ls and has_line(ls[0], center, (ex, ey), 255, aimed=True),
      'zero transparency: the same component returns fully opaque and red')
click(slider, at=0.75)
frames(20)
check(saved()['fire_line_alpha'] == 0.25 and has_line(ls[0], center, (ex, ey), 64, aimed=True)
      and g.cfg['alpha'] == 0.5,
      'slider sets and stores the line opacity independently of the 2D map')
spotter.turret_yaw = math.radians(20.)
frames(2)
check(has_line(ls[0], center, (ex, ey), 64), 'the same opacity applies after turning green')
spotter.turret_yaw = 0.
game.handleKeyEvent(KeyEvent(1))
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
frames(30)
check(light() == 2 and not lines() and not g.spot.lines_on and not g.spot.count_comp.visible,
      'turning off the counter hides every line, including an aiming enemy')
check(('toggle', 'aim_compass') not in [a for r, a in g.panel.hits] and
      'aim_compass' not in hm.DEFAULTS and 'aim_compass' not in g.cfg and
      'aim_compass' not in saved(), 'the former compass toggle and setting are gone')
panel_png('panel_spot.png')
check(click(('toggle', 'fire_count')) is True and g.cfg['fire_count'] is True, 'the count on')
game.handleKeyEvent(KeyEvent(1))

# ---- the count works alone, with no compass GUI or texture ----
g.apply_settings({'spot_light': False})
frames(30)
check(in_line() == 1 and not g.spot.comp.visible and len(lines()) == 1
      and not hasattr(g.spot, 'compass_comp') and not hasattr(g.spot, '_aims')
      and not any('hm_compass' in c.textureName for c in ROOTS)
      and not any(f.startswith('hm_compass') for f in os.listdir(CACHE)),
      'the counter has no compass component, bearing scan or compass textures')
check(hm.aims_at((0.0, 2.0, 248.0), (0.0, 0.0, -1.0), (2.5, 1.2, 0.0))
      and not hm.aims_at((0.0, 2.0, 248.0), (0.0, 0.0, -1.0), (8.0, 1.2, 0.0))
      and not hm.aims_at((0.0, 2.0, 248.0), (0.0, 0.0, 1.0), (0.0, 1.2, 0.0)),
      'aims_at: a line past the vehicle within 3 m, not 8 m, not away from it')


def reject_mapping(c, uv):
    raise TypeError('no UV mapping in this GUI')


previous_lines = list(g.spot.line_comps)
GuiSimple.mapping = property(None, reject_mapping)
GuiSimple.colour = property(None, reject_mapping)
try:
    g.apply_settings({'fire_line_alpha': 0.5})
    frames(25)
finally:
    del GuiSimple.mapping
    del GuiSimple.colour
check(previous_lines and lines() and not g.spot.line_failed and g.spot.lines_on
      and not g.errors and in_line() == 1 and not g.spot.comp.visible,
      'counter lines need neither UV mapping nor tint from the game GUI')
del ENTITIES[spotter.id]
frames(10)
check(in_line() == 0 and not lines() and not g.spot.lines_on,
      'no enemy in sight: zero and no stale lines')
STATE.player.isVehicleAlive = False
frames(40)        # with nothing to show the mod looks every 0.3 s
check(not lines() and not g.spot.count_comp.visible, 'the player dies: no lines or count')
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
