"""Run under Python 2.7 after building. Load the packaged sources from the ZIP."""
import glob
import os
import shutil
import sys
import tempfile
import types
import zipfile

sys.dont_write_bytecode = True



class Stub(object):
    def __init__(self, **fields):
        self.__dict__.update(fields)


class Event(list):
    def __iadd__(self, fn):
        self.append(fn)
        return self

    def __isub__(self, fn):
        self.remove(fn)
        return self

    def __call__(self, *args):
        for fn in list(self):
            fn(*args)


def module(name, **fields):
    parent, _, child = name.rpartition('.')
    if parent:
        owner = sys.modules.get(parent) or module(parent)
        if not hasattr(owner, '__path__'):
            owner.__path__ = []
    m = types.ModuleType(name)
    if parent:
        setattr(owner, child, m)
    m.__dict__.update(fields)
    sys.modules[name] = m
    return m


class Singleton(object):
    def __new__(cls):
        if not hasattr(cls, '_instance'):
            cls._instance = object.__new__(cls)
            if hasattr(cls, '_singleton_init'):
                cls._instance._singleton_init()
        return cls._instance


class Delayer(object):
    def stopCallback(self, fn):
        pass

    def delayCallback(self, delay, fn):
        pass


class Model(object):
    def __init__(self, path):
        self.visible = False

    def addMotor(self, motor):
        pass


def noop(*args):
    pass


pending = []


def process(fn):
    def run(*args):
        task = fn(*args)
        if next(task, None) is not None:
            pending.append(task)
    return run


def drain():
    while pending:
        list(pending.pop())


with open('mod/mod_vegetation.py') as entry:
    version = next(line.split("'")[1] for line in entry if line.startswith('VERSION ='))
package = 'build/vegetation_%s.mtmod' % version
archive = zipfile.ZipFile(package)
sys.path.insert(0, package + '/res/scripts/client/gui/mods')
sources = dict((p[4:], archive.read(p)) for p in archive.namelist()
               if p.startswith('res/mods/vegetation/python/'))
assert len(sources) == 21
for data in sources.values():
    assert 'wotstat' not in data.lower() and '_wsv_g_' not in data


def section(path):
    if path in sources:
        return Stub(asBinary=sources[path])


module('ResMgr', openSection=section, isFile=lambda path: path in sources)
keys = Event()
events = Stub(onAvatarBecomeNonPlayer=Event())
module('PlayerEvents', g_playerEvents=events)
module('gui', InputHandler=Stub(g_instance=Stub(onKeyUp=keys)))
module('gui.Scaleform.genConsts.BATTLE_MESSAGES_CONSTS',
       BATTLE_MESSAGES_CONSTS=Stub(COLOR_YELLOW=0, COLOR_GOLD=1))
module('gui.Scaleform.genConsts.BATTLE_VIEW_ALIASES', BATTLE_VIEW_ALIASES=Stub(PLAYER_MESSAGES=1))
module('gui.Scaleform.framework', WindowLayer=Stub())
module('gui.shared.personality', ServicesLocator=Stub(appLoader=Stub(getDefBattleApp=noop)))
module('gui.Scaleform.daapi.view.battle.shared.messages.fading_messages', _COLOR_TO_METHOD={})
module('helpers', getClientLanguage=lambda: 'ru', isPlayerAvatar=lambda: True)
module('helpers.CallbackDelayer', CallbackDelayer=Delayer)
module('adisp', adisp_process=process)
module('shared_utils', awaitNextFrame=lambda: 1)
module('Event', SafeEvent=Event)
module('Singleton', Singleton=Singleton)
module('AreaDestructibles', g_destructiblesManager=None)
module('DestructiblesCache')
module('physics_shared')
module('ArenaType', getVisibilityMask=lambda arena: 1)
module('Math', Vector3=noop, Matrix=lambda: Stub(setElement=noop))
module('Keys', KEY_F=1, KEY_F2=2, KEY_F3=3, KEY_LCONTROL=4, KEY_RCONTROL=5)
attached = []
down = set()
player = Stub(arenaTypeID=1, arena=Stub(arenaType=Stub(geometryName='test')))
temp = tempfile.mkdtemp(dir=os.path.abspath('build'))
module('BigWorld', Model=Model, Servo=noop, addModel=attached.append,
       isKeyDown=down.__contains__, player=lambda: player,
       getPreferencesFilePath=lambda: temp, getSpaceItemsVisibilityMask=noop,
       getFallingParams=noop, solveDestructibleFallPitch=noop, checkDestructibleIsBush=noop)
