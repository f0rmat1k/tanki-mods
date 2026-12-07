# -*- coding: utf-8 -*-
"""Part 'threat' of the offline test of mod_heatmap (see run_offline.py, which runs all the parts
at once). Threat marks over the enemies that can penetrate the player; old settings files."""
import os
TESTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
execfile(os.path.join(TESTS_DIR, 'harness.py'))
# as the core part leaves the camera
STATE.cam = look_at((0.0, 6.0, -12.0), (2.5, 1.5, 22.0))
STATE.target = enemy
frames(600)
# ---- threat marks: "!" over the enemies that can penetrate the player ----
def gun_of(*shells):
    """A gun descriptor with shots of (penetration, premium?, kind)."""
    return Obj(shots=tuple(
        Obj(piercingPower=(pen, pen), maxDistance=720.0,
            shell=Obj(kind=kind, caliber=100.0, isGold=gold, compactDescr=2000 + n,
                      type=Obj(mechanics='LEGACY'), piercingPowerRandomization=0.25))
        for n, (pen, gold, kind) in enumerate(shells)))


def threat(vid):
    f = g.threats.found.get(vid)
    return f[0] if f is not None else 'not looked at'


def relook(n=120):
    g.threats.clear()
    frames(n)


check(not g.threats.marks and not g.threats.found,
      'no threat marks while the player has no vehicle in the world')
g.cfg['debug'] = True
# the heatmap's target would stand between: out of the way, and one with no gun known aside
STATE.target = None
del ENTITIES[enemy.id]
nogun = Vehicle(62, 2, (-10.0, 0.0, 30.0), 0.0)
ENTITIES[nogun.id] = nogun
me = Vehicle(1, 1, (0.0, 0.0, 0.0), 0.0)      # the player's own vehicle, its front to +z
ENTITIES[me.id] = me
# the own-tank map casts through the player's collisions too, and its grid is now much finer:
# out of the way of the threat counts below (the front part tests it on its own)
g.apply_settings({'own_front': False})
shooter = Vehicle(60, 2, (0.0, 0.0, 40.0), math.radians(180.0))
shooter.typeDescriptor.gun = gun_of((175.0, False, 'ARMOR_PIERCING'),
                                    (230.0, True, 'ARMOR_PIERCING_CR'),
                                    (30.0, False, 'HIGH_EXPLOSIVE'))
ENTITIES[shooter.id] = shooter
STATE.cam = look_at((0.0, 6.0, -12.0), (0.0, 1.5, 22.0))
roots_before = len(ROOTS)
frames(120)
check(threat(shooter.id) == 'standard', 'a gun that penetrates the front with its standard '
      'shell: green (%r)' % (threat(shooter.id),))
found = g.threats.found[shooter.id]
std_area = found[3][0]
print('     front: open %.2f m2, standard %.2f m2' % (found[4], std_area))
check(1.2 < std_area < 2.4 and found[4] > 3.0,
      'the upper front plate counts (%.2f m2), the lower one does not' % std_area)
check(threat(nogun.id) is None and nogun.id not in g.threats.marks,
      'an enemy whose gun is not known gets no mark')
mark_item = g.threats.marks.get(shooter.id)
print('     mark %r, roots %d -> %d' % (mark_item and (mark_item[0].visible, mark_item[1],
                                                   mark_item[0].textureName),
                                     roots_before, len(ROOTS)))
check(mark_item is not None and mark_item[0].visible and mark_item[1] == 'standard'
      and 'threat_standard' in mark_item[0].textureName and mark_item[0] in ROOTS
      and len([r for r in ROOTS if 'threat' in r.textureName]) == 1,
      'a green "!" on screen')
tm = mark_item[0]
sbox = hm.View().box(hm.target_corners(shooter))
check(abs(tm.position[0] + tm.width / 1920.0 - (sbox[0] + sbox[2]) / 2.0) < 0.05
      and tm.position[1] - tm.height * 2.0 / 1080.0 >= sbox[3] + 75 * 2.0 / 1080 - 1e-6
      and tm.position[1] - tm.height * 2.0 / 1080.0 < sbox[3] + 75 * 2.0 / 1080 + 0.08,
      'it stands over the middle of the vehicle, 75 px above it (over the marker of the game)')
