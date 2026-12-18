# -*- coding: utf-8 -*-
"""Live penetration heatmap: a colored grid over the enemy the crosshair is on.

While the crosshair rests on an enemy (BigWorld.target()), a grid of rays is cast from the camera
through the target's bounding box on the screen. Every ray that meets the target's armor
(appearance.collisions.collideAllWorld) is turned into a shot from the player's gun to that point,
and the shot is judged by the game's own rules (gun_marker_ctrl._CrosshairShotResults: ricochet,
normalization, 2 and 3 calibers, spaced armor, HEAT losing power in the air) for the loaded shell
at the distance to the target. The grid becomes a small RGBA picture stretched over the target.

    green      the shell penetrates
    yellow     close call (the armor is within `margin` of the penetration)
    red        no penetration
    dark red   ricochet
    grey       pierced, but nothing that takes damage behind it (gun, tracks, a bare screen)

Refresh: the map is not redrawn every frame. A pass over the grid is cut into slices of at most
`slice_ms`, one per frame, and the picture changes when a pass ends; between passes it follows
the target's box on the screen every frame. There are two kinds of pass:

    fast   while the target, the player or the gun moves: the grid is made as coarse as it takes
           to finish `updates_per_sec` passes a second, from the measured cost of a cell
    fine   once nothing moves: the full grid of the chosen quality, however long it takes;
           it is dropped the moment something moves again

"Moves" is judged on the target, not on the screen (see scene_moved): turning the camera with
the mouse only slides the picture and keeps the fine map. The cost of a cell is measured in
every pass and kept between battles in the settings file.

One slider: `quality` (1 speed to 10 quality) controls both the grid detail and the update
rate together. quality_params() maps it to resolution_grid() and speed_rate() values.
The main map, secondary maps and silhouettes share one time budget, measured from the
frames between passes and kept between battles (Heatmap._slice).
For fine tuning a number in grid_w, grid_h, min_cell_px, updates_per_sec or slice_ms of the
settings file replaces what the slider gives; null takes it from the slider. The file is read
again at the start of every battle.

The picture is a PNG in res_mods/<client>/mods/heatmap_cache shown with GUI.Simple. paths.xml
mounts res_mods with cacheSubdirs, so the folder must exist before the game starts
(build_mod.py --install creates it; the mod creates it too, then one restart is needed).

Ctrl+Shift+H in battle turns the heatmap on and off. Ctrl+Shift+G, in the hangar or in battle,
opens the settings panel: on / off, speed-quality balance, transparency, cover, the best point,
allies. Like the heatmap it
is a PNG the mod draws itself and shows with GUI.Simple; mouse clicks are hit-tested against it.
In battle the game shows the cursor while Ctrl is held, and the map stays on the last target
while the panel is open, so a change is seen at once. The captions use the bitmap font packed with
the mod (FONT_PATHS); if it cannot be read, the panel is drawn with no text.
Every change is stored in mods/configs/heatmap/heatmap.json, which can also be edited by hand.
Cover: with `hide_covered` on, every cell on the armor gets one more ray, from the camera to
that point through the static scene (BigWorld.collideSegment, the test the game's magnetic aim
uses to tell whether a vehicle is seen). A cell whose ray meets the ground, a building or a rock
is left empty, like a miss; `covered_alpha` above 0 draws it dimmed instead. Bushes do not stop
the ray; wrecks (destroyed tanks) are tested alongside the terrain.
Best point: with `best_point` on, a mark shows where to aim. Every pass ends with a look for
the cell around which the aim circle (gunRotator.dispersionAngle at the distance to the target)
holds the most penetrating cells, counted with more weight near the middle, as the shots fall;
close calls count half, and cells left out as covered do not count, like the misses beside the
vehicle. The mark is a picture of its own over the map, so it is as sharp on a coarse fast map
as on a fine one; it stays put while its place is nearly as good as the best one, and is found
again without a new pass when the aim circle grows or shrinks.
Threat marks (`threat_marks`, on by default, a toggle in the panel): an "!" over every enemy on
the screen that can penetrate the player right now, green with its standard shells, yellow only
with premium ones. The rays go the other way, from the enemy's gun at the player's own vehicle,
so its real angle and what of it terrain and other vehicles hide are taken into account; the
lower front plate does not count, and the penetrable armor has to make `threat_area` square
meters (ThreatMarks).
Clip numbers (`clip_marks`, on by default, a toggle in the panel): over an enemy whose gun has a
drum, the shells left in it, blue; violet for an autoreloading gun. They are counted from the
shots the client sees it fire, with the reload times of its gun (Drum); a number that is only a
guess (nothing seen yet, or a reload could have been done) is pale. It stands beside the "!",
the two together centered over the vehicle (ThreatMarks._place).
Spot light (`spot_light`, on by default, a toggle in the panel): a light over the ammo panel, red
if a shot now gets the player spotted by an enemy it can see, yellow if only by one with a good
crew and equipment, green if by none: the game's rule with the concealment of the player's
vehicle at a shot and the trees and bushes of the map on each sight line (SpotLight).
Own front (`own_front`, on by default, a toggle in the panel): while the battle counts down, the
map of the player's own tank seen from the front — rays from a gun standing FRONT_REACH meters
ahead of it along its heading, judged by the player's loaded shell, as a flat picture beside the
crosshair; it lasts `own_front_sec` seconds or until the player fires, whichever first (OwnFront).
Known limit: the shot is a straight line from the gun (no ballistic drop).
"""
import json
import math
import operator
import os
import struct
import string
import time
import traceback
import zlib

import BigWorld
import GUI
import Keys
import Math
import ResMgr
import game
from Avatar import PlayerAvatar
from PlayerEvents import g_playerEvents

try:
    from AvatarInputHandler.gun_marker_ctrl import _CrosshairShotResults
except Exception:
    _CrosshairShotResults = None
try:
    from helpers_common import computeDistanceFactor
except Exception:
    computeDistanceFactor = None

__version__ = '1.32.0'

MOD_ID = 'heatmap'
CONFIG_PATH = os.path.join('mods', 'configs', MOD_ID, MOD_ID + '.json')
DEFAULTS = {
    '_help': ('quality: 1 (speed, coarse grid, rare updates) to 10 (quality, fine grid, '
              'frequent updates); default 5. The slider is in the settings panel, Ctrl+Shift+G. '
              'For fine tuning a number in grid_w, grid_h (up to 512), min_cell_px, '
              'updates_per_sec (1-30) or slice_ms (most milliseconds of work per frame; null: '
              'found from the frame rate) replaces what the slider gives, null takes it from '
              'the slider. Moving the slider puts null back into its numbers'),
    '_cell_cost_us': None,    # microseconds a cell costs on this computer: measured, not set
    '_frame_ms': None,        # milliseconds between frames without the mod: measured, not set
    'enabled': True,
    'quality': 5,             # 1 speed (coarse, rare) ... 10 quality (fine, frequent)
    'grid_w': None,           # most cells across the target (the fine map) ...
    'grid_h': None,           # ... and down; cells are square, a far target gets fewer
    'min_cell_px': None,      # a cell is never smaller than this on the screen
    'slice_ms': None,         # most milliseconds of ray casting per frame
    'updates_per_sec': None,  # fast passes per second while something moves
    'hold': 1.0,              # seconds the map stays after the crosshair left the target
    'alpha': 0.5,             # 2D maps only, including the automatic fallback
    'render_mode': '2d',      # 2d / auto (3D + local 2D patches) / 3d
    'auto_label': True,        # show the renderer of the published primary map
    'margin': 0.10,           # yellow band: the armor is within this share of the penetration
    'show_allies': False,
    'show_all_visible': False,  # draw heatmaps on all visible enemies, not only the aimed one
    'hide_covered': True,     # leave out the parts of the target behind terrain and buildings
    'covered_alpha': 0.0,     # ... or draw them with this share of `alpha` (0: not at all)
    'best_point': True,       # mark the place to aim at: the most penetrations in the aim circle
    'modes': ['arcade', 'sniper', 'dualgun'],
    'colors': {
        'pen': '#00FF00',
        'marginal': '#FFFF00',
        'no_pen': '#FF0000',
        'ricochet': '#880000',
        'no_damage': '#808080',
    },
    'xray': 'off',            # enemy silhouettes behind walls: 'off', 'always', 'key'
    'xray_key': 'MOUSE3',     # key name (Keys.KEY_*) when xray='key'; MOUSE3 = Mouse4
    'threat_marks': True,     # "!" over enemies that can penetrate the player now: green with
                              # standard shells, yellow only with premium ones (ThreatMarks)
    'threat_area': 0.5,       # square meters of open, penetrable armor it takes (the lower
                              # front plate left out)
    'threat_margin': 0.05,    # the armor must be below the penetration by this share
    'clip_marks': True,       # over enemies with a drum, the shells left in it: blue, and
                              # violet for an autoreloading gun; pale when it is a guess
    'marks_raise': 75,        # pixels (on a screen 1080 lines high) the "!" and the drum number
                              # stand over the top of the vehicle: above the game's marker
    'own_front': True,        # during the countdown: the map of one's own tank seen from the
                              # front, by the loaded shell, beside the crosshair (OwnFront)
    'own_front_sec': 30.0,    # ... for this long from the start of the battle, and until the
                              # player fires, whichever first
    'fire_count': True,       # lines to reachable enemies and the off-screen arrow
    'fire_number': False,     # optional number at the common origin of those lines
    'fire_line_aim': True,    # red lines to counted enemies aiming at us
    'fire_line_alpha': 0.65,  # opacity of the lines only; 0 keeps the count and arrow
    'fire_line_width': 6,     # pixels at 1080p, scaled with the screen height
    'fire_line_clear': False, # leave a clear circle around the crosshair
    'fire_line_radius': 100,  # radius of the circle in pixels at 1080p
    'fire_area': 1600,        # pixels (on a screen 1080 lines high) across the crosshair: with
                              # none of those enemies there, an arrow beside the count shows the
                              # side to turn to for the nearest of them
    'spot_view_min': 1.0,     # the enemies' view range, times the base of their turret: the
    'spot_view_max': 1.3,     # least (red: spotted even so) and the most (green: not even so)
    'spot_bush': 0.5,         # concealment a tree or a bush on the sight line gives
    'spot_light_x': 0,        # where the light is: pixels right of the middle of the screen ...
    'spot_light_y': 150,      # ... and up from its bottom, on a screen 1080 lines high
    '_camo': {},              # concealment of your vehicles from the hangar: measured, not set
    'async_maps': True,       # let BigWorld preload the texture before GUI.Simple binds it
    'maps_dds': False,        # the maps as uncompressed DDS, not PNG: the
                              # antivirus does not hold up every new picture (some 2 ms each).
                              # Off since 1.18.0: the game crashed loading the hangar after the
                              # first battle with it on (1.17.0), and the engine took as long
    'debug': False,
}

# quality slider internal ends: (grid_w, min_cell_px) and updates per second.
# The grid is only full on a target that is large on the screen: cells never get smaller
# than min_cell_px.  quality 1 (speed) uses the coarse/slow ends, 10 (quality) the fine/fast.
RES_COARSE = (64, 3.0)       # quality 1 grid
RES_FINE = (512, 1.0)        # quality 10 grid (raised from 256 after the 8x optimization)
SPEED_SLOW = 5.0              # quality 1 updates per second
SPEED_FAST = 30.0             # quality 10 updates per second
GRID_ASPECT = 0.75            # grid_h over grid_w
# the quality presets of 0.2 - 0.5.1 as places on that scale
OLD_QUALITY = {'low': 15, 'medium': 30, 'high': 50, 'ultra': 60, 'max': 75}
# settings of earlier versions that are gone
GONE_KEYS = ('smooth', 'refresh_period', 'balance', 'resolution', 'speed', 'spot_light',
             'aim_compass', 'native', 'dds_maps', 'projection_boost')  # dds_maps: on by default in 1.15-1.17, now maps_dds, off
TUNING_KEYS = ('grid_w', 'grid_h', 'min_cell_px', 'slice_ms', 'updates_per_sec')
# (lowest, highest) a setting may be, whatever the file says
TUNING_LIMITS = ((4, 512), (4, 512), (1.0, 64.0), (0.05, 50.0), (1.0, 30.0))
# the work per frame when slice_ms is not set, from the time between frames without the mod
FRAME_STRETCH = 1.3           # the passes may make a frame this many times longer ...
MIN_FPS = 45.0                # ... but not bring the game below this many frames a second ...
MAX_SLICE = 0.010             # ... nor take more than this, seconds;
MIN_SLICE = 0.0015            # this much they may always take
PRIMARY_SHARE = 0.60          # leave room for other maps while their jobs are running
DEFAULT_IDLE_FRAME = 0.010    # seconds between frames without the mod, until it is measured
IDLE_WORK = 0.0005            # a frame in which the mod took less than this counts as without it

# fast passes: the grid is sized to what the time between two updates pays for
# xray: low-resolution silhouettes of enemies behind walls
XRAY_GW, XRAY_GH = 16, 12    # fixed grid for xray silhouettes
XRAY_COLOR = (255, 100, 30, 100)  # RGBA: semi-transparent orange
XRAY_GUN_COLOR = (255, 183, 75, 150)
XRAY_RATE = 2.0               # updates per second for xray silhouettes
XRAY_MAX = 5                  # most enemies to draw xray silhouettes for
XRAY_MODES = ('off', 'always', 'key')   # panel cycle order
RENDER_MODES = (('2d', u'2D'), ('auto', u'Авто'), ('3d', u'3D'))
XRAY_FOCUS_CELLS = 6000       # cells of the silhouette under the crosshair (others: XRAY_GW*GH)
XRAY_SLICE_SHARE = 0.5        # share of the time slice the silhouettes get a frame

# focus: the target under the crosshair may refine past the grid of the quality, toward
# cells of min_cell pixels, so a big zoomed-in target is sharp. The cap scales with the
# target's screen size, so ultrawide / multi-monitor setups get the same.
FOCUS_MAX_BOOST = 4.0         # strength at the crosshair (1 = no focus)
FOCUS_CENTRE = 0.5            # clip units from the crosshair to the box where it fades out
FOCUS_STICKY = 0.05           # clip units another vehicle must be nearer the crosshair by
                              # to take the full map over when nothing is aimed at
FOCUS_MAX_GRID = 1024         # absolute hard cap on boosted grid_w (keeps fine-pass time sane)

DEFAULT_CELL_COST = 15e-6     # seconds of work per cell, as measured in the game
FAST_FILL = 0.85              # share of that time a fast pass is planned to take
MIN_FAST_CELLS = 200          # a fast grid is never coarser than this many cells
# "nothing moved" between two scenes (see scene_moved)
STILL_VIEW_ANGLE = math.radians(0.5)   # the side the camera sees the target from
STILL_GUN_ANGLE = math.radians(0.4)    # the side the gun shoots at it from
STILL_DISTANCE = 0.03         # share of the distance from the target to the camera or the gun
STILL_PART = 0.15             # meters a corner of a part's box moved on the target (turret, gun)
STILL_ZOOM = 0.01             # share the zoom changed by
STILL_PEN = 1.0               # mm of penetration (distance falloff) that count as no change
# a sharp picture is kept, and a refining pass is let finish, while the scene stays within
# this many times the "still" limits; enemies twitch their turrets all the time
LOOSE = 3.0
REFINE_STEP = 4.0             # each refining pass casts this many times the cells of the last
PART_GROW = 0.3               # meters the part outlines are widened by (Footprint)
OCCLUDER_REACH = 10.0         # meters from the camera-target line a vehicle may hide it from
WALL_PERIOD = 0.15            # seconds an enemy's "behind a wall" answer is kept (xray)
ROUGH_PERIOD = 2.0            # seconds a vehicle's box in its own frame is kept (_rough_box)
PROFILE_PERIOD = 5.0          # debug: seconds between two lines on what the frames took
# a still scene gets a new fine pass when its place on the screen changed this much
REFRESH_SIZE = 0.05           # share of the box's width or height
REFRESH_SHIFT = 0.25          # clip units (the screen is 2 wide) the box moved
REFRESH_SHIFT_CUT = 0.02      # ... if the screen edge cut the box: it was cast only where seen
STILL_CHECK_PERIOD = 0.10     # seconds between looks whether a finished fine map still holds

MISS, PEN, MARGINAL, NO_PEN, RICOCHET, NO_DAMAGE = range(6)
SEAM = 6                  # visible rim of a rear vehicle at an overlap
COVERED = 128             # bit 7: the same outcome, seen through cover
GRAD_BASE = 16            # first gradient code (marginal penetration, continuous)
GRAD_COUNT = 32           # gradient steps: 16 = nearly PEN, 47 = nearly NO_PEN
COVER_GAP = 0.3           # meters before the armor the cover ray stops: tracks stand on the ground
SCENE_FLAGS = 128         # the static scene as shells and the aim meet it (AimingSystems)
COLOR_KEYS = (None, 'pen', 'marginal', 'no_pen', 'ricochet', 'no_damage')
# The scene lights decals, unlike a GUI bitmap. Lift the darker channels
# of the stock colours and keep a distinct pink for ricochets.
DECAL_COLORS = {'pen': '#62FF78', 'marginal': '#FFFF68', 'no_pen': '#FF5846',
                'ricochet': '#FF55AC', 'no_damage': '#BEBEBE'}

# Trace past the selected point to include the rest of the vehicle. Only a
# first hit at that point can be used to colour it as reachable from the gun.
TRACE_FORWARD = 20.0
SURFACE_GAP = 0.10
MAX_HIT_ANGLE = math.pi / 2.0 - 1e-05


# ---- grid optimizations ----

def _spiral_order(gw, gh):
    """Cell indices from the grid center outward (Chebyshev distance rings), each ring in row
    order: the order sorting the cells by (ring, index) gives, made on the go. No list and no
    sort: a pass may begin on a grid of any size without a long first frame (sorting the cells
    of a big grid took tens of milliseconds, and the grid size changes from pass to pass)."""
    ci, cj = gw >> 1, gh >> 1
    for r in xrange(max(ci, gw - 1 - ci, cj, gh - 1 - cj) + 1):
        i0, i1 = max(0, ci - r), min(gw - 1, ci + r)
        left, right = ci - r >= 0, r > 0 and ci + r <= gw - 1
        # Walk just the ring edges that intersect the grid. In a thin strip
        # most rings have no vertical edges left inside the picture.
        y0, y1 = cj - r, cj + r
        if y0 >= 0:
            row = y0 * gw
            for idx in xrange(row + i0, row + i1 + 1):
                yield idx
        if left or right:
            for row in xrange(max(0, y0 + 1) * gw, min(gh, y1) * gw, gw):
                if left:
                    yield row + i0
                if right:
                    yield row + i1
        if r and y1 < gh:
            row = y1 * gw
            for idx in xrange(row + i0, row + i1 + 1):
                yield idx


# the port of the game's shell rules, used when its own functions cannot be called:
# kind -> (has normalization, may ricochet, 3 calibers rule, HEAT jet loss per meter)
SHELL_RULES = {
    'ARMOR_PIERCING': (True, True, True, 0.0),
    'ARMOR_PIERCING_CR': (True, True, True, 0.0),
    'ARMOR_PIERCING_FSDS': (True, True, True, 0.0),
    'ARMOR_PIERCING_HE': (True, False, False, 0.0),
    'HOLLOW_CHARGE': (False, True, False, 0.5),
    'HIGH_EXPLOSIVE': (False, False, False, 0.0),
}
# kind -> (normalization, radians; cos of the ricochet angle), arena_visitor._ArenaModifiersVisitor
SHELL_ANGLES = {
    'ARMOR_PIERCING': (math.radians(5.0), math.cos(math.radians(70.0))),
    'ARMOR_PIERCING_CR': (math.radians(2.0), math.cos(math.radians(70.0))),
    'ARMOR_PIERCING_FSDS': (math.radians(2.0), math.cos(math.radians(80.0))),
    'ARMOR_PIERCING_HE': (0.0, 0.0),
    'HOLLOW_CHARGE': (0.0, math.cos(math.radians(85.0))),
    'HIGH_EXPLOSIVE': (0.0, 0.0),
}
NO_MAP_KINDS = ('FLAME', 'SMOKE')
# aih_constants.SHOT_RESULT of the game's modern HE rules -> cell
HE_CODES = {1: NO_PEN, 2: MARGINAL, 3: PEN}

# collision parts and the model nodes they hang on (common_tank_appearance._connectCollider)
PARTS = ((0, None), (1, 'hull'), (2, 'turret'), (3, 'gun'))
FALLBACK_BOX = ((-2.0, 0.0, -4.5), (2.0, 3.3, 4.5))   # around the vehicle origin, meters
MAX_PART_REACH = 30.0     # a part box farther than this from the vehicle is a broken node

IDLE_PERIOD = 0.1         # seconds between looks for a target while there is none
OFF_PERIOD = 0.3          # ... while the mod is off or the player cannot aim
MAX_ERRORS = 10           # failed frames in a row before the mod gives up for the battle
SECONDARY_SCALE = 0.5     # grid scale for non-primary targets (show_all_visible)
SECONDARY_SLICE_SHARE = 0.7  # share of the time slice a secondary target gets
MAX_SECONDARY = 8         # most non-primary overlays tracked at once
_MISSING = object()


def log(*args):
    print '[heatmap]', ' '.join(str(a) for a in args)


def _game_root():
    cwd = os.getcwd()
    for d in (cwd, os.path.dirname(cwd)):
        if os.path.isdir(os.path.join(d, 'res_mods')):
            return d
    return cwd


def _res_mods_dir(root):
    """First <Path> of paths.xml (./res_mods/<version>), the writable part of the virtual FS."""
    try:
        sec = ResMgr.openSection('../paths.xml')
        for _, p in sec['Paths'].items():
            path = p.asString.strip()
            if 'res_mods' in path:
                return os.path.normpath(os.path.join(root, path))
    except Exception:
        pass
    return None


def opacity(cfg, key):
    """Read an opacity from the hand-editable file, including malformed JSON values."""
    try:
        value = float(cfg[key])
    except (KeyError, TypeError, ValueError, OverflowError):
        return DEFAULTS[key]
    if math.isnan(value) or math.isinf(value):
        return DEFAULTS[key]
    return max(0.0, min(1.0, value))


# Minimum, maximum and step in pixels at 1080p.
LINE_PIXEL_RANGES = {'fire_line_width': (1, 12, 1), 'fire_line_radius': (30, 240, 10)}


def _line_pixels(key, value):
    """Keep the settings file, buttons and draggable sliders on the same steps."""
    if not isinstance(value, bool):
        try:
            value = float(value)
            if not math.isnan(value) and not math.isinf(value):
                lo, hi, step = LINE_PIXEL_RANGES[key]
                value = max(lo, min(hi, value))
                return lo + int(round((value - lo) / float(step))) * step
        except (TypeError, ValueError, OverflowError):
            pass
    return DEFAULTS[key]


def line_width(cfg):
    return _line_pixels('fire_line_width', cfg.get('fire_line_width'))


def line_radius(cfg):
    return _line_pixels('fire_line_radius', cfg.get('fire_line_radius'))


def _load_config(root):
    cfg = dict(DEFAULTS)
    cfg['colors'] = dict(DEFAULTS['colors'])
    path = os.path.join(root, CONFIG_PATH)
    try:
        if os.path.isfile(path):
            with open(path) as f:
                user = json.load(f)
            # settings added since the file was written go into it, so they can be found there,
            # and settings that are gone leave it
            rewrite = bool(set(DEFAULTS) - set(user)) or bool(set(GONE_KEYS) & set(user))
            # a numeric quality (1-10) means a 0.16+ file: skip all migration
            has_quality = isinstance(user.get('quality'), (int, float))
            # a file of 0.1 - 0.5.1: a string quality preset and individual tuning numbers
            if not has_quality and 'balance' not in user and 'resolution' not in user:
                old = OLD_QUALITY.get(str(user.get('quality', '')).strip().lower())
                if old is not None:
                    user['balance'] = old
                for key in TUNING_KEYS:
                    user.pop(key, None)
            # migrate balance to resolution + speed (0.6-0.9)
            if not has_quality and 'resolution' not in user and 'speed' not in user:
                bal = user.get('balance')
                if bal is not None:
                    try:
                        r, s = _migrate_balance(float(bal))
                        user['resolution'] = r
                        user['speed'] = s
                    except (TypeError, ValueError):
                        pass
            # migrate resolution + speed to quality (0.10-0.15 -> 0.16)
            if not has_quality:
                res_val = user.get('resolution')
                spd_val = user.get('speed')
                if res_val is not None or spd_val is not None:
                    try:
                        user['quality'] = _migrate_res_speed_to_quality(
                            float(res_val if res_val is not None else 50),
                            float(spd_val if spd_val is not None else 50))
                        rewrite = True
                    except (TypeError, ValueError):
                        pass
            for key in GONE_KEYS:
                if key in user:
                    del user[key]
                    rewrite = True
            # an old string quality that slipped through
            if not isinstance(user.get('quality'), (int, float)):
                user.pop('quality', None)
            colors = user.pop('colors', None)
            cfg.update(user)
            if cfg['render_mode'] not in ('2d', 'auto', '3d'):
                cfg['render_mode'] = DEFAULTS['render_mode']
                rewrite = True
            line_alpha = opacity(cfg, 'fire_line_alpha')
            if cfg['fire_line_alpha'] != line_alpha:
                cfg['fire_line_alpha'] = line_alpha
                rewrite = True
            for key in LINE_PIXEL_RANGES:
                pixels = _line_pixels(key, cfg[key])
                if type(cfg[key]) is not int or cfg[key] != pixels:
                    cfg[key] = pixels
                    rewrite = True
            if isinstance(colors, dict):
                cfg['colors'].update(colors)
            cfg['_help'] = DEFAULTS['_help']
            if rewrite:
                _save_config(root, cfg)
        else:
            _save_config(root, cfg)
    except Exception:
        log('config error', traceback.format_exc())
    MAP_EXT[0] = '.dds' if cfg.get('maps_dds', False) else '.png'
    return cfg


def resolution_grid(res_val):
    """(grid_w, grid_h, min_cell_px) for a resolution slider value 0-100."""
    b = min(max(float(res_val), 0.0), 100.0) / 100.0
    w0, cell0 = RES_COARSE
    w1, cell1 = RES_FINE
    grid_w = w0 * (float(w1) / w0) ** b
    return (int(round(grid_w)), int(round(grid_w * GRID_ASPECT)),
            round(cell0 + (cell1 - cell0) * b, 2))


def speed_rate(spd_val):
    """updates_per_sec for a speed slider value 0-100."""
    b = min(max(float(spd_val), 0.0), 100.0) / 100.0
    return round(SPEED_SLOW * (SPEED_FAST / SPEED_SLOW) ** b, 1)


def quality_params(quality):
    """(resolution_val, speed_val) for a quality slider value 1-10.
    Resolution scales from coarsest (quality 1) to about the old practical maximum
    (quality 7-8 ~ old 'max' preset), leaving headroom for quality 9-10.
    Speed grows linearly the whole way."""
    t = (min(max(float(quality), 1.0), 10.0) - 1.0) / 9.0
    res_val = t * 75.0
    spd_val = t * 100.0
    return res_val, spd_val


def _migrate_res_speed_to_quality(res_val, spd_val):
    """Convert old resolution (0-100) and speed (0-100) to quality 1-10."""
    avg = (min(max(float(res_val), 0.0), 100.0) + min(max(float(spd_val), 0.0), 100.0)) / 2.0
    return int(min(max(round(avg * 9.0 / 100.0 + 1.0), 1), 10))


def _migrate_balance(balance):
    """Convert old balance (0-100) to (resolution, speed) slider values."""
    b = min(max(float(balance), 0.0), 100.0) / 100.0
    # old grid_w = 64*(256/64)^b; new grid_w = 64*(512/64)^(r/100); r = b*ln(4)/ln(8) = b*2/3
    res = int(round(100.0 * b * math.log(4) / math.log(8)))
    # old updates = 20*(8/20)^b; new updates = 5*(30/5)^(s/100)
    old_rate = 20.0 * (8.0 / 20.0) ** b
    spd = 100.0 * math.log(max(old_rate / SPEED_SLOW, 1.001)) / math.log(SPEED_FAST / SPEED_SLOW)
    return min(max(res, 0), 100), int(round(min(max(spd, 0.0), 100.0)))


def resolution(cfg):
    """(label, grid_w, grid_h, min_cell_px, slice_ms or None, updates_per_sec,
    quality) the settings ask for: what the quality slider gives, with the
    numbers given in the file put over them.  slice_ms None: found from the frame rate."""
    qual = cfg.get('quality')
    try:
        qual = min(max(int(qual), 1), 10)
    except (TypeError, ValueError):
        qual = DEFAULTS['quality']
    res_val, spd_val = quality_params(qual)
    gw, gh, cell = resolution_grid(res_val)
    rate = speed_rate(spd_val)
    presets = (gw, gh, cell, None, rate)
    values = []
    custom = False
    for key, preset, (lowest, highest) in zip(TUNING_KEYS, presets, TUNING_LIMITS):
        value = cfg.get(key)
        if value is None or isinstance(value, bool):
            value = preset
        else:
            try:
                value = min(max(float(value), lowest), highest)
                custom = custom or value != preset
            except (TypeError, ValueError):
                log('bad %s %r in the settings: using %s' % (key, value, preset))
                value = preset
        values.append(value)
    return ('quality %d%s' % (qual, ' + own numbers' if custom else ''),
            int(values[0]), int(values[1]), float(values[2]), values[3], float(values[4]),
            qual)


def _save_config(root, cfg):
    path = os.path.join(root, CONFIG_PATH)
    try:
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
        with open(path, 'w') as f:
            json.dump(cfg, f, indent=2, sort_keys=True)
    except Exception:
        log('config save failed', traceback.format_exc())


def _store_value(root, key, value):
    """Put one value into the settings file as it is on disk now: the user may have edited the
    file since it was read, and that must not be undone."""
    path = os.path.join(root, CONFIG_PATH)
    try:
        with open(path) as f:
            data = json.load(f)
        data[key] = value
        with open(path, 'w') as f:
            json.dump(data, f, indent=2, sort_keys=True)
    except Exception:
        log('settings file not updated', traceback.format_exc())


def _rgb(text, default):
    try:
        text = str(text).lstrip('#')
        return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except Exception:
        return default


def _notify(text):
    """A line in the battle chat, so the hotkey gives some feedback."""
    try:
        from messenger import MessengerEntry
        MessengerEntry.g_instance.gui.addClientMessage(text)
    except Exception:
        pass


def png_rgba(w, h, rows):
    """rows: h strings of w RGBA pixels each."""
    def chunk(tag, body):
        return (struct.pack('>I', len(body)) + tag + body +
                struct.pack('>I', zlib.crc32(tag + body) & 0xFFFFFFFF))
    raw = b''.join([b'\x00' + r for r in rows])
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(raw, 1)) + chunk(b'IEND', b''))


PNG_ROWS = 16             # rows of a picture encoded between two looks at the clock
# the frequently updated maps: '.dds' or '.png' (maps_dds)
MAP_EXT = ['.png']
DDS_HEADER = '<4s7I44x8I5I'


def dds_rgba(w, h, raw):
    """An uncompressed DDS (B8G8R8A8, no mipmaps) of raw: w * h RGBA pixels, the top row first.
    The engine takes it as it is, with nothing to decode; and unlike a new PNG the antivirus
    does not read it before the engine may (some 2 ms a picture on Windows Defender)."""
    px = bytearray(raw)
    px[0::4], px[2::4] = px[2::4], px[0::4]
    return struct.pack(DDS_HEADER, b'DDS ', 124, 0x100F, h, w, w * 4, 0, 0,
                       32, 0x41, 0, 32, 0xFF0000, 0xFF00, 0xFF, 0xFF000000,
                       0x1000, 0, 0, 0, 0) + bytes(px)


def map_rgba(w, h, rows):
    """A picture that changes all the time, in the format of MAP_EXT; rows: h strings of w RGBA
    pixels each."""
    if MAP_EXT[0] == '.dds':
        return dds_rgba(w, h, b''.join(rows))
    return png_rgba(w, h, rows)


def map_steps(codes, gw, gh, palette, out):
    """Encode a bytearray in blocks of PNG_ROWS. Translate each channel in bulk
    with a 256-byte lookup table, without calling Python for every pixel."""
    packed = b''.join(palette)
    channels = [packed[i::4] for i in xrange(4)]
    dds = MAP_EXT[0] == '.dds'
    if not dds:
        z = zlib.compressobj(1)
    stride = gw * 4
    parts = []
    for j0 in xrange(0, gh, PNG_ROWS):
        block = codes[j0 * gw:(j0 + PNG_ROWS) * gw]
        rgba = bytearray(len(block) * 4)
        for i in xrange(4):
            rgba[i::4] = block.translate(channels[i])
        if dds:
            parts.append(bytes(rgba))
        else:
            raw = bytes(rgba)
            parts.append(z.compress(b''.join([b'\x00' + raw[k:k + stride]
                                              for k in xrange(0, len(raw), stride)])))
        yield
    if dds:
        out.append(dds_rgba(gw, gh, b''.join(parts)))
        return
    parts.append(z.flush())

    def chunk(tag, body):
        return (struct.pack('>I', len(body)) + tag + body +
                struct.pack('>I', zlib.crc32(tag + body) & 0xFFFFFFFF))
    out.append(b'\x89PNG\r\n\x1a\n' +
               chunk(b'IHDR', struct.pack('>IIBBBBB', gw, gh, 8, 6, 0, 0, 0)) +
               chunk(b'IDAT', b''.join(parts)) + chunk(b'IEND', b''))


def map_from_codes(codes, gw, gh, palette):
    """The picture of a codes grid + palette list, in the format of MAP_EXT."""
    pick = palette.__getitem__
    if MAP_EXT[0] == '.dds':
        return dds_rgba(gw, gh, b''.join(map(pick, codes)))
    raw = b''.join([b'\x00' + b''.join(map(pick, codes[j * gw:(j + 1) * gw]))
                    for j in xrange(gh)])
    def chunk(tag, body):
        return (struct.pack('>I', len(body)) + tag + body +
                struct.pack('>I', zlib.crc32(tag + body) & 0xFFFFFFFF))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', gw, gh, 8, 6, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(raw, 1)) + chunk(b'IEND', b''))


# ---- penetration rules ----

def pen_at(shot, distance):
    """Penetration of the loaded shell at a distance (gun_marker_ctrl._computePiercingPowerAtDist)."""
    p100, p500 = shot.piercingPower
    if distance <= 100.0:
        pen = p100
    elif distance < shot.maxDistance:
        pen = max(0.0, p100 + (p500 - p100) * (distance - 100.0) / 400.0)
    else:
        pen = 0.0
    if computeDistanceFactor is not None:
        try:
            pen *= computeDistanceFactor(shot.shell, distance, 'pierceFactor')
        except Exception:
            pass
    return pen


def _arena_angles(kind):
    """(normalization, ricochet cos) of a shell kind with the battle's modifiers applied."""
    try:
        from helpers import dependency
        from skeletons.gui.battle_session import IBattleSessionProvider
        mods = dependency.instance(IBattleSessionProvider).arenaVisitor.modifiers
        return mods.getShellNormalization(kind), mods.getShellRicochetCos(kind)
    except Exception:
        return SHELL_ANGLES.get(kind, (0.0, 0.0))


class Rules(object):
    """Ricochet and effective armor for one shell: the game's functions, or their port."""

    def __init__(self, shell, use_game):
        kind = shell.kind
        self.shell = shell
        self.caliber = shell.caliber
        extra = SHELL_RULES.get(kind, (False, False, False, 0.0))
        self.game = False
        if use_game and _CrosshairShotResults is not None:
            try:
                e = _CrosshairShotResults._SHELL_EXTRA_DATA[kind]
                extra = (e.hasNormalization, e.mayRicochet, e.checkCaliberForRicochet,
                         e.jetLossPPByDist)
                self.game = True
            except Exception:
                pass
        has_norm, self.may_ricochet, self.check_caliber, self.jet_loss = extra
        if self.game:
            self.ricochets = self._game_ricochets
            self.armor = self._game_armor
            self.normalization, self.ricochet_cos = 0.0, 0.0
        else:
            norm, self.ricochet_cos = _arena_angles(kind)
            self.normalization = norm if has_norm else 0.0

    def _game_ricochets(self, cos, mat):
        return _CrosshairShotResults._shouldRicochet(self.shell, cos, mat)

    def _game_armor(self, cos, mat):
        return _CrosshairShotResults._computePenetrationArmor(self.shell, cos, mat)

    def ricochets(self, cos, mat):
        """Port of _CrosshairShotResults._shouldRicochet."""
        if not mat.mayRicochet or not self.may_ricochet:
            return False
        armor = mat.armor
        if armor == 0:
            return False
        if cos <= self.ricochet_cos:
            if not mat.checkCaliberForRichet or not self.check_caliber:
                return True
            if armor * 3 >= self.caliber:
                return True
        return False

    def armor(self, cos, mat):
        """Port of _CrosshairShotResults._computePenetrationArmor."""
        armor = mat.armor
        if not mat.useHitAngle:
            return armor
        norm = self.normalization
        if norm > 0.0 and cos < 1.0:
            if mat.checkCaliberForHitAngleNorm and self.caliber > armor * 2 > 0:
                norm *= 1.4 * self.caliber / (armor * 2)
            angle = math.acos(cos) - norm
            if angle < 0.0:
                cos = 1.0
            else:
                cos = math.cos(min(angle, MAX_HIT_ANGLE))
        if cos < 1e-05:
            cos = 1e-05
        return armor / cos