import vegetation_pyd
module('vegetation_pyd.native_loader', loadNative=lambda v: Stub(probe_big_world=lambda: True))
from vegetation_pyd import bootstrap as b


def check():
    missing = 'mods/vegetation/python/wsv/core/mapCache.py'
    data = sources.pop(missing)
    try:
        b.init('test')
        raise AssertionError('missing module accepted')
    except ImportError as error:
        assert missing in str(error), error
    assert not any(n.startswith(b._ROOT) for n in sys.modules)
    sources[missing] = data
    b.init('test')
    b.init('test')
    c = b._controller
    assert len(b._loaded) == 21 and keys == [c.handleKeyUpEvent]
    assert len(events.onAvatarBecomeNonPlayer) == len(c.restriction.onRestrictionChange) == 1
    rc = sys.modules[b._ROOT + '.core.runtimeCache']
    path = os.path.join(temp, 'cache')
    rc.writeProtected(path, {'value': 3}, 'key')
    assert rc.readProtected(path, 'key') == {'value': 3}
    try:
        rc.readProtected(path, 'other')
        raise AssertionError('wrong context accepted')
    except ValueError:
        pass

    packages = '../../res/packages/'
    if glob.glob(packages + '01_karelia_bin.pkg'):
        name = 'spaces/01_karelia/space.bin'
        with zipfile.ZipFile(packages + '01_karelia_bin.pkg') as z:
            sources[name] = z.read(name)
        maps = sys.modules[b._ROOT + '.core.mapCache']
        vegetation = maps.loadMapVegetation('01_karelia', temp, 'test')
        del sources[name]
        assert vegetation and maps.loadMapVegetation('01_karelia', temp, 'test') == vegetation
        cache = c.getColliderCache()
        cache.densities._densities = {}
        with zipfile.ZipFile(packages + '01_karelia.pkg') as z:
            for asset in z.namelist():
                if not asset.endswith('.srt'):
                    continue
                sources[asset] = z.read(asset)
                meta = cache.densities.metadataFor(asset, 1)
                if cache.ensureColliderModel(asset, meta):
                    cache.purgeMaterializedFiles()
                    assert cache.ensureColliderModel(asset, meta)
                    assert cache.metrics()['protectedHits'] == 1
                    break
            else:
                raise AssertionError('no collider exported')

    c.vegetationDataArena = 'test'
    entry = dict(visibilityMask=1, matrix=[[0]*4]*4, destrIndex=1)
    c.vegetationData = [dict(entry, asset='a')]*101 + [dict(entry, asset='b')]
    cache = c.getColliderCache()
    cache.densities._densities = {'a': 0.5}
    cache.ensureColliderModel = lambda asset, meta: asset
    keys(Stub(key=1))
    assert not attached
    keys(Stub(key=2))
    drain()
    assert len(attached) == 101 and all(m.visible for m in attached)
    keys(Stub(key=3))
    drain()
    assert len(attached) == 102 and attached[-1].visible
    keys(Stub(key=3))
    drain()
    assert not attached[-1].visible
    down.add(5)
    keys(Stub(key=1))
    drain()
    assert not any(m.visible for m in attached)
    keys(Stub(key=2))
    assert pending
    c.markers = [object()]
    events.onAvatarBecomeNonPlayer()
    drain()
    assert not (c.markers or c.colliders or c.colliderInstances or c.showColliders or c.collidersProcessing)
    assert len(attached) == 102
    b.fini()
    b.fini()
    assert not (keys or events.onAvatarBecomeNonPlayer or c.restriction.onRestrictionChange)
    b.init('test')
    b.fini()


try:
    check()
    print 'OK'
finally:
    shutil.rmtree(temp)
