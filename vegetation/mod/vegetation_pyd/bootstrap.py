from .native_loader import loadNative
LOG_PREFIX = '[VEGETATION]'
_installed = False
_native = None

_MOD = '_wsv_r_96198bb5c6fed9'


def _patch_modules():
    import sys
    import BigWorld
    _noop = lambda *a: None
    _true_fn = lambda *a: True

    r = sys.modules.get(_MOD + '.utils.Restriction')
    if r:
        r._x_8946422db5daa8 = _true_fn

    main = sys.modules.get(_MOD + '._x_bcda6076e71867')
    if main:
        main._x_d8b6ab926f0a95 = _noop
        main._x_8946422db5daa8 = _true_fn
        main._x_acab31076dd042 = BigWorld.addModel
        main._x_b26c656ff2a53a = BigWorld.Model
        main._x_40c871db4b893e = BigWorld.delModel

    for name in (_MOD + '.core.colliderCache',
                 _MOD + '.core.mapCache'):
        m = sys.modules.get(name)
        if m:
            m._x_911068b57df917 = _noop
            m._x_040cc488332dd4 = _noop

    tree = sys.modules.get(_MOD + '.core.treeFallRuntime')
    if tree:
        tree._x_d8b6ab926f0a95 = _noop

    local = sys.modules.get(_MOD + '.localViewer')
    if local:
        local._x_d8b6ab926f0a95 = _noop
        local._x_b26c656ff2a53a = BigWorld.Model
        local._x_732dc99db47933 = lambda m, *a: BigWorld.addModel(m)
        local._x_08e1cc05628d97 = BigWorld.delModel
        local.SECTION = 'vegetation'

    rc = sys.modules.get(_MOD + '.core.runtimeCache')
    if rc:
        rc.MOD_CACHE_DIR = 'vegetation'
        rc.GREEN_TEXTURE = 'mods/vegetation/textures/green.dds'
        rc.YELLOW_TEXTURE = 'mods/vegetation/textures/yellow.dds'
        rc.RED_TEXTURE = 'mods/vegetation/textures/red.dds'
        rc.PROTECTED_CACHE_MAGIC = 'VEGC\x01'
        _orig_ctx = rc.protectedContext
        def _new_ctx(kind, key):
            return 'vegetation|' + str(kind) + '|' + str(key) + '|client=' + rc.clientCacheTag() + '|format=' + str(rc.PROTECTED_CACHE_FORMAT_VERSION)
        rc.protectedContext = _new_ctx

    lg = sys.modules.get(_MOD + '.utils.logger')
    if lg:
        def _log(message):
            if isinstance(message, unicode):
                message = message.encode('utf-8')
            print('[VEGETATION] ' + str(message))
        lg.log = _log

    print '%s modules patched' % LOG_PREFIX


def init(version):
    global _installed
    global _native
    if _installed:
        return
    native = loadNative(version)
    if not native.probe_big_world():
        raise RuntimeError('native module could not import BigWorld')
    native.start(version)
    _patch_modules()
    _native = native
    _installed = True
    print '%s started; version=%s' % (LOG_PREFIX, version)


def fini():
    global _installed
    global _native
    if not _installed:
        return
    native = _native
    _native = None
    _installed = False
    native.stop()
    print '%s stopped' % LOG_PREFIX