KINETIC_KINDS = ('ARMOR_PIERCING', 'ARMOR_PIERCING_CR', 'ARMOR_PIERCING_FSDS')


class SceneCover(object):
    """Keep the visual obstacle test separate from the game's destructible data.
    A trace returns the number of confirmed light objects, or -1 for cover."""

    def __init__(self):
        self.kinetic = False
        self.cache = {}
        self.lookup = self.broken = self.descriptors = None
        self.reported = False
        self.seen = set()
        # Fallbacks from 1.47 scripts/destructibles.xml. The production client
        # omits the corresponding properties when it builds its in-memory cache.
        self.max_hp, self.loss = 19., 25.

    def start(self):
        try:
            import AreaDestructibles
            from helpers.EffectMaterialCalculation import isDestructibleBroken
            self.lookup = BigWorld.getMatInfoNearPoint
            self.broken = isDestructibleBroken
            self.descriptors = AreaDestructibles
        except (ImportError, AttributeError) as error:
            log('map cover: destructible data unavailable, keeping cover: %s' % error)
            return
        try:
            sec = ResMgr.openSection('scripts/destructibles.xml')
            self.max_hp = sec.readFloat('maxHpForShootingThrough', self.max_hp)
            # All materials in the current client have the same minimum.
            reduction = sec.readVector2('projectilePiercingPowerReduction/ground')
            if reduction[1] > 0.:
                self.loss = float(reduction[1])
        except Exception:
            pass

    def _object(self, space, point, mat, dx, dy, dz):
        # The same small patch of a sign or fence is sampled many times.
        # Cache only classification data. No model or collision references.
        x, y, z = point.x, point.y, point.z
        key = (mat, int(x * 4.), int(y * 4.), int(z * 4.))
        if key in self.cache:
            return self.cache[key]
        start = Math.Vector3(x - dx, y - dy, z - dz)
        end = Math.Vector3(x + dx, y + dy, z + dz)
        ok, pos, _, kind, name = self.lookup(space, start, end, point, self.broken)
        if not ok or kind != mat or not name or (pos - point).length > .15:
            return None
        desc = self.descriptors.g_cache.getDescByFilename(name)
        hp = None
        if desc:
            part = desc['modules'].get(mat) if 'modules' in desc else desc
            if part:
                hp = part.get('health')
        allowed = hp is not None and 0 < hp <= self.max_hp
        if len(self.seen) < 24 and (name, mat) not in self.seen:
            self.seen.add((name, mat))
            log('map cover: %s mat=%d hp=%s light=%s' %
                (name.rsplit('/', 1)[-1], mat, hp, allowed))
        if len(self.cache) >= 1024:
            self.cache.clear()
        self.cache[key] = name if allowed else None
        return self.cache[key]

    def trace(self, space, a, b, kinetic=None):
        scene = BigWorld.collideSegment
        hit = scene(space, a, b, SCENE_FLAGS)
        if hit is None:
            return 0
        if kinetic is None:
            kinetic = self.kinetic
        if not kinetic or self.lookup is None:
            return -1
        # Only intact destructible materials are candidates. Ordinary terrain,
        # rocks, damaged buildings and unknown objects stay opaque.
        try:
            mat = getattr(hit, 'matKind', -1)
            if not 71 <= mat <= 86:
                return -1
            delta = b - a
            length = delta.length
            if length < .001:
                return -1
            dx, dy, dz = delta.x / length, delta.y / length, delta.z / length
            last, last_dist, previous, count = None, -10., -1., 0
            for _ in xrange(4):
                point = hit.closestPoint
                dist = (point - a).length
                if dist <= previous + .005:
                    return -1
                previous = dist
                obj = self._object(space, point, mat, dx, dy, dz)
                if obj is None:
                    return -1
                # The two faces of a light prop are normally one object.
                if obj != last or dist - last_dist > 2.:
                    count += 1
                    last, last_dist = obj, dist
                if length - dist <= .03:
                    return count
                # Continue past this surface. A rock immediately behind it
                # must still clip the map.
                start = Math.Vector3(point.x + dx * .03, point.y + dy * .03, point.z + dz * .03)
                hit = scene(space, start, b, SCENE_FLAGS)
                if hit is None:
                    return count
                mat = getattr(hit, 'matKind', -1)
                if not 71 <= mat <= 86:
                    return -1
        except Exception:
            if not self.reported:
                self.reported = True
                log('destructible lookup failed, keeping cover', traceback.format_exc())
        return -1


def _shot_at(target, collide, gun, hx, hy, hz, drift, he_result, min_pp, max_pp,
             mats, get_mat, full_pp, rules, lo, hi, cache):
    """The camera only selects a surface. Always evaluate it from the gun.
    A short trace at the surface can start inside a part that hides it from
    the gun, especially with a raised camera. Never reuse the camera normal."""
    dx, dy, dz = hx - gun.x, hy - gun.y, hz - gun.z
    distance = math.sqrt(dx * dx + dy * dy + dz * dz)
    if distance < 0.01:
        return NO_DAMAGE
    k = TRACE_FORWARD / distance
    a, b = gun, Math.Vector3(hx + dx * k, hy + dy * k, hz + dz * k)
    if drift is not None:
        a, b = drift.applyPoint(a), drift.applyPoint(b)
    if he_result is not None:
        details = target.collideSegmentExt(a, b)
        if not details:
            return NO_PEN
        if abs(getattr(details[0], 'dist', distance) - distance) > SURFACE_GAP:
            return NO_DAMAGE
        return HE_CODES.get(int(he_result(details, full_pp, rules.shell, min_pp, max_pp, target)),
                            NO_PEN)
    hits = collide(a, b)
    if not hits or abs(hits[0][0] - distance) > SURFACE_GAP:
        return NO_DAMAGE
    # Spacing matters for a jet crossing several materials. Reuse an answer
    # only when the material stack and angles are the same.
    if cache is None or (rules.jet_loss and len(hits) > 1):
        return shot_code(hits, mats, get_mat, full_pp, rules, lo, hi)
    key = (full_pp, tuple((h[3], h[2], int(h[1] * 1000)) for h in hits))
    code = cache.get(key)
    if code is None:
        code = cache[key] = shot_code(hits, mats, get_mat, full_pp, rules, lo, hi)
    return code


def shot_code(hits, mats, get_mat, full_pp, rules, lo, hi):
    """The outcome of one shot: _CrosshairShotResults.__shotResultDefault with ricochet, the
    yellow band and "no damage" told apart.

    hits: collideAllWorld's (dist, hitAngleCos, matKind, partIndex) along the shot;
    mats: cache of get_mat(partIndex, matKind) -> MaterialInfo;
    lo, hi: the yellow band in percent of the full penetration (100 = armor equals penetration).
    """
    pp = full_pp
    jet_loss = rules.jet_loss
    is_jet = False
    jet_start = 0.0
    ignored = None
    for h in hits:
        dist, cos, kind, part = h[0], h[1], h[2], h[3]
        if is_jet:
            jet_dist = dist - jet_start
            if jet_dist > 0.0:
                pp *= 1.0 - jet_dist * jet_loss
        key = (part, kind)
        mat = mats.get(key, _MISSING)
        if mat is _MISSING:
            mat = mats[key] = get_mat(part, kind)
        armor = 0.0
        if mat is not None:
            if ignored is not None and key in ignored:
                continue
            armor = mat.armor
            if armor is None:
                continue
            if not mat.useHitAngle:
                cos = 1.0
            if not is_jet and rules.ricochets(cos, mat):
                return RICOCHET
            percent = 1000.0
            if pp > 0.0:
                effective = rules.armor(cos, mat)
                percent = 100.0 + (effective - pp) / full_pp * 100.0
                pp -= effective
            if mat.vehicleDamageFactor:
                if percent <= lo:
                    return PEN
                if percent < hi:
                    t = (percent - lo) / (hi - lo)
                    step = int(t * (GRAD_COUNT - 1) + 0.5)
                    if step < 0:
                        step = 0
                    elif step >= GRAD_COUNT:
                        step = GRAD_COUNT - 1
                    return GRAD_BASE + step
                return NO_PEN
            if mat.collideOnceOnly:
                if ignored is None:
                    ignored = set()
                ignored.add(key)
        if pp <= 0.0:
            return NO_PEN
        if jet_loss > 0.0:
            is_jet = True
            jet_start = dist + armor * 0.001
    return NO_DAMAGE


# ---- geometry ----

class View(object):
    """The camera at one moment: world points <-> clip coordinates (x right, y up, -1..1)."""

    def __init__(self):
        inv = Math.Matrix(BigWorld.camera().invViewMatrix)
        p, r, u, f = inv.translation, inv.applyToAxis(0), inv.applyToAxis(1), inv.applyToAxis(2)
        self.pos = (p.x, p.y, p.z)
        self.right = (r.x, r.y, r.z)
        self.up = (u.x, u.y, u.z)
        self.fwd = (f.x, f.y, f.z)
        proj = BigWorld.projection()
        self.tan_y = math.tan(proj.fov * 0.5)
        self.tan_x = self.tan_y * BigWorld.getAspectRatio()
        self.near = proj.nearPlane

    def outside(self, position):
        """Conservative frustum reject before asking the engine for all part boxes.
        target_corners discards anything beyond MAX_PART_REACH from the vehicle origin."""
        x, y, z = position.x - self.pos[0], position.y - self.pos[1], position.z - self.pos[2]
        fx, fy, fz = self.fwd
        far = x * fx + y * fy + z * fz + MAX_PART_REACH
        if far <= self.near:
            return True
        rx, ry, rz = self.right
        ux, uy, uz = self.up
        return (abs(x * rx + y * ry + z * rz) > far * self.tan_x + MAX_PART_REACH or
                abs(x * ux + y * uy + z * uz) > far * self.tan_y + MAX_PART_REACH)

    def box(self, points):
        """(x0, y0, x1, y1) in clip coordinates around world points, None if one is behind."""
        cx, cy, cz = self.pos
        rx, ry, rz = self.right
        ux, uy, uz = self.up
        fx, fy, fz = self.fwd
        kx, ky = 1.0 / self.tan_x, 1.0 / self.tan_y
        near = self.near + 0.05
        x0 = y0 = 1e9
        x1 = y1 = -1e9
        for px, py, pz in points:
            vx, vy, vz = px - cx, py - cy, pz - cz
            depth = vx * fx + vy * fy + vz * fz
            if depth <= near:
                return None
            x = (vx * rx + vy * ry + vz * rz) / depth * kx
            y = (vx * ux + vy * uy + vz * uz) / depth * ky
            if x < x0:
                x0 = x
            if x > x1:
                x1 = x
            if y < y0:
                y0 = y
            if y > y1:
                y1 = y
        return x0, y0, x1, y1

    def point(self, p):
        """(x, y) of a world point in clip coordinates, None if it is behind the camera."""
        cx, cy, cz = self.pos
        vx, vy, vz = p[0] - cx, p[1] - cy, p[2] - cz
        fx, fy, fz = self.fwd
        depth = vx * fx + vy * fy + vz * fz
        if depth <= self.near + 0.05:
            return None
        rx, ry, rz = self.right
        ux, uy, uz = self.up
        return ((vx * rx + vy * ry + vz * rz) / depth / self.tan_x,
                (vx * ux + vy * uy + vz * uz) / depth / self.tan_y)


def _ray_axes(view, grid):
    """Split the unnormalised camera ray into one term per column and row.
    Keep the order of the floating-point operations used by all three grids."""
    gw, gh, left, top, cw, ch = grid
    rx, ry, rz = view.right
    ux, uy, uz = view.up
    fx, fy, fz = view.fwd
    tan_x, tan_y = view.tan_x, view.tan_y
    cols, rows = [], []
    for i in xrange(gw):
        nx = (left + (i + 0.5) * cw) * tan_x
        cols.append((nx, rx * nx, ry * nx, rz * nx))
    for j in xrange(gh):
        ny = (top - (j + 0.5) * ch) * tan_y
        rows.append((ny, fx + ux * ny, fy + uy * ny, fz + uz * ny))
    return cols, rows


def _box_corners(matrix, lo, hi, out):
    V3 = Math.Vector3
    for x in (lo[0], hi[0]):
        for y in (lo[1], hi[1]):
            for z in (lo[2], hi[2]):
                p = matrix.applyPoint(V3(x, y, z))
                out.append((p.x, p.y, p.z))


def target_corners(target):
    """World corners of the boxes of the target's collision parts (chassis, hull, turret, gun)."""
    base = Math.Matrix(target.matrix)
    origin = base.translation
    out = []
    try:
        appearance = target.appearance
        collisions, model = appearance.collisions, appearance.compoundModel
        for idx, node_name in PARTS:
            try:
                if node_name is None:
                    matrix = base
                else:
                    node = model.node(node_name)
                    if node is None:
                        continue
                    matrix = Math.Matrix(node)
                bb = collisions.getBoundingBox(idx)
                part = []
                _box_corners(matrix, bb[0], bb[1], part)
            except Exception:
                continue
            reach = max(abs(p[0] - origin.x) + abs(p[1] - origin.y) + abs(p[2] - origin.z)
                        for p in part)
            if reach < MAX_PART_REACH:
                out.extend(part)
    except Exception:
        pass
    if len(out) < 16:
        out = []
        _box_corners(base, FALLBACK_BOX[0], FALLBACK_BOX[1], out)
    return out


def _hull2d(points):
    """Convex hull of 2D points, counter-clockwise (monotone chain)."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def turn(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and turn(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and turn(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


_OCCUPIED = bytearray(b'1' * 256)
_OCCUPIED[0] = ord('0')
_OCCUPIED = bytes(_OCCUPIED)          # a code or a hit -> '1', none -> '0'
_BITS = string.maketrans(b'01', b'\x00\x01')
SILHOUETTE_BOX = 0.15                 # the hull's outline may change by this share of its size
SILHOUETTE_GROW = 2                   # cells of the last pass the silhouette is widened by: one
                                      # lost the edge of a track seen at a slant


class Silhouette(object):
    """Where the last pass over a target found it, laid over the outline of its hull then (the
    anchor: the hull's bounds on the screen, which a turning turret or gun leaves alone): cells
    with a code, or whose camera ray hit it (behind cover too), widened by SILHOUETTE_GROW
    cells. A refining pass over the same scene casts no ray where this says there is nothing,
    within the outlines of the hull (and of the turret, if that is still): in the game some 70%
    of the camera rays inside the parts' boxes hit nothing (the boxes are much bigger than the
    model), and those rays took some 40% of a pass."""

    def __init__(self, target_id, codes, hits, grid, anchor, scene=None):
        gw, gh, left, top, cw, ch = grid
        self.target_id, self.grid, self.box, self.scene = target_id, grid, anchor, scene
        grow = SILHOUETTE_GROW
        pad = '0' * grow
        width = gw + 2 * grow
        rows = []
        codes, hits = bytes(codes), bytes(hits)
        for j in xrange(gh):
            a, b = j * gw, (j + 1) * gw
            v = int(pad + codes[a:b].translate(_OCCUPIED) + pad, 2) | \
                int(pad + hits[a:b].translate(_OCCUPIED) + pad, 2)
            w = v
            for k in xrange(1, grow + 1):
                w |= (v << k) | (v >> k)
            rows.append(w)
        full = (1 << width) - 1
        fmt = '0%db' % width
        self.rows = []
        for j in xrange(gh):
            v = 0
            for jj in xrange(max(0, j - grow), min(gh, j + grow + 1)):
                v |= rows[jj]
            # a row: a byte a cell, `grow` padding cells before and after, then 1 for "unknown"
            self.rows.append(bytearray((format(v & full, fmt) + '1').translate(_BITS)))

    def fits(self, target_id, anchor, scene):
        """(the PARTS it may narrow now, or None; a few words why, for the log). It stands for
        the same target seen from about the same side (within the LOOSE limits a refining pass
        is begun in), its hull about the same size on the screen. The hull stays still within
        the target, so its outline may always be narrowed; the turret's only if the turret has
        not turned (by STILL_PART at a corner): it may have moved where the silhouette was
        empty. The gun and the chassis never are (a coarse pass may miss a thin barrel or the
        edge of a track at a slant with every ray)."""
        if target_id != self.target_id:
            return None, 'another target'
        if anchor is None or self.box is None:
            return None, 'no part boxes'
        if self.scene is None or scene is None or scene_moved(self.scene, scene, LOOSE, False):
            return None, 'the camera or the target moved'
        b = self.box
        w0, h0, w1, h1 = b[2] - b[0], b[3] - b[1], anchor[2] - anchor[0], anchor[3] - anchor[1]
        if not (w0 > 0.0 and h0 > 0.0 and w1 > 0.0 and h1 > 0.0
                and abs(w1 / w0 - 1.0) < SILHOUETTE_BOX and abs(h1 / h0 - 1.0) < SILHOUETTE_BOX):
            return None, 'the hull grew or shrank on the screen'
        a, c = self.scene[3][16:24], scene[3][16:24]     # the turret's corners (PARTS[2])
        if len(a) != 8 or len(c) != 8 or any(
                abs(p[0] - q[0]) + abs(p[1] - q[1]) + abs(p[2] - q[2]) > STILL_PART
                for p, q in zip(a, c)):
            return (1,), 'the hull; the turret turned'
        return (1, 2), 'the hull and the turret'

    def limit(self, grid, box):
        """row(j) -> bytearray of a grid's row j: 1 where the target may be. The grid's cells are
        taken to the old one through the anchor (box), then and now."""
        gw, gh, left, top, cw, ch = grid
        pgw, pgh, pleft, ptop, pcw, pch = self.grid
        b, pb = box, self.box
        sx = (pb[2] - pb[0]) / (b[2] - b[0])
        sy = (pb[3] - pb[1]) / (b[3] - b[1])
        grow = SILHOUETTE_GROW
        unknown = pgw + 2 * grow
        cols = []
        for i in xrange(gw):
            x = pb[0] + (left + (i + 0.5) * cw - b[0]) * sx
            k = int(math.floor((x - pleft) / pcw))
            cols.append(k + grow if 0 <= k < pgw else unknown)
        everywhere = bytearray(b'\x01' * gw)
        rows = self.rows

        def row(j):
            y = pb[1] + (top - (j + 0.5) * ch - b[1]) * sy
            k = int(math.floor((ptop - y) / pch))
            if not 0 <= k < pgh:
                return everywhere
            return bytearray(map(rows[k].__getitem__, cols))
        return row


class Footprint(object):
    """Where on a grid the target can be. The collision model lies within the boxes of its
    parts, so a ray through a cell's centre outside the screen outlines of all of them misses:
    such cells need no ray. The outlines are widened by PART_GROW meters, for a turret that
    turns while a pass runs. Without all the parts every cell counts as inside. Also the
    sphere around the target (center, radius) for the cover tests."""

    def __init__(self, view, corners, grid):
        gw, gh, left, top, cw, ch = grid
        self.gw, self.left, self.top, self.cw, self.ch = gw, left, top, cw, ch
        n = float(len(corners))
        cx = sum(c[0] for c in corners) / n
        cy = sum(c[1] for c in corners) / n
        cz = sum(c[2] for c in corners) / n
        self.center = (cx, cy, cz)
        self.radius = math.sqrt(max((c[0] - cx) ** 2 + (c[1] - cy) ** 2 + (c[2] - cz) ** 2
                                    for c in corners))
        self.rows = [None] * gh
        self.hulls = None
        self.limit = None       # row(j) of the last pass's Silhouette, when it stands
        self.narrow = ()        # the PARTS whose outlines it narrows
        self.skipped = 0        # cells in the parts' outlines it left out
        self.anchor = None      # the hull's bounds on the screen (Silhouette)
        self.sil_note = ''      # what the silhouette did, for the log
        if len(corners) != 8 * len(PARTS):
            return
        px, py, pz = view.pos
        rx, ry, rz = view.right
        ux, uy, uz = view.up
        fx, fy, fz = view.fwd
        tan_x, tan_y = view.tan_x, view.tan_y
        flat, nearest = [], 1e9
        for x, y, z in corners:
            vx, vy, vz = x - px, y - py, z - pz
            depth = vx * fx + vy * fy + vz * fz
            if depth <= 0.01:
                return
            nearest = min(nearest, depth)
            flat.append(((vx * rx + vy * ry + vz * rz) / depth / tan_x,
                         (vx * ux + vy * uy + vz * uz) / depth / tan_y))
        self.hulls = [_hull2d(flat[k:k + 8]) for k in xrange(0, len(flat), 8)]
        hull = flat[8:16]       # PARTS[1]
        self.anchor = (min(p[0] for p in hull), min(p[1] for p in hull),
                       max(p[0] for p in hull), max(p[1] for p in hull))
        # a part moved by PART_GROW meters shifts on the screen by at most this much, the
        # (1 + tan) for the shift along the view direction; and a quarter cell for rounding
        self.pad_x = PART_GROW * (1.0 + tan_x) / (nearest * tan_x) + cw * 0.25
        self.pad_y = PART_GROW * (1.0 + tan_y) / (nearest * tan_y) + ch * 0.25

    def row(self, j):
        """bytearray of the row's cells: 1 where the target can be."""
        m = self.rows[j]
        if m is not None:
            return m
        if self.limit is not None and self.hulls is not None:
            # only the parts Silhouette.fits allows are narrowed
            narrow = [self.hulls[k] for k in self.narrow]
            m = self._outlines(j, narrow)
            if any(m):
                lim = self.limit(j)
                before = sum(m)
                m = bytearray([a & b for a, b in zip(m, lim)])
                self.skipped += before - sum(m)
            thin = self._outlines(j, [h for k, h in enumerate(self.hulls)
                                      if k not in self.narrow])
            if any(thin):
                m = bytearray([a | b for a, b in zip(m, thin)])
        else:
            m = self._outlines(j)
        self.rows[j] = m
        return m

    def _outlines(self, j, hulls=None):
        """The row within the outlines of the parts (of those hulls: all of them by default)."""
        gw = self.gw
        if self.hulls is None:
            return bytearray(b'\x01' * gw)
        m = bytearray(gw)
        yc = self.top - (j + 0.5) * self.ch
        lo_y, hi_y = yc - self.pad_y, yc + self.pad_y
        left, cw, pad_x = self.left, self.cw, self.pad_x
        for hull in (self.hulls if hulls is None else hulls):
            # the hull's extent in x over the band lo_y..hi_y: its corners in the band and
            # where its edges cross the band's borders
            x0, x1 = 1e9, -1e9
            prev = hull[-1]
            for p in hull:
                if lo_y <= p[1] <= hi_y:
                    if p[0] < x0:
                        x0 = p[0]
                    if p[0] > x1:
                        x1 = p[0]
                ay, by = prev[1], p[1]
                if ay != by:
                    for yy in (lo_y, hi_y):
                        if (ay <= yy <= by) or (by <= yy <= ay):
                            x = prev[0] + (yy - ay) * (p[0] - prev[0]) / (by - ay)
                            if x < x0:
                                x0 = x
                            if x > x1:
                                x1 = x
                prev = p
            if x0 > x1:
                continue
            a = max(0, int(math.ceil((x0 - pad_x - left) / cw - 0.5)))
            b = min(gw - 1, int(math.floor((x1 + pad_x - left) / cw - 0.5)))
            if a <= b:
                m[a:b + 1] = b'\x01' * (b - a + 1)
        return m


def _occluders(target_id, cam, center, radius, shooter_id=None):
    """collideAllWorld of the vehicles that may hide the target from the camera: live allies
    (not the player) and wrecks, only those near the line from the camera to the target.
    Live enemies in camera maps are handled separately by VehicleOverlap.
    With shooter_id (an enemy gun in place of the camera, the player the target) every vehicle
    but those two counts, live enemies too.
    Never keep what this returns past the frame: a vehicle that dies swaps its collision model,
    and a call into the old one crashes the game."""
    out = []
    try:
        player = BigWorld.player()
        my_team = player.team
        my_id = shooter_id if shooter_id is not None else getattr(player, 'playerVehicleID', None)
        entities = BigWorld.entities.values()
    except Exception:
        return out
    dx, dy, dz = center[0] - cam[0], center[1] - cam[1], center[2] - cam[2]
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length < 0.01:
        return out
    dx, dy, dz = dx / length, dy / length, dz / length
    reach = (radius + OCCLUDER_REACH) ** 2
    for entity in entities:
        try:
            if entity.id == target_id or entity.id == my_id:
                continue
            if entity.__class__.__name__ != 'Vehicle':
                continue
            if (shooter_id is None and entity.isAlive()
                    and entity.publicInfo['team'] != my_team):
                continue
            fn = entity.appearance.collisions.collideAllWorld
            p = entity.position
            vx, vy, vz = p.x - cam[0], p.y - cam[1], p.z - cam[2]
            t = vx * dx + vy * dy + vz * dz
            if t < -OCCLUDER_REACH or t > length + OCCLUDER_REACH:
                continue
            if vx * vx + vy * vy + vz * vz - t * t > reach:
                continue
            out.append(fn)
        except Exception:
            continue
    return out


def _intersects(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def _overlap_changed(old, new, loose=1.0):
    if len(old) != len(new):
        return True
    for (eid, _, pose), (other, _, moved) in zip(old, new):
        if eid != other or len(pose) != len(moved):
            return True
        for a, b in zip(pose, moved):
            if abs(a - b) > 0.02 * loose:
                return True
    return False


class VehicleOverlap(object):
    """Only cells inside another vehicle's projection need a depth test. Keep IDs,
    never engine collision objects, between slices of a pass."""

    def __init__(self, obstacles, view, grid):
        gw, gh, left, top, cw, ch = grid
        self.origin = Math.Vector3(*view.pos)
        self.pos = view.pos
        self.rows = [[] for _ in xrange(gh)]
        self.cut = [0] * (gh + 2)
        self.width = gw
        for eid, box, _ in obstacles:
            i0 = max(0, int((box[0] - left) / cw))
            i1 = min(gw, int((box[2] - left) / cw) + 1)
            j0 = max(0, int((top - box[3]) / ch))
            j1 = min(gh, int((top - box[1]) / ch) + 1)
            for j in xrange(j0, j1):
                self.rows[j].append((i0, i1, eid))

    def contains(self, i, j):
        for start, stop, eid in self.rows[j]:
            if start <= i < stop:
                return True
        return False

    def blocked(self, i, j, dx, dy, dz, depth):
        end = None
        for start, stop, eid in self.rows[j]:
            if not start <= i < stop:
                continue
            if end is None:
                x, y, z = self.pos
                t = depth - 0.001
                end = Math.Vector3(x + dx * t, y + dy * t, z + dz * t)
            try:
                entity = BigWorld.entities.get(eid)
                if entity is not None and entity.appearance.collisions.collideAllWorld(
                        self.origin, end):
                    self.cut[j + 1] |= 1 << i
                    return True
            except Exception:
                continue    # left the world during a pass
        return False

    def separate(self, codes):
        # Dilate the cut by one cell, painting only its visible four-neighbours.
        gw, cut = self.width, self.cut
        mask = (1 << gw) - 1
        for j in xrange(1, len(cut) - 1):
            row = cut[j]
            edge = ((row << 1) | (row >> 1) | cut[j - 1] | cut[j + 1]) & ~row & mask
            while edge:
                bit = edge & -edge
                idx = (j - 1) * gw + bit.bit_length() - 1
                if MISS < codes[idx] < COVERED:
                    codes[idx] = SEAM
                edge ^= bit
            if not j & 7:
                yield


def scene_moved(a, b, loose=1.0, parts=True):
    """True if scene b is not scene a seen again (scenes: Heatmap._scene). The camera and the
    gun are compared as directions and distances from the target, in its own frame, so turning
    the camera with the mouse is not a move, and a step of the player counts by the angle it
    makes at the target. loose widens every limit by that factor; parts=False leaves out the
    turret and the gun of the target."""
    if _overlap_changed(a[6], b[6], loose):
        return True
    if (a[0][0] != b[0][0] or abs(a[0][1] - b[0][1]) > STILL_PEN * loose
            or len(a[3]) != len(b[3]) or abs(a[4] - b[4]) > STILL_ZOOM * loose * a[4]):
        return True
    for p, q, angle in ((a[1], b[1], STILL_VIEW_ANGLE), (a[2], b[2], STILL_GUN_ANGLE)):
        lp = math.sqrt(p[0] * p[0] + p[1] * p[1] + p[2] * p[2])
        lq = math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2])
        if lp < 0.01 or lq < 0.01 or abs(lp - lq) > STILL_DISTANCE * loose * lp:
            return True
        if (p[0] * q[0] + p[1] * q[1] + p[2] * q[2]) / (lp * lq) < math.cos(angle * loose):
            return True
    if not parts:
        return False
    part = STILL_PART * loose
    for p, q in zip(a[3], b[3]):
        if abs(p[0] - q[0]) + abs(p[1] - q[1]) + abs(p[2] - q[2]) > part:
            return True
    return False


def box_drifted(a, b):
    """True if the target's box b on the screen is far enough from box a, the one a fine pass
    was cast for, to cast it again: it grew or shrank, or slid a good way across the screen."""
    aw, ah = a[2] - a[0], a[3] - a[1]
    if aw <= 0.0 or ah <= 0.0:
        return True
    if abs(b[2] - b[0] - aw) > REFRESH_SIZE * aw or abs(b[3] - b[1] - ah) > REFRESH_SIZE * ah:
        return True
    shift = max(abs(b[0] + b[2] - a[0] - a[2]), abs(b[1] + b[3] - a[1] - a[3])) * 0.5
    cut = min(a[0], a[1]) < -1.0 or max(a[2], a[3]) > 1.0
    return shift > (REFRESH_SHIFT_CUT if cut else REFRESH_SHIFT)


# ---- the best point to aim at ----

MARK_SIZE = 33            # pixels: the mark is a ring with a dot and four ticks
MARK_Z = 0.99             # in front of the map (smaller z draws on top)
MAX_BLUR = 12             # cells: the widest box the aim circle is spread with
MARK_KEEP = 0.92          # the mark stays where it is while that place scores this share of the best
MARK_PLATEAU = 0.97       # places within this share of the best count as equally good
MARK_REDO = 1.25          # the aim circle grew or shrank by this factor: find the mark again
# cell code -> its worth as a hit; PEN and MARGINAL cells as places the mark may stand on
def _is_grad(c):
    base = c & 0x7F
    return GRAD_BASE <= base < GRAD_BASE + GRAD_COUNT

_WEIGHTS = b''.join([chr(2 if c == PEN else 1 if c == MARGINAL or _is_grad(c) else 0)
                     for c in xrange(256)])
_IS_PEN = b''.join([chr(1 if c == PEN else 0) for c in xrange(256)])
_IS_MARGINAL = b''.join([chr(1 if c == MARGINAL or _is_grad(c) else 0) for c in xrange(256)])
# adaptive skip: map each code to its category (all gradient steps -> MARGINAL)
_GRAD_CAT = bytearray(256)
for _c in xrange(256):
    _base = _c & 0x7F
    if GRAD_BASE <= _base < GRAD_BASE + GRAD_COUNT:
        _GRAD_CAT[_c] = MARGINAL | (_c & COVERED)
    else:
        _GRAD_CAT[_c] = _c


def _blur_steps(rows, h):
    """In-place square box sums. Keep the vertical sum and only the rows still due to
    leave it. No full-grid transposes, and even a wide blur can pause between rows."""
    width = len(rows[0])
    column = [0] * width
    pending = {}
    for j in xrange(-h, len(rows)):
        if j > h:
            column = map(operator.sub, column, pending.pop(j - h - 1))
        if j + h < len(rows):
            column = map(operator.add, column, rows[j + h])
        if j >= 0:
            pending[j] = rows[j]
            prefix = [0] * (h + 1)
            total = 0
            append = prefix.append
            for value in column:
                total += value
                append(total)
            prefix.extend([total] * h)
            rows[j] = map(operator.sub, prefix[2 * h + 1:], prefix[:width])
        yield


def find_best(codes, gw, gh, radius, keep, out):
    """The cell to aim at in a grid of cell codes, for an aim circle of `radius` cells: where
    the shots, falling thicker near the middle of the circle, penetrate most often.

    A generator: it yields between its steps, so that the caller can spread them over frames,
    and appends the answer to `out`: (column, row, kept), or None if nothing can be pierced.
    keep: the (column, row) of the mark on screen, which stays if nearly as good (kept = True).

    The circle is three box blurs of a third of its radius each, close to a bell curve.
    The mark stands on a penetrating cell (on a close call only if there is no better kind).
    Among places that are equally good, as inside a large green field, the one deepest in the
    green wins: the same sum over a wider circle decides, and after it the nearness to the
    middle of everything that can be pierced (an aim circle wider than the vehicle).
    """
    data = bytes(codes)
    weights = bytearray(data.translate(_WEIGHTS))
    if not (chr(2) in weights or chr(1) in weights):
        out.append(None)
        return
    allowed = bytearray(data.translate(_IS_PEN if chr(PEN) in data else _IS_MARGINAL))
    rows, down = [], []
    across = [0] * gw
    for j in xrange(gh):
        row = weights[j * gw:(j + 1) * gw]
        rows.append(row)
        down.append(sum(row))
        across = map(operator.add, across, row)
        yield
    total = float(sum(down))
    mid_i = sum(i * v for i, v in enumerate(across)) / total
    mid_j = sum(j * v for j, v in enumerate(down)) / total
    h = min(MAX_BLUR, max(1, int(round(radius / 3.0))))
    for _ in xrange(3):
        for _ in _blur_steps(rows, h):
            yield
    peaks = []
    for j, row in enumerate(rows):
        peaks.append(max(map(operator.mul, row, allowed[j * gw:(j + 1) * gw])))
        yield
    best = max(peaks)
    if keep is not None:
        i, j = keep
        if (0 <= i < gw and 0 <= j < gh and allowed[j * gw + i]
                and rows[j][i] >= MARK_KEEP * best):
            while rows:
                rows.pop()
                yield
            out.append((i, j, True))
            return
    floor = best * MARK_PLATEAU
    # Keep one byte per candidate, not a tuple per cell on a broad plateau.
    candidates = {}
    count = 0
    for j, peak in enumerate(peaks):
        if peak >= floor:
            offset = j * gw
            mask = bytearray(v >= floor and allowed[offset + i] for i, v in enumerate(rows[j]))
            candidates[j] = mask
            count += sum(mask)
        yield
    if count > 1:
        for _ in _blur_steps(rows, 2 * h + 1):
            yield
    top = None
    for j in xrange(gh):
        row = rows[j]
        if j in candidates:
            dy2 = (j - mid_j) ** 2
            for i, ok in enumerate(candidates[j]):
                if ok:
                    rank = (row[i], -dy2 - (i - mid_i) ** 2)
                    if top is None or rank > top:
                        top, choice = rank, (i, j, False)
        rows[j] = None   # release large lists over several frames too
        yield
    out.append(choice)


def mark_png():
    """The mark as a PNG: a white ring with a dot and four ticks, edged dark to show on any
    color of the map."""
    size, c = MARK_SIZE, MARK_SIZE // 2

    def white(x, y):
        dx, dy = abs(x - c), abs(y - c)
        d = math.sqrt(dx * dx + dy * dy)
        return (6.5 <= d <= 8.5 or d <= 1.5
                or (dx <= 0.5 and 10.0 <= dy <= 15.0) or (dy <= 0.5 and 10.0 <= dx <= 15.0))

    rows = []
    for y in xrange(size):
        row = []
        for x in xrange(size):
            if white(x, y):
                row.append(b'\xff\xff\xff\xff')
            elif any(white(x + ox, y + oy) for ox in (-1, 0, 1) for oy in (-1, 0, 1)):
                row.append(b'\x00\x00\x00\xc8')
            else:
                row.append(b'\x00\x00\x00\x00')
        rows.append(b''.join(row))
    return png_rgba(size, size, rows)


def _pose(matrix):
    p = matrix.translation
    return p.x, p.y, p.z, matrix.yaw, matrix.pitch, matrix.roll


# ---- settings panel ----

# the caption font: a font.bin baked by penmap/make_font.py. build_mod.py packs it with the mod;
# the other paths are the same font in the repo's other mods, for a package built without it
FONT_PATHS = ('mods/heatmap/font.bin', 'mods/penmap/font.bin', 'mods/gun_marks/font.bin',
              'mods/shell_cost/font.bin')