g.apply_settings({'marks_raise': 0})
frames(30)
tm = g.threats.marks[shooter.id][0]
check(tm.position[1] - tm.height * 2.0 / 1080.0 < sbox[3] + 0.08, 'marks_raise 0: right over it')
g.apply_settings({'marks_raise': 75})
frames(30)
with open(os.path.join(CACHE, g.threats.tex['standard'].split('/')[-1]), 'rb') as f:
    open(os.path.join(OUT, 'threat_standard.png'), 'wb').write(f.read())
# nothing moves: the answer stands without new rays
calls = me.appearance.collisions.calls
frames(60)      # still within THREAT_RECAST of the look
check(me.appearance.collisions.calls == calls and threat(shooter.id) == 'standard',
      'nothing moved: no new rays (%d)' % (me.appearance.collisions.calls - calls))
# the lower front plate counted too: more area
hm.LFP_HEIGHT = 0.0
relook()
check(g.threats.found[shooter.id][3][0] > std_area + 1.0,
      'with the lower front plate counted it is bigger (%.2f m2)' % g.threats.found[shooter.id][3][0])
hm.LFP_HEIGHT = 0.5
# only the premium shell penetrates the front: yellow
shooter.typeDescriptor.gun = gun_of((100.0, False, 'ARMOR_PIERCING'),
                                    (175.0, True, 'ARMOR_PIERCING_CR'))
relook()
check(threat(shooter.id) == 'gold' and g.threats.marks[shooter.id][1] == 'gold'
      and 'threat_gold' in g.threats.marks[shooter.id][0].textureName,
      'only the premium shell penetrates: yellow (%r)' % (threat(shooter.id),))
with open(os.path.join(CACHE, g.threats.tex['gold'].split('/')[-1]), 'rb') as f:
    open(os.path.join(OUT, 'threat_gold.png'), 'wb').write(f.read())
# neither does: no mark
shooter.typeDescriptor.gun = gun_of((100.0, False, 'ARMOR_PIERCING'),
                                    (110.0, True, 'ARMOR_PIERCING_CR'))
relook()
check(threat(shooter.id) is None and (shooter.id not in g.threats.marks
                                      or not g.threats.marks[shooter.id][0].visible),
      'neither penetrates: no mark')
# the same gun from the side: the 80 mm side gives way
shooter.matrix.setRotateY(math.radians(-90.0))
shooter.matrix.translation = (30.0, 0.0, 1.0)
STATE.cam = look_at((0.0, 6.0, -12.0), (30.0, 1.0, 1.0))
relook()
print('     side: open %.2f m2, %r m2' % (g.threats.found[shooter.id][4],
                                         g.threats.found[shooter.id][3]))
check(threat(shooter.id) == 'standard', 'the side to it: green with the same gun')
# a building between: nothing open to the gun
shooter.matrix.setRotateY(math.radians(180.0))
shooter.matrix.translation = (0.0, 0.0, 40.0)
shooter.typeDescriptor.gun = gun_of((175.0, False, 'ARMOR_PIERCING'))
STATE.cam = look_at((0.0, 6.0, -12.0), (0.0, 1.5, 22.0))
relook()
check(threat(shooter.id) == 'standard', 'green again in the open')
WALL['x'] = 5.0
frames(260)
check(threat(shooter.id) is None and g.threats.found[shooter.id][4] == 0.0,
      'behind a building: nothing open to its gun, no mark (cast again though nothing moved)')
WALL['x'] = None
frames(260)
check(threat(shooter.id) == 'standard', 'out of cover: green again')
# a wreck between hides the vehicle from the gun as well
blocker = Vehicle(61, 2, (0.0, 0.0, 20.0), 0.0)
blocker.alive = False
blocker.matrix.translation = (0.0, 0.5, 20.0)
ENTITIES[blocker.id] = blocker
relook()
check(g.threats.found[shooter.id][4] < 2.0, 'a wreck on the line hides most of the vehicle '
      '(%.2f m2 open)' % g.threats.found[shooter.id][4])
