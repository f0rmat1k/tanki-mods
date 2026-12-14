from __future__ import absolute_import
import sys
import types
import ResMgr

from .native_loader import loadNative

_ROOT = '_wsv_r_96198bb5c6fed9'
_MAIN = '_x_bcda6076e71867'
_PACKAGES = ('', 'utils', 'core', 'core.unpack')
_MODULES = (
    'utils.logger', 'utils.BigWorldCompat', 'utils.Restriction',
    'utils.i18n', 'utils.battleMessages', 'utils.visibilityMask',
    'core.unpack.spaceBinUnpacker', 'core.unpack.srtCollisionUnpacker',
    'core.unpack.wotModelExporter', 'core.runtimeCache', 'core.densityCache',
    'core.colliderCache', 'core.mapCache', 'core.treeFallRuntime',
    'core.treeFallTransform', 'localViewer', _MAIN,
)
_loaded = []
_controller = None


def _load(name):
    package = name in _PACKAGES
    fullname = _ROOT + ('.' + name if name else '')
    if fullname in sys.modules:
        raise ImportError('module already registered: ' + fullname)
    path = 'mods/vegetation/python/wsv/' + name.replace('.', '/')
    if package:
        path += ('/' if name else '') + '__init__'
    path += '.py'
    section = ResMgr.openSection(path)
    if section is None:
        raise ImportError('missing source: ' + path)
    code = compile(str(section.asBinary), path, 'exec')
    module = types.ModuleType(fullname)
    module.__file__ = path
    parent, _, child = fullname.rpartition('.')
    module.__package__ = fullname if package else parent
    if package:
        module.__path__ = []
    sys.modules[fullname] = module
    _loaded.append(module)
    if parent:
        setattr(sys.modules[parent], child, module)
    exec code in module.__dict__
    return module


def _unload():
    while _loaded:
        module = _loaded.pop()
        if sys.modules.get(module.__name__) is module:
            del sys.modules[module.__name__]


def init(version):
    global _controller
    if _controller is not None:
        return
    if not loadNative(version).probe_big_world():
        raise RuntimeError('native module could not import BigWorld')
    try:
        for name in _PACKAGES + _MODULES:
            _load(name)
        cls = getattr(sys.modules[_ROOT + '.' + _MAIN], _MAIN)
        _controller = cls(version)
    except Exception:
        _unload()
        raise
    print '[VEGETATION] started; version=' + version


def fini():
    global _controller
    if _controller is None:
        return
    try:
        _controller.dispose()
    finally:
        _controller = None
        _unload()
    print '[VEGETATION] stopped'