PANEL_W = 480
P_PAD = 16
P_ROW = 29
P_HEADER = 36
P_HINT_ROW = 22
P_FOOTER = 92
P_BG = (24, 26, 29, 242)
P_HEADER_BG = (44, 41, 34, 255)
P_TEXT = (232, 226, 212)
P_HINT = (138, 132, 120)
P_VALUE = (240, 192, 96)
P_BOX = (52, 56, 61, 255)
P_EDGE = (96, 100, 106, 255)
P_ON = (60, 150, 70, 255)
P_BUTTON = (59, 63, 69, 255)
LEGEND = (('pen', u'пробитие'), ('marginal', u'на грани'), ('no_pen', u'нет'),
          ('ricochet', u'рикошет'), ('no_damage', u'без урона'))
# what "defaults" in the panel puts back
PANEL_LINE_KEYS = ('fire_number', 'fire_line_aim', 'fire_line_alpha', 'fire_line_width',
                   'fire_line_clear', 'fire_line_radius')
PANEL_DEFAULTS = ('enabled', 'quality', 'render_mode') + TUNING_KEYS + ('alpha', 'hide_covered',
                  'best_point', 'show_allies', 'show_all_visible', 'xray', 'threat_marks',
                  'clip_marks', 'fire_count', 'own_front') + PANEL_LINE_KEYS
TRANSPARENCY_STEP = 5     # percent


def transparency(cfg, key='alpha'):
    """The panel's number for an opacity (0..1): percent of see-through."""
    return int(round((1.0 - opacity(cfg, key)) * 100.0))


def alpha_of(percent):
    """Opacity for a transparency in percent, snapped to the panel's step."""
    step = TRANSPARENCY_STEP
    percent = min(max(int(round(percent / float(step))) * step, 0), 100)
    return round(1.0 - percent / 100.0, 2)


class Font(object):
    """The repo's baked bitmap font: 'PMFN', u8 height, u16 count, then per glyph u16 code
    point, u8 width and width * height alpha bytes."""

    def __init__(self, data):
        if data[:4] != b'PMFN':
            raise ValueError('not a PMFN font')
        self.height, n = struct.unpack_from('<BH', data, 4)
        p = 7
        self.glyphs = {}
        for _ in xrange(n):
            cp, w = struct.unpack_from('<HB', data, p)
            p += 3
            self.glyphs[cp] = (w, bytearray(data[p:p + w * self.height]))
            p += w * self.height

    def glyph(self, ch):
        return self.glyphs.get(ord(ch)) or self.glyphs.get(ord(u'?'))

    def width(self, text):
        return sum((self.glyph(ch) or (0, None))[0] for ch in text)


class Canvas(object):
    def __init__(self, w, h, rgba):
        self.w, self.h = w, h
        self.px = bytearray(struct.pack('4B', *rgba) * (w * h))

    def rect(self, x0, y0, x1, y1, rgba):
        x0, x1 = max(0, x0), min(self.w, x1)
        if x1 <= x0:
            return
        if len(rgba) == 3:
            rgba = tuple(rgba) + (255,)
        line = struct.pack('4B', *rgba) * (x1 - x0)
        for y in xrange(max(0, y0), min(self.h, y1)):
            o = (y * self.w + x0) * 4
            self.px[o:o + len(line)] = line

    def box(self, r, fill, edge):
        self.rect(r[0], r[1], r[2], r[3], edge)
        self.rect(r[0] + 1, r[1] + 1, r[2] - 1, r[3] - 1, fill)

    def sign(self, r, kind, rgb):
        """'-', '+' or 'x' in the middle of rectangle r: drawn, so it needs no font."""
        cx, cy = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
        if kind == 'x':
            for i in xrange(-5, 5):
                self.rect(cx + i, cy + i, cx + i + 2, cy + i + 1, rgb)
                self.rect(cx + i, cy - i - 1, cx + i + 2, cy - i, rgb)
            return
        self.rect(cx - 5, cy - 1, cx + 5, cy + 1, rgb)
        if kind == '+':
            self.rect(cx - 1, cy - 5, cx + 1, cy + 5, rgb)

    def text(self, font, x, y, s, rgb):
        """Draw s with its top-left at (x, y) over what is there; returns the x after it."""
        if font is None:
            return x
        px, w = self.px, self.w
        for ch in s:
            g = font.glyph(ch)
            if g is None:
                continue
            gw, bits = g
            for gy in xrange(font.height):
                yy = y + gy
                if not 0 <= yy < self.h:
                    continue
                src = gy * gw
                for gx in xrange(gw):
                    a = bits[src + gx]
                    xx = x + gx
                    if a and 0 <= xx < w:
                        o = (yy * w + xx) * 4
                        k = a / 255.0
                        px[o] = int(px[o] + (rgb[0] - px[o]) * k)
                        px[o + 1] = int(px[o + 1] + (rgb[1] - px[o + 1]) * k)
                        px[o + 2] = int(px[o + 2] + (rgb[2] - px[o + 2]) * k)
            x += gw
        return x

    def png(self):
        row = self.w * 4
        return png_rgba(self.w, self.h, [bytes(self.px[y * row:(y + 1) * row])
                                         for y in xrange(self.h)])

    def map_image(self):
        """The picture in the format of MAP_EXT (for one that changes all the time)."""
        if MAP_EXT[0] == '.dds':
            return dds_rgba(self.w, self.h, bytes(self.px))
        return self.png()