del ENTITIES[blocker.id]
# the player's vehicle changes its collision model during a look: the old one is not called
freed = {'on': False, 'calls': 0}
my_old = me.appearance.collisions
real_my_old = my_old.collideAllWorld


def my_old_call(a, b):
    if freed['on']:
        freed['calls'] += 1
    return real_my_old(a, b)


my_old.collideAllWorld = my_old_call
g.res = g.res[:4] + (0.2,) + g.res[5:]        # small slices: a look over many frames
g.threats.clear()
frames(2)
check(g.threats.job is not None, 'a look under way')
freed['on'] = True
me.appearance = Obj(collisions=Collisions(me), compoundModel=me.appearance.compoundModel)
frames(300)
g.res = g.res[:4] + (None,) + g.res[5:]
check(freed['calls'] == 0 and threat(shooter.id) == 'standard',
      'the old collision model of the player is not called after it changed (%d calls)'
      % freed['calls'])
# the marks without the heatmap, and off
g.apply_settings({'enabled': False})
frames(120)
check(threat(shooter.id) == 'standard' and g.threats.marks[shooter.id][0].visible,
      'the marks stay with the heatmap off')
g.apply_settings({'enabled': True})
game.handleKeyEvent(PANEL_KEY)
check(click(('toggle', 'threat_marks')) is True and g.cfg['threat_marks'] is False
      and saved()['threat_marks'] is False and not g.threats.marks,
      'the panel turns them off')
frames(60)
check(not g.threats.marks and not g.threats.found, 'off: no marks, no looks')
check(click(('toggle', 'threat_marks')) is True and g.cfg['threat_marks'] is True, 'and on')
panel_png('panel_threat.png')
game.handleKeyEvent(KeyEvent(1))
frames(120)
check(g.threats.marks[shooter.id][0].visible, 'the mark is back')
STATE.player.isVehicleAlive = False
frames(10)
check(not g.threats.marks, 'the player dies: the marks go')
STATE.player.isVehicleAlive = True
frames(120)

# ---- clip numbers: the shells in an enemy's drum ----
def numbers():
    return dict((eid, item) for eid, item in g.threats.clips.items() if item[0].visible)


check(not numbers(), 'a gun loaded a shell at a time: no number')
# the shooter's gun gets a drum of 4: the number stands beside the "!"
shooter.typeDescriptor.gun.clip = (4, 2.5)
shooter.typeDescriptor.gun.tags = frozenset(['clip'])
shooter.typeDescriptor.gun.reloadTime = 30.0
g.drums.clear()       # in the game a vehicle's gun is known once and does not change
relook()
num = numbers().get(shooter.id)
excl = g.threats.marks.get(shooter.id)
check(num is not None and num[1] == ('drum', 4, False)
      and 'hm_clip_drum_4_guess' in num[0].textureName
      and excl is not None and excl[0].visible,
      'a drum of 4, no shot seen: a pale 4 (a guess) and the "!" both over it')
with open(os.path.join(CACHE, num[0].textureName.split('/')[-1]), 'rb') as f:
    open(os.path.join(OUT, 'clip_drum_4.png'), 'wb').write(f.read())
ex, nx = excl[0], num[0]
sbox = hm.View().box(hm.target_corners(shooter))
left, right = ex.position[0], nx.position[0] + nx.width * 2.0 / 1920
middle = (sbox[0] + sbox[2]) / 2.0
check(ex.position[0] + ex.width * 2.0 / 1920 < nx.position[0]
      and abs((left + right) / 2.0 - middle) < 0.01,
      'side by side, not over each other, together over the middle of the vehicle')
check(abs((ex.position[1] - ex.height * 2.0 / 1080) - (nx.position[1] - nx.height * 2.0 / 1080))
      < 1e-6 and nx.height < ex.height, 'on one line at the bottom, the number smaller')
# with no "!" the number alone is in the middle
shooter.typeDescriptor.gun.shots = gun_of((50.0, False, 'ARMOR_PIERCING')).shots
relook()
num = numbers().get(shooter.id)
check(threat(shooter.id) is None and num is not None
      and abs(num[0].position[0] + num[0].width / 1920.0 - middle) < 0.01,
      'no "!": the number alone over the middle')
