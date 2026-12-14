import hashlib, imp, os, sys, ResMgr
MODULE_NAME = 'wotstat_vegetation_native'
NATIVE_RESOURCE_PATH = 'mods/vegetation/native/vegetation_native.pyd'
LESTA_BRIDGE_RESOURCE_PATH = 'mods/vegetation/native/veg_py27.dll'


def _readResourcePayload(resourcePath):
    section = ResMgr.openSection(resourcePath, True)
    if section is None:
        raise ImportError('native resource is missing: ' + resourcePath)
    payload = section.asBinary
    if not isinstance(payload, str):
        payload = str(payload)
    if not payload:
        raise ImportError('native resource is empty: ' + resourcePath)
    return payload


def _getCacheRoot(version, digest):
    executablePath = os.path.abspath(sys.executable)
    gameRoot = os.path.dirname(os.path.dirname(executablePath))
    return os.path.join(gameRoot, 'mods', 'temp', 'vegetation.pyd', version, digest)


def _writeIfChanged(path, payload):
    if os.path.isfile(path):
        existing = open(path, 'rb')
        try:
            if existing.read() == payload:
                return
        finally:
            existing.close()

    temporaryPath = path + '.tmp'
    output = open(temporaryPath, 'wb')
    try:
        output.write(payload)
        output.flush()
    finally:
        output.close()

    if os.path.isfile(path):
        os.remove(path)
    os.rename(temporaryPath, path)


def loadNative(version):
    loaded = sys.modules.get(MODULE_NAME)
    if loaded is not None:
        return loaded
    nativePayload = _readResourcePayload(NATIVE_RESOURCE_PATH)
    isLesta = os.path.basename(sys.executable).lower() == 'tanki.exe'
    bridgePayload = None
    digestBuilder = hashlib.sha256(nativePayload)
    if isLesta:
        bridgePayload = _readResourcePayload(LESTA_BRIDGE_RESOURCE_PATH)
        digestBuilder.update(bridgePayload)
    digest = digestBuilder.hexdigest()[:16]
    cacheRoot = _getCacheRoot(version, digest)
    if not os.path.isdir(cacheRoot):
        os.makedirs(cacheRoot)
    if isLesta:
        bridgePath = os.path.join(cacheRoot, 'veg_py27.dll')
        _writeIfChanged(bridgePath, bridgePayload)
        saved = sys.modules.get('python27')
        imp.load_dynamic('python27', bridgePath)
        if saved is not None:
            sys.modules['python27'] = saved
    modulePath = os.path.join(cacheRoot, 'vegetation_native.pyd')
    _writeIfChanged(modulePath, nativePayload)
    return imp.load_dynamic(MODULE_NAME, modulePath)