def render_panel(cfg, res, font, measured=None):
    """The settings panel as (png, w, h, hits); hits: [((x0, y0, x1, y1), action)] in panel
    pixels. font may be None: then only the boxes, signs and bars are drawn.
    measured: {'fast': (grid w, h, passes a second), 'fine': (grid w, h, seconds it took)} of
    the last passes of this battle, as far as there were any.

    Actions: ('toggle', key), ('step', key, delta), ('slider', key, x0, x1)
    with the track's ends, ('cycle_xray',), ('reset',), ('close',).
    """
    W, PAD, ROW = PANEL_W, P_PAD, P_ROW
    th = font.height if font is not None else 14
    width = font.width if font is not None else (lambda text: 0)
    h = P_HEADER + 8 + ROW * 19 + P_HINT_ROW + P_FOOTER
    c = Canvas(W, h, P_BG)
    hits = []

    def mid(y0, y1):
        return y0 + (y1 - y0 - th) // 2

    def toggle(y, key, label, left=0, right=W):
        on = bool(cfg[key])
        r = (right - PAD - 20, y + 5, right - PAD, y + 25)
        c.box(r, P_ON if on else P_BOX, P_EDGE)
        if on:
            c.rect(r[0] + 6, r[1] + 6, r[2] - 6, r[3] - 6, (235, 245, 235))
        c.text(font, left + PAD, mid(y, y + ROW), label, P_TEXT if key != 'enabled' or on else P_HINT)
        hits.append(((left, y, right, y + ROW), ('toggle', key)))

    def slider(y, key, track, share):
        # a track filled up to the knob; clicked or dragged anywhere along it
        c.box(track, P_BOX, P_EDGE)
        knob = track[0] + int(round((track[2] - track[0]) * share))
        c.rect(track[0] + 1, track[1] + 1, knob, track[3] - 1, P_VALUE)
        c.box((knob - 4, y + 5, knob + 4, y + ROW - 5), P_TEXT + (255,), P_EDGE)
        hits.append(((track[0] - 5, y, track[2] + 5, y + ROW), ('slider', key, track[0], track[2])))

    def stepped_slider(y, key, label, value, share, step):
        c.text(font, PAD, mid(y, y + ROW), label, P_TEXT)
        c.text(font, W - PAD - width(value), mid(y, y + ROW), value, P_VALUE)
        plus = (W - PAD - 46 - 24, y + 3, W - PAD - 46, y + ROW - 3)
        track = (plus[0] - 6 - 180, y + 11, plus[0] - 6, y + ROW - 11)
        minus = (track[0] - 6 - 24, y + 3, track[0] - 6, y + ROW - 3)
        for r, kind, delta in ((minus, '-', -step), (plus, '+', step)):
            c.box(r, P_BUTTON, P_EDGE)
            c.sign(r, kind, P_TEXT)
            hits.append((r, ('step', key, delta)))
        slider(y, key, track, share)

    def transparency_row(y, key, label):
        percent = transparency(cfg, key)
        stepped_slider(y, key, label, u'%d%%' % percent, percent / 100.0, TRANSPARENCY_STEP)
        return percent

    def pixel_row(y, key, label):
        lo, hi, step = LINE_PIXEL_RANGES[key]
        pixels = _line_pixels(key, cfg[key])
        stepped_slider(y, key, label, u'%d px' % pixels, (pixels - lo) / float(hi - lo), step)

    c.rect(0, 0, W, P_HEADER, P_HEADER_BG)
    title = u'Тепловая карта пробития'
    c.text(font, PAD, mid(0, P_HEADER), title, P_TEXT)
    c.text(font, PAD + width(title) + 10, mid(0, P_HEADER), u'v%s' % __version__, P_VALUE)
    close = (W - 34, 6, W - 8, P_HEADER - 6)
    c.box(close, P_BUTTON, P_EDGE)
    c.sign(close, 'x', P_TEXT)
    hits.append((close, ('close',)))
    y = P_HEADER + 8

    toggle(y, 'enabled', u'Тепловая карта включена')
    y += ROW

    c.text(font, PAD, mid(y, y + ROW), u'Режим отрисовки', P_TEXT)
    for i, (mode, label) in enumerate(RENDER_MODES):
        x = W - PAD - 196 + i * 67
        r = (x, y + 3, x + 62, y + ROW - 3)
        active = cfg.get('render_mode', '2d') == mode
        c.box(r, P_ON if active else P_BOX, P_EDGE)
        c.text(font, x + (62 - width(label)) // 2, mid(y, y + ROW), label, P_TEXT)
        hits.append((r, ('render_mode', mode)))
    y += ROW

    # quality slider: speed ← → quality
    speed_l, quality_l = u'Скорость', u'Качество'
    c.text(font, PAD, mid(y, y + ROW), speed_l, P_TEXT)
    c.text(font, W - PAD - width(quality_l), mid(y, y + ROW), quality_l, P_TEXT)
    slider(y, 'quality', (PAD + width(speed_l) + 14, y + 11,
                           W - PAD - width(quality_l) - 14, y + ROW - 11),
           (res[6] - 1) / 9.0)
    y += ROW

    parts = []
    if measured and 'fast' in measured:
        parts.append(u'в движении %dx%d, %.0f раз/с' % measured['fast'])
    if measured and 'fine' in measured:
        parts.append(u'стоя %dx%d за %.2f с' % measured['fine'])
    if parts:
        hint = u'; '.join(parts)
    elif res[0].endswith('own numbers'):
        hint = u'часть чисел задана в файле настроек; ползунок их сбросит'
    else:
        hint = u'детальность сетки и частота обновления зависят от ползунка'
    c.text(font, PAD, y + 2, hint, P_HINT)
    y += P_HINT_ROW

    percent = transparency_row(y, 'alpha', u'Прозрачность 2D')
    y += ROW

    # the colors as they come out with this transparency, over light and dark ground
    alpha = 1.0 - percent / 100.0
    x = PAD
    for key, label in LEGEND:
        rgb = _rgb(cfg['colors'].get(key), _rgb(DEFAULTS['colors'][key], (255, 0, 255)))
        for k, ground in enumerate(((176, 170, 150), (58, 66, 52))):
            mix = [int(g + (v - g) * alpha) for v, g in zip(rgb, ground)]
            c.rect(x + k * 11, y + 6, x + k * 11 + 11, y + ROW - 6, mix)
        x = c.text(font, x + 27, mid(y, y + ROW), label, P_HINT) + 12
    y += ROW

    toggle(y, 'hide_covered', u'Скрывать за укрытиями')
    y += ROW
    toggle(y, 'best_point', u'Показывать лучшую точку')
    y += ROW
    toggle(y, 'show_allies', u'Показывать и на союзниках')
    y += ROW
    toggle(y, 'show_all_visible', u'Все видимые танки')
    y += ROW

    # xray: cycle through off / always / by key
    xray = cfg.get('xray', 'off')
    xray_labels = {'off': u'Выкл', 'always': u'Всегда', 'key': u'По клавише'}
    xray_label = xray_labels.get(xray, u'Выкл')
    c.text(font, PAD, mid(y, y + ROW), u'Силуэты за стенами:', P_TEXT)
    bw = max(width(xray_label) + 16, 60) if font else 60
    r = (W - PAD - bw, y + 5, W - PAD, y + 25)
    c.box(r, P_VALUE if xray != 'off' else P_BOX, P_EDGE)
    c.text(font, r[0] + (bw - width(xray_label)) // 2, mid(y, y + ROW), xray_label,
           P_TEXT if xray != 'off' else P_HINT)
    hits.append(((0, y, W, y + ROW), ('cycle_xray',)))
    y += ROW
    toggle(y, 'threat_marks', u'«!» над врагами, что пробьют меня')
    y += ROW
    toggle(y, 'clip_marks', u'Сколько осталось в барабане у врагов')
    y += ROW
    toggle(y, 'fire_count', u'Линии к врагам', right=W // 2)
    toggle(y, 'fire_number', u'Показывать число', left=W // 2)
    y += ROW
    toggle(y, 'fire_line_aim', u'Те, кто целится в меня, рисуются красным')
    y += ROW
    transparency_row(y, 'fire_line_alpha', u'Прозрачность линий')
    y += ROW
    pixel_row(y, 'fire_line_width', u'Толщина линий')
    y += ROW
    toggle(y, 'fire_line_clear', u'Чистая зона прицела')
    y += ROW
    pixel_row(y, 'fire_line_radius', u'Радиус зоны')
    y += ROW
    toggle(y, 'own_front', u'В отсчёте: карта пробития своего танка')
    y += ROW

    y += 8
    c.text(font, PAD, y, u'Ctrl+Shift+G — это окно, Ctrl+Shift+H — вкл/выкл', P_HINT)
    c.text(font, PAD, y + th + 4, u'В бою курсор появляется, пока зажат Ctrl', P_HINT)
    by0 = y + 2 * th + 14
    x1 = W - PAD
    for label, action, fill in ((u'Закрыть', ('close',), P_BUTTON),
                                (u'По умолчанию', ('reset',), P_BUTTON)):
        bw = max(width(label) + 24, 60)
        r = (x1 - bw, by0, x1, by0 + 26)
        c.box(r, fill, P_EDGE)
        if font is None and action == ('close',):
            c.sign(r, 'x', P_TEXT)
        c.text(font, r[0] + 12, by0 + (26 - th) // 2, label, P_TEXT)
        hits.append((r, action))
        x1 -= bw + 8
    return c.png(), W, h, hits


def panel_hit(hits, x, y):
    """The action under panel pixel (x, y), or None; a button wins over the row it sits in."""
    found = [(r[2] - r[0], a) for r, a in hits if r[0] <= x < r[2] and r[1] <= y < r[3]]
    return min(found, key=lambda f: f[0])[1] if found else None


class _PanelScript(object):
    """GUI-level mouse handlers: with focus on and z in front of the game's Flash movie, the
    engine offers mouse events to the panel before the interface under it."""

    def __init__(self, panel):
        self.panel = panel

    def handleMouseButtonEvent(self, comp, event):
        # an exception escaping a GUI script handler takes the game down: report it and go on
        try:
            return self.panel.on_event(event)
        except Exception:
            log('settings panel click failed', traceback.format_exc())
            return True

    def handleMouseClickEvent(self, comp):
        return True

    def handleMouseEvent(self, comp, event):
        return True

    def handleMouseEnterEvent(self, comp):
        return False

    def handleMouseLeaveEvent(self, comp):
        return False


class Panel(object):
    """The settings window: a picture with clickable places, redrawn after every change."""
    Z = 0.1   # GUI roots with a smaller z draw on top; the game's Flash movie sits at 0.5

    def __init__(self, owner):
        self.owner = owner      # the Heatmap: cfg, res, cache folder, apply_settings
        self.comp = None
        self.hits = []
        self.rect = None        # (x, y, w, h) in screen pixels, kept between openings
        self.counter = 0
        self.file_name = None
        self.swallow_release = False
        self.last_event = None  # the same click can arrive via the GUI script and the key hook
        self.slider = None      # (key, x0, x1) of the track in panel pixels while it is dragged
        self.drag_cb = None
        self._font = _MISSING

    @property
    def visible(self):
        return self.comp is not None

    def font(self):
        if self._font is _MISSING:
            self._font = None
            for path in FONT_PATHS:
                try:
                    sec = ResMgr.openSection(path)
                    if sec is not None:
                        self._font = Font(sec.asBinary)
                        break
                except Exception:
                    log('bad font', path, traceback.format_exc())
            if self._font is None:
                log('no caption font (%s): the settings panel has no text' % ', '.join(FONT_PATHS))
        return self._font

    def _draw(self):
        owner = self.owner
        cfg = owner.cfg
        if owner.in_battle:
            cfg = dict(cfg, render_mode=owner._render_mode())
        png, w, h, self.hits = render_panel(cfg, owner.res, self.font(), owner.measured)
        self.counter += 1
        name = 'hm_panel_%d_%d.png' % (os.getpid(), self.counter)
        with open(os.path.join(owner.cache_dir, name), 'wb') as f:
            f.write(png)
        old, self.file_name = self.file_name, name
        tex = '%s/%s' % (owner.cache_vfs, name)
        try:
            ResMgr.purge(tex)
        except Exception:
            pass
        if self.comp is None:
            S = GUI.Simple
            c = S(tex)
            c.materialFX = S.eMaterialFX.BLEND
            c.widthMode = c.heightMode = S.eSizeMode.PIXEL
            c.horizontalPositionMode = c.verticalPositionMode = S.ePositionMode.CLIP
            c.horizontalAnchor = S.eHAnchor.LEFT
            c.verticalAnchor = S.eVAnchor.TOP
            c.width, c.height = w, h
            for flag in ('focus', 'mouseButtonFocus', 'moveFocus', 'crossFocus'):
                try:
                    setattr(c, flag, True)
                except Exception:
                    log('settings panel: no', flag)
            c.script = _PanelScript(self)
            c.visible = True
            sw, sh = GUI.screenResolution()[:2]
            if self.rect is None:
                # right of the center, clear of the crosshair and of the vehicle in the hangar
                self.rect = (sw * 0.65 - w / 2.0, (sh - h) / 2.0, w, h)
            x = int(min(max(0, self.rect[0]), max(0, sw - w)))
            y = int(min(max(0, self.rect[1]), max(0, sh - h)))
            self.rect = (x, y, w, h)
            c.position = (x / sw * 2.0 - 1.0, 1.0 - y / sh * 2.0, self.Z)
            self.comp = c
            GUI.addRoot(c)
            try:
                GUI.reSort()
            except Exception:
                pass
        else:
            self.comp.textureName = tex
        if old:
            try:
                os.remove(os.path.join(owner.cache_dir, old))
            except OSError:
                pass

    def redraw(self):
        if self.visible:
            self._draw()

    def open(self):
        if self.visible:
            return
        if not self.owner.cache_ready:
            log('the settings panel needs the picture folder: restart the game once')
            return
        self._draw()

    def close(self):
        self._stop_drag()
        if self.comp is not None:
            try:
                GUI.delRoot(self.comp)
            except Exception:
                pass
            self.comp.script = None
            self.comp = None
        if self.file_name:
            try:
                os.remove(os.path.join(self.owner.cache_dir, self.file_name))
            except OSError:
                pass
            self.file_name = None

    def toggle(self):
        if self.visible:
            self.close()
        else:
            self.open()

    def _cursor(self):
        cx, cy = GUI.mcursor().position[:2]
        sw, sh = GUI.screenResolution()[:2]
        return (cx + 1.0) / 2.0 * sw, (1.0 - cy) / 2.0 * sh

    def on_event(self, event):
        """Mouse and Esc while the panel is open. Returns True if the event is the panel's."""
        stamp = (event.key, event.isKeyDown(), BigWorld.time())
        duplicate = stamp == self.last_event
        self.last_event = stamp
        if self.swallow_release and event.isMouseButton() and not event.isKeyDown():
            # the release of the click that closed the panel
            self.swallow_release = False
            return True
        if not self.visible:
            return False
        if event.key == Keys.KEY_ESCAPE:
            if event.isKeyDown() and not duplicate:
                self.close()
            return True
        if not event.isMouseButton():
            return False
        px, py = self._cursor()
        x, y, w, h = self.rect
        if not (x <= px < x + w and y <= py < y + h):
            return False
        # the panel takes both press and release, so what is under it gets no half-click
        if event.isKeyDown() and event.key == Keys.KEY_LEFTMOUSE and not duplicate:
            action = panel_hit(self.hits, px - x, py - y)
            if action is not None:
                self.do(action, px - x)
        return True

    def do(self, action, x=0):
        """Carry out a clicked action; x is the click's place across the panel."""
        cfg = self.owner.cfg
        kind = action[0]
        if kind == 'close':
            self.swallow_release = True
            return self.close()
        if kind == 'toggle':
            changes = {action[1]: not cfg[action[1]]}
        elif kind == 'step':
            key = action[1]
            if key in LINE_PIXEL_RANGES:
                changes = {key: _line_pixels(key, cfg[key]) + action[2]}
            else:
                changes = {key: alpha_of(transparency(cfg, key) + action[2])}
        elif kind == 'slider':
            self.slider = action[1:]
            changes = self._slider_changes(x)
            if self.drag_cb is None:
                self.drag_cb = BigWorld.callback(0.0, self._drag_step)
        elif kind == 'render_mode':
            changes = {'render_mode': action[1]}
        elif kind == 'cycle_xray':
            cur = cfg.get('xray', 'off')
            try:
                idx = list(XRAY_MODES).index(cur)
            except ValueError:
                idx = -1
            changes = {'xray': XRAY_MODES[(idx + 1) % len(XRAY_MODES)]}
        elif kind == 'reset':
            changes = dict((key, DEFAULTS[key]) for key in PANEL_DEFAULTS)
        else:
            return
        self.owner.apply_settings(changes)

    def _slider_changes(self, x):
        """The settings for the knob of the dragged slider at x across the panel."""
        key, x0, x1 = self.slider
        percent = (x - x0) * 100.0 / (x1 - x0)
        if key in ('alpha', 'fire_line_alpha'):
            return {key: alpha_of(percent)}
        if key in LINE_PIXEL_RANGES:
            lo, hi, step = LINE_PIXEL_RANGES[key]
            return {key: _line_pixels(key, lo + (hi - lo) * percent / 100.0)}
        if key == 'quality':
            q = int(round(percent / 100.0 * 9.0 + 1.0))
            q = min(max(q, 1), 10)
            return {'quality': q, 'grid_w': None, 'grid_h': None, 'min_cell_px': None,
                    'slice_ms': None, 'updates_per_sec': None}
        return {key: percent}

    def _drag_step(self):
        """Every frame while the button is held on the track: the knob follows the cursor."""
        self.drag_cb = None
        try:
            if self.slider is None or self.comp is None:
                return
            if not BigWorld.isKeyDown(Keys.KEY_LEFTMOUSE):
                self.slider = None
                return
            changes = self._slider_changes(self._cursor()[0] - self.rect[0])
            cfg = self.owner.cfg
            if any(cfg.get(key) != value for key, value in changes.items()):
                self.owner.apply_settings(changes)
            self.drag_cb = BigWorld.callback(0.0, self._drag_step)
        except Exception:
            self.slider = None
            log('slider drag failed', traceback.format_exc())

    def _stop_drag(self):
        self.slider = None
        if self.drag_cb is not None:
            try:
                BigWorld.cancelCallback(self.drag_cb)
            except Exception:
                pass
            self.drag_cb = None


def _is_repeat(event):
    """A key held down sends the press again and again."""
    try:
        return bool(event.isRepeat())
    except Exception:
        return False


# ---- secondary (all-visible) overlays ----

class SecondaryOverlay(object):
    """A heatmap overlay for a visible enemy that is not under the crosshair.

    One overlay per enemy; created and destroyed by Heatmap._frame_secondaries.
    The grid is SECONDARY_SCALE of the primary resolution, with no best-point mark.
    """

    def __init__(self, owner):
        self.owner = owner
        self.projector = owner.projector.secondary() if owner.projector is not None else None
        self.comp = None
        self.pic = None           # (entity_id, (left, top, w, h) clip, box)
        self.pic_sig = None
        self.cur_box = None
        self.job = None
        self.job_scene = None
        self.job_fine = False
        self.last_key = None
        self.next_pass = 0.0
        self.pass_start = 0.0
        self.deadline = 0.0
        self.files = []

    # ---- files and picture ----

    def _component(self, tex):
        c = self.comp
        if c is not None:
            c.textureName = tex
            return c
        S = GUI.Simple
        c = self.comp = S(tex)
        c.materialFX = S.eMaterialFX.BLEND
        c.widthMode = c.heightMode = S.eSizeMode.PIXEL
        c.horizontalPositionMode = c.verticalPositionMode = S.ePositionMode.CLIP
        c.horizontalAnchor = S.eHAnchor.LEFT
        c.verticalAnchor = S.eVAnchor.TOP
        try:
            c.filterType = S.eFilterType.POINT
        except Exception:
            pass
        c.visible = False
        GUI.addRoot(c)
        return c

    def _publish(self, target, codes, gw, gh, rect, box, png=None):
        if not any(codes):
            self.pic = None
            self._hide()
            return
        self.pic = (target.id, rect, box)
        self._place(self.cur_box or box)

    def _place(self, box):
        c = self.comp
        if c is None or self.pic is None:
            return
        if self.pic_sig is None:
            c.visible = False
            return
        _, (left, top, w, h), then = self.pic
        tw, th = then[2] - then[0], then[3] - then[1]
        if tw <= 0.0 or th <= 0.0:
            return
        kx, ky = (box[2] - box[0]) / tw, (box[3] - box[1]) / th
        x = box[0] + (left - then[0]) * kx
        y = box[3] + (top - then[3]) * ky
        sw, sh = GUI.screenResolution()[:2]
        c.position = (x, y, 1.0)
        c.width, c.height = w * kx * 0.5 * sw, h * ky * 0.5 * sh
        c.visible = True

    def _hide(self, keep_decals=False):
        if not keep_decals and self.projector is not None and self.projector.layers:
            self.projector.clear()
        if self.comp is not None:
            self.comp.visible = False

    def destroy(self):
        self._hide()
        owner = self.owner
        if self.comp is not None:
            try:
                GUI.delRoot(self.comp)
            except Exception:
                pass
            self.comp = None
        for name in self.files:
            try:
                os.remove(os.path.join(owner.cache_dir, name))
            except OSError:
                pass
        self.files = []
        self.job = None
        self.pic = self.pic_sig = self.cur_box = self.last_key = None

    # ---- pass ----

    def start_pass(self, player, target, view, corners, box, scene, fine):
        """Begin a pass over the grid with SECONDARY_SCALE of the primary resolution."""
        owner = self.owner
        shot = player.getVehicleDescriptor().shot
        shell = shot.shell
        kind = shell.kind
        if kind in NO_MAP_KINDS:
            self.pic = self.last_key = None
            self._hide()
            self.next_pass = BigWorld.time() + 0.5
            return
        modern_he = kind == 'HIGH_EXPLOSIVE' and getattr(shell.type, 'mechanics', None) == 'MODERN'
        he_result = None
        if modern_he:
            he_result = getattr(_CrosshairShotResults,
                                '_CrosshairShotResults__shotResultModernHE', None)
            if he_result is None:
                self.pic = self.last_key = None
                self._hide()
                self.next_pass = BigWorld.time() + 0.5
                return

        n = float(len(corners))
        cx = sum(c[0] for c in corners) / n
        cy = sum(c[1] for c in corners) / n
        cz = sum(c[2] for c in corners) / n
        radius = math.sqrt(max((c[0] - cx) ** 2 + (c[1] - cy) ** 2 + (c[2] - cz) ** 2
                               for c in corners))
        own = player.getOwnVehiclePosition()
        distance = math.sqrt((cx - own.x) ** 2 + (cy - own.y) ** 2 + (cz - own.z) ** 2)
        full_pp = pen_at(shot, distance)
        gun = owner._gun(player, own)

        sw, sh = GUI.screenResolution()[:2]
        x0, y0 = max(box[0], -1.0), max(box[1], -1.0)
        x1, y1 = min(box[2], 1.0), min(box[3], 1.0)
        w_px, h_px = (x1 - x0) * 0.5 * sw, (y1 - y0) * 0.5 * sh
        if w_px < 2.0 or h_px < 2.0:
            return

        grid_w = max(4, int(owner.res[1] * SECONDARY_SCALE))
        grid_h = max(4, int(owner.res[2] * SECONDARY_SCALE))
        if self.projector is not None:
            grid_w, grid_h = min(64, grid_w), min(48, grid_h)
        min_cell = owner.res[3]
        finest = max(min_cell, w_px / grid_w, h_px / grid_h)
        cell = finest
        if not fine:
            cell = max(finest, math.sqrt(w_px * h_px / owner._fast_cells()))
        full = cell <= finest * 1.001
        gw = min(grid_w, max(1, int(math.ceil(w_px / cell - 1e-6))))
        gh = min(grid_h, max(1, int(math.ceil(h_px / cell - 1e-6))))
        cw, ch = cell * 2.0 / sw, cell * 2.0 / sh
        left = (x0 + x1) * 0.5 - gw * cw * 0.5
        top = (y0 + y1) * 0.5 + gh * ch * 0.5

        rules = Rules(shell, owner.use_game_rules)
        cam_dist = math.sqrt((cx - view.pos[0]) ** 2 + (cy - view.pos[1]) ** 2
                             + (cz - view.pos[2]) ** 2)
        span = (max(view.near, cam_dist - radius - 0.5), cam_dist + radius + 0.5)
        self.job_scene, self.job_fine = scene, fine
        grid = (gw, gh, left, top, cw, ch)
        self.job = self._do_pass(target, view, grid, span, box, rules, full_pp, gun,
                                 (scene, full), he_result, Footprint(view, corners, grid))

    def _do_pass(self, target, view, grid, span, box, rules, full_pp, gun, done, he_result,
                 foot):
        """Cast the grid: like Heatmap._pass but without best-point analysis."""
        owner = self.owner
        gw, gh, left, top, cw, ch = grid
        t0, t1 = span
        cx, cy, cz = view.pos
        ray_cols, ray_rows = _ray_axes(view, grid)
        shot_origin = Math.Vector3(*gun)
        margin = max(0.0, float(owner.cfg['margin'])) * 100.0
        lo, hi = 100.0 - margin, 100.0 + margin
        shell = rules.shell
        min_pp = max_pp = 0.0
        if he_result is not None:
            min_pp, max_pp = _CrosshairShotResults._computePiercingPowerRandomization(shell)
        collide = target.appearance.collisions.collideAllWorld
        p = self.projector
        auto = p is not None and p.auto
        surface = p.begin(target, view, cw * view.tan_x) if p is not None else None
        cover = owner._check_cover()
        trace, space = owner.scene_cover.trace, BigWorld.player().spaceID
        kinetic = shell.kind in KINETIC_KINDS
        loss = owner.scene_cover.loss
        occluders = _occluders(target.id, view.pos, foot.center, foot.radius) if cover else []
        covered_code = COVERED if p is None and owner.palette[COVERED + PEN][3:] != b'\x00' else None
        overlap = VehicleOverlap(done[0][6], view, grid) if done[0][6] else None
        batch_mask = 3 if overlap else 7
        get_mat = target.getMatinfo
        mats = {}
        codes = bytearray(gw * gh)
        V3, sqrt, clock = Math.Vector3, math.sqrt, time.clock
        base = Math.Matrix(target.matrix)
        base_pose = _pose(base)
        base_inv = Math.Matrix(base)
        base_inv.invert()
        drift = None

        rays = 0
        for j in xrange(gh):
            ny, ax, ay, az = ray_rows[j]
            row = j * gw
            inside = foot.row(j)
            for i in xrange(gw):
                if not inside[i]:
                    continue    # no part of the target there: the ray would miss
                nx, bx, by, bz = ray_cols[i]
                dx, dy, dz = ax + bx, ay + by, az + bz
                k = 1.0 / sqrt(dx * dx + dy * dy + dz * dz)
                dx *= k
                dy *= k
                dz *= k
                sx, sy, sz = cx + dx * t0, cy + dy * t0, cz + dz * t0
                a = V3(sx, sy, sz)
                b = V3(cx + dx * t1, cy + dy * t1, cz + dz * t1)
                if drift is not None:
                    a, b = drift.applyPoint(a), drift.applyPoint(b)
                hits = collide(a, b)
                if hits:
                    d0 = hits[0][0]
                    clipped = overlap and overlap.blocked(i, j, dx, dy, dz, t0 + d0)
                    hidden, crossed, patch = False, 0, False
                    if cover and not clipped:
                        seen = t0 + d0 - COVER_GAP
                        if seen > 1.0:
                            cam_a = V3(cx + dx, cy + dy, cz + dz)
                            cam_b = V3(cx + dx * seen, cy + dy * seen, cz + dz * seen)
                            try:
                                if auto:
                                    crossed, patch = p.cell(owner.scene_cover, cam_a, cam_b, kinetic)
                                else:
                                    crossed = trace(space, cam_a, cam_b, kinetic)
                                hidden = crossed < 0
                            except Exception:
                                cover = hidden = False
                                owner.cover_failed = True
                            if not hidden:
                                for fn in occluders:
                                    try:
                                        if fn(cam_a, cam_b):
                                            hidden = True
                                            break
                                    except Exception:
                                        pass
                    if surface is not None and not patch and hits[0][3] not in surface.samples:
                        clipped = True
                    if clipped or (hidden and covered_code is None):
                        code = MISS
                    else:
                        hx, hy, hz = sx + dx * d0, sy + dy * d0, sz + dz * d0
                        pp = max(0., full_pp - loss * crossed) if crossed > 0 else full_pp
                        code = _shot_at(target, collide, shot_origin, hx, hy, hz, drift,
                                        he_result, min_pp, max_pp, mats, get_mat,
                                        pp, rules, lo, hi, None)
                        if hidden:
                            code |= covered_code
                    codes[row + i] = code
                    if surface is not None and MISS < code < COVERED:
                        surface.hit(hits[0][3], row + i, nx, ny, (t0 + d0) * k, patch)
                # Count actual rays: the footprint can skip every eighth grid index.
                rays += 1
                if not rays & batch_mask and clock() >= self.deadline:
                    yield
                    # the target may have been destroyed while yielded
                    try:
                        app = target.appearance
                        if app is None or app.collisions is None:
                            return
                        collide = app.collisions.collideAllWorld
                    except Exception:
                        return
                    # fresh every frame: a vehicle that dies swaps its collision model, and a
                    # call into the old one crashes the game
                    if cover:
                        occluders = _occluders(target.id, view.pos, foot.center, foot.radius)
                    now = Math.Matrix(target.matrix)
                    if max(abs(p - q) for p, q in zip(_pose(now), base_pose)) > 1e-3:
                        drift = Math.Matrix(base_inv)
                        drift.postMultiply(now)
                    else:
                        drift = None

        if overlap:
            for _ in overlap.separate(codes):
                if clock() >= self.deadline:
                    yield
        rendered = []
        for _ in owner._render_cells(self, target, surface, codes, gw, gh, rendered):
            yield
        if not rendered:
            return
        self._publish(target, codes, gw, gh, (left, top, gw * cw, gh * ch), box, rendered[0])
        self.last_key = done


# ---- xray: silhouettes of enemies behind walls ----

class XrayOverlay(object):
    """A two-colour silhouette of an enemy behind a wall.

    No penetration analysis -- just show the outline so the player knows which way
    the enemy faces. About XRAY_GW x XRAY_GH cells, XRAY_FOCUS_CELLS for the one nearest
    the crosshair; the rays go against the target's collision model, a slice per frame.
    """

    def __init__(self, owner):
        self.owner = owner
        self.comp = None
        self.pic = None           # (entity_id, (left, top, w, h) clip, box)
        self.pic_sig = None
        self.files = []
        self.next_pass = 0.0
        self.job = None           # generator of the silhouette being cast
        self.shape = None         # projected part corners of the last finished cast
        self.cast_time = 0.0
        self.deadline = 0.0
        self.cur_box = None       # the target's box this frame

    # ---- files and picture ----

    def _component(self, tex):
        c = self.comp
        if c is not None:
            c.textureName = tex
            return c
        S = GUI.Simple
        c = self.comp = S(tex)
        c.materialFX = S.eMaterialFX.BLEND
        c.widthMode = c.heightMode = S.eSizeMode.PIXEL
        c.horizontalPositionMode = c.verticalPositionMode = S.ePositionMode.CLIP
        c.horizontalAnchor = S.eHAnchor.LEFT
        c.verticalAnchor = S.eVAnchor.TOP
        try:
            c.filterType = S.eFilterType.POINT
        except Exception:
            pass
        c.visible = False
        GUI.addRoot(c)
        return c

    def start(self, target, budget, box, corners, view, min_cell):
        """Begin casting a silhouette of about `budget` cells (none smaller than min_cell
        pixels); the job runs a slice per frame and then draws it."""
        sw, sh = GUI.screenResolution()[:2]
        x0, y0 = max(box[0], -1.0), max(box[1], -1.0)
        x1, y1 = min(box[2], 1.0), min(box[3], 1.0)
        w_px, h_px = (x1 - x0) * 0.5 * sw, (y1 - y0) * 0.5 * sh
        if w_px < 2.0 or h_px < 2.0:
            self.job = None
            self._hide()
            return
        cell = max(min_cell, math.sqrt(w_px * h_px / float(budget)))
        gw = max(1, int(math.ceil(w_px / cell - 1e-6)))
        gh = max(1, int(math.ceil(h_px / cell - 1e-6)))
        cw, ch = cell * 2.0 / sw, cell * 2.0 / sh
        left = (x0 + x1) * 0.5 - gw * cw * 0.5
        top = (y0 + y1) * 0.5 + gh * ch * 0.5
        grid = (gw, gh, left, top, cw, ch)
        shape = []
        for corner in corners:
            p = view.point(corner)
            if p is None:
                return
            shape.extend(((p[0] - left) / cw, (top - p[1]) / ch))
        # Position is updated every frame. Reuse an unchanged silhouette until a part
        # has moved a fraction of a cell, the resolution changes, or the safety refresh.
        if (self.pic is not None and self.pic_sig[:2] == (gw, gh)
                and self.shape is not None and len(self.shape) == len(shape)
                and 0.0 <= BigWorld.time() - self.cast_time < 2.0
                and all(abs(x - y) < 0.2 for x, y in zip(shape, self.shape))):
            return
        self.job = self._cast(target, view, grid, box, corners, shape)

    def _cast(self, target, view, grid, box, corners, shape):
        gw, gh, left, top, cw, ch = grid
        foot = Footprint(view, corners, grid)
        center_x, center_y, center_z = foot.center
        radius = foot.radius
        cx, cy, cz = view.pos
        cam_dist = math.sqrt((center_x - cx) ** 2 + (center_y - cy) ** 2
                             + (center_z - cz) ** 2)
        t0 = max(view.near, cam_dist - radius - 0.5)
        t1 = cam_dist + radius + 0.5
        ray_cols, ray_rows = _ray_axes(view, grid)
        V3, sqrt, clock = Math.Vector3, math.sqrt, time.clock
        # the rays move with the target if it drives on during the cast
        base = Math.Matrix(target.matrix)
        base_pose = _pose(base)
        base_inv = Math.Matrix(base)
        base_inv.invert()
        drift = None
        try:
            collide = target.appearance.collisions.collideAllWorld
        except (AttributeError, TypeError):
            self._hide()
            return

        color = bytes(bytearray(XRAY_COLOR))
        barrel = bytes(bytearray(XRAY_GUN_COLOR))
        empty = bytes(bytearray((0, 0, 0, 0)))
        rows = []
        n = 0
        for j in xrange(gh):
            _, ax, ay, az = ray_rows[j]
            row = []
            inside = foot.row(j)
            for i in xrange(gw):
                if not inside[i]:
                    row.append(empty)
                    continue
                _, bx, by, bz = ray_cols[i]
                dx, dy, dz = ax + bx, ay + by, az + bz
                k = 1.0 / sqrt(dx * dx + dy * dy + dz * dz)
                dx *= k; dy *= k; dz *= k
                a = V3(cx + dx * t0, cy + dy * t0, cz + dz * t0)
                b = V3(cx + dx * t1, cy + dy * t1, cz + dz * t1)
                if drift is not None:
                    a, b = drift.applyPoint(a), drift.applyPoint(b)
                hits = collide(a, b)
                if hits:
                    row.append(barrel if hits[0][3] == 3 else color)
                else:
                    row.append(empty)
                n += 1
                if not n & 7 and clock() > self.deadline:
                    yield
                    try:
                        app = target.appearance
                        if app is None or app.collisions is None:
                            return
                        collide = app.collisions.collideAllWorld
                    except Exception:
                        return
                    now = Math.Matrix(target.matrix)
                    if max(abs(p - q) for p, q in zip(_pose(now), base_pose)) > 1e-3:
                        drift = Math.Matrix(base_inv)
                        drift.postMultiply(now)
                    else:
                        drift = None
            rows.append(b''.join(row))

        if not any(any(bytearray(r)) for r in rows):
            self.pic = None
            self._hide()
            return

        sig = (gw, gh, rows)
        if sig != self.pic_sig or self.comp is None:
            for _ in self.owner._display_map(self, 'xr', map_rgba(gw, gh, rows), 2):
                yield
            self.pic_sig = sig
        self.shape = shape
        self.cast_time = BigWorld.time()
        rect = (left, top, gw * cw, gh * ch)
        self.pic = (target.id, rect, box)
        self._place(self.cur_box or box)

    def _place(self, box):
        c = self.comp
        if c is None or self.pic is None:
            return
        _, (left, top, w, h), then = self.pic
        tw, th = then[2] - then[0], then[3] - then[1]
        if tw <= 0.0 or th <= 0.0:
            return
        kx, ky = (box[2] - box[0]) / tw, (box[3] - box[1]) / th
        x = box[0] + (left - then[0]) * kx
        y = box[3] + (top - then[3]) * ky
        sw, sh = GUI.screenResolution()[:2]
        c.position = (x, y, 1.0)
        c.width, c.height = w * kx * 0.5 * sw, h * ky * 0.5 * sh
        c.visible = True

    def _hide(self):
        if self.comp is not None:
            self.comp.visible = False

    def destroy(self):
        owner = self.owner
        if self.comp is not None:
            try:
                GUI.delRoot(self.comp)
            except Exception:
                pass
            self.comp = None
        for name in self.files:
            try:
                os.remove(os.path.join(owner.cache_dir, name))
            except OSError:
                pass
        self.files = []
        self.pic = self.pic_sig = None
        self.job = None


def _is_behind_wall(entity, view, cover):
    """True if the static scene blocks the line from the camera to the entity's center."""
    try:
        pos = entity.position
        vp = view.pos
        a = Math.Vector3(vp[0], vp[1], vp[2])
        b = Math.Vector3(pos.x, pos.y + 1.0, pos.z)   # roughly center mass
        return cover.trace(BigWorld.player().spaceID, a, b) < 0
    except Exception:
        return False


def _xray_key_code(cfg):
    """The key code for the xray hold-to-show key, or None."""
    name = cfg.get('xray_key', 'MOUSE3')
    try:
        return getattr(Keys, 'KEY_' + str(name).upper())
    except (AttributeError, TypeError):
        return None


# ---- threat marks: the enemies that can penetrate the player now ----

THREAT_CELL = 0.25        # meters: a cell of the player's vehicle as an enemy gun sees it
THREAT_MAX_GRID = 64      # most cells across or down; a very near gun gets bigger cells
THREAT_PERIOD = 0.5       # seconds between two looks at one enemy
THREAT_STILL = 0.15       # meters the enemy gun or a corner of the player's parts may move
                          # before a look is cast again (until then the last answer stands) ...
THREAT_RECAST = 2.0       # ... but not for longer than this, seconds: other vehicles move
THREAT_SLICE_SHARE = 0.3  # share of the frame's time slice the looks get ...
THREAT_MAX_SLICE = 0.0015  # ... but no more than this, seconds; they get what the heatmap left
THREAT_FLOOR = 0.00015    # of the frame's time (Heatmap._left), and at least this
THREAT_HEIGHT = 34        # pixels: the height of the mark on a screen 1080 lines high
THREAT_GAP = 4            # pixels between the top of the vehicle and the mark
THREAT_Z = 0.98           # in front of the map and its mark
THREAT_RGB = {'standard': (70, 235, 70), 'gold': (255, 205, 40)}
THREAT_LEVELS = ('standard', 'gold')
CLIP_HEIGHT = 24          # pixels: the height of the clip number on a screen 1080 lines high
CLIP_RGB = {'drum': (90, 200, 255), 'autoreload': (215, 130, 255)}
# 5x7 digits of the clip number, drawn so they need no font
DIGITS = {
    '0': ('01110', '10001', '10011', '10101', '11001', '10001', '01110'),
    '1': ('00100', '01100', '00100', '00100', '00100', '00100', '01110'),
    '2': ('01110', '10001', '00001', '00010', '00100', '01000', '11111'),
    '3': ('11110', '00001', '00001', '01110', '00001', '00001', '11110'),
    '4': ('00010', '00110', '01010', '10010', '11111', '00010', '00010'),
    '5': ('11111', '10000', '11110', '00001', '00001', '10001', '01110'),
    '6': ('00110', '01000', '10000', '11110', '10001', '10001', '01110'),
    '7': ('11111', '00001', '00010', '00100', '01000', '01000', '01000'),
    '8': ('01110', '10001', '10001', '01110', '10001', '10001', '01110'),
    '9': ('01110', '10001', '10001', '01111', '00001', '00010', '01100'),
}


def number_metrics(text, h):
    """Digit and outline sizes, then the total width and height in screen pixels."""
    k = max(2, int(round(h / 8.0)))       # pixels of a digit's dot
    o = max(1, k // 2)                    # of the outline
    return k, o, len(text) * 6 * k - k + 2 * o, 7 * k + 2 * o


def number_png(text, h, rgb, opacity=1.0):
    """A number about h pixels high in rgb, outlined dark, of blocky 5x7 digits, drawn with
    `opacity`; (png, w, h)."""
    k, o, w, hh = number_metrics(text, h)
    c = Canvas(w, hh, (0, 0, 0, 0))
    # the outline fades less than the digits, so a pale number still reads over a bright ground
    for grow, rgba in ((o, (12, 12, 12, int(230 * (0.5 + 0.5 * opacity)))),
                       (0, tuple(rgb) + (int(255 * opacity),))):
        x0 = o
        for ch in text:
            for r, row in enumerate(DIGITS[ch]):
                for col, bit in enumerate(row):
                    if bit == '1':
                        px, py = x0 + col * k, o + r * k
                        c.rect(px - grow, py - grow, px + k + grow, py + k + grow, rgba)
            x0 += 6 * k
    return c.png(), w, hh


CLIP_GUESS = 0.45         # opacity of a number that is a guess, not counted from shots seen
DRUM_FAST = 0.75          # the quickest reload crew, equipment and food may give: a share of
                          # the gun's own reload time


def drum_of(vehicle):
    """A Drum for the vehicle's gun; None for a gun loaded a shell at a time (vehicles.py: the
    'clip' and 'autoreload' tags, gun.clip[0], gun.reloadTime, gun.autoreload.reloadTime)."""
    try:
        gun = vehicle.typeDescriptor.gun
        n = int(gun.clip[0])
        if n <= 1:
            return None
        if 'autoreload' in gun.tags:
            times = tuple(float(t) for t in gun.autoreload.reloadTime)
            return Drum('autoreload', n, max(times), times) if times else None
        return Drum('drum', n, float(gun.reloadTime), ())
    except Exception:
        return None


class Drum(object):
    """What is left in an enemy's clip, counted from the shots the client sees it fire
    (Vehicle.showShooting, while it is spotted).

    'drum': shells go back only all at once, `reload` seconds after the last one is fired (or
    when its crew reloads by hand, which takes as long). So shots none of which comes
    reload * DRUM_FAST after the one before have no reload between them, and after m of them at
    most n - m are left, whatever the drum held when they began: a number that is not a guess.
    It stays one until a reload could be done, then it is a guess; an empty drum is taken as
    full again once `reload` has gone by. Before any shot is seen the drum is guessed full.
    'autoreload': shells come back one at a time, times[k] seconds for the one after k in the
    clip; a count is not a guess until the next shell could be back.
    A shot from a drum taken for empty means a reload was missed: it starts over from full."""

    def __init__(self, kind, n, reload, times):
        self.kind, self.n, self.reload, self.times = kind, n, reload, times
        self.left = float(n)
        self.sure_until = None    # BigWorld.time() until which self.left is not a guess
        self.last = None          # BigWorld.time() of the last shot seen
        self.run = 0              # shots with no room for a reload between them
        self.empty_at = None      # BigWorld.time() the drum was emptied
        self.filled_to = None     # autoreload: BigWorld.time() self.left is brought up to

    def _next(self):
        """Seconds the next shell of an autoreloading clip takes to come back."""
        return self.times[min(int(self.left), len(self.times) - 1)]

    def _refill(self, now):
        if self.filled_to is None or now <= self.filled_to:
            self.filled_to = now if self.filled_to is None else self.filled_to
            return
        dt, self.filled_to = now - self.filled_to, now
        while dt > 0.0 and self.left < self.n:
            step = self._next()
            need = (int(self.left) + 1 - self.left) * step
            if dt >= need:
                self.left = float(int(self.left) + 1)
                dt -= need
            else:
                self.left += dt / step
                dt = 0.0

    def shot(self, now, burst):
        """The enemy fired `burst` shells at BigWorld.time() now."""
        if self.kind == 'autoreload':
            self._refill(now)
            self.left = max(0.0, self.left - burst)
            self.last = now
            self.sure_until = now + self._next() * DRUM_FAST
            return
        gap = None if self.last is None else now - self.last
        if gap is None or gap >= self.reload * DRUM_FAST:
            self.run = 0
            if self.left <= 0.0:
                self.left = float(self.n)     # it was reloaded meanwhile
        elif self.left <= 0.0:
            self.left, self.run = float(self.n), 0
        self.run += burst
        self.left = 0.0 if self.run >= self.n else max(0.0, self.left - burst)
        self.last = now
        if self.left <= 0.0:
            self.empty_at = now
        self.sure_until = now + self.reload * DRUM_FAST

    def value(self, now):
        """(shells left, not a guess?) at BigWorld.time() now."""
        if self.kind == 'autoreload':
            self._refill(now)
        elif (self.left <= 0.0 and self.empty_at is not None
              and now - self.empty_at >= self.reload):
            self.left, self.run = float(self.n), 0
        return int(self.left), self.sure_until is not None and now < self.sure_until
LFP_LENGTH = 0.3          # the lower front plate: in the front share of the hull's box ...
LFP_HEIGHT = 0.5          # ... and in its lower share


def threat_png(h, rgb):
    """The mark: an exclamation mark h pixels high in rgb, outlined dark; (png, w, h)."""
    w = max(7, int(round(h * 0.42)))
    c = Canvas(w, h, (0, 0, 0, 0))
    o = max(1, int(round(h / 16.0)))
    bar_end = int(round(h * 0.68))
    dot_top = int(round(h * 0.78))
    mid = w / 2.0

    def shape(inset, rgba):
        # a bar narrowing downwards, then the dot
        for y in xrange(inset, bar_end - inset):
            half = mid - (mid - w * 0.24) * y / float(bar_end) - inset
            c.rect(int(round(mid - half)), y, int(round(mid + half)), y + 1, rgba)
        half = w * 0.27 - inset
        c.rect(int(round(mid - half)), dot_top + inset, int(round(mid + half)), h - inset, rgba)
    shape(0, (12, 12, 12, 230))
    shape(o, tuple(rgb) + (255,))
    return c.png(), w, h


class _Eye(object):
    """An enemy gun looking at the player, in the shape Footprint takes a camera: its clip
    units are tangents."""
    tan_x = tan_y = 1.0

    def __init__(self, pos, right, up, fwd):
        self.pos, self.right, self.up, self.fwd = pos, right, up, fwd


def _gun_point(vehicle):
    """Where a vehicle's shells start, near enough: its gun's node, else above its middle."""
    p = vehicle.position
    try:
        g = Math.Matrix(vehicle.appearance.compoundModel.node('gun')).translation
        if abs(g.x - p.x) + abs(g.y - p.y) + abs(g.z - p.z) < MAX_PART_REACH:
            return g.x, g.y, g.z
    except Exception:
        pass
    return p.x, p.y + 2.0, p.z


def _threat_moved(a, b):
    """True unless look key b is key a seen again: (gun point, corners of the player's parts),
    each point within THREAT_STILL."""
    if a is None or len(a[1]) != len(b[1]):
        return True
    for p, q in zip((a[0],) + tuple(a[1]), (b[0],) + tuple(b[1])):
        if abs(p[0] - q[0]) + abs(p[1] - q[1]) + abs(p[2] - q[2]) > THREAT_STILL:
            return True
    return False


class ThreatMarks(object):
    """An "!" over every enemy on the screen whose gun can penetrate the player now: green
    with its standard shells, yellow only with premium ones.

    One enemy at a time, rays go from its gun through a grid of THREAT_CELL squares over the
    player's vehicle as that gun sees it (Footprint leaves out the cells beside it). A cell
    counts if its ray meets the armor, the point is not on the lower front plate (the front
    and lower part of the hull's box, LFP_*: anyone penetrates that, so it is taken as kept
    hidden), neither the static scene nor another vehicle hides it from the gun, and the shell
    penetrates there by the game's rules (shot_code) with `threat_margin` to spare, at the
    distance between them. When the cells that count make `threat_area` square meters with the
    best standard shell of the enemy's gun the mark is green; if only with its best premium
    one, yellow. The real angle of the player's vehicle to the gun is in the rays themselves.
    An enemy is looked at again every THREAT_PERIOD; the rays are cast again if its gun or the
    player moved, or after THREAT_RECAST (other vehicles drive in and out between). The looks
    get THREAT_SLICE_SHARE of the frame's time slice, THREAT_MAX_SLICE at most.
    Engine callables are fetched again after every yield (see _occluders)."""

    def __init__(self, owner):
        self.owner = owner
        self.found = {}       # enemy id -> (level or None, BigWorld.time() of the look, key,
                              # square meters penetrated per shell, square meters open,
                              # BigWorld.time() the rays were last cast)
        self.marks = {}       # enemy id -> [GUI.Simple, level]
        self.tops = {}        # enemy id -> meters from its position up to its top
        self.tex = {}         # level -> texture name
        self.size = None      # (w, h) of the mark in pixels
        self.job = None       # generator of the look in progress ...
        self.job_id = None    # ... at this enemy
        self.deadline = 0.0
        self.clips = {}       # enemy id -> [GUI.Simple, (kind, shells, sure)] of its number
        self.clip_tex = {}    # (kind, shells, sure) -> (texture name, w, h)

    def clear(self):
        for item in self.marks.values() + self.clips.values():
            try:
                GUI.delRoot(item[0])
            except Exception:
                pass
        self.marks.clear()
        self.clips.clear()
        self.found.clear()
        self.tops.clear()
        self.job = self.job_id = None

    def drop_textures(self):
        """The end of a battle: the folder with the pictures is emptied."""
        self.clear()
        self.tex.clear()
        self.clip_tex.clear()
        self.size = None

    def _clip_texture(self, clip):
        """(texture name, w, h) of the number for clip (kind, shells, sure): a guess is pale."""
        got = self.clip_tex.get(clip)
        if got is None:
            owner = self.owner
            sh = GUI.screenResolution()[1]
            png, w, h = number_png(str(clip[1]), max(10, int(round(CLIP_HEIGHT * sh / 1080.0))),
                                   CLIP_RGB[clip[0]], 1.0 if clip[2] else CLIP_GUESS)
            name = 'hm_clip_%s_%d_%s_%d.png' % (clip[0], clip[1], 'sure' if clip[2] else 'guess',
                                                 os.getpid())
            with open(os.path.join(owner.cache_dir, name), 'wb') as f:
                f.write(png)
            tex = '%s/%s' % (owner.cache_vfs, name)
            try:
                ResMgr.purge(tex)
            except Exception:
                pass
            got = self.clip_tex[clip] = (tex, w, h)
        return got

    @staticmethod
    def _new_comp(tex):
        S = GUI.Simple
        c = S(tex)
        c.materialFX = S.eMaterialFX.BLEND
        c.widthMode = c.heightMode = S.eSizeMode.PIXEL
        c.horizontalPositionMode = c.verticalPositionMode = S.ePositionMode.CLIP
        c.horizontalAnchor = S.eHAnchor.LEFT
        c.verticalAnchor = S.eVAnchor.TOP
        GUI.addRoot(c)
        try:
            GUI.reSort()
        except Exception:
            pass
        return c

    def _texture(self, level):
        tex = self.tex.get(level)
        if tex is None:
            owner = self.owner
            sh = GUI.screenResolution()[1]
            png, w, h = threat_png(max(14, int(round(THREAT_HEIGHT * sh / 1080.0))),
                                   THREAT_RGB[level])
            name = 'hm_threat_%s_%d.png' % (level, os.getpid())
            with open(os.path.join(owner.cache_dir, name), 'wb') as f:
                f.write(png)
            tex = self.tex[level] = '%s/%s' % (owner.cache_vfs, name)
            try:
                ResMgr.purge(tex)
            except Exception:
                pass
            self.size = (w, h)
        return tex

    @staticmethod
    def _enemies(player):
        """{id: entity} of the live enemy vehicles in the world."""
        out = {}
        try:
            entities = BigWorld.entities.values()
        except Exception:
            return out
        for entity in entities:
            try:
                if entity.__class__.__name__ != 'Vehicle':
                    continue
                if not getattr(entity, 'isStarted', True) or not entity.isAlive():
                    continue
                if entity.publicInfo['team'] == player.team:
                    continue
                if entity.appearance is None:
                    continue
                out[entity.id] = entity
            except Exception:
                continue
        return out

    def frame(self, player, now, budget, threats=True, clips=True, enemies=None):
        """Put the marks over the enemies on the screen: with `threats` the "!" (and look at
        the enemies for `budget` seconds), with `clips` the number of shells in a drum or an
        autoreloading clip. enemies: _enemies(player) if it was found this frame already.
        True while an enemy is on the screen."""
        my_id = getattr(player, 'playerVehicleID', None)
        me = BigWorld.entities.get(my_id) if my_id is not None else None
        if me is None:
            enemies = {}
        elif enemies is None:
            enemies = self._enemies(player)
        if not threats:
            self.found.clear()
            self.job = self.job_id = None
        for eid in list(self.found):
            if eid not in enemies:
                del self.found[eid]
        for eid in list(self.tops):
            if eid not in enemies:
                del self.tops[eid]
        drums = self.owner.drums
        if self.job_id is not None and self.job_id not in enemies:
            self.job = self.job_id = None
        shown = {}
        if enemies:
            view = View()
            for eid, entity in enemies.items():
                try:
                    if eid not in self.tops:
                        self.tops[eid] = self._top(entity)
                    if clips and eid not in drums:
                        drums[eid] = drum_of(entity)
                    p = entity.position
                    at = view.point((p.x, p.y + self.tops[eid], p.z))
                except Exception:
                    continue
                if at is not None and -1.0 <= at[0] <= 1.0 and -1.0 <= at[1] <= 1.0:
                    shown[eid] = at
        # what each enemy on the screen gets: (threat level or None, clip or None)
        wanted = {}
        for eid in shown:
            f = self.found.get(eid)
            level = f[0] if f is not None else None
            drum = drums.get(eid) if clips else None
            clip = (drum.kind,) + drum.value(now) if drum is not None else None
            if level is not None or clip is not None:
                wanted[eid] = (level, clip)
        for store, k in ((self.marks, 0), (self.clips, 1)):
            for eid in list(store):
                if eid not in wanted or wanted[eid][k] is None:
                    if eid in enemies:
                        store[eid][0].visible = False
                    else:
                        try:
                            GUI.delRoot(store[eid][0])
                        except Exception:
                            pass
                        del store[eid]
        for eid, (level, clip) in wanted.items():
            self._place(eid, level, clip, shown[eid])
        if threats and shown and budget > 0.0:
            self._work(player, me, enemies, shown, now, budget)
        return bool(shown)

    def _top(self, entity):
        """Meters from the vehicle's position up to the top of its parts."""
        return max(1.0, max(c[1] for c in self.owner._corners(entity)) - entity.position.y)

    def _place(self, eid, level, clip, at):
        """The "!" of `level` and the number of `clip`, side by side and together centered,
        their bottoms THREAT_GAP + `marks_raise` pixels over clip point at; either may be None."""
        sw, sh = GUI.screenResolution()[:2]
        parts = []
        if level is not None:
            tex = self._texture(level)
            parts.append((self.marks, level, tex) + self.size)
        if clip is not None:
            parts.append((self.clips,) + (clip,) + self._clip_texture(clip))
        gap = THREAT_GAP * sh / 1080.0
        # over the game's marker of the vehicle (name, health, type icon), not under it
        try:
            raise_px = min(max(float(self.owner.cfg['marks_raise']), 0.0), 1000.0)
        except (KeyError, TypeError, ValueError):
            raise_px = DEFAULTS['marks_raise']
        lift = (THREAT_GAP + raise_px) * sh / 1080.0
        total = sum(p[3] for p in parts) + gap * (len(parts) - 1)
        x = at[0] * sw * 0.5 - total * 0.5      # pixels from the middle of the screen
        for store, what, tex, w, h in parts:
            item = store.get(eid)
            if item is None:
                item = store[eid] = [self._new_comp(tex), what]
                item[0].width, item[0].height = w, h
            elif item[1] != what:
                item[0].textureName = tex
                item[0].width, item[0].height = w, h
                item[1] = what
            c = item[0]
            c.position = (x * 2.0 / sw, min(1.0, at[1] + (lift + h) * 2.0 / sh), THREAT_Z)
            c.visible = True
            x += w + gap

    def _due(self, shown, now):
        """The enemy on the screen looked at longest ago, if that is THREAT_PERIOD ago."""
        best, best_t = None, None
        for eid in sorted(shown):
            f = self.found.get(eid)
            t = f[1] if f is not None else -1e9
            if now - t >= THREAT_PERIOD and (best_t is None or t < best_t):
                best, best_t = eid, t
        return best

    def _work(self, player, me, enemies, shown, now, budget):
        self.deadline = time.clock() + budget
        for _ in xrange(len(shown) + 1):
            if self.job is None:
                eid = self._due(shown, now)
                if eid is None:
                    return
                self._start(player, me, enemies[eid], now)
                if self.job is None:
                    continue    # nothing moved since the last look: its answer stands
            try:
                next(self.job)
            except StopIteration:
                self.job = self.job_id = None
                if time.clock() > self.deadline:
                    return
                continue
            except Exception:
                self._give_up(self.job_id)
                self.job = self.job_id = None
                if 'threat' not in self.owner.logged:
                    self.owner.logged.add('threat')
                    log('threat look failed', traceback.format_exc())
                return
            return      # it yielded: the time is used up

    def _give_up(self, eid):
        """A look that could not be finished: the answer before it stays for a while."""
        if eid is not None:
            f = self.found.get(eid)
            self.found[eid] = (f[0] if f is not None else None, BigWorld.time(), None, (), 0.0,
                              BigWorld.time())

    def _start(self, player, me, enemy, now):
        corners = self.owner._corners(me)
        gun = _gun_point(enemy)
        key = (gun, corners)
        try:
            self.tops[enemy.id] = self._top(enemy)
        except Exception:
            pass
        f = self.found.get(enemy.id)
        if f is not None and now - f[5] < THREAT_RECAST and not _threat_moved(f[2], key):
            self.found[enemy.id] = (f[0], now) + f[2:]
            return
        n = float(len(corners))
        center = (sum(c[0] for c in corners) / n, sum(c[1] for c in corners) / n,
                  sum(c[2] for c in corners) / n)
        dist = math.sqrt(sum((center[k] - gun[k]) ** 2 for k in xrange(3)))
        shells = self._shells(enemy, dist)
        if not shells or dist < 1.0:
            self.found[enemy.id] = (None, now, key, (), 0.0, now)
            return
        try:
            name = enemy.typeDescriptor.type.name
        except Exception:
            name = str(enemy.id)
        self.job_id = enemy.id
        self.job = self._look(player, me.id, enemy.id, name, gun, corners, center, dist,
                              shells, key)

    def _shells(self, enemy, dist):
        """[(level, Rules, penetration at dist)] of the best standard shell of the enemy's gun
        and of its best premium one, as far as it has them."""
        try:
            shots = enemy.typeDescriptor.gun.shots
        except Exception:
            return []
        best = {}
        for shot in shots:
            try:
                shell = shot.shell
                if shell.kind in NO_MAP_KINDS:
                    continue
                pp = pen_at(shot, dist)
                level = 'gold' if getattr(shell, 'isGold', False) else 'standard'
            except Exception:
                continue
            if pp > 0.0 and (level not in best or pp > best[level][1]):
                best[level] = (shot, pp)
        return [(level, Rules(best[level][0].shell, self.owner.use_game_rules), best[level][1])
                for level in THREAT_LEVELS if level in best]

    def _setting(self, key, lowest, highest):
        try:
            return min(max(float(self.owner.cfg[key]), lowest), highest)
        except (KeyError, TypeError, ValueError):
            return DEFAULTS[key]

    def _look(self, player, my_id, enemy_id, name, gun, corners, center, dist, shells, key):
        """Cast the rays from the enemy's gun at the player's vehicle, a slice per frame
        (yields when self.deadline passes), then store the answer in self.found."""
        need = self._setting('threat_area', 0.0, 100.0)
        lo = 100.0 - self._setting('threat_margin', 0.0, 0.9) * 100.0
        me = BigWorld.entities.get(my_id)
        try:
            app = me.appearance
            collide = app.collisions.collideAllWorld
        except Exception:
            self._give_up(enemy_id)
            return
        get_mat = me.getMatinfo
        # the lower front plate: a box in the hull's frame, as the hull stood at the start
        lfp = None
        try:
            hull_inv = Math.Matrix(app.compoundModel.node('hull'))
            hull_inv.invert()
            b_lo, b_hi = app.collisions.getBoundingBox(1)[:2]
            lfp = (hull_inv, b_hi[2] - LFP_LENGTH * (b_hi[2] - b_lo[2]),
                   b_lo[1] + LFP_HEIGHT * (b_hi[1] - b_lo[1]))
        except Exception:
            pass
        gx, gy, gz = gun
        fx, fy, fz = [(center[k] - gun[k]) / dist for k in xrange(3)]
        rx, rz = fz, -fx                       # up x forward
        rl = math.sqrt(rx * rx + rz * rz)
        if rl < 1e-3:
            rx, rz, rl = 1.0, 0.0, 1.0         # the gun right above or below
        rx, ry, rz = rx / rl, 0.0, rz / rl
        ux, uy, uz = fy * rz - fz * ry, fz * rx - fx * rz, fx * ry - fy * rx
        eye = _Eye(gun, (rx, ry, rz), (ux, uy, uz), (fx, fy, fz))
        # the vehicle's outline as the gun sees it, cut into cells of THREAT_CELL meters
        x0 = y0 = 1e9
        x1 = y1 = -1e9
        for c in corners:
            vx, vy, vz = c[0] - gx, c[1] - gy, c[2] - gz
            depth = vx * fx + vy * fy + vz * fz
            if depth <= 0.3:
                self.found[enemy_id] = (None, BigWorld.time(), key, (), 0.0,
                                         BigWorld.time())
                return      # the gun is at the vehicle itself
            x = (vx * rx + vy * ry + vz * rz) / depth
            y = (vx * ux + vy * uy + vz * uz) / depth
            x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
        cell = max(THREAT_CELL / dist, (x1 - x0) / THREAT_MAX_GRID, (y1 - y0) / THREAT_MAX_GRID)
        gw = max(1, int(math.ceil((x1 - x0) / cell)))
        gh = max(1, int(math.ceil((y1 - y0) / cell)))
        left = (x0 + x1) * 0.5 - gw * cell * 0.5
        top = (y0 + y1) * 0.5 + gh * cell * 0.5
        foot = Footprint(eye, corners, (gw, gh, left, top, cell, cell))
        radius = foot.radius
        t0 = max(0.5, dist - radius - 0.5)
        t1 = dist + radius + 0.5
        cover = bool(self.owner.cfg['hide_covered']) and not self.owner.cover_failed
        scene, space = BigWorld.collideSegment, player.spaceID
        occluders = _occluders(my_id, gun, center, radius, enemy_id) if cover else []
        V3, sqrt, clock = Math.Vector3, math.sqrt, time.clock
        mats = {}
        caches = [{} for _ in shells]
        areas = [0.0] * len(shells)
        opened = 0.0
        lfp_cells = rays = 0
        # the rays move with the player's vehicle if it drives on during the look
        base = Math.Matrix(me.matrix)
        base_pose = _pose(base)
        base_inv = Math.Matrix(base)
        base_inv.invert()
        drift = None
        for j in xrange(gh):
            ny = top - (j + 0.5) * cell
            ax, ay, az = fx + ux * ny, fy + uy * ny, fz + uz * ny
            inside = foot.row(j)
            for i in xrange(gw):
                if not inside[i]:
                    continue
                nx = left + (i + 0.5) * cell
                dx, dy, dz = ax + rx * nx, ay + ry * nx, az + rz * nx
                k = 1.0 / sqrt(dx * dx + dy * dy + dz * dz)
                dx *= k
                dy *= k
                dz *= k
                a = V3(gx + dx * t0, gy + dy * t0, gz + dz * t0)
                b = V3(gx + dx * t1, gy + dy * t1, gz + dz * t1)
                if drift is not None:
                    a, b = drift.applyPoint(a), drift.applyPoint(b)
                hits = collide(a, b)
                rays += 1
                if hits:
                    reach = t0 + hits[0][0]
                    on_lfp = False
                    if lfp is not None:
                        p = lfp[0].applyPoint(V3(gx + dx * reach, gy + dy * reach,
                                                 gz + dz * reach))
                        on_lfp = p[2] >= lfp[1] and p[1] <= lfp[2]
                    if on_lfp:
                        lfp_cells += 1
                    else:
                        hidden = False
                        seen = reach - COVER_GAP
                        if cover and seen > 0.6:
                            gun_a = V3(gx + dx * 0.3, gy + dy * 0.3, gz + dz * 0.3)
                            gun_b = V3(gx + dx * seen, gy + dy * seen, gz + dz * seen)
                            try:
                                hidden = scene(space, gun_a, gun_b, SCENE_FLAGS) is not None
                            except Exception:
                                cover = hidden = False
                            if not hidden:
                                for fn in occluders:
                                    try:
                                        if fn(gun_a, gun_b):
                                            hidden = True
                                            break
                                    except Exception:
                                        pass
                        if not hidden:
                            size = reach * cell
                            area = size * size
                            opened += area
                            plate = tuple((h[3], h[2], int(h[1] * 40)) for h in hits)
                            for s, (_, rules, pp) in enumerate(shells):
                                code = caches[s].get(plate)
                                if code is None:
                                    code = caches[s][plate] = shot_code(
                                        hits, mats, get_mat, pp, rules, lo, lo)
                                if code == PEN:
                                    areas[s] += area
                if not rays & 7 and clock() > self.deadline:
                    yield
                    # the player's vehicle may have died or changed its model meanwhile
                    try:
                        if not getattr(BigWorld.player(), 'isVehicleAlive', False):
                            return
                        me = BigWorld.entities.get(my_id)
                        app = me.appearance
                        if app is None or app.collisions is None:
                            self._give_up(enemy_id)
                            return
                        collide = app.collisions.collideAllWorld
                    except Exception:
                        self._give_up(enemy_id)
                        return
                    if cover:
                        occluders = _occluders(my_id, gun, center, radius, enemy_id)
                    now = Math.Matrix(me.matrix)
                    if max(abs(p - q) for p, q in zip(_pose(now), base_pose)) > 1e-3:
                        drift = Math.Matrix(base_inv)
                        drift.postMultiply(now)
                    else:
                        drift = None
        level = None
        for (lv, _, _), area in zip(shells, areas):
            if area >= need:
                level = lv
                break
        self.found[enemy_id] = (level, BigWorld.time(), key, tuple(areas), opened,
                                  BigWorld.time())
        if self.owner.cfg['debug']:
            log('threat: %s at %.0f m: %s; open %.2f m2, penetrated %s m2, %d cells on the lower '
                'front plate, %d rays' % (
                    name, dist, level or 'none', opened,
                    ', '.join('%s %.2f' % (lv, area) for (lv, _, _), area in zip(shells, areas)),
                    lfp_cells, rays))


# ---- own tank's front during the countdown ----

FRONT_CELL = 0.04        # meters: a cell of the tank as a gun in front of it sees it (the grid
                         # ends up about the tank's size over this, like the threat marks').
                         # Fine on purpose: the picture is a schematic of its own, at the most
                         # detail there is room for, whatever the quality slider gives the map
FRONT_MAX_GRID = 96      # most cells across or down; a very near eye gets bigger cells
FRONT_REACH = 14.0       # meters in front of the tank the judging gun stands at
FRONT_PERIOD = 0.5       # seconds between two looks at the tank while it moves
FRONT_STILL = 0.15       # meters the gun or a corner may move before a look is cast again
FRONT_SLICE_SHARE = 0.3  # share of the frame's time slice the cast gets ...
FRONT_MAX_SLICE = 0.0015  # ... but no more than this, seconds
FRONT_FLOOR = 0.00015    # of the frame's time (Heatmap._left), and at least this
FRONT_PX = 400           # pixels the picture is wide on a screen 1080 lines high
FRONT_ALPHA = 1.0        # the opacity of its colours: solid, not through the transparency
                         # setting, which is the map's own thing
FRONT_X = 0.10           # clip units: its left edge, right of the crosshair
FRONT_TOP = 0.30         # clip units: its top edge, above the crosshair's level


class OwnFront(object):
    """The player's own tank mapped from the front during the countdown: a flat picture beside
    the crosshair, the live penetration map of its own armor by the player's loaded shell.

    The rays go the other way, like the threat marks (ThreatMarks): from an _Eye standing
    FRONT_REACH meters in front of the tank along its heading, through a grid of FRONT_CELL
    cells over the vehicle as that eye sees it (Footprint leaves out the cells beside it). A
    cell that meets the armor is a shot from the eye to that point, judged by the game's rules
    (shot_code) at the distance to the tank's middle, like the main map: its margin, its
    colours. The picture is cast at its own detail (FRONT_CELL, FRONT_MAX_GRID) and drawn at
    its own opacity (FRONT_ALPHA), not through the quality slider or the transparency setting,
    which are the main map's. A cast runs a slice per frame and is kept while the tank stands;
    it is cast again when the tank turns or drives, at most every FRONT_PERIOD (FRONT_STILL to
    spare). It belongs to the start of a battle (Heatmap.on_avatar_ready) and lasts
    `own_front_sec` seconds or until the player fires (Heatmap.on_shooting), whichever first.
    A modern HE is judged by the legacy rule: the game's own modern-HE result is not applied
    here."""

    def __init__(self, owner):
        self.owner = owner
        self.cast_at = 0.0      # BigWorld.time() of the start of the battle
        self.stopped = False    # the player fired: the countdown is over
        self.job = None         # generator of the cast in progress
        self.deadline = 0.0     # time.clock() at which the cast yields the frame
        self.codes = None       # (codes, gw, gh) of the finished cast
        self.key = None         # (gun point, corners of the parts) the cast was made for
        self.sig = None         # (gw, gh, codes, palette id) of the picture on screen
        self.next_pass = 0.0
        self.comp = None
        self.files = []         # pictures written and not yet removed, oldest first
        self.counter = 0
        self._palette = None    # its colours at its own opacity, rebuilt on a change
        self._colors = None

    def palette(self):
        """The colours of the picture: the settings' colours at FRONT_ALPHA, the map's own
        opacity, whatever the transparency setting gives the main map."""
        owner = self.owner
        colors = owner.cfg['colors']
        if self._palette is None or self._colors != colors:
            self._palette = owner._make_palette(opacity=FRONT_ALPHA)
            self._colors = dict(colors)
        return self._palette

    def stop(self):
        """The player fired: the countdown is over, the map goes."""
        self.stopped = True

    def active(self, player, now):
        cfg = self.owner.cfg
        return (self.owner.cache_ready and bool(cfg.get('own_front')) and bool(cfg['enabled'])
                and not self.stopped and getattr(player, 'isVehicleAlive', False)
                and now - self.cast_at < float(cfg.get('own_front_sec', 30.0)))

    def frame(self, player, now, budget):
        """One frame of the cast, within `budget` seconds; hides the picture when the window is
        over. Returns True while a cast is running."""
        if not self.active(player, now):
            self._reset()
            return False
        me = BigWorld.entities.get(getattr(player, 'playerVehicleID', None))
        if me is None or me.__class__.__name__ != 'Vehicle':
            return False
        try:
            if not getattr(me, 'isStarted', True) or not me.isAlive():
                self._reset()
                return False
            corners = self.owner._corners(me)
        except Exception:
            return False
        key = (_gun_point(me), corners)
        if (self.job is None and now >= self.next_pass
                and (self.codes is None or _threat_moved(self.key, key))):
            self.job = self._cast(me, corners, key)
            self.next_pass = now + FRONT_PERIOD
        if self.job is not None:
            self.deadline = time.clock() + budget
            try:
                next(self.job)
            except StopIteration:
                self.job = None
            except Exception:
                self.job = None
                log('own front cast failed', traceback.format_exc())
            return True
        return False

    def _cast(self, me, corners, key):
        """Cast the grid from the eye in front of the tank, a slice per frame (yields when
        self.deadline passes), then put the picture beside the crosshair."""
        owner = self.owner
        player = BigWorld.player()
        try:
            shot = player.getVehicleDescriptor().shot
        except Exception:
            return
        shell = shot.shell
        if shell is None or shell.kind in NO_MAP_KINDS:
            return
        rules = Rules(shell, owner.use_game_rules)
        try:
            collide = me.appearance.collisions.collideAllWorld
            get_mat = me.getMatinfo
        except Exception:
            return
        n = float(len(corners))
        cx = sum(c[0] for c in corners) / n
        cy = sum(c[1] for c in corners) / n
        cz = sum(c[2] for c in corners) / n
        gun = _gun_point(me)
        heading = Math.Matrix(me.matrix).applyToAxis(2)   # the tank's front: its +z axis
        hl = math.sqrt(heading.x ** 2 + heading.y ** 2 + heading.z ** 2)
        if hl < 1e-6:
            return
        # the gun stands FRONT_REACH meters in front of the tank, looking back at it
        ex, ey, ez = (gun[0] + heading.x / hl * FRONT_REACH,
                      gun[1] + heading.y / hl * FRONT_REACH,
                      gun[2] + heading.z / hl * FRONT_REACH)
        dist = math.sqrt((cx - ex) ** 2 + (cy - ey) ** 2 + (cz - ez) ** 2)
        fx, fy, fz = [(cx - ex) / dist, (cy - ey) / dist, (cz - ez) / dist]
        rx, rz = fz, -fx                                # up x forward, as in a threat look
        rl = math.sqrt(rx * rx + rz * rz)
        if rl < 1e-3:
            rx, rz, rl = 1.0, 0.0, 1.0                  # the eye above or below
        rx, ry, rz = rx / rl, 0.0, rz / rl
        ux, uy, uz = fy * rz - fz * ry, fz * rx - fx * rz, fx * ry - fy * rx
        eye = _Eye((ex, ey, ez), (rx, ry, rz), (ux, uy, uz), (fx, fy, fz))
        # the tank's outline as the eye sees it, cut into cells of FRONT_CELL meters
        x0 = y0 = 1e9
        x1 = y1 = -1e9
        for c in corners:
            vx, vy, vz = c[0] - ex, c[1] - ey, c[2] - ez
            depth = vx * fx + vy * fy + vz * fz
            if depth <= 0.3:
                return                                  # the eye is at the tank itself
            x = (vx * rx + vy * ry + vz * rz) / depth
            y = (vx * ux + vy * uy + vz * uz) / depth
            x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
        cell = max(FRONT_CELL / dist, (x1 - x0) / FRONT_MAX_GRID, (y1 - y0) / FRONT_MAX_GRID)
        gw = max(1, int(math.ceil((x1 - x0) / cell)))
        gh = max(1, int(math.ceil((y1 - y0) / cell)))
        left = (x0 + x1) * 0.5 - gw * cell * 0.5
        top = (y0 + y1) * 0.5 + gh * cell * 0.5
        foot = Footprint(eye, corners, (gw, gh, left, top, cell, cell))
        radius = foot.radius
        t0 = max(0.5, dist - radius - 0.5)
        t1 = dist + radius + 0.5
        full_pp = pen_at(shot, dist)
        margin = max(0.0, float(owner.cfg['margin'])) * 100.0
        lo, hi = 100.0 - margin, 100.0 + margin
        mats = {}
        plate_cache = {}
        codes = bytearray(gw * gh)
        V3, sqrt, clock = Math.Vector3, math.sqrt, time.clock
        # the rays are laid out for the tank as it stood when the cast began; if it drives on
        # meanwhile, the rest of them move along with it (as in a threat look)
        base = Math.Matrix(me.matrix)
        base_pose = _pose(base)
        base_inv = Math.Matrix(base)
        base_inv.invert()
        drift = None
        rays = 0
        for j in xrange(gh):
            ny = top - (j + 0.5) * cell
            ax, ay, az = fx + ux * ny, fy + uy * ny, fz + uz * ny
            inside = foot.row(j)
            for i in xrange(gw):
                if not inside[i]:
                    continue
                nx = left + (i + 0.5) * cell
                dx, dy, dz = ax + rx * nx, ay + ry * nx, az + rz * nx
                k = 1.0 / sqrt(dx * dx + dy * dy + dz * dz)
                dx, dy, dz = dx * k, dy * k, dz * k
                a = V3(ex + dx * t0, ey + dy * t0, ez + dz * t0)
                b = V3(ex + dx * t1, ey + dy * t1, ez + dz * t1)
                if drift is not None:
                    a, b = drift.applyPoint(a), drift.applyPoint(b)
                hits = collide(a, b)
                rays += 1
                if hits:
                    plate = tuple((h[3], h[2], int(h[1] * 40)) for h in hits)
                    code = plate_cache.get(plate)
                    if code is None:
                        code = plate_cache[plate] = shot_code(
                            hits, mats, get_mat, full_pp, rules, lo, hi)
                    codes[j * gw + i] = code
                if not rays & 7 and clock() > self.deadline:
                    yield
                    # the tank may have died or changed its model meanwhile
                    try:
                        me = BigWorld.entities.get(
                            getattr(BigWorld.player(), 'playerVehicleID', None))
                        app = me.appearance
                        if app is None or app.collisions is None:
                            return
                        collide = app.collisions.collideAllWorld
                    except Exception:
                        return
                    now = Math.Matrix(me.matrix)
                    if max(abs(p - q) for p, q in zip(_pose(now), base_pose)) > 1e-3:
                        drift = Math.Matrix(base_inv)
                        drift.postMultiply(now)
                    else:
                        drift = None
        self.key = key
        self.codes = (codes, gw, gh)
        if owner.cfg['debug']:
            log('own front: %dx%d cells, %d rays, %.0f mm at %.0f m' % (gw, gh, rays, full_pp, dist))
        self._publish()

    def _publish(self):
        """Put the finished grid beside the crosshair, encoding it when it differs from the
        picture on screen."""
        owner = self.owner
        codes, gw, gh = self.codes
        if not any(codes):
            self.sig = None
            self._hide()
            return
        sig = (gw, gh, bytes(codes), id(self.palette()))
        if sig == self.sig and self.comp is not None:
            self._place(gw, gh)
            return
        png = map_from_codes(codes, gw, gh, self.palette())
        self.counter += 1
        name = 'hm_front_%d_%d%s' % (os.getpid(), self.counter, MAP_EXT[0])
        with open(os.path.join(owner.cache_dir, name), 'wb') as f:
            f.write(png)
        tex = '%s/%s' % (owner.cache_vfs, name)
        try:
            ResMgr.purge(tex)
        except Exception:
            pass
        self.files.append(name)
        # the texture before the current one may still be loading: remove the ones before it
        while len(self.files) > 2:
            try:
                os.remove(os.path.join(owner.cache_dir, self.files.pop(0)))
            except OSError:
                pass
        S = GUI.Simple
        if self.comp is None:
            c = self.comp = S(tex)
            c.materialFX = S.eMaterialFX.BLEND
            c.widthMode = c.heightMode = S.eSizeMode.PIXEL
            c.horizontalPositionMode = c.verticalPositionMode = S.ePositionMode.CLIP
            c.horizontalAnchor = S.eHAnchor.LEFT
            c.verticalAnchor = S.eVAnchor.TOP
            try:
                # a pixel of the picture is a cell: draw it as a square
                c.filterType = S.eFilterType.POINT
            except Exception:
                log('no point texture filter: the front cells are blended')
            GUI.addRoot(c)
            try:
                GUI.reSort()
            except Exception:
                pass
        else:
            self.comp.textureName = tex
        self.sig = sig
        self._place(gw, gh)

    def _place(self, gw, gh):
        c = self.comp
        if c is None:
            return
        sh = GUI.screenResolution()[1]
        w = max(60, int(FRONT_PX * sh / 1080.0))
        h = max(40, int(round(w * float(gh) / gw)))
        c.width, c.height = w, h
        # beside the crosshair: its left edge right of the centre, its top above the centre
        c.position = (FRONT_X, FRONT_TOP, 1.0)
        c.visible = True

    def _hide(self):
        if self.comp is not None:
            self.comp.visible = False

    def _reset(self):
        """Nothing on screen, nothing of a cast running, the pictures of the files go."""
        self.job = None
        self.codes = self.key = self.sig = None
        self.next_pass = 0.0
        self._hide()
        while self.files:
            try:
                os.remove(os.path.join(self.owner.cache_dir, self.files.pop(0)))
            except OSError:
                pass

    def invalidate(self):
        """Settings changed (the colours, the margin): the picture is of the old ones."""
        self._reset()
        self._palette = self._colors = None

    def destroy(self):
        """The end of a battle: the picture goes, the next one starts clean."""
        self._reset()
        self.stopped = False
        self.cast_at = 0.0
        if self.comp is not None:
            try:
                GUI.delRoot(self.comp)
            except Exception:
                pass
            self.comp = None


# ---- the spot light: would a shot now get the player spotted? ----

VIS_MIN, VIS_MAX = 50.0, 445.0   # constants.VISIBILITY: always seen nearer, never seen farther
SPOT_PERIOD = 0.25        # seconds between two looks at one enemy ...
SPOT_RECAST = 1.0         # ... but rays only if it or the player moved, or after this long
SPOT_STILL = 0.3          # meters the enemy's eye or a point of the player may move meanwhile
SPOT_SLICE = 0.0008       # most seconds of looks a frame: what the rest left of the frame's
SPOT_FLOOR = 0.0001       # time, and at least this (Heatmap._left)
SPOT_BUSH_RULE = 15.0     # meters: leaves this near the player do not hide a vehicle that fires
SPOT_SPEED = 1.0          # meters a second above which the player counts as moving
SPOT_CELL = 16.0          # meters: the grid the trees and bushes are filed in
SPOT_PAD = 4.0            # meters around a bush it is filed with (the points of the player
                          # stand this far from the line to its middle)
SPOT_TALL = 8.0           # meters: foliage taller than this is a tree, its leaves ...
SPOT_CROWN = 0.35         # ... begin this share of its height up
SPOT_SHRINK = 0.8         # the leaves fill this share of the box around a bush
SPOT_EYE = 0.5            # meters the commander's eye is above the gun
LIGHT_LAMP = 100          # pixels: a lamp of the light on a screen 1080 lines high
COUNT_HEIGHT = 72         # pixels: the number over the light, of the enemies in the line of fire
COUNT_GAP = 30            # pixels between it and the light
COUNT_RGB = ((150, 150, 150), (70, 230, 80), (235, 60, 50))   # none, 1-2, 3 and more
COUNT_MANY = 3            # from this many enemies in the line of fire the number is red


def count_height(k):
    return max(10, int(round(COUNT_HEIGHT * k)))


def count_rgb(count):
    """The colour of the number of enemies in the line of fire: grey for none, green for one
    or two, red for COUNT_MANY and more."""
    return COUNT_RGB[0 if count <= 0 else 1 if count < COUNT_MANY else 2]


ARROW_GAP = 16            # pixels between the count and the arrow beside it
LINE_RGB = (45, 255, 65)
LINE_AIM_RGB = (255, 55, 45)
LINE_TILE = 256           # cap both PNG generation and texture uploads on the render thread
COUNT_TICK = 0.05         # seconds between looks at most while the count is on: its arrow
                          # follows the camera


def line_png(stroke, alpha, aimed=False, fade=None):
    """A regular RGBA sprite. The client can ignore both custom UVs and GUI tint."""
    rgb = LINE_AIM_RGB if aimed else LINE_RGB
    ink = struct.pack('4B', *(rgb + (alpha,)))
    if not stroke and fade is None:
        return png_rgba(4, 4, [ink * 4] * 4), 4, 4
    # 3 coloured texels per row. Supersample small sprites to keep steep
    # diagonals smooth when one dimension is stretched across the screen.
    scale = ((96 if fade else 160) // max(1, abs(stroke))) | 1
    size = abs(stroke) * scale if stroke else 96
    ramp = None
    if fade:
        # A fade is part of the cached sprite, never an opaque cover over the game.
        horizontal, reverse, span, low, high = fade
        ramp = []
        for i in xrange(size):
            u = min(1., (i + .5) * 32. / (size * span))
            level = low + (high - low) * u * u * (3. - 2. * u)
            ramp.append(ink[:3] + chr(int(round(alpha * level / 8.))))
        if reverse:
            ramp.reverse()
        if not stroke:
            if horizontal:
                return png_rgba(size, 4, [b''.join(ramp)] * 4), size, 4
            return png_rgba(4, size, [pixel * 4 for pixel in ramp]), 4, size
    radius = (3 * scale) // 2
    blank = ink[:3] + b'\x00'
    rows = []
    for y in xrange(size):
        x = y if stroke > 0 else size - 1 - y
        left, right = max(0, x - radius), min(size, x + radius + 1)
        paint = ramp[y] if ramp else ink
        rows.append(blank * left + paint * (right - left) + blank * (size - right))
    return png_rgba(size, size, rows), size, size


def line_layout(origin, x, y, sw, sh, width):
    """Yield each sprite's rectangle, shape and start/end distances along the line."""
    ox, oy = origin
    dx, dy = x - ox, y - oy
    # A target just in front of the camera may project thousands of screens away.
    t = 1.0
    if (x < 0 and dx < 0) or (x > sw and dx > 0):
        t = ((0.0 if dx < 0 else sw) - ox) / float(dx)
    if (y < 0 and dy < 0) or (y > sh and dy > 0):
        t = min(t, ((0.0 if dy < 0 else sh) - oy) / float(dy))
    dx, dy = dx * t, dy * t
    length = math.hypot(dx, dy)
    if t <= 0.0 or length < 1.0:
        return
    # A band 3 texels wide in an N x N square becomes 3 * span / N
    # pixels perpendicular to the diagonal of the on-screen rectangle.
    span = abs(dx * dy) / length
    if span < width:
        w, h = (width, abs(dy)) if abs(dx) < abs(dy) else (abs(dx), width)
        yield ox + (dx - w) * .5, oy + (dy - h) * .5, w, h, 0, 0., length
        return
    ideal = 3.0 * span / width
    parts = int(math.ceil(ideal / (LINE_TILE - 3)))
    # Very long, thin lines share a small sprite. Overlap the corners just
    # enough to avoid a break across the stroke at each join.
    pad = .5 * width / span if parts > 1 else 0.
    nominal = ideal / parts + (3 if parts > 1 else 0)
    step = 1 << max(0, int(nominal).bit_length() - 3)
    sprite = int(round(nominal / step)) * step
    if dx * dy < 0:
        sprite = -sprite
    for i in xrange(parts):
        a = max(0., float(i) / parts - pad)
        b = min(1., float(i + 1) / parts + pad)
        yield (ox + dx * (a if dx > 0 else b), oy + dy * (a if dy > 0 else b),
               abs(dx) * (b - a), abs(dy) * (b - a), sprite, a * length, b * length)


def clear_zone(cfg, sw, sh):
    """Crosshair centre in screen pixels and the outer radius of the fade."""
    if not cfg['fire_line_clear']:
        return None
    cx, cy = sw * .5, sh * .5
    try:
        x, y = BigWorld.player().guiSessionProvider.shared.crosshair.getPosition()
        if 0 < x < sw and 0 < y < sh:
            cx, cy = x, y
    except Exception:
        pass
    return cx, cy, line_radius(cfg) * sh / 1080.


def _zone_segments(origin, x, y, zone):
    """Split at the clear inner disc. Describe both sides from the gap outwards."""
    cx, cy, radius = zone
    ox, oy = origin
    dx, dy = x - ox, y - oy
    length = math.hypot(dx, dy)
    if length < 1.:
        return
    dx, dy = dx / length, dy / length
    # Distance along the line to the closest point, and perpendicular distance
    # to the reticle. Use screen pixels to keep the circle round on ultrawide.
    along = (cx - ox) * dx + (cy - oy) * dy
    across = abs((cx - ox) * dy - (cy - oy) * dx)
    outer = math.sqrt(max(0., radius * radius - across * across))
    if not outer or along + outer <= 0. or along - outer >= length:
        yield origin, x, y, None
        return
    core = radius * .6
    inner = math.sqrt(max(0., core * core - across * across))
    for sign, start, end in ((-1, along - length, along), (1, -along, length - along)):
        start = max(start, inner)
        if end > start:
            a = along + sign * start
            first = (ox + dx * a, oy + dy * a)
            last = origin if sign < 0 else (x, y)
            yield first, last[0], last[1], (start, across, outer, core, radius)


def counter_line(origin, x, y, sw, sh, width, zone):
    """Fade only the parts of the line inside the crosshair's outer circle."""
    segments = _zone_segments(origin, x, y, zone) if zone else ((origin, x, y, None),)
    for first, ex, ey, band in segments:
        for l, t, w, h, stroke, a, b in line_layout(first, ex, ey, sw, sh, width):
            fade = None
            if band:
                start, across, outer, core, radius = band
                near, far = start + a, start + b
                if near < outer:
                    # Quantise the gradient, not the endpoints. Small movements
                    # reuse the same PNG. A grazing line only fades partway.
                    span = max(1, min(32, int(round(32 * (outer-near) / (far-near)))))
                    low = int(round(8 * (math.hypot(near, across)-core) / (radius-core)))
                    high = min(8, int(round(8 * (math.hypot(far, across)-core) / (radius-core))))
                    if high <= 0:
                        continue
                    if low < 8:
                        horizontal = not stroke and abs(ex-first[0]) > abs(ey-first[1])
                        reverse = ex < first[0] if horizontal else ey < first[1]
                        fade = (horizontal, reverse, span, low, high)
            yield l, t, w, h, stroke, fade


def arrow_png(h, rgb, side):
    """A triangle h pixels high pointing to `side` ('left' or 'right') in rgb, outlined dark like
    the digits; (png, w, h)."""
    w = max(6, int(round(h * 0.6)))
    o = max(1, int(round(h / 16.0)))
    c = Canvas(w, h, (0, 0, 0, 0))
    mid = (h - 1) / 2.0
    for inset, rgba in ((0, (12, 12, 12, 230)), (o, tuple(rgb) + (255,))):
        for y in xrange(inset, h - inset):
            # the width of the triangle at this row: all of it in the middle, none at the ends
            reach = int(round((w - 2 * inset) * (1.0 - abs(y - mid) / (mid + 0.5 - inset))))
            if reach <= 0:
                continue
            if side == 'right':
                c.rect(inset, y, inset + reach, y + 1, rgba)
            else:
                c.rect(w - inset - reach, y, w - inset, y + 1, rgba)
    return c.png(), w, h


AIM_TOLERANCE = math.radians(0.6)  # the gun angles come packed (yaw 10 bits, pitch 6): slack
AIM_REACH = 3.0           # meters from the middle of the player's vehicle a gun line may pass


def aims_at(origin, direction, target, reach=AIM_REACH):
    """Whether a gun at `origin` pointing along `direction` (unit) points at a vehicle whose
    middle is `target`: the line passes within `reach` meters of it, with AIM_TOLERANCE more."""
    vx, vy, vz = target[0] - origin[0], target[1] - origin[1], target[2] - origin[2]
    dist = math.sqrt(vx * vx + vy * vy + vz * vz)
    if dist < 1.0:
        return True
    cos = (vx * direction[0] + vy * direction[1] + vz * direction[2]) / dist
    if cos <= 0.0:
        return False
    return math.acos(min(1.0, cos)) <= math.atan2(reach, dist) + AIM_TOLERANCE


def gun_line(vehicle):
    """(origin, unit direction) of a vehicle's gun as its model shows it (the angles the server
    sends of a spotted vehicle, Vehicle.gunAnglesPacked), None if not known."""
    model = vehicle.appearance.compoundModel
    # The animated node of a live model is 'Gun'. Some models expose only
    # the part named 'gun'. Never turn a missing node into an identity matrix.
    for name in ('Gun', 'gun'):
        try:
            node = model.node(name)
            if node is not None:
                m = Math.Matrix(node)
                break
        except Exception:
            continue
    else:
        return None
    d = m.applyToAxis(2)
    n = math.sqrt(d.x * d.x + d.y * d.y + d.z * d.z)
    if n < 1e-6:
        return None
    p = m.translation
    return (p.x, p.y, p.z), (d.x / n, d.y / n, d.z / n)


def bearing(view, point):
    """Radians from where the camera looks to the point, around the vertical: + to the right."""
    fx, fz = view.fwd[0], view.fwd[2]
    rx, rz = view.right[0], view.right[2]
    vx, vz = point[0] - view.pos[0], point[2] - view.pos[2]
    return math.atan2(vx * rx + vz * rz, vx * fx + vz * fz)


def turn_side(view, points, half):
    """None if one of the world points is within `half` clip units of the middle of the screen
    across (in front of the camera); else 'left' or 'right': the side the camera turns to the
    least to face one of them (behind it too). points must not be empty."""
    cx, cy, cz = view.pos
    rx, ry, rz = view.right
    fx, fy, fz = view.fwd
    best = None
    for p in points:
        vx, vy, vz = p[0] - cx, p[1] - cy, p[2] - cz
        across = vx * rx + vy * ry + vz * rz
        ahead = vx * fx + vy * fy + vz * fz
        if ahead > 0.0 and abs(across / ahead / view.tan_x) <= half:
            return None
        turn = math.atan2(across, ahead)
        if best is None or abs(turn) < abs(best):
            best = turn
    return 'right' if best >= 0.0 else 'left'
LIGHT_RGB = ((235, 60, 50), (250, 205, 40), (70, 230, 80))   # red, yellow, green
LIGHT_Z = 0.97


def _space_sections(data):
    """{magic: (offset, length)} of the sections of a BigWorld space.bin."""
    if data[:4] != b'BWTB':
        raise ValueError('not a space.bin')
    n = struct.unpack_from('<I', data, 20)[0]
    out = {}
    for i in xrange(n):
        magic, _, off, length = struct.unpack_from('<4sIQQ', data, 24 + i * 24)
        out[magic] = (off, length)
    return out


def _space_strings(data, off):
    """{key: string} of the BWST section: the names the other sections refer to."""
    size, count = struct.unpack_from('<II', data, off)
    blob = off + 8 + size * count
    blob += 4
    out = {}
    for i in xrange(count):
        key, at, length = struct.unpack_from('<III', data, off + 8 + i * size)
        out[key] = data[blob + at:blob + at + length]
    return out


def srt_extents(data):
    """(x0, y0, z0, x1, y1, z1) of a SpeedTree 6 file (.srt), None if it is not one."""
    if data is None or data[:6] != b'SRT 06' or len(data) < 44:
        return None
    e = struct.unpack_from('<6f', data, 20)
    if not (e[3] > e[0] and e[4] > e[1] and e[5] > e[2]):
        return None
    return e


def read_flora(space, srt):
    """[(x, z, radius, bottom, top)] of the leaves of every tree and bush of a map: the
    SpeedTree instances of its space.bin (SpTr: a matrix and the key of the .srt), each a
    vertical cylinder in its box (srt(path) gives the box of a .srt, or None); a tall tree only
    from SPOT_CROWN of its height up."""
    sections = _space_sections(space)
    names = _space_strings(space, sections[b'BWST'][0])
    off = sections[b'SpTr'][0]
    size, count = struct.unpack_from('<II', space, off)
    boxes = {}
    out = []
    sqrt = math.sqrt
    for i in xrange(count):
        p = off + 8 + i * size
        m = struct.unpack_from('<16f', space, p)
        key = struct.unpack_from('<I', space, p + 64)[0]
        e = boxes.get(key, _MISSING)
        if e is _MISSING:
            path = names.get(key)
            e = boxes[key] = srt(path) if path else None
        if e is None:
            continue
        sx = sqrt(m[0] * m[0] + m[1] * m[1] + m[2] * m[2])
        sy = sqrt(m[4] * m[4] + m[5] * m[5] + m[6] * m[6])
        sz = sqrt(m[8] * m[8] + m[9] * m[9] + m[10] * m[10])
        lx, lz = (e[0] + e[3]) * 0.5, (e[2] + e[5]) * 0.5
        x = m[12] + lx * m[0] + lz * m[8]
        z = m[14] + lx * m[2] + lz * m[10]
        r = 0.25 * ((e[3] - e[0]) * sx + (e[5] - e[2]) * sz) * SPOT_SHRINK
        y0, y1 = e[1] * sy, e[4] * sy
        if y1 - y0 > SPOT_TALL:
            y0 += (y1 - y0) * SPOT_CROWN
        out.append((x, z, r, m[13] + y0, m[13] + y1))
    return out


class Flora(object):
    """The leaves of a map's trees and bushes, filed in a grid of SPOT_CELL meters."""

    def __init__(self, items):
        self.items = items
        self.cells = {}
        floor, cell = math.floor, SPOT_CELL
        for k, (x, z, r, _, _) in enumerate(items):
            reach = r + SPOT_PAD
            for ix in xrange(int(floor((x - reach) / cell)), int(floor((x + reach) / cell)) + 1):
                for iz in xrange(int(floor((z - reach) / cell)),
                                 int(floor((z + reach) / cell)) + 1):
                    self.cells.setdefault((ix, iz), []).append(k)

    def near(self, a, b):
        """Indices of the foliage within SPOT_PAD of the line a-b (x, y, z), and some more."""
        dx, dz = b[0] - a[0], b[2] - a[2]
        n = int(math.sqrt(dx * dx + dz * dz) / (SPOT_CELL * 0.25)) + 1
        seen, out = set(), set()
        floor, cell, cells = math.floor, SPOT_CELL, self.cells
        for s in xrange(n + 1):
            t = float(s) / n
            key = (int(floor((a[0] + dx * t) / cell)), int(floor((a[2] + dz * t) / cell)))
            if key not in seen:
                seen.add(key)
                out.update(cells.get(key, ()))
        return out

    def leaves(self, a, b, ks):
        """[(t in, t out)]: where the line a-b (from 0 at a to 1 at b) is in the leaves of
        the foliage ks."""
        ax, ay, az = a
        dx, dy, dz = b[0] - ax, b[1] - ay, b[2] - az
        qa = dx * dx + dz * dz
        out = []
        if qa < 1e-9:
            return out
        items = self.items
        for k in ks:
            x, z, r, y0, y1 = items[k]
            fx, fz = ax - x, az - z
            qb = 2.0 * (dx * fx + dz * fz)
            qc = fx * fx + fz * fz - r * r
            disc = qb * qb - 4.0 * qa * qc
            if disc <= 0.0:
                continue
            root = math.sqrt(disc)
            t0 = max(0.0, (-qb - root) / (2.0 * qa))
            t1 = min(1.0, (-qb + root) / (2.0 * qa))
            if t0 >= t1:
                continue
            # the part of that where the line is between the bottom and the top of the leaves
            if abs(dy) > 1e-9:
                u0, u1 = (y0 - ay) / dy, (y1 - ay) / dy
                if u0 > u1:
                    u0, u1 = u1, u0
                t0, t1 = max(t0, u0), min(t1, u1)
            elif not y0 <= ay <= y1:
                continue
            if t0 < t1:
                out.append((t0, t1))
        return out


def spot_level(eye, points, camo, view_lo, view_hi, bush, flora, blocked):
    """2 if a vehicle with `camo` (its concealment at the shot) is seen at one of `points` from
    `eye` even by a view range of view_lo meters, 1 if by one of view_hi, else 0 (hidden).
    Each sight line not `blocked` gets `bush` of concealment for every tree or bush it goes
    through farther than SPOT_BUSH_RULE from the point; seen at range - (range - 50) * that."""
    level = 0
    ks = None
    for p in points:
        dx, dy, dz = p[0] - eye[0], p[1] - eye[1], p[2] - eye[2]
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        if dist > max(view_hi, VIS_MIN) or blocked(eye, p):
            continue
        if dist <= VIS_MIN:
            return 2
        hide = camo
        if flora is not None and bush > 0.0:
            if ks is None:
                ks = flora.near(eye, p)
            for _, t1 in flora.leaves(eye, p, ks):
                if (1.0 - t1) * dist >= SPOT_BUSH_RULE:
                    hide += bush
        hide = min(1.0, max(0.0, hide))
        if dist <= view_lo - (view_lo - VIS_MIN) * hide:
            return 2
        if dist <= view_hi - (view_hi - VIS_MIN) * hide:
            level = 1
    return level


def light_size(lamp):
    """(w, h) in pixels of the light with lamps `lamp` pixels wide."""
    pad = max(2, lamp // 4)
    return 3 * lamp + 4 * pad, lamp + 2 * pad


def light_png(lamp, lit):
    """The light: three lamps (red, yellow, green) in a dark box, the one of level `lit` on
    (2 red, 1 yellow, 0 green; None: all off); (png, w, h)."""
    pad = max(2, lamp // 4)
    w, h = light_size(lamp)
    c = Canvas(w, h, (0, 0, 0, 0))
    c.rect(1, 0, w - 1, h, (16, 16, 16, 210))
    c.rect(0, 1, w, h - 1, (16, 16, 16, 210))
    rr = lamp / 2.0
    for i, rgb in enumerate(LIGHT_RGB):
        on = lit is not None and 2 - i == lit
        color = tuple(rgb) + (255,) if on else (int(rgb[0] * 0.25), int(rgb[1] * 0.25),
                                                int(rgb[2] * 0.25), 255)
        x0 = pad + i * (lamp + pad)
        for y in xrange(lamp):
            half = math.sqrt(max(0.0, rr * rr - (y + 0.5 - rr) ** 2))
            c.rect(int(round(x0 + rr - half)), pad + y, int(round(x0 + rr + half)), pad + y + 1,
                   color)
    return c.png(), w, h


class SpotLight(object):
    """A light over the ammo panel: would a shot now get the player spotted by an enemy it
    can see? Above it, lines to spotted, live enemies in the line of fire (_in_line) and
    an optional count. The light and the lines are controlled separately
    (spot_light, fire_count). The lines keep their origin with the light off, and
    then nothing of the light is worked out. Red: yes, even by an enemy whose view range is only spot_view_min times the
    base of its turret; yellow: by one with spot_view_max times; green: by none of them.

    The rule (constants.VISIBILITY; the hangar's figures, items/utils.getInvisibility): an
    enemy with view range R sees the player at R - (R - 50) * C meters, nearer than 50 always,
    farther than 445 never; C is the concealment of the player's vehicle right after a shot
    (the hangar's "at shot" figure, stored when it is shown there; else from its type), plus
    spot_bush for every tree or bush on the sight line farther than 15 m from the player (a
    shot gives away the bushes nearer than that). The sight lines go from the enemy's eye to
    five points of the player's hull, unless terrain or a building is between; one seen is
    enough. The trees and bushes are those of the map's space.bin (read_flora), read once at
    the start of a battle. The enemy's crew and equipment and the concealment of a bush are
    not known to the client: they are the settings.
    Enemies are looked at one at a time, SPOT_SLICE a frame at most; rays are cast again only
    when the enemy or the player moved, or after SPOT_RECAST."""

    def __init__(self, owner):
        self.owner = owner
        self.flora = None         # Flora of the map, None: not read
        self.flora_map = None     # the map it is of
        self.found = {}           # enemy id -> (level, BigWorld.time(), key, cast time,
                                  # a clear line from the player's gun to it?)
        self.comp = None
        self.tex = {}             # level or None -> (texture, w, h)
        self.lit = _MISSING       # what the light shows now
        self.placed = None        # (lit, count, screen, place) the pictures were put for
        self.count_comp = None    # the number of enemies in the line of fire, over the light
        self.arrow_comp = None    # beside it: the side the nearest of them is to turn to
        self.line_comps = []      # lines to the enemies, kept for reuse
        self.line_state = None    # avoid touching the GUI for unmoved lines
        self.line_failed = False  # unsupported GUI: skip the lines until next battle
        self.count_center = None  # fixed line origin even while the number is hidden
        self.line_tex = {}        # (diagonal, opacity, aimed, fade) -> (texture, w, h)
        self.lines_on = False     # lines on the screen now: they are moved every frame
        self.arrow_tex = {}       # (side, colour, height) -> (texture, w, h)
        self.count_tex = {}       # (count, height) -> (texture, w, h)
        self.mode = None          # (light on, count on) the looks in self.found were made for

    def prepare(self, player):
        """At the start of a battle: the trees and bushes of the map, once a map."""
        try:
            geometry = player.arena.arenaType.geometryName
        except Exception:
            return
        if geometry == self.flora_map:
            return
        self.flora, self.flora_map = None, geometry
        started = time.clock()
        try:
            section = ResMgr.openSection('spaces/%s/space.bin' % geometry)
            space = section.asBinary if section is not None else None
            if not space:
                log('spot light: no space.bin of %s: bushes are not counted' % geometry)
                return

            def srt(path):
                sec = ResMgr.openSection(path)
                return srt_extents(sec.asBinary) if sec is not None else None
            items = read_flora(space, srt)
            space = None
            self.flora = Flora(items)
            log('spot light: %d trees and bushes of %s read in %.2f s'
                % (len(items), geometry, time.clock() - started))
        except Exception:
            log('spot light: the trees and bushes of %s could not be read' % geometry,
                traceback.format_exc())

    def clear(self):
        """Nothing shown, nothing known (the textures stay)."""
        self.found.clear()
        for c in [self.comp, self.count_comp, self.arrow_comp] + self.line_comps:
            if c is not None:
                c.visible = False
        self.lines_on = False
        self.line_state = None
        self.lit = _MISSING
        self.placed = None
        self.mode = None

    def destroy(self):
        """The end of a battle: the folder with the pictures is emptied."""
        for c in [self.comp, self.count_comp, self.arrow_comp] + self.line_comps:
            if c is not None:
                try:
                    GUI.delRoot(c)
                except Exception:
                    pass
        self.comp = self.count_comp = self.arrow_comp = None
        self.line_comps = []
        self.lines_on = False
        self.line_state = None
        self.line_failed = False
        self.arrow_tex.clear()
        self.line_tex.clear()
        self.found.clear()
        self.tex.clear()
        self.count_tex.clear()
        self.lit = _MISSING
        self.placed = None
        self.mode = None

    def _setting(self, key, lowest, highest):
        try:
            return min(max(float(self.owner.cfg[key]), lowest), highest)
        except (KeyError, TypeError, ValueError):
            return DEFAULTS[key]

    def camo(self, player):
        """Concealment of the player's vehicle right after a shot, as it moves or stands now."""
        moving = False
        try:
            moving = abs(player.getOwnVehicleSpeeds()[0]) > SPOT_SPEED
        except Exception:
            pass
        descr = player.vehicleTypeDescriptor
        stored = self.owner.cfg.get('_camo') or {}
        known = stored.get(str(descr.type.compactDescr))
        if known and len(known) == 4:
            return float(known[2 if moving else 3])
        misc = getattr(descr, 'miscAttrs', None) or {}
        base = descr.type.invisibility[0 if moving else 1] * misc.get('invisibilityFactor', 1.0)
        shot = misc.get('invisibilityFactorAtShot', descr.gun.invisibilityFactorAtShot)
        return base * shot

    @staticmethod
    def points(me):
        """Five points of the player's hull: front, back, left, right, top."""
        try:
            app = me.appearance
            hull = Math.Matrix(app.compoundModel.node('hull'))
            lo, hi = app.collisions.getBoundingBox(1)[:2]
            lo, hi = (lo[0], lo[1], lo[2]), (hi[0], hi[1], hi[2])
        except Exception:
            hull = Math.Matrix(me.matrix)
            lo, hi = FALLBACK_BOX
        cx, cy, cz = [(lo[k] + hi[k]) * 0.5 for k in xrange(3)]
        out = []
        V3 = Math.Vector3
        for x, y, z in ((cx, cy, hi[2]), (cx, cy, lo[2]), (lo[0], cy, cz), (hi[0], cy, cz),
                        (cx, hi[1], cz)):
            p = hull.applyPoint(V3(x, y, z))
            out.append((p.x, p.y, p.z))
        return out

    def frame(self, player, now, enemies, budget=SPOT_SLICE, light=True, count=True):
        """Refresh the count and light on their budget. Update visible lines every frame."""
        if light:
            self.prepare(player)      # turned on during a battle: the map is read now
        if (light, count) != self.mode:
            self.found.clear()        # made without what is wanted now
            self.mode = (light, count)
        my_id = getattr(player, 'playerVehicleID', None)
        me = BigWorld.entities.get(my_id) if my_id is not None else None
        for eid in list(self.found):
            if eid not in enemies:
                del self.found[eid]
        if me is not None and enemies and (light or count):
            self._work(player, me, enemies, now, budget, light, count)
        levels = [f[0] for f in self.found.values()]
        hits = [eid for eid, f in self.found.items() if f[4]]
        side, targets, alpha = None, [], 0
        if count and hits:
            # fire_area controls the turn arrow only. Lines also follow nearby targets.
            sw, sh = GUI.screenResolution()[:2]
            half = self._setting('fire_area', 0.0, 100000.0) * 0.5 * sh / 1080.0 / (sw * 0.5)
            view = View()
            points = []
            alpha = int(round(255 * opacity(self.owner.cfg, 'fire_line_alpha')))
            draw = alpha and not self.line_failed
            player_point = None
            if draw and self.owner.cfg['fire_line_aim'] and me is not None:
                try:
                    p = me.position
                    player_point = (p.x, p.y + 1.2, p.z)
                except Exception:
                    pass
            rear = {}
            for eid in hits:
                enemy = enemies[eid]
                try:
                    p = enemy.position
                    point = (p.x, p.y + 1.5, p.z)
                except Exception:
                    continue
                points.append(point)
                if not draw:
                    continue
                # A stationary enemy can turn its turret between visibility checks.
                aimed = player_point is not None and self._aimed_at_player(enemy, player_point)
                at = view.point(point)
                if at is None:
                    # Keep one rear line per side. Red wins even if a green one comes last.
                    edge = 1.0 if bearing(view, point) >= 0.0 else -1.0
                    rear[edge] = aimed or rear.get(edge, False)
                else:
                    targets.append((at[0], at[1], aimed))
            for edge, aimed in rear.iteritems():
                targets.append((edge, None, aimed))
            if points:
                side = turn_side(view, points, half)
        self._show(max(levels) if levels else None, len(hits), light, count, side)
        if targets or self.line_state is not None:
            try:
                self._show_lines(targets, alpha)
            except Exception:
                # A line component failure must not stop the counter or the frame loop.
                log('counter lines off for this battle', traceback.format_exc())
                self.line_failed = True
                self.lines_on = False
                self.line_state = None
                for c in self.line_comps:
                    try:
                        GUI.delRoot(c)
                    except Exception:
                        pass
                self.line_comps = []

    def _show_lines(self, targets, alpha):
        """Draw each line under the digits, red only while that enemy is aiming at us."""
        state = None
        used = 0
        if targets:
            sw, sh = GUI.screenResolution()[:2]
            origin = self.count_center
            lw = max(1.0, round(line_width(self.owner.cfg) * sh / 1080.0))
            zone = clear_zone(self.owner.cfg, sw, sh)
            state = (targets, alpha, lw, origin, sw, sh, zone)
            if self.line_state == state:
                return
            for px, py, aimed in targets:
                x = (px + 1.0) * 0.5 * sw
                y = origin[1] if py is None else (1.0 - py) * 0.5 * sh
                for left, top, w, h, stroke, fade in counter_line(origin, x, y, sw, sh, lw, zone):
                    tex = self._line_texture(stroke, alpha, aimed, fade)
                    if used == len(self.line_comps):
                        c = ThreatMarks._new_comp(tex)
                        self.line_comps.append(c)
                        try:
                            c.filterType = GUI.Simple.eFilterType.LINEAR
                        except (AttributeError, TypeError, ValueError):
                            pass  # keep the client's default filtering
                    c = self.line_comps[used]
                    used += 1
                    if c.textureName != tex:
                        c.textureName = tex
                    c.width, c.height = w, h
                    c.position = (left / sw * 2.0 - 1.0, 1.0 - top / sh * 2.0, LIGHT_Z + 0.001)
                    c.visible = True
        for c in self.line_comps[used:]:
            c.visible = False
        self.line_state = state
        self.lines_on = bool(used)

    @staticmethod
    def _aimed_at_player(enemy, player_point):
        """Use model direction only for a counted vehicle with a known direct aim."""
        try:
            if 'SPG' in getattr(enemy.typeDescriptor.type, 'tags', ()):
                return False
            line = gun_line(enemy)
            return line is not None and aims_at(line[0], line[1], player_point)
        except Exception:
            # The model can disappear before the visibility cache expires.
            return False

    def _work(self, player, me, enemies, now, budget, light=True, count=True):
        deadline = time.clock() + budget
        points = None
        camo = view_min = view_max = bush = None
        due = sorted(enemies, key=lambda eid: self.found[eid][1] if eid in self.found else -1e9)
        for eid in due:
            f = self.found.get(eid)
            if f is not None and now - f[1] < SPOT_PERIOD:
                break
            if time.clock() > deadline:
                break
            enemy = enemies[eid]
            if points is None:
                points = self.points(me)
                gun = _gun_point(me)
                camo = self.camo(player) if light else 0.0
                view_min = self._setting('spot_view_min', 0.5, 2.0)
                view_max = max(view_min, self._setting('spot_view_max', 0.5, 2.0))
                bush = self._setting('spot_bush', 0.0, 1.0)
            try:
                g = _gun_point(enemy)
                eye = (g[0], g[1] + SPOT_EYE, g[2])
                base = float(enemy.typeDescriptor.turret.circularVisionRadius)
            except Exception:
                self.found[eid] = (0, now, None, now, False)
                continue
            key = (eye, points + [gun], round(camo, 3))
            if (f is not None and f[2] is not None and now - f[3] < SPOT_RECAST
                    and not self._moved(f[2], key)):
                self.found[eid] = (f[0], now, f[2], f[3], f[4])
                continue
            hit = self._in_line(gun, enemy, me.id) if count else False
            level = 0
            if light:
                level = spot_level(eye, points, camo, min(VIS_MAX, base * view_min),
                                   min(VIS_MAX, base * view_max), bush, self.flora,
                                   self._blocked)
            if light and self.owner.cfg['debug'] and (f is None or f[0] != level):
                log('spot light: %s %.0f m away, view %.0f-%.0f m, camo at shot %.2f: %s'
                    % (getattr(getattr(enemy.typeDescriptor, 'type', None), 'name', eid),
                       math.sqrt(sum((eye[k] - points[4][k]) ** 2 for k in xrange(3))),
                       min(VIS_MAX, base * view_min), min(VIS_MAX, base * view_max), camo,
                       ('hidden', 'maybe', 'spotted')[level]))
            self.found[eid] = (level, now, key, now, hit)

    def _in_line(self, gun, enemy, my_id):
        """Whether a straight line from the player's gun reaches the middle of one of the
        enemy's parts (tracks, hull, turret, gun) past terrain, buildings and other vehicles:
        it can be shot at and hit now (the gun's angles and the shell's drop left aside).
        The other vehicles' collision models are asked for here and not kept (_occluders)."""
        corners = self.owner._corners(enemy)
        n = float(len(corners))
        center = tuple(sum(c[k] for c in corners) / n for k in xrange(3))
        radius = math.sqrt(max(sum((c[k] - center[k]) ** 2 for k in xrange(3))
                               for c in corners))
        others = _occluders(enemy.id, gun, center, radius, my_id)
        V3 = Math.Vector3
        a = V3(*gun)
        for k in xrange(0, len(corners), 8):
            part = corners[k:k + 8]
            p = tuple(sum(c[i] for c in part) / 8.0 for i in xrange(3))
            if self._blocked(gun, p):
                continue
            b = V3(*p)
            free = True
            for fn in others:
                try:
                    if fn(a, b):
                        free = False
                        break
                except Exception:
                    pass
            if free:
                return True
        return False

    @staticmethod
    def _moved(a, b):
        if abs(a[2] - b[2]) > 1e-3:
            return True
        for p, q in zip((a[0],) + tuple(a[1]), (b[0],) + tuple(b[1])):
            if abs(p[0] - q[0]) + abs(p[1] - q[1]) + abs(p[2] - q[2]) > SPOT_STILL:
                return True
        return False

    @staticmethod
    def _blocked(a, b):
        """Terrain or a building between a and b (the static scene, as shells meet it)."""
        try:
            V3 = Math.Vector3
            return BigWorld.collideSegment(BigWorld.player().spaceID, V3(*a), V3(*b),
                                           SCENE_FLAGS) is not None
        except Exception:
            return False

    def _picture(self, store, key, name, make):
        """(texture, w, h) of a picture kept in store under key, made by make() -> (png, w, h)."""
        got = store.get(key)
        if got is None:
            owner = self.owner
            png, w, h = make()
            with open(os.path.join(owner.cache_dir, name), 'wb') as f:
                f.write(png)
            tex = '%s/%s' % (owner.cache_vfs, name)
            try:
                ResMgr.purge(tex)
            except Exception:
                pass
            got = store[key] = (tex, w, h)
        return got

    def _show(self, lit, count=0, light=True, count_on=True, side=None):
        """Keep the count in the same position whether the light is visible or not."""
        owner = self.owner
        sw, sh = GUI.screenResolution()[:2]
        place = (lit, count, light, count_on, side, sw, sh, owner.cfg['fire_number'],
                 owner.cfg.get('spot_light_x'), owner.cfg.get('spot_light_y'))
        if place == self.placed:
            return        # as it is on the screen already: no calls into the engine
        k = sh / 1080.0
        w, h = light_size(max(8, int(round(LIGHT_LAMP * k))))
        x = sw * 0.5 + self._setting('spot_light_x', -5000.0, 5000.0) * k - w * 0.5
        bottom = sh - self._setting('spot_light_y', 0.0, 5000.0) * k
        if light:
            self._show_light(lit, x, bottom, sw, sh)
        elif self.comp is not None:
            self.comp.visible = False
        if count_on:
            self._show_count(count, x + w * 0.5, bottom - h - COUNT_GAP * k, sw, sh, k, side)
        else:
            for c in (self.count_comp, self.arrow_comp):
                if c is not None:
                    c.visible = False
        self.placed = place

    def _show_light(self, lit, x, bottom, sw, sh):
        """The light's picture, its left at pixel x and its bottom at pixel row `bottom`."""
        owner = self.owner
        got = self.tex.get(lit)
        if got is None:
            png, w, h = light_png(max(8, int(round(LIGHT_LAMP * sh / 1080.0))), lit)
            name = 'hm_light_%s_%d.png' % ('off' if lit is None else lit, os.getpid())
            with open(os.path.join(owner.cache_dir, name), 'wb') as f:
                f.write(png)
            tex = '%s/%s' % (owner.cache_vfs, name)
            try:
                ResMgr.purge(tex)
            except Exception:
                pass
            got = self.tex[lit] = (tex, w, h)
        tex, w, h = got
        c = self.comp
        if c is None:
            c = self.comp = ThreatMarks._new_comp(tex)
        elif lit != self.lit:
            c.textureName = tex
        self.lit = lit
        c.width, c.height = w, h
        c.position = (x / sw * 2.0 - 1.0, 1.0 - (bottom - h) / sh * 2.0, LIGHT_Z)
        c.visible = True

    def _line_texture(self, stroke=0, alpha=None, aimed=False, fade=None):
        if alpha is None:
            alpha = int(round(255 * opacity(self.owner.cfg, 'fire_line_alpha')))
        key = (stroke, alpha, aimed, fade)
        if key not in self.line_tex:
            suffix = '_%d%d_%d_%d%d' % fade if fade else ''
            name = 'hm_line_%d_%d_%d_%d%s.png' % (os.getpid(), stroke, alpha, aimed, suffix)
            self._picture(self.line_tex, key, name, lambda: line_png(stroke, alpha, aimed, fade))
        return self.line_tex[key][0]

    def _number_texture(self, count, k):
        height = count_height(k)
        return self._picture(
            self.count_tex, (count, height), 'hm_count_%d_%d_%d.png' % (count, height, os.getpid()),
            lambda: number_png(str(count), height, count_rgb(count)))

    def _arrow_texture(self, side, rgb, ch):
        name = 'hm_arrow_%s_%d_%d_%d.png' % (side, COUNT_RGB.index(rgb), ch, os.getpid())
        return self._picture(self.arrow_tex, (side, rgb, ch), name, lambda: arrow_png(ch, rgb, side))

    def _show_count(self, count, middle, bottom, sw, sh, k, side=None):
        """Keep the arrow and line origin fixed without loading hidden digits."""
        n = self.count_comp
        if self.owner.cfg['fire_number']:
            ctex, cw, ch = self._number_texture(count, k)
            if n is None:
                n = self.count_comp = ThreatMarks._new_comp(ctex)
            elif n.textureName != ctex:
                n.textureName = ctex
            n.width, n.height = cw, ch
            n.position = ((middle - cw * 0.5) / sw * 2.0 - 1.0, 1.0 - (bottom - ch) / sh * 2.0,
                          LIGHT_Z)
            n.visible = True
        else:
            if n is not None:
                n.visible = False
            cw, ch = number_metrics(str(count), count_height(k))[2:]
        self.count_center = (middle, bottom - ch * .5)
        a = self.arrow_comp
        if side is None:
            if a is not None:
                a.visible = False
            return
        rgb = count_rgb(count)
        atex, aw, ah = self._arrow_texture(side, rgb, ch)
        if a is None:
            a = self.arrow_comp = ThreatMarks._new_comp(atex)
        elif a.textureName != atex:
            a.textureName = atex
        a.width, a.height = aw, ah
        gap = ARROW_GAP * k
        left = middle + cw * 0.5 + gap if side == 'right' else middle - cw * 0.5 - gap - aw
        a.position = (left / sw * 2.0 - 1.0, 1.0 - (bottom - ah) / sh * 2.0, LIGHT_Z)
        a.visible = True


# ---- the mod ----

TEXTURE_WAIT = 0.12       # seconds before giving up on a background load
TEXTURE_LIMIT = 4         # bound outstanding requests even while changing targets rapidly
TEXTURE_RETRY = (2.0, 4.0)  # seconds until each of two recovery attempts per battle
TEXTURE_SLOW = 0.020      # report individual GUI binds this long when debugging
TICK_SLOW = 0.100         # distinguish work inside a callback from delayed delivery


def _texture_time(timestamp):
    """Local time in the format of python.log, down to milliseconds."""
    seconds, ms = divmod(int(round(timestamp * 1000)), 1000)
    return '%s.%03d' % (time.strftime('%H:%M:%S', time.localtime(seconds)), ms)


class TextureRequest(object):
    """Only the loader sees the callback. No reference to a vehicle, GUI or battle.
    Keep the resource list alive until the game thread binds the texture."""

    def __init__(self):
        self.done = self.retired = False
        self.resources = None

    def loaded(self, resources):
        if not self.retired:
            self.resources = resources
        self.done = True

class Heatmap(object):
    def __init__(self):
        self.root = _game_root()
        self.cfg = _load_config(self.root)
        # (label, grid_w, grid_h, min_cell_px, slice_ms or None, updates_per_sec, quality)
        self.res = resolution(self.cfg)
        self.res_mods = _res_mods_dir(self.root)
        self.cache_vfs = 'mods/%s_cache' % MOD_ID
        self.cache_dir = (os.path.join(self.res_mods, 'mods', MOD_ID + '_cache')
                          if self.res_mods else None)
        self.files = []           # PNGs written and not yet removed, oldest first
        self._loading = {}        # filename -> TextureRequest, including cancelled reads
        self._bg_failed = False
        self._bg_tries = 0
        self._bg_retry_at = 0.0
        self._bg_maps = 0
        self._warmup = None
        self._icons = []
        self.cache_ready = self._prepare_cache()
        self.comp = None
        self.counter = 0
        self.tick_cb = None
        self.in_battle = False
        self.target = None
        self.seen = 0.0           # when the crosshair was last on the target
        self.job = None           # generator of the pass in progress
        self.deadline = 0.0       # time.clock() at which the pass yields the frame
        self.next_pass = 0.0
        self.last_key = None      # (scene, full grid?, level, seconds it took) of the last
                                  # finished pass
        self.last_look = None     # (target id, time, scene) when the next pass was last chosen
        self.mark_comp = None     # the picture of the mark
        self.mode_comp = None
        self.mode_textures = {}
        self.published_mode = None
        self._mark_tex = None
        self.projector = None     # 3D or auto controller, only during a battle
        self.mark_uv = None       # where the mark is in the target's box: shares of it, from
                                  # the left and from the top
        self.mark_disp = 0.0      # the dispersion angle the mark was found for
        self.grid = None          # the grid on screen, for finding the mark again: (codes,
                                  # gw, gh, left, top, cw, ch, box, cells per unit of dispersion)
        self.job_scene = None     # the scene the pass in progress was begun for
        self.job_fine = False     # ... and whether it refines (level > 0)
        self.pic = None           # (target id, (left, top, w, h) in clip coords, target box
                                  # then, the mark's place in clip coords then or None)
        self.pic_sig = None       # (w, h, rows) of the picture in the texture
        self.cur_box = None
        self.probes = CoverProbes()   # the open armor of the map on the screen, for cover
        self.scene_cover = SceneCover()
        self.silhouette = None    # where the last pass found its target (Silhouette)
        self.sil_notes = {}       # what the silhouette did in the passes of the battle: count
        self.cover_drops = 0      # maps dropped because their target went behind cover
        self.palette = self._make_palette()
        self.use_game_rules = True
        self.errors = 0
        self.logged = set()
        self.cover_failed = False     # the scene ray raised: no cover test for this battle
        self.passes = 0
        self.pass_start = 0.0     # BigWorld.time() the pass in progress began at
        # seconds of work per cell, smoothed over the passes
        self.cost = self._stored('_cell_cost_us', 1e-6, DEFAULT_CELL_COST)
        self.cost_dirty = False   # ... measured in this battle, to be stored after it
        self.frame_dirty = False  # ... and so was idle_dt
        # seconds between frames when the mod does nothing: what the game runs at
        self.idle_dt = self._stored('_frame_ms', 1e-3, DEFAULT_IDLE_FRAME)
        # seconds of a frame that are not the mod's while a pass runs (None: not known yet);
        # less than idle_dt when the game waits for the video card or a frame limit
        self.base_dt = None
        self.mod_time = 0.0       # seconds the mod took in the last frame
        self.last_frame = None
        self._tick_due = None
        self.measured = {}        # see render_panel
        self.report = 0           # passes the open panel still wants to show the numbers of
        self.panel = Panel(self)
        self.secondaries = {}     # entity id -> SecondaryOverlay
        self._sec_robin = 0       # round-robin index for time-slicing among secondaries
        self.xrays = {}           # entity id -> XrayOverlay (enemies behind walls)
        self._xray_robin = 0
        self._xray_side_first = False
        self._xray_first = False
        self._background_busy = False
        self._map_written = False
        self._texture_peak = self._texture_load = 0.0
        self._map_advanced = False
        self._background_wait = 0
        self.frame_no = 0
        self._primary_seen = None   # (id, corners, box, view) of the target this frame
        self._scan = {}             # targets on the screen, found once a frame (_on_screen)
        self._scan_no = -1
        self._frame_corners = None
        self._walls = {}            # entity id -> (time, behind a wall?)
        self._rough = {}            # entity id -> (time, lo, hi): its box in its own frame
        self.prof = None            # debug: [since, frames, seconds per part, most a frame]
        self.threats = ThreatMarks(self)
        self.front = OwnFront(self)
        self.battle_start = 0.0
        self.drums = {}             # enemy id -> Drum (None: no clip) for the battle
        self.spot = SpotLight(self)
        log('v%s loaded; cache=%s' % (__version__, self.cache_dir))

    # ---- files ----

    def _prepare_cache(self):
        """True if the picture folder was there when the game started."""
        if not self.cache_dir:
            log('no res_mods folder in paths.xml: nowhere to put the picture')
            return False
        try:
            if not os.path.isdir(self.cache_dir):
                os.makedirs(self.cache_dir)
                log('created %s: restart the game once to see the heatmap' % self.cache_dir)
                return False
            self._clean_cache()
        except Exception:
            log('cache folder failed', traceback.format_exc())
            return False
        return True

    def _clean_cache(self):
        self.files = []
        self._reap_loads()
        if not self.cache_dir or not os.path.isdir(self.cache_dir):
            return
        for f in os.listdir(self.cache_dir):
            if f not in self._loading and f.startswith('hm_') and f.endswith(('.png', '.dds')):
                try:
                    os.remove(os.path.join(self.cache_dir, f))
                except OSError:
                    pass

    def _icon_textures(self):
        """Only the fixed, frequently reused icons. Unattached components keep engine
        textures resident across counter changes and repeated sightings until battle end."""
        if self.cfg['auto_label'] and self.cfg['render_mode'] == 'auto':
            for mode in ('2D', '3D', '3D+'):
                tex = self._mode_texture(mode)
                if tex:
                    yield tex
        if self.cfg['fire_count']:
            k = GUI.screenResolution()[1] / 1080.0
            if self.cfg['fire_line_alpha']:
                yield self.spot._line_texture()
                if self.cfg['fire_line_aim']:
                    yield self.spot._line_texture(aimed=True)
            h = number_metrics('1', count_height(k))[3]
            for count in (1, COUNT_MANY):
                for side in ('left', 'right'):
                    yield self.spot._arrow_texture(side, count_rgb(count), h)[0]
            if self.cfg['fire_number']:
                for count in (1, 2, 3, 4, 5):
                    yield self.spot._number_texture(count, k)[0]
        if self.cfg['best_point']:
            yield self._mark_texture()
        if self.cfg['threat_marks']:
            for level in THREAT_LEVELS:
                yield self.threats._texture(level)
        if self.cfg['clip_marks']:
            for n in (3, 4, 2, 1, 5, 6):
                for kind in ('drum', 'autoreload'):
                    yield self.threats._clip_texture((kind, n, True))[0]
        # Warm the common diagonal sprites only while the scene is idle.
        if self.cfg['fire_count'] and self.cfg['fire_line_alpha']:
            for size in (32, 48, 64, 80, 16, 24, 96, 112, 128, 40, 56, 20, 28,
                         12, 14, 10, 8, 7, 6, 5, 4, 3, 160, 192, 224, 256):
                for aimed in (False, True):
                    if aimed and not self.cfg['fire_line_aim']:
                        continue
                    yield self.spot._line_texture(size, aimed=aimed)
                    yield self.spot._line_texture(-size, aimed=aimed)

    def _warm_icon(self):
        try:
            self._icons.append(GUI.Simple(next(self._warmup)))
        except StopIteration:
            self._warmup = None
        except Exception:
            self._warmup = None
            log('icon warmup skipped', traceback.format_exc())

    def _reap_loads(self):
        """Only unlink abandoned pictures once the engine has finished reading them."""
        for name, request in self._loading.items():
            if request.retired and request.done:
                del self._loading[name]
                try:
                    os.remove(os.path.join(self.cache_dir, name))
                except OSError:
                    pass

    def _pause_preloads(self, reason):
        self._bg_failed = True
        if self._bg_tries < len(TEXTURE_RETRY):
            delay = TEXTURE_RETRY[self._bg_tries]
            self._bg_retry_at = time.clock() + delay
            retry = 'retry after %.0f s and an empty queue' % delay
        else:
            retry = 'no more retries this battle'
        log('texture preload: %s, using direct loading, %s' % (reason, retry))

    def _display_map(self, overlay, prefix, png, keep):
        """Preload a unique file without blocking a frame. Only the original job may
        attach it, so switching targets, hiding and leaving battle cancel publication."""
        loader = getattr(BigWorld, 'loadResourceListBG', None) if self.cfg['async_maps'] else None
        if self._loading:
            self._reap_loads()
        until = time.clock() + TEXTURE_WAIT
        while loader and not self._bg_failed and len(self._loading) >= TEXTURE_LIMIT:
            if time.clock() >= until:
                # All slots could be abandoned requests with no callback.
                self._pause_preloads('queue stalled')
                break
            yield
            self._reap_loads()
        self._map_written = True
        started = time.clock()
        files = overlay.files
        self.counter += 1
        name = 'hm_%s%d_%d%s' % (prefix, os.getpid(), self.counter, MAP_EXT[0])
        with open(os.path.join(self.cache_dir, name), 'wb') as f:
            f.write(png)
        tex = '%s/%s' % (self.cache_vfs, name)
        try:
            ResMgr.purge(tex)
        except Exception:
            pass
        # Test recovery with one real picture. Keep the others on the direct path
        # until this job succeeds. A missing callback keeps the queue nonempty.
        retry = (self._bg_failed and self._bg_tries < len(TEXTURE_RETRY)
                 and not self._loading and started >= self._bg_retry_at)
        preloaded = False
        if loader and (not self._bg_failed or retry):
            if retry:
                # Count even cancelled probes. A late callback only frees a slot.
                self._bg_tries += 1
                if self._bg_tries < len(TEXTURE_RETRY):
                    self._bg_retry_at = started + TEXTURE_RETRY[self._bg_tries]
            request = TextureRequest()
            self._loading[name] = request
            try:
                error = None
                try:
                    loader([tex], request.loaded)
                except Exception as exc:
                    error = type(exc).__name__
                    request.done = True
                queued = time.clock()
                while not request.done and time.clock() - queued < TEXTURE_WAIT:
                    yield
                # Exclude idle frames from the main-thread cost.
                started += time.clock() - queued
                if request.resources is None or getattr(request.resources, 'failedIDs', ()):
                    if retry or not self._bg_failed:
                        reason = error or ('timeout' if not request.done else 'resource rejected')
                        self._pause_preloads('%s, %s' % (name, reason))
                    if not request.done:
                        # Do not bind or unlink a file the loader might still be reading.
                        for _ in self._display_map(overlay, prefix, png, keep):
                            yield
                        return
                else:
                    preloaded = True
                    self._bg_maps += 1
                    if retry:
                        self._bg_failed = False
                        log('texture preload restored on attempt %d: %s' % (self._bg_tries, name))
                del self._loading[name]
            finally:
                # A cancelled generator must never retain an engine resource after battle.
                if name in self._loading:
                    request.retired = True
                    request.resources = None
        self._map_written = True
        files.append(name)
        while len(files) > keep:
            try:
                os.remove(os.path.join(self.cache_dir, files.pop(0)))
            except OSError:
                pass
        creating = overlay.comp is None
        loading = time.clock()
        overlay._component(tex)
        done = time.clock()
        if done - started > self._texture_peak:
            self._texture_peak, self._texture_load = done - started, done - loading
        elapsed = done - loading
        if elapsed >= TEXTURE_SLOW and self.cfg['debug']:
            end = time.time()
            log('slow texture bind: %s-%s, %.2f ms, frame %d, %s %s %s, %s (%d bytes)'
                % (_texture_time(end - elapsed), _texture_time(end), elapsed * 1e3,
                   self.frame_no, {'': 'primary', 's': 'secondary', 'xr': 'xray'}.get(prefix, prefix),
                   'create' if creating else 'replace', 'preloaded' if preloaded else 'direct',
                   name, len(png)))

    # ---- picture ----

    def _make_palette(self, opacity=None, colors=None):
        """RGBA of every cell code; codes COVERED+ are the dimmed ones, GRAD_BASE+ the gradient.
        opacity: the share of see-through the colours get, None: the setting's one."""
        share = self.cfg['alpha'] if opacity is None else opacity
        alpha = max(0.0, min(1.0, float(share))) * 255
        try:
            dim = max(0.0, min(1.0, float(self.cfg['covered_alpha'])))
        except (TypeError, ValueError):
            dim = 0.0
        if colors is None:
            colors = self.cfg['colors']
        pen_rgb = _rgb(colors.get('pen'), _rgb(DEFAULTS['colors']['pen'], (0, 255, 0)))
        mar_rgb = _rgb(colors.get('marginal'), _rgb(DEFAULTS['colors']['marginal'], (255, 255, 0)))
        nop_rgb = _rgb(colors.get('no_pen'), _rgb(DEFAULTS['colors']['no_pen'], (255, 0, 0)))
        trans = b'\x00\x00\x00\x00'
        pal = [trans] * 256
        for share in (1.0, dim):
            offset = 0 if share == 1.0 else COVERED
            a = int(alpha * share)
            for idx, key in enumerate(COLOR_KEYS):
                if key is None:
                    pal[offset + idx] = trans
                else:
                    r, g, b = _rgb(colors.get(key), _rgb(DEFAULTS['colors'][key], (255, 0, 255)))
                    pal[offset + idx] = struct.pack('4B', r, g, b, a)
            # gradient: PEN color -> MARGINAL color -> NO_PEN color
            for step in xrange(GRAD_COUNT):
                t = step / float(GRAD_COUNT - 1) if GRAD_COUNT > 1 else 0.5
                if t <= 0.5:
                    s = t * 2.0
                    r = int(pen_rgb[0] + (mar_rgb[0] - pen_rgb[0]) * s + 0.5)
                    g = int(pen_rgb[1] + (mar_rgb[1] - pen_rgb[1]) * s + 0.5)
                    b = int(pen_rgb[2] + (mar_rgb[2] - pen_rgb[2]) * s + 0.5)
                else:
                    s = (t - 0.5) * 2.0
                    r = int(mar_rgb[0] + (nop_rgb[0] - mar_rgb[0]) * s + 0.5)
                    g = int(mar_rgb[1] + (nop_rgb[1] - mar_rgb[1]) * s + 0.5)
                    b = int(mar_rgb[2] + (nop_rgb[2] - mar_rgb[2]) * s + 0.5)
                pal[offset + GRAD_BASE + step] = struct.pack('4B', r, g, b, a)
        pal[SEAM] = struct.pack('4B', 20, 24, 30, int(min(220, alpha * 1.7)))
        return pal

    def _rows(self, codes, gw, gh):
        """The grid as PNG rows, a pixel per cell."""
        pal = self.palette
        return [b''.join([pal[c] for c in codes[j * gw:(j + 1) * gw]]) for j in xrange(gh)]

    def _projection_colours(self):
        """Use the brighter endpoints for the whole gradient, preserving custom RGBs."""
        colors = dict(self.cfg['colors'])
        for key, bright in DECAL_COLORS.iteritems():
            default = _rgb(DEFAULTS['colors'][key], None)
            if _rgb(colors.get(key), default) == default:
                colors[key] = bright
        self.projector.colours = self._make_palette(opacity=1.0, colors=colors)

    def _component(self, tex):
        c = self.comp
        if c is not None:
            c.textureName = tex
            return c
        S = GUI.Simple
        c = self.comp = S(tex)
        c.materialFX = S.eMaterialFX.BLEND
        c.widthMode = c.heightMode = S.eSizeMode.PIXEL
        c.horizontalPositionMode = c.verticalPositionMode = S.ePositionMode.CLIP
        c.horizontalAnchor = S.eHAnchor.LEFT
        c.verticalAnchor = S.eVAnchor.TOP
        try:
            # a pixel of the picture is a cell: draw it as a square, not blended with the next
            c.filterType = S.eFilterType.POINT
        except Exception:
            log('no point texture filter: the cells are blended')
        c.visible = False
        GUI.addRoot(c)
        return c

    def _render_cells(self, overlay, target, surface, codes, gw, gh, out):
        """One pass for both renderers, also on low-resolution side targets.
        Only the sparse screen mask participates in the GUI texture cache."""
        primary = overlay is self
        p = overlay.projector
        screen, palette = codes, self.palette
        images = {}
        if surface is not None:
            try:
                for _ in surface.textures(codes, p.colours, png_rgba, images, gw):
                    if time.clock() >= overlay.deadline:
                        yield
            except Exception as error:
                if not p.auto:
                    self._projection_failed()
                    return
                p.unavailable(target.id, error)
                surface = None
                images = {}
            if surface is not None:
                screen = surface.patches(codes) if p.auto else None
        png = sig = None
        if screen is not None and palette is not None and any(screen):
            sig = (gw, gh, bytes(screen), id(palette))
            if sig != overlay.pic_sig or overlay.comp is None:
                rows = []
                for _ in map_steps(screen, gw, gh, palette, rows):
                    if time.clock() >= overlay.deadline:
                        yield
                png = rows[0]
                for _ in self._display_map(overlay, '' if primary else 's', png, 3):
                    yield
        # The previous decals remain attached while a screen texture loads.
        # Publish both layers together, without yielding between them.
        if surface is not None:
            try:
                if images:
                    p.show(target, images)
                    self._map_written = True
                else:
                    p.clear()
            except Exception as error:
                if not p.auto:
                    self._projection_failed()
                else:
                    p.unavailable(target.id, error)
                    overlay._hide()
                    overlay.pic = overlay.pic_sig = overlay.last_key = None
                    overlay.next_pass = 0.
                return
            if self.cfg['debug'] and images and p.updates % 60 == 1:
                log('3D grid: %s %dx%d, parts %s, screen cells %d, primary %s' %
                    (target.id, gw, gh, sorted(images), len(surface.gaps) if p.auto else 0,
                     primary))
        overlay.pic_sig = sig
        out.append(png)

    def _publish(self, target, codes, gw, gh, rect, box, mark=None, png=None):
        """Show a finished grid; rect is its place in clip coordinates when the pass began,
        mark the point to aim at, in the same coordinates; png: the grid encoded already."""
        if not any(codes):
            self.pic = None
            self._hide()
            return
        p = self.projector
        mode = None
        if p is not None and p.auto:
            mode = ('3D+' if self.pic_sig else '3D') if p.layers else '2D'
            if self.cfg['debug'] and mode != self.published_mode:
                flat = gw * gh - self.pic_sig[2].count(b'\x00') if self.pic_sig else 0
                log('auto map: %s for %s (parts %s, screen cells %d)' %
                    (mode, target.id, sorted(p.layers), flat))
        self.published_mode = mode
        self.pic = (target.id, rect, box, mark)
        self._place(self.cur_box or box)

    def _place(self, box):
        """Put the picture where the target's box is now: it was made for the box of self.pic."""
        c = self.comp
        if self.pic is None or (c is None and self.projector is None):
            return
        _, (left, top, w, h), then, mark = self.pic
        tw, th = then[2] - then[0], then[3] - then[1]
        if tw <= 0.0 or th <= 0.0:
            return
        kx, ky = (box[2] - box[0]) / tw, (box[3] - box[1]) / th
        x = box[0] + (left - then[0]) * kx
        y = box[3] + (top - then[3]) * ky
        sw, sh = GUI.screenResolution()[:2]
        if c is not None and self.pic_sig is not None:
            c.position = (x, y, 1.0)
            c.width, c.height = w * kx * 0.5 * sw, h * ky * 0.5 * sh
            c.visible = True
        elif c is not None:
            c.visible = False
        if self.published_mode is not None and self.cfg['auto_label']:
            self._place_mode(box, sw, sh)
        elif self.mode_comp is not None:
            self.mode_comp.visible = False
        if mark is None:
            self._hide_mark()
        else:
            m = self._mark_component()
            # the picture hangs by its top left corner: half its size back from the point
            m.position = (box[0] + (mark[0] - then[0]) * kx - MARK_SIZE / sw,
                          box[3] + (mark[1] - then[3]) * ky + MARK_SIZE / sh, MARK_Z)
            m.visible = True

    def _mode_texture(self, mode):
        if mode not in self.mode_textures:
            font = self.panel.font()
            if font is None:
                return None
            canvas = Canvas(32, 20, (16, 20, 25, 205))
            colour = (97, 234, 207) if mode.startswith('3D') else (246, 216, 144)
            canvas.text(font, (32 - font.width(mode)) // 2, (20 - font.height) // 2,
                        mode, colour)
            name = 'hm_mode_%s_%d.png' % (mode, os.getpid())
            with open(os.path.join(self.cache_dir, name), 'wb') as f:
                f.write(canvas.png())
            self.mode_textures[mode] = '%s/%s' % (self.cache_vfs, name)
        return self.mode_textures[mode]

    def _place_mode(self, box, sw, sh):
        """Auto only. Label the published picture, not an unfinished pass."""
        try:
            tex = self._mode_texture(self.published_mode)
            if tex is None:
                return
            c = self.mode_comp
            if c is None:
                S = GUI.Simple
                c = S(tex)
                c.materialFX = S.eMaterialFX.BLEND
                c.widthMode = c.heightMode = S.eSizeMode.PIXEL
                c.horizontalPositionMode = c.verticalPositionMode = S.ePositionMode.CLIP
                c.horizontalAnchor = S.eHAnchor.LEFT
                c.verticalAnchor = S.eVAnchor.TOP
                c.width, c.height = 32, 20
                GUI.addRoot(c)
                self.mode_comp = c
            elif c.textureName != tex:
                c.textureName = tex
            c.position = (max(-.99, min(1. - 72. / sw, box[0] - 72. / sw)),
                          min(.99, max(-1. + 48. / sh, box[3])), MARK_Z)
            c.visible = True
        except Exception:
            if 'mode-label' not in self.logged:
                self.logged.add('mode-label')
                log('auto label unavailable', traceback.format_exc())

    def _mark_texture(self):
        if self._mark_tex is None:
            name = 'hm_mark_%d.png' % os.getpid()
            with open(os.path.join(self.cache_dir, name), 'wb') as f:
                f.write(mark_png())
            self._mark_tex = '%s/%s' % (self.cache_vfs, name)
            try:
                ResMgr.purge(self._mark_tex)
            except Exception:
                pass
        return self._mark_tex

    def _mark_component(self):
        m = self.mark_comp
        if m is None:
            S = GUI.Simple
            m = self.mark_comp = S(self._mark_texture())
            m.materialFX = S.eMaterialFX.BLEND
            m.widthMode = m.heightMode = S.eSizeMode.PIXEL
            m.horizontalPositionMode = m.verticalPositionMode = S.ePositionMode.CLIP
            m.horizontalAnchor = S.eHAnchor.LEFT
            m.verticalAnchor = S.eVAnchor.TOP
            m.width = m.height = MARK_SIZE
            m.visible = False
            GUI.addRoot(m)
            try:
                GUI.reSort()
            except Exception:
                pass
        return m

    def _hide_mark(self):
        if self.mark_comp is not None:
            self.mark_comp.visible = False

    def _hide(self, keep_decals=False):
        self.published_mode = None
        if self.mode_comp is not None:
            self.mode_comp.visible = False
        if not keep_decals and self.projector is not None and self.projector.target_id is not None:
            self.projector.clear()
            self.last_key = self.pic = None
            self.next_pass = 0.0
        if self.comp is not None:
            self.comp.visible = False
        self._hide_mark()

    def _check_cover(self):
        """Auto needs the same cover policy for grid cells and between-frame checks."""
        return not self.cover_failed and (self.cfg['hide_covered'] or
                                          (self.projector is not None and self.projector.auto))

    def _covered(self, target, view):
        """Whether the armor the map shows open has gone behind cover (CoverProbes)."""
        if not self.probes.points or not self._check_cover():
            return False
        try:
            return self.probes.covered(target, view.pos, self.scene_cover)
        except Exception:
            self.probes.clear()
            self.cover_failed = True
            log('cover check failed, the map shows through cover', traceback.format_exc())
            return False

    def _drop(self):
        """No target: nothing on screen, no pass running."""
        self.target = None
        self.job = None
        self.pic = None
        self.last_key = None
        self.grid = self.mark_uv = None
        self.silhouette = None
        self.probes.clear()
        self._hide()

    def _drop_secondaries(self):
        """Remove all secondary overlays."""
        for ov in self.secondaries.values():
            ov.destroy()
        self.secondaries.clear()
        self._sec_robin = 0

    def _drop_xrays(self):
        """Remove all xray overlays."""
        for ov in self.xrays.values():
            ov.destroy()
        self.xrays.clear()
        self._walls.clear()
        self._xray_robin = 0

    def _xray_active(self):
        """True if xray silhouettes should be drawn this frame."""
        mode = self.cfg.get('xray', 'off')
        if mode == 'off':
            return False
        if mode == 'always':
            return True
        if mode == 'key':
            code = _xray_key_code(self.cfg)
            return code is not None and BigWorld.isKeyDown(code)
        return False

    def _hidden_enemies(self, player):
        """Entity IDs with (entity, corners, box, view) for enemies behind walls. Whether one
        is behind a wall is looked at again after WALL_PERIOD, not every frame."""
        primary_id = self.target.id if self.target is not None else None
        scan = self._on_screen(player)
        now = BigWorld.time()
        walls = self._walls
        for eid in list(walls):
            if eid not in scan:
                del walls[eid]
        result = {}
        for eid, item in scan.items():
            # A fully covered primary has no heatmap. Keep its silhouette
            # eligible until any part of the coloured map is visible again.
            if eid == primary_id and (self.pic is not None or self.last_key is None):
                continue
            ov = self.secondaries.get(eid)
            if (ov is not None and ov.projector is not None and
                    (ov.pic is not None or ov.projector.layers)):
                continue  # a visible fragment overrides a coarse wall test
            entity, view = item[0], item[3]
            # skip allies: xray is for enemies only
            try:
                if entity.publicInfo['team'] == player.team:
                    continue
            except Exception:
                continue
            if not self._behind_wall(eid, entity, view, now):
                continue
            result[eid] = item
            if len(result) >= XRAY_MAX:
                break
        return result

    def _frame_xrays(self, player, now):
        """Manage xray overlays; returns True if any are active."""
        hidden = self._hidden_enemies(player)
        # remove stale overlays
        for tid in list(self.xrays):
            if tid not in hidden:
                self.xrays[tid].destroy()
                del self.xrays[tid]
        # create new overlays
        for tid in hidden:
            if tid not in self.xrays:
                self.xrays[tid] = XrayOverlay(self)
        if not self.xrays:
            self._xray_robin = 0
            return False
        # update positions of existing silhouettes
        for tid, (entity, corners, box, view) in hidden.items():
            ov = self.xrays[tid]
            ov.cur_box = box
            if ov.pic is not None and ov.pic[0] == tid:
                ov._place(box)
            else:
                ov._hide()
        # Alternate first choice so a long fine silhouette cannot starve the coarse ones.
        focus, best = None, None
        for tid, item in hidden.items():
            off = self._off_crosshair(item[2])
            if best is None or off < best:
                focus, best = tid, off
        others = sorted(t for t in self.xrays if t != focus and t in hidden)
        jobs = [(focus, XRAY_FOCUS_CELLS)]
        if others:
            tid = others[self._xray_robin % len(others)]
            jobs.append((tid, XRAY_GW * XRAY_GH))
            if self._xray_side_first:
                jobs.reverse()
        for tid, budget in jobs:
            deadline = self._map_deadline(XRAY_SLICE_SHARE)
            if deadline is None:
                break
            if tid != focus:
                self._xray_robin += 1
            if self._xray_step(self.xrays[tid], hidden[tid], now, budget, deadline):
                self._xray_side_first = tid == focus
        return True

    def _xray_step(self, ov, item, now, budget, deadline):
        """Start a silhouette when it is due, then advance it up to the shared deadline."""
        entity, corners, box, view = item
        if ov.job is None and now >= ov.next_pass:
            ov.next_pass = now + 1.0 / XRAY_RATE
            ov.start(entity, budget, box, corners, view, self.res[3])
        if ov.job is not None:
            self._map_advanced = True
            ov.deadline = deadline
            try:
                next(ov.job)
            except StopIteration:
                ov.job = None
            except Exception:
                ov.job = None
            return True
        return False

    # ---- target ----

    def _can_aim(self, player):
        if not isinstance(player, PlayerAvatar) or not getattr(player, 'isVehicleAlive', False):
            return False
        handler = getattr(player, 'inputHandler', None)
        if handler is None or not getattr(handler, 'isGuiVisible', True):
            return False
        return handler.ctrlModeName in self.cfg['modes']

    def _is_target(self, entity, player):
        """A live, started enemy vehicle (or ally, if configured) with a collision model."""
        if entity is None or entity.__class__.__name__ != 'Vehicle':
            return False
        try:
            if not getattr(entity, 'isStarted', True) or not entity.isAlive():
                return False
            if entity.id == getattr(player, 'playerVehicleID', None):
                return False
            appearance = entity.appearance
            if appearance is None or appearance.collisions is None:
                return False
            return bool(self.cfg['show_allies'] or entity.publicInfo['team'] != player.team)
        except Exception:
            # a vehicle that is just leaving the world
            return False

    def _pick_target(self, player, now):
        """The vehicle the full map is for: the one aimed at; for `hold` seconds after the aim
        left it (and while the settings panel is open) still that one; else the vehicle on the
        screen nearest the crosshair that is not behind a wall."""
        aimed = BigWorld.target()
        if self._is_target(aimed, player):
            chosen = aimed
            self.seen = now
        else:
            chosen = None
            if self.target is not None and self._is_target(self.target, player):
                # with the settings panel open the cursor is free and nothing is aimed at: the
                # map stays on the last target, so a change made in the panel is seen
                if self.panel.visible or now - self.seen <= float(self.cfg['hold']):
                    chosen = self.target
            if chosen is None:
                chosen = self._nearest_seen(player, now)
        if chosen is not self.target:
            # Switch resolution, not attachments. Keep the last complete decals
            # while the new owner builds a grid at the appropriate resolution.
            p = self.projector if self.cfg['show_all_visible'] else None
            if self.target is not None:
                if p is not None and p.layers and p.target_id == self.target.id:
                    old = SecondaryOverlay(self)
                    p.handoff(old.projector)
                    self.secondaries[self.target.id] = old
                self._drop()
            self.target = chosen
            if p is not None and chosen is not None:
                prev = self.secondaries.pop(chosen.id, None)
                if prev is not None:
                    if prev.projector is not None and prev.projector.layers:
                        prev.projector.handoff(p)
                    prev.destroy()
            self.next_pass = 0.0
        return self.target

    @staticmethod
    def _off_crosshair(box):
        """(clip units from the crosshair to the box, from the crosshair to its middle)."""
        dx = max(box[0], -box[2], 0.0)
        dy = max(box[1], -box[3], 0.0)
        mx, my = (box[0] + box[2]) * 0.5, (box[1] + box[3]) * 0.5
        return math.sqrt(dx * dx + dy * dy), math.sqrt(mx * mx + my * my)

    def _behind_wall(self, eid, entity, view, now):
        """Check cheap visibility probes only once per WALL_PERIOD. A hidden centre
        is inconclusive when the turret or a side is visible above a low wall."""
        wall = self._walls.get(eid)
        if wall is None or not 0.0 <= now - wall[0] < WALL_PERIOD:
            blocked = _is_behind_wall(entity, view, self.scene_cover)
            if blocked:
                try:
                    space = BigWorld.player().spaceID
                    origin = Math.Vector3(*view.pos)
                    corners = self._corners(entity)
                    # Box corners are ordered by x, y, z. Use points inside
                    # the turret top and hull shoulders, not empty box edges.
                    for part, side, height in ((2, .5, .76), (1, .2, .72), (1, .8, .72)):
                        offset = 8 * part
                        if len(corners) < offset + 8:
                            continue
                        lo, z, y, x = [corners[offset + k] for k in (0, 1, 2, 4)]
                        sample = Math.Vector3(*[lo[k] + (x[k] - lo[k]) * side +
                                               (y[k] - lo[k]) * height +
                                               (z[k] - lo[k]) * .5 for k in xrange(3)])
                        if self.scene_cover.trace(space, origin, sample) >= 0:
                            blocked = False
                            break
                except Exception:
                    pass
            wall = self._walls[eid] = (now, blocked)
        return wall[1]

    def _corners(self, entity):
        """One snapshot per vehicle per tick for maps, target selection, marks and count.
        Only numeric tuples are shared, never a bound collision method or an engine node."""
        cache = self._frame_corners
        if cache is None:
            return target_corners(entity)
        eid = entity.id
        if eid not in cache:
            cache[eid] = target_corners(entity)
        return cache[eid]

    def _rough_box(self, entity, view, now):
        """The vehicle's box on the screen from one box around all its parts in its own
        frame, found again every ROUGH_PERIOD: 8 corners a frame where target_corners takes 32
        and some 80 calls into the engine. For choosing the vehicle nearest the crosshair, which
        happens every frame nothing is aimed at; the map itself is laid out on the precise
        parts (Heatmap._frame)."""
        got = self._rough.get(entity.id)
        if got is None or not 0.0 <= now - got[0] < ROUGH_PERIOD:
            inv = Math.Matrix(entity.matrix)
            inv.invert()
            V3 = Math.Vector3
            pts = [inv.applyPoint(V3(c[0], c[1], c[2])) for c in self._corners(entity)]
            got = self._rough[entity.id] = (
                now, (min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)),
                (max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
        out = []
        _box_corners(Math.Matrix(entity.matrix), got[1], got[2], out)
        return view.box(out)

    def _nearest_seen(self, player, now):
        """The vehicle on the screen nearest the crosshair, not behind a wall; the one chosen
        before is kept unless another is clearly nearer."""
        view = None
        seen = {}
        try:
            entities = BigWorld.entities.values()
        except Exception:
            entities = []
        for entity in entities:
            try:
                if not self._is_target(entity, player):
                    continue
                if view is None:
                    view = View()
                if view.outside(entity.position):
                    continue
                box = self._rough_box(entity, view, now)
                if box is None or box[2] < -1.0 or box[0] > 1.0 or box[3] < -1.0 or box[1] > 1.0:
                    continue
                seen[entity.id] = (entity, box)
            except Exception:
                continue   # a vehicle that is just leaving the world
        for eid in list(self._rough):
            # Keep live off-screen boxes too: rebuilding them every frame defeats the cache.
            if BigWorld.entities.get(eid) is None:
                del self._rough[eid]
        best, best_off = None, None
        for eid, (entity, box) in seen.items():
            if self._behind_wall(eid, entity, view, now):
                continue
            off = self._off_crosshair(box)
            if best_off is None or off < best_off:
                best, best_off = entity, off
        cur = self.target
        if best is not None and cur is not None and cur is not best and cur.id in seen:
            cur_off = self._off_crosshair(seen[cur.id][1])
            if (cur_off[0] <= best_off[0] + FOCUS_STICKY and
                    not self._behind_wall(cur.id, cur, view, now)):
                return cur
        return best

    # ---- the pass ----

    def _stored(self, key, unit, default):
        """A measurement of earlier battles kept in the settings file, in seconds."""
        try:
            value = float(self.cfg.get(key))
            if 0.5 <= value <= 1000.0:
                return value * unit
        except (TypeError, ValueError):
            pass
        return default

    def _base(self):
        """Seconds of a frame that are the game's own while a pass runs."""
        return self.base_dt if self.base_dt is not None else self.idle_dt * 0.5

    def _slice(self):
        """Seconds of ray casting a frame may take: slice_ms of the settings file if it is
        set, else what makes a frame FRAME_STRETCH times as long as without the mod, with the
        game kept above MIN_FPS as far as MIN_SLICE allows."""
        if self.res[4] is not None:
            return self.res[4] / 1000.0
        base = self._base()
        return max(MIN_SLICE, min(MAX_SLICE, self.idle_dt * FRAME_STRETCH - base,
                                  1.0 / MIN_FPS - base))

    @staticmethod
    def _gun(player, own):
        """Where the player's shells start."""
        try:
            g = player.gunRotator.getCurShotPosition()[0]
            return g.x, g.y, g.z
        except Exception:
            return own.x, own.y + 2.0, own.z

    def _overlaps(self, player, target, view, corners, box):
        """Candidates in front of this map. Reuse the frame's projections when drawing
        several maps. Retain numeric snapshots only, so a moving neighbour can invalidate
        a parked target's map without keeping a vehicle alive."""
        multi = self.cfg.get('show_all_visible') or self._xray_active()
        scan = self._on_screen(player, None if multi else box)
        fx, fy, fz = view.fwd
        far = None
        out = []
        for eid, (entity, points, bounds, _) in scan.iteritems():
            if eid == target.id or not _intersects(box, bounds):
                continue
            if self.cfg['show_allies'] and entity.publicInfo['team'] == player.team:
                continue
            if far is None:
                far = max(x * fx + y * fy + z * fz for x, y, z in corners)
            if all(x * fx + y * fy + z * fz >= far for x, y, z in points):
                continue
            # Screen drift relative to this map, plus one corner per part for turns
            # (including a rotating turret inside unchanged outer bounds).
            w, h = max(1e-6, box[2] - box[0]), max(1e-6, box[3] - box[1])
            pose = [(bounds[0] - box[0]) / w, (bounds[1] - box[1]) / h,
                    (bounds[2] - box[0]) / w, (bounds[3] - box[1]) / h]
            pose.extend(v * (0.02 / STILL_PART) for p in points[7::8] for v in p)
            out.append((eid, bounds, tuple(pose)))
        return tuple(sorted(out))

    def _scene(self, player, target, view, corners, box):
        """What a pass depends on: (shell and its penetration; the camera, the gun and the
        corners of the target's parts in the target's own frame; zoom; box; live overlaps).
        Two scenes are compared by scene_moved and box_drifted."""
        shot = player.getVehicleDescriptor().shot
        shell = shot.shell
        inv = Math.Matrix(target.matrix)
        origin = inv.translation
        inv.invert()
        own = player.getOwnVehiclePosition()
        pen = pen_at(shot, math.sqrt((origin.x - own.x) ** 2 + (origin.y - own.y) ** 2
                                     + (origin.z - own.z) ** 2))
        V3 = Math.Vector3
        cam = inv.applyPoint(V3(*view.pos))
        gun = inv.applyPoint(V3(*self._gun(player, own)))
        parts = []
        for c in corners:
            p = inv.applyPoint(V3(c[0], c[1], c[2]))
            parts.append((p.x, p.y, p.z))
        return ((getattr(shell, 'compactDescr', shell.kind), int(round(pen))),
                (cam.x, cam.y, cam.z), (gun.x, gun.y, gun.z), parts, view.tan_y, box,
                self._overlaps(player, target, view, corners, box))

    def _fast_cells(self):
        """How many cells a fast pass may have to be done in time for the next one: the work
        the frames between two updates have room for, by the cost of a cell."""
        most = self._slice()
        # a frame with a slice in it lasts the game's part and the slice, or as long as a
        # frame without the mod if that is longer
        frame = max(self.idle_dt, self._base() + most)
        work = most / frame / self.res[5] * FAST_FILL
        if self._background_busy:
            work *= PRIMARY_SHARE
        return max(MIN_FAST_CELLS, work / self.cost)

    @staticmethod
    def _focus_boost(box):
        """How much finer the full grid of the aimed target may get: FOCUS_MAX_BOOST when its
        box holds the crosshair (the screen centre), less the farther the box is from it."""
        if FOCUS_MAX_BOOST <= 1.0:
            return 1.0
        dx = max(box[0], -box[2], 0.0)    # clip units from the centre to the box
        dy = max(box[1], -box[3], 0.0)
        off = min(math.sqrt(dx * dx + dy * dy) / FOCUS_CENTRE, 1.0)
        return 1.0 + (FOCUS_MAX_BOOST - 1.0) * (1.0 - off)

    def _start_pass(self, player, target, view, corners, box, scene, level):
        """Begin a pass over the grid. Level 0 is a fast one with as many cells as there is
        time for between two updates; each next level casts REFINE_STEP times as many, up to
        the full grid of the quality (a fine pass). Every level is shown when it is done, so a
        still target sharpens step by step instead of waiting for one long pass."""
        shot = player.getVehicleDescriptor().shot
        shell = shot.shell
        kind = shell.kind
        if kind in NO_MAP_KINDS:
            return self._no_map(kind)
        modern_he = kind == 'HIGH_EXPLOSIVE' and getattr(shell.type, 'mechanics', None) == 'MODERN'
        he_result = None
        if modern_he:
            he_result = getattr(_CrosshairShotResults, '_CrosshairShotResults__shotResultModernHE',
                                None)
            if he_result is None:
                return self._no_map(kind)

        n = float(len(corners))
        cx = sum(c[0] for c in corners) / n
        cy = sum(c[1] for c in corners) / n
        cz = sum(c[2] for c in corners) / n
        radius = math.sqrt(max((c[0] - cx) ** 2 + (c[1] - cy) ** 2 + (c[2] - cz) ** 2
                               for c in corners))
        own = player.getOwnVehiclePosition()
        distance = math.sqrt((cx - own.x) ** 2 + (cy - own.y) ** 2 + (cz - own.z) ** 2)
        full_pp = pen_at(shot, distance)
        gun = self._gun(player, own)

        # the part of the target's box that is on the screen, cut into square cells
        sw, sh = GUI.screenResolution()[:2]
        x0, y0 = max(box[0], -1.0), max(box[1], -1.0)
        x1, y1 = min(box[2], 1.0), min(box[3], 1.0)
        w_px, h_px = (x1 - x0) * 0.5 * sw, (y1 - y0) * 0.5 * sh
        if w_px < 2.0 or h_px < 2.0:
            return
        grid_w, grid_h, min_cell = self.res[1:4]
        # focus: the target under the crosshair may refine past the grid of the quality, up
        # to cells of min_cell pixels (on a big zoomed-in target the grid is the limit). The
        # fast passes stay sized to the time there is; the refining ones get there.
        boost = self._focus_boost(box)
        base_gw, base_gh = grid_w, grid_h
        if boost > 1.0:
            # the ideal grid that makes cells exactly min_cell pixels, hard-capped
            ideal_w = min(int(w_px / min_cell) + 1, FOCUS_MAX_GRID)
            ideal_h = min(int(h_px / min_cell) + 1, int(FOCUS_MAX_GRID * GRID_ASPECT))
            t = (boost - 1.0) / (FOCUS_MAX_BOOST - 1.0)   # 0..1
            grid_w = max(grid_w, int(grid_w + (ideal_w - grid_w) * t))
            grid_h = max(grid_h, int(grid_h + (ideal_h - grid_h) * t))
        if self.projector is not None:
            # Every sample needs the actual part and depth. Limit the prototype's
            # worst-case work independently of the 2D focus boost.
            grid_w, grid_h = min(128, grid_w), min(96, grid_h)
        # Distant targets otherwise get as few as 9x6 cells. Still respect
        # the fast pass budget and explicit pixel-size overrides in both modes.
        if self.cfg['min_cell_px'] is None:
            min_cell = min(min_cell, max(.35, w_px / 40., h_px / 28.))
        finest = max(min_cell, w_px / grid_w, h_px / grid_h)
        budget = self._fast_cells() * REFINE_STEP ** level
        cell = max(finest, math.sqrt(w_px * h_px / budget))
        full = cell <= finest * 1.001     # the whole grid of the quality
        gw = min(grid_w, max(1, int(math.ceil(w_px / cell - 1e-6))))
        gh = min(grid_h, max(1, int(math.ceil(h_px / cell - 1e-6))))
        if self.cfg['debug']:
            log('focus: boost=%.2f cap %dx%d -> %dx%d level %d grid %dx%d '
                'cell %.1f px target_px=%.0fx%.0f min_cell=%.1f%s'
                % (boost, base_gw, base_gh, grid_w, grid_h, level, gw, gh, cell,
                   w_px, h_px, min_cell, ' full' if full else ''))
        cw, ch = cell * 2.0 / sw, cell * 2.0 / sh
        left = (x0 + x1) * 0.5 - gw * cw * 0.5
        top = (y0 + y1) * 0.5 + gh * ch * 0.5

        rules = Rules(shell, self.use_game_rules)
        cam_dist = math.sqrt((cx - view.pos[0]) ** 2 + (cy - view.pos[1]) ** 2
                             + (cz - view.pos[2]) ** 2)
        span = (max(view.near, cam_dist - radius - 0.5), cam_dist + radius + 0.5)
        aim = None
        if self.cfg['best_point']:
            # the aim circle on the target, in cells: its radius is the dispersion angle times
            # the distance (VehicleGunRotator), seen from the camera
            disp = self._dispersion(player)
            per_disp = distance / (cam_dist * view.tan_y) * 0.5 * sh / cell
            aim = (disp, per_disp, self._mark_cell(box, (left, top, cw, ch)))
        self.job_scene, self.job_fine = scene, level > 0
        grid = (gw, gh, left, top, cw, ch)
        foot = Footprint(view, corners, grid)
        sil = self.silhouette
        if level == 0:
            foot.sil_note = 'a fast pass'
        elif sil is None:
            foot.sil_note = 'none yet'
        else:
            # refining the same scene: no rays where the last pass found nothing
            narrow, foot.sil_note = sil.fits(target.id, foot.anchor, scene)
            if narrow:
                foot.narrow = narrow
                foot.limit = sil.limit(grid, foot.anchor)
        self.sil_notes[foot.sil_note] = self.sil_notes.get(foot.sil_note, 0) + 1
        self.job = self._pass(target, view, grid, span, box, rules, full_pp, gun,
                              (scene, full, level), he_result, aim, foot)

    @staticmethod
    def _dispersion(player):
        """The aim circle now, as its radius over the distance (0 if it cannot be read)."""
        try:
            return float(player.gunRotator.dispersionAngle)
        except Exception:
            return 0.0

    def _mark_cell(self, box, grid):
        """The cell of a grid laid over `box` that the mark on screen is in, or None."""
        if self.mark_uv is None:
            return None
        left, top, cw, ch = grid
        x = box[0] + self.mark_uv[0] * (box[2] - box[0])
        y = box[3] - self.mark_uv[1] * (box[3] - box[1])
        return int(math.floor((x - left) / cw)), int(math.floor((top - y) / ch))

    def _marked(self, found, box, grid):
        """The mark's place in clip coordinates for find_best's answer, remembered as a place
        in the target's box. A mark that was kept does not jump to the middle of its cell."""
        if found is None:
            self.mark_uv = None
            return None
        left, top, cw, ch = grid
        w, h = box[2] - box[0], box[3] - box[1]
        if not found[2] or self.mark_uv is None:
            x, y = left + (found[0] + 0.5) * cw, top - (found[1] + 0.5) * ch
            self.mark_uv = ((x - box[0]) / w, (box[3] - y) / h)
        return box[0] + self.mark_uv[0] * w, box[3] - self.mark_uv[1] * h

    def _remark(self, target, disp):
        """Find the mark again for the grid on screen: the aim circle changed, the armor did
        not. A job like a pass, a step per frame at most."""
        codes, gw, gh, left, top, cw, ch, box, per_disp = self.grid
        grid = (left, top, cw, ch)
        found = []
        for _ in find_best(codes, gw, gh, disp * per_disp, self._mark_cell(box, grid), found):
            if time.clock() > self.deadline:
                yield
        self.mark_disp = disp
        if self.pic is not None and self.pic[0] == target.id and self.pic[2] is box:
            self.pic = self.pic[:3] + (self._marked(found[0], box, grid),)
            self._place(self.cur_box or box)

    def _no_map(self, kind):
        """Shells the map is not drawn for: say so once and look again in a while."""
        self.pic = self.last_key = None
        self._hide()
        self.next_pass = BigWorld.time() + 0.5
        if kind not in self.logged:
            self.logged.add(kind)
            log('no heatmap for %s shells' % kind)

    def _pass(self, target, view, grid, span, box, rules, full_pp, gun, done, he_result, aim,
              foot):
        """Cast the grid, a slice per frame (yields when self.deadline passes), then publish.
        done: (scene, full grid?, level), what self.last_key becomes when the pass ends;
        aim: (dispersion, cells per unit of it, the cell of the mark on screen) or None;
        foot: the target's Footprint on the grid (cells outside it get no ray)."""
        gw, gh, left, top, cw, ch = grid
        t0, t1 = span
        cx, cy, cz = view.pos
        shot_origin = Math.Vector3(*gun)
        margin = max(0.0, float(self.cfg['margin'])) * 100.0
        lo, hi = 100.0 - margin, 100.0 + margin
        shell = rules.shell
        min_pp = max_pp = 0.0
        if he_result is not None:
            min_pp, max_pp = _CrosshairShotResults._computePiercingPowerRandomization(shell)
        collide = target.appearance.collisions.collideAllWorld
        # cover: the camera's line to a point of the armor against the static scene, as it stood
        # when the pass began (so no drift here: the scene does not move with the target)
        cover = self._check_cover()
        trace, space = self.scene_cover.trace, BigWorld.player().spaceID
        kinetic = shell.kind in KINETIC_KINDS
        loss = self.scene_cover.loss
        light_cells = 0
        occluders = _occluders(target.id, view.pos, foot.center, foot.radius) if cover else []
        covered_code = COVERED if self.palette[COVERED + PEN][3:] != b'\x00' else None
        overlap = VehicleOverlap(done[0][6], view, grid) if done[0][6] else None
        batch_mask = 3 if overlap else 7
        covered_cells = outside_cells = 0
        get_mat = target.getMatinfo
        mats = {}
        codes = bytearray(gw * gh)
        hit_mask = bytearray(gw * gh)       # 1 = the camera ray hit the target
        done_mask = bytearray(gw * gh)      # 1 = computed or filled by adaptive skip
        plate_cache = {}                     # (hit signature) -> shot code
        open_points = []                     # world points in the pose at pass start
        V3, sqrt, clock = Math.Vector3, math.sqrt, time.clock
        masks, row_of = foot.rows, foot.row
        # the rays are laid out for the target as it stood when the pass began; if it drives on
        # during the pass, the rest of them move along with it
        base = Math.Matrix(target.matrix)
        base_pose = _pose(base)
        base_inv = Math.Matrix(base)
        base_inv.invert()
        drift = None
        frames, hit_cells = 1, 0
        work, slice_start = 0.0, clock()
        ray_cols, ray_rows = _ray_axes(view, grid)
        surface = None
        auto = self.projector is not None and self.projector.auto
        if self.projector is not None:
            try:
                surface = self.projector.begin(target, view, cw * view.tan_x)
                covered_code = None   # only project the visible surface
            except Exception:
                self._projection_failed()
                return

        # spiral order: cast from the center of the grid outward so the aiming area is
        # always fresh even when a fine pass is interrupted
        order = _spiral_order(gw, gh)
        n_cells = 0

        for idx in order:
            i = idx % gw
            j = idx // gw

            if not (masks[j] or row_of(j))[i]:
                # no part of the target there: the ray would miss
                fill, nbr = True, MISS
                outside_cells += 1
            elif surface is not None or (overlap and overlap.contains(i, j)):
                # Interpolation cannot recover a part index, depth or a foreground edge.
                fill = False
            else:
                # ---- adaptive grid: skip the raycast when enough computed neighbours agree ----
                cat = -1    # category: -1 = none yet; -2 = disagree
                nbr = -1    # actual code to fill with
                n_ok = 0
                if i > 0 and done_mask[idx - 1]:
                    nbr = codes[idx - 1]
                    cat = _GRAD_CAT[nbr]
                    n_ok = 1
                if i < gw - 1 and done_mask[idx + 1]:
                    nc = codes[idx + 1]
                    ncat = _GRAD_CAT[nc]
                    if n_ok == 0:
                        nbr = nc
                        cat = ncat
                        n_ok = 1
                    elif cat != -2:
                        if ncat == cat:
                            n_ok += 1
                            nbr = nc
                        else:
                            cat = -2
                if j > 0 and done_mask[idx - gw]:
                    nc = codes[idx - gw]
                    ncat = _GRAD_CAT[nc]
                    if n_ok == 0:
                        nbr = nc
                        cat = ncat
                        n_ok = 1
                    elif cat != -2:
                        if ncat == cat:
                            n_ok += 1
                            nbr = nc
                        else:
                            cat = -2
                if j < gh - 1 and done_mask[idx + gw]:
                    nc = codes[idx + gw]
                    ncat = _GRAD_CAT[nc]
                    if n_ok == 0:
                        nbr = nc
                        cat = ncat
                        n_ok = 1
                    elif cat != -2:
                        if ncat == cat:
                            n_ok += 1
                            nbr = nc
                        else:
                            cat = -2
                fill = n_ok >= 2 and cat > 0

            if fill:
                # filled without casting: outside the target, or all checked neighbours agree
                codes[idx] = nbr
                done_mask[idx] = 1
                n_cells += 1
                if not n_cells & 63 and clock() > self.deadline:
                    work += clock() - slice_start
                    yield
                    try:
                        app = target.appearance
                        if app is None or app.collisions is None:
                            return
                        collide = app.collisions.collideAllWorld
                    except Exception:
                        return
                    # fresh every frame: a vehicle that dies swaps its collision model, and a
                    # call into the old one crashes the game
                    if cover:
                        occluders = _occluders(target.id, view.pos, foot.center, foot.radius)
                    slice_start = clock()
                    frames += 1
                    now = Math.Matrix(target.matrix)
                    if max(abs(p - q) for p, q in zip(_pose(now), base_pose)) > 1e-3:
                        drift = Math.Matrix(base_inv)
                        drift.postMultiply(now)
                    else:
                        drift = None
                continue

            # ---- cast the ray ----
            ny, ax, ay, az = ray_rows[j]
            nx, bx, by, bz = ray_cols[i]
            dx, dy, dz = ax + bx, ay + by, az + bz
            k = 1.0 / sqrt(dx * dx + dy * dy + dz * dz)
            dx *= k
            dy *= k
            dz *= k
            sx, sy, sz = cx + dx * t0, cy + dy * t0, cz + dz * t0
            a = V3(sx, sy, sz)
            b = V3(cx + dx * t1, cy + dy * t1, cz + dz * t1)
            if drift is not None:
                a, b = drift.applyPoint(a), drift.applyPoint(b)
            hits = collide(a, b)
            if hits:
                hit_cells += 1
                hit_mask[idx] = 1
                d0 = hits[0][0]
                if surface is not None:
                    camera_part = hits[0][3]
                # cover first: a cell hidden and not drawn needs no shell
                clipped = overlap and overlap.blocked(i, j, dx, dy, dz, t0 + d0)
                hidden, crossed, patch = False, 0, False
                if cover and not clipped:
                    seen = t0 + d0 - COVER_GAP    # meters from the camera
                    if seen > 1.0:
                        cam_a = V3(cx + dx, cy + dy, cz + dz)
                        cam_b = V3(cx + dx * seen, cy + dy * seen, cz + dz * seen)
                        try:
                            if auto:
                                crossed, patch = self.projector.cell(self.scene_cover, cam_a, cam_b, kinetic)
                            else:
                                crossed = trace(space, cam_a, cam_b, kinetic)
                            hidden = crossed < 0
                            if crossed > 0:
                                light_cells += 1
                        except Exception:
                            # the engine call is not what the scripts suggest: do without
                            cover = hidden = False
                            self.cover_failed = True
                            log('cover test failed, the map shows through cover',
                                traceback.format_exc())
                        if not hidden:
                            for fn in occluders:
                                try:
                                    if fn(cam_a, cam_b):
                                        hidden = True
                                        break
                                except Exception:
                                    pass
                if surface is not None and not patch and camera_part not in surface.samples:
                    clipped = True   # no projectable geometry for the tracks
                if clipped or hidden:
                    covered_cells += 1
                if clipped or (hidden and covered_code is None):
                    code = MISS
                else:
                    # the point the camera sees, and the shot from the gun to it
                    hx, hy, hz = sx + dx * d0, sy + dy * d0, sz + dz * d0
                    pp = max(0., full_pp - loss * crossed) if crossed > 0 else full_pp
                    code = _shot_at(target, collide, shot_origin, hx, hy, hz, drift,
                                    he_result, min_pp, max_pp, mats, get_mat,
                                    pp, rules, lo, hi, plate_cache)
                    if hidden:
                        code |= covered_code
                    elif cover and _GRAD_CAT[code] in (PEN, MARGINAL):
                        open_points.append(V3(hx, hy, hz))
                codes[idx] = code
                if surface is not None and MISS < code < COVERED:
                    surface.hit(camera_part, idx, nx, ny, (t0 + d0) * k, patch)
            done_mask[idx] = 1
            n_cells += 1
            if not n_cells & batch_mask and clock() > self.deadline:
                work += clock() - slice_start
                yield
                # the target may have been destroyed while yielded
                try:
                    app = target.appearance
                    if app is None or app.collisions is None:
                        return
                    collide = app.collisions.collideAllWorld
                except Exception:
                    return
                # fresh every frame: a vehicle that dies swaps its collision model, and a
                # call into the old one crashes the game
                if cover:
                    occluders = _occluders(target.id, view.pos, foot.center, foot.radius)
                slice_start = clock()
                frames += 1
                now = Math.Matrix(target.matrix)
                if max(abs(p - q) for p, q in zip(_pose(now), base_pose)) > 1e-3:
                    drift = Math.Matrix(base_inv)
                    drift.postMultiply(now)
                else:
                    drift = None

        work += clock() - slice_start
        slice_start = clock()
        cast = work             # the rays alone: what a cell costs
        if overlap:
            for _ in overlap.separate(codes):
                if clock() >= self.deadline:
                    work += clock() - slice_start
                    yield
                    slice_start = clock()
                    frames += 1
        mark = None
        if aim is not None:
            found = []
            for _ in find_best(codes, gw, gh, aim[0] * aim[1], aim[2], found):
                if clock() > self.deadline:
                    work += clock() - slice_start
                    yield
                    slice_start = clock()
                    frames += 1
        rendered = []
        for _ in self._render_cells(self, target, surface, codes, gw, gh, rendered):
            work += clock() - slice_start
            yield
            slice_start = clock()
            frames += 1
        if not rendered:
            return
        png = rendered[0]
        self.grid = None
        if aim is not None:
            mark = self._marked(found[0], box, (left, top, cw, ch))
            self.mark_disp = aim[0]
            self.grid = (codes, gw, gh, left, top, cw, ch, box, aim[1])
        self.probes.set(target.id, open_points, base_inv)
        self.silhouette = Silhouette(target.id, codes, hit_mask, (gw, gh, left, top, cw, ch),
                                     foot.anchor, done[0])
        self._publish(target, codes, gw, gh, (left, top, gw * cw, gh * ch), box, mark, png)
        took = max(BigWorld.time() - self.pass_start, 1e-3)
        self.last_key = done + (took,)
        self.passes += 1
        work += clock() - slice_start
        # the cost of a cell on this computer, for sizing the fast passes: follow it, but do
        # not let one odd pass throw it far
        # (as if without the silhouette: the fast passes, sized by it, go without one)
        sample = cast / max(1, gw * gh - foot.skipped)
        if 0.5 < sample / self.cost < 2.0:
            self.cost = self.cost * 0.7 + sample * 0.3
        else:
            self.cost = sample
        self.cost_dirty = True
        fine = self.job_fine
        if not fine:
            # fast passes follow each other as often as asked for, if they take no longer
            self.measured['fast'] = (gw, gh, 1.0 / max(took, 1.0 / self.res[5]))
        if done[1]:
            self.measured['fine'] = (gw, gh, took)
        if self.report:
            self.report -= 1
            self.panel.redraw()
        kind = 'fine pass' if done[1] else 'refine pass' if fine else 'fast pass'
        if self.cfg['debug'] or kind not in self.logged:
            self.logged.add(kind)
            log('%s %d: %s grid %dx%d, %d cells outside the parts (%d of them by the last pass\'s '
                'silhouette: %s), %d cells on armor, %d of them '
                'behind cover, %d through light objects, %s pen %.0f mm, %.1f ms of work in %d frames, %.2f s; a cell '
                'costs %.1f us'
                % (kind, self.passes, target.typeDescriptor.type.name, gw, gh, outside_cells,
                   foot.skipped, foot.sil_note,
                   hit_cells, covered_cells, light_cells, shell.kind, full_pp, work * 1000.0, frames, took,
                   self.cost * 1e6))
            if self.passes == 1:
                log(self._resolution_text())

    # ---- frames ----

    def _map_deadline(self, share):
        """Time left for a background job, including setup. Always place existing overlays
        even when no ray work fits. After two missed frames allow one batch to make progress."""
        if self._map_written:
            return None
        start = time.clock()
        if start >= self._maps_end and (self._map_advanced or self._background_wait < 2):
            return None
        return min(self._maps_end, start + self._map_budget * share)

    def _frame(self):
        """One frame of work; returns the delay to the next one."""
        cfg = self.cfg
        player = BigWorld.player()
        # all the work of a frame shares one budget: the heatmap first, as before; the marks
        # and the light get what it left, and a little at least (_left)
        frame_start = time.clock()
        self._map_budget = self._slice()
        frame_end = frame_start + self._map_budget
        # the own-tank map of the countdown first, as before the marks and the light get what
        # it leaves (_left); it is inactive outside the countdown and costs nothing there
        front_active = self.front.frame(player, BigWorld.time(), self._front_slice())
        threats, clips = self._marks_on(player)
        if not (threats or clips):
            self.threats.clear()
        light, count = self._spot_on(player)
        spot = light or count
        if not spot:
            self.spot.clear()
        enemies = ThreatMarks._enemies(player) if threats or clips or spot else None
        if not cfg['enabled'] or not self.cache_ready or not self._can_aim(player):
            self._drop()
            self._drop_secondaries()
            self._drop_xrays()
            active = False
            if threats or clips:
                # the marks do without the heatmap
                self.frame_no += 1
                self._primary_seen = None
                active = self.threats.frame(
                    player, BigWorld.time(),
                    self._left(frame_end, THREAT_FLOOR, self._threat_slice()),
                    threats, clips, enemies)
            if spot:
                self.spot.frame(player, BigWorld.time(), enemies,
                                self._left(frame_end, SPOT_FLOOR, SPOT_SLICE), light, count)
            if active or front_active or (spot and self.spot.lines_on):
                return 0.0
            return COUNT_TICK if count else OFF_PERIOD
        now = BigWorld.time()
        if self.last_frame is not None and 0.0 < now - self.last_frame < 0.25:
            dt = now - self.last_frame
            if self.mod_time < IDLE_WORK:
                # no pass in that frame: the pace of the game itself
                self.idle_dt = self.idle_dt * 0.9 + dt * 0.1
                self.frame_dirty = True
            else:
                base = max(0.0005, dt - self.mod_time)
                self.base_dt = base if self.base_dt is None else self.base_dt * 0.8 + base * 0.2
        self.last_frame = now
        self.frame_no += 1
        self._primary_seen = None
        self._map_written = self._map_advanced = False
        reserve = (THREAT_FLOOR if threats else 0.0) + (SPOT_FLOOR if light or count else 0.0)
        self._maps_end = frame_end - min(reserve, self._map_budget * 0.25)
        self._background_busy = any(ov.job is not None or now >= ov.next_pass
                                    for pool in (self.secondaries, self.xrays)
                                    for ov in pool.itervalues())
        try:
            kinetic = player.getVehicleDescriptor().shot.shell.kind in KINETIC_KINDS
        except Exception:
            kinetic = False
        if self.scene_cover.kinetic != kinetic:
            self.scene_cover.kinetic = kinetic
            self._walls.clear()
            self._drop()
            self._drop_secondaries()
        target = self._pick_target(player, now)
        if target is not None:
            scanned = self._scan.get(target.id) if self._scan_no == self.frame_no else None
            if scanned is not None:
                corners, box, view = scanned[1], scanned[2], scanned[3]
            else:
                view = View()
                corners = self._corners(target)
                box = view.box(corners)
            if box is None or box[2] < -1.0 or box[0] > 1.0 or box[3] < -1.0 or box[1] > 1.0:
                # behind the camera or off the screen
                self.job = None
                self.cur_box = None
                self._hide()
            else:
                self._primary_seen = (target.id, corners, box, view)
                self.cur_box = box
                p = self.projector
                if (p is not None and p.auto and self.job is None
                        and p.changed(target.id, corners, view, now, self.scene_cover)):
                    self.last_key = None
                    self.next_pass = now
                if self.pic is not None and self.pic[0] == target.id and self._covered(target, view):
                    # the open armor of the map went behind cover: no old picture of it
                    self.pic = self.job = self.last_key = None
                    self._hide()
                    self.probes.clear()
                    self.next_pass = now
                    self.cover_drops += 1
                    if cfg['debug']:
                        log('cover check: the map of %s dropped, it went behind cover'
                            % target.typeDescriptor.type.name)
                if self.pic is not None and self.pic[0] == target.id:
                    self._place(box)
                else:
                    self._hide(keep_decals=p is not None and p.target_id == target.id)
                scene = None
                if self.job is not None and self.job_fine:
                    scene = self._scene(player, target, view, corners, box)
                    if scene_moved(self.job_scene, scene, LOOSE):
                        self.job = None
                        self.next_pass = now
                if self.job is None and now >= self.next_pass:
                    if scene is None:
                        scene = self._scene(player, target, view, corners, box)
                    done = self.last_key
                    if (done is None or _overlap_changed(done[0][6], scene[6])
                            or scene_moved(done[0], scene, LOOSE)):
                        level = 0
                    elif scene_moved(done[0], scene):
                        # a small change: the same sharpness again, the picture on the screen
                        # stays meanwhile; refining further would not keep up with it. But if
                        # the camera or the target is on the move (it went past the still
                        # limits since the last look, by the time that pass takes), that pass
                        # would be dropped half way: a fast one
                        level = done[2]
                        look = self.last_look
                        took = done[3] if len(done) > 3 else 0.0
                        if look is not None and look[0] == target.id and took > 0.0:
                            dt = now - look[1]
                            if dt > 0.0 and scene_moved(look[2], scene,
                                                        max(1.0, LOOSE * dt / took), False):
                                level = 0
                    elif not done[1]:
                        level = done[2] + 1
                    elif box_drifted(done[0][5], box):
                        level = done[2]
                    else:
                        level = None
                    self.last_look = (target.id, now, scene)
                    if level is None:
                        self.next_pass = now + STILL_CHECK_PERIOD
                        if self.grid is not None and self.mark_disp > 0.0:
                            disp = self._dispersion(player)
                            if not 1.0 / MARK_REDO < disp / self.mark_disp < MARK_REDO:
                                self.job_scene, self.job_fine = scene, False
                                self.job = self._remark(target, disp)
                    else:
                        self.next_pass = now + 1.0 / self.res[5]
                        self.pass_start = now
                        self._start_pass(player, target, view, corners, box, scene, level)
                if self.job is not None and self._background_wait < 2:
                    self.deadline = self._maps_end
                    if self._background_busy:
                        self.deadline = min(self.deadline, frame_start + self._map_budget * PRIMARY_SHARE)
                    try:
                        next(self.job)
                    except StopIteration:
                        self.job = None
                    except Exception:
                        self.job = None
                        if not self.use_game_rules:
                            raise
                        self.use_game_rules = False
                        log('pass failed with the game rules, using their port',
                            traceback.format_exc())
        t_heat = time.clock()
        # The two background layers take turns going first. Both still track the camera.
        secondary, xray = cfg.get('show_all_visible'), self._xray_active()
        if not secondary and self.secondaries:
            self._drop_secondaries()
        if not xray and self.xrays:
            self._drop_xrays()
        if self._xray_first:
            xray_active = xray and self._frame_xrays(player, now)
            sec_active = secondary and self._frame_secondaries(player, now)
        else:
            sec_active = secondary and self._frame_secondaries(player, now)
            xray_active = xray and self._frame_xrays(player, now)
        if self._map_advanced:
            self._xray_first = not self._xray_first
        if self._background_busy and not self._map_advanced and self._background_wait < 2:
            self._background_wait += 1
        else:
            self._background_wait = 0
        t_maps = time.clock()
        # "!" over the enemies that can penetrate the player, the shells in their drums
        threat_active = (threats or clips) and self.threats.frame(
            player, now, self._left(frame_end, THREAT_FLOOR, self._threat_slice()),
            threats, clips, enemies)
        t_marks = time.clock()
        # the light: would a shot now get the player spotted
        if spot:
            self.spot.frame(player, now, enemies, self._left(frame_end, SPOT_FLOOR, SPOT_SLICE),
                            light, count)
        if self._warmup is not None:
            if enemies or target is not None or self.front.stopped or now - self.battle_start > 15.0:
                self._warmup = None
            elif (not front_active and not self._map_written and time.clock() < frame_end
                  and now >= self._warm_after
                  and BigWorld.entities.get(getattr(player, 'playerVehicleID', None)) is not None):
                self._warm_icon()
                self._warm_after = now + 0.05
        if cfg['debug']:
            self._profile(now, (frame_start, t_heat, t_maps, t_marks, time.clock()))
        if target is not None or front_active or sec_active or xray_active or threat_active or (
                spot and self.spot.lines_on):
            return 0.0
        return COUNT_TICK if count else IDLE_PERIOD

    def _marks_on(self, player):
        """(threat marks, clip numbers): whether each is drawn: on in the settings, the
        player alive in battle and the interface shown."""
        threats, clips = bool(self.cfg.get('threat_marks')), bool(self.cfg.get('clip_marks'))
        if not (threats or clips) or not self.cache_ready:
            return False, False
        if not isinstance(player, PlayerAvatar) or not getattr(player, 'isVehicleAlive', False):
            return False, False
        handler = getattr(player, 'inputHandler', None)
        if handler is None or not getattr(handler, 'isGuiVisible', True):
            return False, False
        return threats, clips

    def _spot_on(self, player):
        """(the spot light, the count of the enemies in the line of fire): whether each is
        shown: on in the settings, the player alive in battle and the interface shown."""
        light, count = bool(self.cfg.get('spot_light')), bool(self.cfg.get('fire_count'))
        if not (light or count) or not self.cache_ready:
            return False, False
        if not isinstance(player, PlayerAvatar) or not getattr(player, 'isVehicleAlive', False):
            return False, False
        handler = getattr(player, 'inputHandler', None)
        if handler is None or not getattr(handler, 'isGuiVisible', True):
            return False, False
        return light, count

    def store_camo(self, vehicle):
        """In the hangar: the concealment of the vehicle shown, with its crew, equipment and
        camouflage (the hangar's own figures), kept in the settings file for the spot light."""
        from gui.shared.items_parameters.params import VehicleParams
        params = VehicleParams(vehicle)
        moving, still = params.invisibilityMovingFactor, params.invisibilityStillFactor
        values = [moving[0], still[0], moving[1], still[1]]
        values = [round(v / 100.0 if v > 1.5 else v, 4) for v in values]
        camo = dict(self.cfg.get('_camo') or {})
        key = str(vehicle.intCD)
        if camo.get(key) != values:
            camo[key] = values
            self.cfg['_camo'] = camo
            _store_value(self.root, '_camo', camo)

    def _profile(self, now, marks):
        """debug: what the parts of the frames took (marks: time.clock() at the start, after
        the heatmap, the other maps, the marks and the light), a line every PROFILE_PERIOD."""
        p = self.prof
        if p is None or not 0.0 <= now - p[0] < PROFILE_PERIOD * 3:
            p = self.prof = [now, 0, [0.0] * 4, 0.0, [0.0] * 4]
        p[1] += 1
        for i in xrange(4):
            part = marks[i + 1] - marks[i]
            p[2][i] += part
            p[4][i] = max(p[4][i], part)
        p[3] = max(p[3], marks[-1] - marks[0])
        if now - p[0] >= PROFILE_PERIOD:
            n = float(p[1])
            log('frames: %.0f a second with the mod at work; it took %.2f ms a frame (heatmap '
                '%.2f, other maps %.2f, marks %.2f, light %.2f), %.2f ms at most (%.2f, %.2f, '
                '%.2f, %.2f); budget %.2f ms; peak texture update %.2f ms (the engine load %.2f, '
                'pictures %s, preloaded %d)'
                % ((n / (now - p[0]), sum(p[2]) / n * 1e3) + tuple(v / n * 1e3 for v in p[2])
                   + (p[3] * 1e3,) + tuple(v * 1e3 for v in p[4])
                   + (self._slice() * 1e3, self._texture_peak * 1e3,
                      self._texture_load * 1e3, MAP_EXT[0][1:], self._bg_maps)))
            self._bg_maps = 0
            self._texture_peak = self._texture_load = 0.0
            self.prof = [now, 0, [0.0] * 4, 0.0, [0.0] * 4]

    @staticmethod
    def _left(frame_end, floor, most):
        """Seconds a part of the frame's work may take: what is left of the frame's budget,
        `most` at the most and `floor` at least (so it never stops)."""
        return min(most, max(floor, frame_end - time.clock()))

    def _threat_slice(self):
        """Seconds of a frame the threat marks may look for."""
        return min(self._slice() * THREAT_SLICE_SHARE, THREAT_MAX_SLICE)

    def _front_slice(self):
        """Seconds of a frame the own-tank map may cast for."""
        return min(self._slice() * FRONT_SLICE_SHARE, FRONT_MAX_SLICE)

    def _on_screen(self, player, only_box=None):
        """{id: (entity, corners, box, view)} of the targets on the screen this frame, the
        aimed one too. Found once a frame and shared by the focus count, the secondary maps
        and the xray silhouettes."""
        if self._scan_no == self.frame_no:
            return self._scan
        seen = self._primary_seen
        view = seen[3] if seen is not None else None
        result = {}
        try:
            entities = BigWorld.entities.values()
        except Exception:
            entities = []
        for entity in entities:
            try:
                if not self._is_target(entity, player):
                    continue
                if seen is not None and seen[0] == entity.id:
                    corners, box, v = seen[1], seen[2], seen[3]
                else:
                    if view is None:
                        view = View()
                    if view.outside(entity.position):
                        continue
                    if only_box is not None:
                        rough = self._rough_box(entity, view, BigWorld.time())
                        if rough is not None and not _intersects(only_box, rough):
                            continue
                    corners, v = self._corners(entity), view
                    box = view.box(corners)
                if box is None or box[2] < -1.0 or box[0] > 1.0 or box[3] < -1.0 or box[1] > 1.0:
                    continue
                result[entity.id] = (entity, corners, box, v)
            except Exception:
                continue   # a vehicle that is just leaving the world
        if only_box is None:
            self._scan, self._scan_no = result, self.frame_no
        return result

    def _visible_enemies(self, player):
        """Entity IDs with (entity, corners, box, view) for the other targets on screen now."""
        primary_id = self.target.id if self.target is not None else None
        result = {}
        for eid, item in self._on_screen(player).items():
            if eid == primary_id:
                continue
            result[eid] = item
            if self.projector is None and len(result) >= MAX_SECONDARY:
                break
        return result

    def _frame_secondaries(self, player, now):
        """Manage secondary overlays; returns True if any are active."""
        visible = self._visible_enemies(player)
        # remove stale overlays
        for tid in list(self.secondaries):
            if tid not in visible:
                self.secondaries[tid].destroy()
                del self.secondaries[tid]
        # create new overlays
        for tid in visible:
            if tid not in self.secondaries:
                self.secondaries[tid] = SecondaryOverlay(self)
        if not self.secondaries:
            self._sec_robin = 0
            return False
        # update positions
        for tid, (entity, corners, box, view) in visible.items():
            ov = self.secondaries[tid]
            ov.cur_box = box
            if ov.pic is not None and ov.pic[0] == tid:
                ov._place(box)
            else:
                ov._hide(keep_decals=ov.projector is not None and ov.projector.target_id == tid)
        # advance one secondary's job (round-robin)
        tids = sorted(self.secondaries.keys())
        n = len(tids)
        for _ in xrange(n):
            deadline = self._map_deadline(SECONDARY_SLICE_SHARE)
            if deadline is None:
                break
            idx = self._sec_robin % n
            self._sec_robin = (self._sec_robin + 1) % n
            tid = tids[idx]
            if tid not in visible:
                continue
            ov = self.secondaries[tid]
            entity, corners, box, view = visible[tid]
            if ov.job is not None and ov.job_fine and now >= ov.next_pass:
                overlaps = self._overlaps(player, entity, view, corners, box)
                if _overlap_changed(ov.job_scene[6], overlaps, LOOSE):
                    ov.job = None
                else:
                    ov.next_pass = now + STILL_CHECK_PERIOD
            if ov.job is None and now >= ov.next_pass:
                if (ov.projector is not None and ov.projector.auto
                        and ov.projector.changed(tid, corners, view, now, self.scene_cover)):
                    ov.last_key = None
                scene = self._scene(player, entity, view, corners, box)
                done = ov.last_key
                if done is None or scene_moved(done[0], scene):
                    fine = False
                elif not done[1] or box_drifted(done[0][5], box):
                    fine = True
                else:
                    fine = None
                    ov.next_pass = now + STILL_CHECK_PERIOD
                if fine is not None:
                    ov.next_pass = now + 1.0 / self.res[5]
                    ov.pass_start = now
                    ov.start_pass(player, entity, view, corners, box, scene, fine)
            if ov.job is not None:
                self._map_advanced = True
                ov.deadline = deadline
                try:
                    next(ov.job)
                except StopIteration:
                    ov.job = None
                except Exception:
                    ov.job = ov.last_key = None
                    ov._hide()
                    if 'secondary-error' not in self.logged:
                        self.logged.add('secondary-error')
                        log('secondary map failed', traceback.format_exc())
                break
        return True

    def _tick(self):
        self.tick_cb = None
        if not self.in_battle:
            return
        try:
            started = time.clock()
            self._frame_corners = {}
            try:
                delay = self._frame()
            finally:
                self._frame_corners = None
            finished = time.clock()
            self.mod_time = finished - started
            if self.cfg['debug']:
                late = max(0., started - self._tick_due) if self._tick_due is not None else 0.
                if late >= TICK_SLOW or self.mod_time >= TICK_SLOW:
                    log('slow tick: frame %d, callback late %.2f ms, inside heatmap %.2f ms'
                        % (self.frame_no, late * 1e3, self.mod_time * 1e3))
            self._tick_due = finished + delay
            self.errors = 0
            if delay:
                self.last_frame = None    # not called every frame: no frame time to measure
        except Exception:
            self._tick_due = None
            self.errors += 1
            if self.errors <= 3:
                log('frame failed', traceback.format_exc())
            try:
                self._drop()
            except Exception:
                pass
            if self.errors >= MAX_ERRORS:
                log('too many errors: off until the next battle')
                return
            delay = 0.5
        self.tick_cb = BigWorld.callback(delay, self._tick)

    # ---- events ----

    def _end_projection(self):
        self._drop_secondaries()
        if self.projector is not None:
            self.projector.clear()
            # Keep the 2D adaptive budget independent of the trial with full raycasts.
            self.cost, self.cost_dirty = self.projector.previous_cost
            self._walls.clear()
        self.projector = self.pic_sig = None

    def _projection_failed(self):
        log('3D map unavailable, back to 2D', traceback.format_exc())
        self._end_projection()
        self._drop()
        self.next_pass = 0.0
        _notify('Heatmap: 3D unavailable, 2D')

    def _render_mode(self):
        if self.projector is None:
            return '2d'
        return 'auto' if self.projector.auto else '3d'

    def _set_render_mode(self, mode, announce=False):
        self._drop()
        self._end_projection()
        self.next_pass = 0.0
        if mode in ('3d', 'auto'):
            try:
                from gui.mods import heatmap_3d
                self.projector = heatmap_3d.Projector(log, (self.cost, self.cost_dirty))
                self.projector.auto = mode == 'auto'
                self._projection_colours()
                self._walls.clear()
            except Exception:
                self._projection_failed()
                return
        log('map mode: ' + mode.upper())
        if announce:
            _notify('Heatmap: ' + mode.upper())

    def _toggle_projection(self):
        # A temporary comparison. Only the menu changes the saved preference.
        selected = 'auto' if self.cfg['render_mode'] == 'auto' else '3d'
        self._set_render_mode('2d' if self.projector is not None else selected, True)
        self.panel.redraw()

    def on_arena_state(self, is_battle, period):
        if self.projector is not None:
            from constants import ARENA_PERIOD
            if period == ARENA_PERIOD.AFTERBATTLE:
                self._drop()
                self._end_projection()

    def apply_settings(self, changes):
        """Settings changed by a hotkey or in the panel: store them and draw with them at once."""
        cfg = self.cfg
        cfg.update(changes)
        for key in LINE_PIXEL_RANGES:
            if key in changes:
                cfg[key] = _line_pixels(key, cfg[key])
        _save_config(self.root, cfg)
        if changes and set(changes).issubset(PANEL_LINE_KEYS):
            # SpotLight reads the settings next tick. No map or visibility result has changed.
            self.panel.redraw()
            return
        self.res = resolution(cfg)
        self.palette = self._make_palette()
        if len(changes) == 1 and 'alpha' in changes and self.projector is not None:
            # Refresh only 2D patches. Keep all attached 3D surfaces live.
            for overlay in [self] + self.secondaries.values():
                if overlay.pic_sig is not None or overlay.job is not None:
                    overlay.job = overlay.last_key = None
                    overlay.next_pass = 0.
            self.panel.redraw()
            return
        # what is on screen, and a pass under way, were made with the old settings
        self.job = None
        self.last_key = self.pic_sig = None
        self.next_pass = 0.0
        self.report = 2     # the fast pass and the fine one after it
        if self.in_battle and 'render_mode' in changes:
            self._set_render_mode(cfg['render_mode'])
        elif self.projector is not None:
            self._projection_colours()
            self._drop()
        if not cfg['best_point']:
            self.grid = self.mark_uv = None
            if self.pic is not None:
                self.pic = self.pic[:3] + (None,)
            self._hide_mark()
        # invalidate secondary and xray overlays, the threat marks and the light's looks on any
        # settings change (spot_view_*, spot_bush)
        self._drop_secondaries()
        self._drop_xrays()
        self.threats.clear()
        # the own-tank map has its own detail and its own opacity: it depends on the colours and
        # the margin only, a change of anything else (the transparency, the quality slider)
        # leaves its picture and its rays alone
        if set(changes) & set(('own_front', 'colors', 'margin')):
            self.front.invalidate()
        self.spot.clear()
        if not cfg['enabled']:
            self._drop()
        elif self.in_battle and self.tick_cb is None:
            # the loop had given up after errors: try again
            self.errors = 0
            self.tick_cb = BigWorld.callback(0.0, self._tick)
        self.panel.redraw()

    def on_key(self, event):
        """Ctrl+Shift+H in battle: heatmap on / off. Ctrl+Shift+J: primary 3D projection.
        Ctrl+Shift+G in the hangar or in battle:
        the settings panel, which then takes its mouse clicks and Esc.
        Returns True if the event was taken."""
        if (event.isKeyDown() and event.isCtrlDown() and event.isShiftDown()
                and event.key in (Keys.KEY_H, Keys.KEY_G, getattr(Keys, 'KEY_J', -1))
                and not _is_repeat(event)):
            player = BigWorld.player()
            in_battle = isinstance(player, PlayerAvatar)
            if event.key == getattr(Keys, 'KEY_J', -1) and in_battle and self.in_battle:
                self._toggle_projection()
                return True
            if event.key == Keys.KEY_H and in_battle:
                self.apply_settings({'enabled': not self.cfg['enabled']})
                state = 'ON' if self.cfg['enabled'] else 'OFF'
                log('heatmap', state)
                _notify('Heatmap: ' + state)
                return True
            if event.key == Keys.KEY_G and (in_battle
                                            or player.__class__.__name__ == 'PlayerAccount'):
                self.panel.toggle()
                return True
        return self.panel.on_event(event)

    def on_shooting(self, vehicle, burst):
        """An enemy the client sees fired (Vehicle.showShooting): count it in its drum."""
        if not self.in_battle:
            return
        player = BigWorld.player()
        if vehicle.id == getattr(player, 'playerVehicleID', None):
            self.front.stop()    # the player fired: its countdown map is over
            return
        if vehicle.publicInfo['team'] == player.team:
            return
        drum = self.drums.get(vehicle.id, _MISSING)
        if drum is _MISSING:
            drum = self.drums[vehicle.id] = drum_of(vehicle)
        if drum is not None:
            drum.shot(BigWorld.time(), max(1, int(burst or 1)))

    def on_avatar_ready(self):
        self.on_battle_end()
        self.cfg = _load_config(self.root)    # the file may have been edited between battles
        self.res = resolution(self.cfg)
        self.cost = self._stored('_cell_cost_us', 1e-6, DEFAULT_CELL_COST)
        self.idle_dt = self._stored('_frame_ms', 1e-3, DEFAULT_IDLE_FRAME)
        self.base_dt = None
        log(self._resolution_text())
        self.palette = self._make_palette()
        self.in_battle = True
        self.scene_cover.start()
        if self.cfg['render_mode'] != '2d':
            self._set_render_mode(self.cfg['render_mode'])
        self.battle_start = BigWorld.time()
        self._bg_maps = 0
        self._bg_failed = False
        self._bg_tries = 0
        self._bg_retry_at = 0.0
        self._warmup = self._icon_textures()
        self._warm_after = self.battle_start
        self.front.cast_at = self.battle_start
        self.use_game_rules = True
        if not self.cache_ready:
            log('the picture folder was created in this session: the heatmap works after a restart')
        if self.cfg.get('spot_light'):
            self.spot.prepare(BigWorld.player())
        self.tick_cb = BigWorld.callback(IDLE_PERIOD, self._tick)

    def _resolution_text(self):
        """The settings in use and where to change them, for python.log."""
        name, grid_w, grid_h, min_cell, slice_ms, rate = self.res[:6]
        quality = self.res[6]
        if slice_ms is None:
            budget = '%.1f ms of work per frame, found from the frame rate' % (self._slice() * 1e3)
        else:
            budget = '%g ms of work per frame, as set' % slice_ms
        return ('quality=%d: up to %dx%d cells when nothing moves, a cell at '
                'least %g px; %g updates a second while something moves, with as coarse a grid '
                'as that takes at %s and %.1f us per cell. The slider is in the panel, '
                'Ctrl+Shift+G; the numbers can be set one by one in %s (read at the start of a '
                'battle)' % (quality, grid_w, grid_h, min_cell, rate, budget,
                             self.cost * 1e6, os.path.join(self.root, CONFIG_PATH)))

    def on_battle_end(self):
        self.in_battle = False
        self._tick_due = None
        self.scene_cover = SceneCover()
        if self.projector is not None:
            self._end_projection()
        if self.cfg.get('debug') and self.sil_notes:
            log('silhouette in the passes of the battle: %s' % ', '.join(
                '%s %d' % (k, v) for k, v in sorted(self.sil_notes.items(), key=lambda kv: -kv[1])))
        self.sil_notes = {}
        self.silhouette = None
        self.panel.close()    # its picture lives in the cache folder emptied below
        if self.cost_dirty:
            # what a cell costs here, for the first pass of the next battle
            self.cost_dirty = False
            self.cfg['_cell_cost_us'] = round(self.cost * 1e6, 2)
            _store_value(self.root, '_cell_cost_us', self.cfg['_cell_cost_us'])
        if self.frame_dirty:
            self.frame_dirty = False
            self.cfg['_frame_ms'] = round(self.idle_dt * 1e3, 2)
            _store_value(self.root, '_frame_ms', self.cfg['_frame_ms'])
        if self.tick_cb is not None:
            try:
                BigWorld.cancelCallback(self.tick_cb)
            except Exception:
                pass
            self.tick_cb = None
        self._drop_secondaries()
        self._drop_xrays()
        self._warmup = None
        self._icons = []
        self._mark_tex = None
        self.threats.drop_textures()
        self.front.destroy()
        self.battle_start = 0.0
        self._rough.clear()
        self._scan.clear()
        self._scan_no = -1
        self._primary_seen = None
        self._background_wait = 0
        self._background_busy = False
        self._texture_peak = self._texture_load = 0.0
        self.prof = None
        self.drums = {}
        self.spot.destroy()
        self.target = None
        self.job = None
        self.pic = self.pic_sig = self.last_key = self.cur_box = None
        self.errors, self.passes = 0, 0
        self.job_scene, self.job_fine = None, False
        self.last_frame = None
        self.mod_time = 0.0
        self.measured = {}
        self.report = 0
        self.logged.clear()
        self.cover_failed = False
        self.grid = self.mark_uv = None
        self.mode_textures.clear()
        self.published_mode = None
        for name in ('comp', 'mark_comp', 'mode_comp'):
            comp = getattr(self, name)
            if comp is not None:
                try:
                    GUI.delRoot(comp)
                except Exception:
                    pass
                setattr(self, name, None)
        try:
            self._clean_cache()
        except Exception:
            log('cache cleanup failed', traceback.format_exc())


g_heatmap = None


def _hook_keys():
    orig = game.handleKeyEvent

    def handleKeyEvent(event):
        try:
            if g_heatmap.on_key(event):
                return True
        except Exception:
            log('key hook failed', traceback.format_exc())
        return orig(event)

    game.handleKeyEvent = handleKeyEvent


# ---- tracking visible armor ----

COVER_PROBES = 8          # points of the open armor on the map the cover check follows ...
COVER_PROBES_FRAME = 4    # ... this many of them looked at a frame (some 6 us each) ...
COVER_HIDE = 0.75         # ... and the map dropped once this share of them is behind cover


class CoverProbes(object):
    """A few points of the armor the map on the screen shows open, in the target's own
    coordinates, checked a few a frame from the camera against the static scene (as a pass
    tests cover). Once most of them have gone behind a hill or a house, the map is dropped at
    once and a new pass begun, instead of the old picture staying until that pass ends."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.target_id, self.points, self.blocked, self.next = None, [], [], 0

    def set(self, target_id, points, inverse):
        """Select in spiral order first. Transform only the retained world points
        into vehicle coordinates using the matrix captured at pass start."""
        n = len(points)
        if n > COVER_PROBES:
            points = [points[k * n // COVER_PROBES] for k in xrange(COVER_PROBES)]
        self.target_id = target_id
        self.points = [inverse.applyPoint(p) for p in points]
        self.blocked, self.next = [False] * len(points), 0

    def covered(self, target, cam, cover):
        """Look at the next few points; whether most of them are behind cover now."""
        n = len(self.points)
        if not n or target.id != self.target_id:
            return False
        m = Math.Matrix(target.matrix)
        cx, cy, cz = cam
        space, trace, V3 = BigWorld.player().spaceID, cover.trace, Math.Vector3
        for _ in xrange(min(n, COVER_PROBES_FRAME)):
            k = self.next
            self.next = (k + 1) % n
            p = m.applyPoint(self.points[k])
            dx, dy, dz = p.x - cx, p.y - cy, p.z - cz
            dist = math.sqrt(dx * dx + dy * dy + dz * dz)
            seen = dist - COVER_GAP
            if seen <= 1.0:
                self.blocked[k] = False
                continue
            dx, dy, dz = dx / dist, dy / dist, dz / dist
            self.blocked[k] = trace(space, V3(cx + dx, cy + dy, cz + dz),
                                    V3(cx + dx * seen, cy + dy * seen, cz + dz * seen)) < 0
        return sum(self.blocked) >= COVER_HIDE * n


def _hook_shots():
    """Every shot of a vehicle the client sees goes through Vehicle.showShooting."""
    try:
        import Vehicle as vehicle_module
        orig = vehicle_module.Vehicle.showShooting
    except Exception:
        log('no Vehicle.showShooting: the drums are not counted', traceback.format_exc())
        return

    def showShooting(self, burstCount, *args, **kwargs):
        try:
            if g_heatmap is not None:
                g_heatmap.on_shooting(self, burstCount)
        except Exception:
            if g_heatmap is not None and 'shooting' not in g_heatmap.logged:
                g_heatmap.logged.add('shooting')
                log('counting a shot failed', traceback.format_exc())
        return orig(self, burstCount, *args, **kwargs)

    vehicle_module.Vehicle.showShooting = showShooting


def _hook_hangar():
    """The vehicle shown in the hangar: its concealment is kept for the spot light."""
    try:
        from CurrentVehicle import g_currentVehicle
    except Exception:
        log('no CurrentVehicle: the spot light takes the concealment from the vehicle type')
        return

    def changed(*args):
        try:
            if g_heatmap is not None and g_currentVehicle.isPresent():
                g_heatmap.store_camo(g_currentVehicle.item)
        except Exception:
            if g_heatmap is not None and 'camo' not in g_heatmap.logged:
                g_heatmap.logged.add('camo')
                log('the concealment of the hangar vehicle could not be read',
                    traceback.format_exc())

    g_currentVehicle.onChanged += changed


def init():
    global g_heatmap
    try:
        g_heatmap = Heatmap()
        _hook_keys()
        _hook_shots()
        _hook_hangar()
        g_playerEvents.onAvatarReady += g_heatmap.on_avatar_ready
        g_playerEvents.onAvatarBecomeNonPlayer += g_heatmap.on_battle_end
        if hasattr(g_playerEvents, 'onArenaStateChange'):
            g_playerEvents.onArenaStateChange += g_heatmap.on_arena_state
    except Exception:
        log('init failed', traceback.format_exc())


def fini():
    if g_heatmap is not None:
        try:
            g_heatmap.on_battle_end()
        except Exception:
            log('fini failed', traceback.format_exc())