# an autoreloading gun: violet
auto = Vehicle(63, 2, (6.0, 0.0, 36.0), math.radians(180.0))
auto.typeDescriptor.gun = gun_of((50.0, False, 'ARMOR_PIERCING'))
auto.typeDescriptor.gun.clip = (3, 1.5)
auto.typeDescriptor.gun.tags = frozenset(['clip', 'autoreload'])
auto.typeDescriptor.gun.autoreload = Obj(reloadTime=(3.0, 3.0, 3.0))
ENTITIES[auto.id] = auto
frames(60)
num = numbers().get(auto.id)
check(num is not None and num[1] == ('autoreload', 3, False)
      and 'hm_clip_autoreload_3' in num[0].textureName,
      'an autoreloading gun of 3: its own color')
with open(os.path.join(CACHE, num[0].textureName.split('/')[-1]), 'rb') as f:
    open(os.path.join(OUT, 'clip_autoreload_3.png'), 'wb').write(f.read())


# ---- what is left in the drum, counted from the shots seen ----
def left(vid):
    item = g.threats.clips.get(vid)
    return item[1][1:] if item is not None and item[0].visible else None


def fire(vehicle, burst=1):
    vehicle.showShooting(burst, 0)       # what the server calls on the entity
    frames(2)


shown_before = getattr(shooter, 'shown', 0)
fire(shooter)
check(left(shooter.id) == (3, True) and shooter.shown == shown_before + 1,
      'a shot seen: 3 left, not a guess (and the game still gets the call)')
with open(os.path.join(CACHE, g.threats.clips[shooter.id][0].textureName.split('/')[-1]),
          'rb') as f:
    open(os.path.join(OUT, 'clip_drum_3_sure.png'), 'wb').write(f.read())
frames(2300)
check(left(shooter.id) == (3, False), 'a reload could be done by now: 3 is a guess')
for _ in range(3):
    fire(shooter)
    frames(200)
check(left(shooter.id) == (0, True), 'three more shots: empty for sure')
frames(2300)
check(left(shooter.id) == (0, False), 'the quickest reload could be over: 0 is a guess')
frames(800)
check(left(shooter.id) == (4, False), 'its own reload time over: full, a guess')
for _ in range(4):
    fire(shooter)
    frames(150)
check(left(shooter.id) == (0, True), 'four shots with no room for a reload: empty')
fire(shooter)
check(left(shooter.id) == (3, True), 'a shot from a drum taken for empty: a reload was missed, '
      'counted from full again')
fire(shooter, burst=2)
check(left(shooter.id) == (1, True), 'a burst of two counts two')
ally_gun = Vehicle(64, 1, (-6.0, 0.0, 30.0), 0.0)
ally_gun.typeDescriptor.gun = gun_of((50.0, False, 'ARMOR_PIERCING'))
ally_gun.typeDescriptor.gun.clip, ally_gun.typeDescriptor.gun.tags = (4, 2.5), frozenset(['clip'])
ally_gun.typeDescriptor.gun.reloadTime = 30.0
ENTITIES[ally_gun.id] = ally_gun
fire(ally_gun)
me.typeDescriptor.gun = ally_gun.typeDescriptor.gun
fire(me)
check(ally_gun.id not in g.drums and me.id not in g.drums and ally_gun.id not in g.threats.clips,
      'shots of allies and of the player are not counted, allies get no number')
del ENTITIES[ally_gun.id]
# an autoreloading gun: a shell back every 3 s
fire(auto)
check(left(auto.id) == (2, True), 'autoreload: a shot, 2 left')
frames(230)
check(left(auto.id) == (2, False), 'a shell could be back by now: a guess')
frames(80)
check(left(auto.id) == (3, False), 'its own time for a shell over: back to 3')
for _ in range(3):
    fire(auto)
    frames(50)
