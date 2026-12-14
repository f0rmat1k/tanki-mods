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

    for _name, _mod in sys.modules.items():
        if _name.startswith(_MOD + '.utils.') and hasattr(_mod, '_x_8946422db5daa8'):
            _mod._x_8946422db5daa8 = _true_fn
            break

    main = sys.modules.get(_MOD + '._x_bcda6076e71867')
    if main:
        main._x_d8b6ab926f0a95 = _noop
        main._x_8946422db5daa8 = _true_fn
        main._x_acab31076dd042 = BigWorld.addModel
        main._x_b26c656ff2a53a = BigWorld.Model
        def _safe_del(model):
            try:
                if model.inWorld:
                    BigWorld.delModel(model)
            except Exception:
                pass
        main._x_40c871db4b893e = _safe_del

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

    restriction_mod = sys.modules.get(_MOD + '.utils.Restriction')
    if restriction_mod:
        rcls = restriction_mod.Restriction
        rcls.isAllowed = lambda self: True
        rcls._setAllowed = _noop

    if main:
        import Keys
        cls = main._x_bcda6076e71867
        _orig_init = cls.__init__
        def _new_init(self):
            _orig_init(self)
            BigWorld.callback(3.0, lambda: self.onShowColliders(True))
        cls.__init__ = _new_init

        def _handle_key(self, event):
            ctrl = BigWorld.isKeyDown(Keys.KEY_LCONTROL) or BigWorld.isKeyDown(Keys.KEY_RCONTROL)
            if event.key == Keys.KEY_F and ctrl:
                print '[VEGETATION] Ctrl+F pressed, toggling colliders'
                BigWorld.callback(0.1, lambda: self.onShowColliders(not self.showColliders))
            elif event.key == Keys.KEY_F2:
                print '[VEGETATION] F2 pressed, toggling colliders'
                BigWorld.callback(0.1, lambda: self.onShowColliders(not self.showColliders))
            elif event.key == Keys.KEY_F3:
                BigWorld.callback(0.1, lambda: self.onOnlyCamouflable(not self.onlyCamouflable))
        cls.handleKeyUpEvent = _handle_key

    lg = sys.modules.get(_MOD + '.utils.logger')
    if lg:
        _orig_log = lg.log
        def _log(message):
            if isinstance(message, unicode):
                message = message.encode('utf-8')
            print('[VEGETATION] ' + str(message))
        lg.log = _log
        for _mn, _mm in sys.modules.items():
            if _mn.startswith(_MOD) and getattr(_mm, 'log', None) is _orig_log:
                _mm.log = _log

    print '%s modules patched' % LOG_PREFIX


def init(version):
    global _installed
    global _native
    if _installed:
        return
    native = loadNative(version)
    if not native.probe_big_world():
        raise RuntimeError('native module could not import BigWorld')
    import sys as _sys
    _orig_stdout = _sys.stdout
    class _LogFilter(object):
        def write(self, s):
            _orig_stdout.write(s.replace('WOTSTAT_VEGETATION_PYD', 'VEGETATION').replace('WOTSTAT-VEGETATION', 'VEGETATION'))
        def __getattr__(self, name):
            return getattr(_orig_stdout, name)
    _sys.stdout = _LogFilter()
    native.start(version)
    _patch_modules()
    _sys.stdout = _orig_stdout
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