check(left(auto.id) == (0, True), 'three quick shots: empty')
frames(900)
check(left(auto.id) == (3, False), 'nine seconds later the clip is full again')
# a model of its own, not drawn: the numbers a drum gives at given times
d = hm.Drum('drum', 5, 20.0, ())
check(d.value(0.0) == (5, False), 'Drum: full, a guess before any shot')
for t in (1.0, 2.0, 3.0, 4.0, 5.0):
    d.shot(t, 1)
check(d.value(5.5) == (0, True) and d.value(19.9) == (0, True) and d.value(21.0) == (0, False)
      and d.value(25.5) == (5, False), 'Drum: emptied, then a guess, then full again')
d = hm.Drum('drum', 5, 20.0, ())
d.shot(0.0, 1)
d.shot(30.0, 1)
check(d.value(30.5) == (3, True), 'Drum: a long pause between shots keeps the count (no reload '
      'while shells are left)')

big = hm.number_png('12', 24, (255, 255, 255))
check(big[1] > hm.number_png('3', 24, (255, 255, 255))[1], 'two digits are wider than one')
# the numbers without the "!", and off
g.apply_settings({'threat_marks': False})
frames(60)
check(not g.threats.found and set(numbers()) == set([shooter.id, auto.id]),
      'the "!" off: the numbers stay')
game.handleKeyEvent(PANEL_KEY)
check(click(('toggle', 'clip_marks')) is True and g.cfg['clip_marks'] is False
      and saved()['clip_marks'] is False, 'the panel turns the numbers off')
panel_png('panel_clip.png')
game.handleKeyEvent(KeyEvent(1))
frames(60)
check(not numbers() and not g.threats.clips, 'both off: nothing over the enemies')
g.apply_settings({'threat_marks': True, 'clip_marks': True})
frames(60)
check(set(numbers()) == set([shooter.id, auto.id]), 'on again: the numbers are back')
del ENTITIES[auto.id]
frames(10)
check(auto.id not in g.threats.clips, 'an enemy that leaves takes its number along')
shooter.alive = False
frames(10)
check(shooter.id not in g.threats.marks and shooter.id not in g.threats.found,
      'the enemy dies: its mark goes')
del ENTITIES[shooter.id]
del ENTITIES[me.id]
del ENTITIES[nogun.id]
ENTITIES[enemy.id] = enemy
STATE.target = enemy
frames(10)
g.cfg['debug'] = False
g.apply_settings({'own_front': True})   # back on for the parts that follow

# settings files of earlier versions: the quality preset becomes a place on the new scale, and
# the numbers the old panel wrote do not outvote the slider
# legacy quality preset migration: quality -> balance -> resolution + speed -> quality 1-10
with open(CONFIG, 'w') as f:
    json.dump({'quality': 'max', 'updates_per_sec': 15, 'slice_ms': 8, 'grid_w': 192,
               'refresh_period': 0.25, 'smooth': True, 'alpha': 0.3, 'best_point': False}, f)
cfg = hm._load_config(ROOT)
# quality max -> balance 75 -> resolution + speed -> numeric quality
check(cfg['alpha'] == 0.3 and cfg['best_point'] is False
      and [cfg[k] for k in hm.TUNING_KEYS] == [None] * 5, 'quality max: numbers dropped')
mig_r, mig_s = hm._migrate_balance(75)
mig_q = hm._migrate_res_speed_to_quality(mig_r, mig_s)
check(cfg['quality'] == mig_q,
      'quality max -> balance 75 -> res/spd -> quality %d' % mig_q)
check(not set(('smooth', 'refresh_period', 'balance', 'resolution', 'speed')) & (set(cfg) | set(saved())),
      'settings that are gone leave the file')
# a file with balance and an explicit number: the number stays through migration
with open(CONFIG, 'w') as f:
    json.dump({'balance': 40, 'updates_per_sec': 9}, f)
cfg = hm._load_config(ROOT)
mig_r2, mig_s2 = hm._migrate_balance(40)
mig_q2 = hm._migrate_res_speed_to_quality(mig_r2, mig_s2)
check(cfg['quality'] == mig_q2 and cfg['updates_per_sec'] == 9,
      'balance 40 migrated to quality %d, numbers next to it are kept' % mig_q2)

finish()
