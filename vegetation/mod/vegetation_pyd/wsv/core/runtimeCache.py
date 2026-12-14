import hashlib, marshal, os, re, shutil, sys, time, zlib
MOD_CACHE_DIR = 'vegetation'
DEFAULT_CACHE_VERSION = 'runtime-v1'
EXPORT_FORMAT_VERSION = 'wot-collider-export-v3'
MAP_CACHE_FORMAT_VERSION = 4
PROTECTED_CACHE_FORMAT_VERSION = 1
PROTECTED_CACHE_MAGIC = 'VEGC\x01'
GREEN_TEXTURE = 'mods/vegetation/textures/green.dds'
YELLOW_TEXTURE = 'mods/vegetation/textures/yellow.dds'
RED_TEXTURE = 'mods/vegetation/textures/red.dds'
_clientCacheTag = None
_sessionID = None
_cleanedSessionBases = set()

def cacheVersion(version):
    value = str(version or '').strip()
    if not value or value.startswith('{{'):
        return DEFAULT_CACHE_VERSION
    return value


def preferencesCacheRoot(preferencesPath):
    if not preferencesPath:
        return u''
    path = preferencesPath if isinstance(preferencesPath, unicode) else preferencesPath.decode('utf-8')
    normalized = path.replace('\\', '/')
    fileName = normalized.rsplit('/', 1)[-1].lower()
    if fileName.startswith('preferences') and fileName.endswith('.xml'):
        directory = os.path.dirname(path)
        if directory and directory != path:
            return directory
        parts = normalized.rsplit('/', 1)
        if len(parts) == 2:
            return parts[0]
    return path


def clientCacheTag():
    global _clientCacheTag
    if _clientCacheTag is not None:
        return _clientCacheTag
    else:
        executablePath = os.path.abspath(sys.executable)
        candidates = (
         os.path.join(os.path.dirname(os.path.dirname(executablePath)), 'version.xml'),
         os.path.join(os.path.dirname(executablePath), 'version.xml'))
        payload = None
        for path in candidates:
            try:
                with open(path, 'rb') as handle:
                    candidate = handle.read()
                if candidate:
                    payload = candidate
                    break
            except IOError:
                pass

        if not payload:
            payload = executablePath.lower()
            try:
                payload += '|size=' + str(os.path.getsize(executablePath))
                payload += '|mtime=' + str(int(os.path.getmtime(executablePath)))
            except OSError:
                pass

        _clientCacheTag = stableDigest(payload, 24)
        return _clientCacheTag


def cacheRoot(preferencesPath, version):
    return os.path.join(preferencesCacheRoot(preferencesPath), 'mods', MOD_CACHE_DIR, cacheVersion(version), 'client-' + clientCacheTag())


def cachePaths(preferencesPath, version):
    root = cacheRoot(preferencesPath, version)
    return {'root': root,
       'colliders': (os.path.join(root, 'colliders')),
       'maps': (os.path.join(root, 'maps')),
       'sessions': (os.path.join(root, 'sessions'))}


def ensureDir(path):
    if path and not os.path.isdir(path):
        os.makedirs(path)
    return


def densityVariant(density):
    try:
        value = float(density)
    except (TypeError, ValueError):
        return 'red'

    if abs(value - 0.5) <= 0.0001:
        return 'green'
    if abs(value - 0.25) <= 0.0001:
        return 'yellow'
    return 'red'


def textureResourceForDensity(density):
    variant = densityVariant(density)
    if variant == 'green':
        return GREEN_TEXTURE
    if variant == 'yellow':
        return YELLOW_TEXTURE
    return RED_TEXTURE


def stableDigest(value, length=16):
    if not isinstance(value, basestring):
        value = str(value)
    if not isinstance(value, bytes):
        value = value.encode('utf-8')
    return hashlib.sha256(value).hexdigest()[:length]


def safeName(value, fallback='item'):
    value = str(value)
    name = os.path.splitext(value.rsplit('/', 1)[-1])[0]
    name = re.sub('[^A-Za-z0-9._-]+', '_', name).strip('._-')
    return name or fallback


def colliderCacheKey(assetPath, density):
    normalized = assetPath.lower()
    variant = densityVariant(density)
    material = textureResourceForDensity(density)
    return stableDigest(normalized + '|density=' + str(density) + '|variant=' + variant + '|texture=' + material + '|export=' + EXPORT_FORMAT_VERSION + '|client=' + clientCacheTag(), 40)


def colliderCachePaths(preferencesPath, version, assetPath, density):
    roots = cachePaths(preferencesPath, version)
    key = colliderCacheKey(assetPath, density)
    return {'key': key,
       'blob': (os.path.join(roots['colliders'], key + '.vegc'))}


def mapCachePath(preferencesPath, version, arenaName):
    roots = cachePaths(preferencesPath, version)
    normalized = arenaName.lower()
    key = stableDigest('map|' + normalized + '|format=' + str(MAP_CACHE_FORMAT_VERSION) + '|client=' + clientCacheTag(), 40)
    return os.path.join(roots['maps'], key + '.vegc')


def protectedContext(kind, key):
    return 'vegetation|' + str(kind) + '|' + str(key) + '|client=' + clientCacheTag() + '|format=' + str(PROTECTED_CACHE_FORMAT_VERSION)


def readProtected(path, context):
    with open(path, 'rb') as handle:
        sealed = handle.read()
    if not sealed:
        raise ValueError('protected cache is empty')
    packed = sealed
    if not packed.startswith(PROTECTED_CACHE_MAGIC):
        raise ValueError('protected cache magic mismatch')
    clear = zlib.decompress(packed[len(PROTECTED_CACHE_MAGIC):])
    envelope = marshal.loads(clear)
    if not isinstance(envelope, dict):
        raise ValueError('protected cache envelope invalid')
    if envelope.get('context') != context:
        raise ValueError('cache context mismatch')
    if envelope.get('format') != PROTECTED_CACHE_FORMAT_VERSION:
        raise ValueError('protected cache format mismatch')
    return envelope.get('payload')


def writeProtected(path, payload, context):
    envelope = {'context': context, 'format': PROTECTED_CACHE_FORMAT_VERSION,
       'payload': payload}
    clear = marshal.dumps(envelope, 2)
    packed = PROTECTED_CACHE_MAGIC + zlib.compress(clear, 9)
    _writeBinaryAtomic(path, packed)
    return


def readBinary(path):
    with open(path, 'rb') as handle:
        return handle.read()
    return


def writeBinary(path, payload):
    ensureDir(os.path.dirname(path))
    with open(path, 'wb') as handle:
        handle.write(payload)
    return


def _writeBinaryAtomic(path, payload):
    ensureDir(os.path.dirname(path))
    tmpPath = path + '.tmp'
    with open(tmpPath, 'wb') as handle:
        handle.write(payload)
        handle.flush()
    if os.path.exists(path):
        os.remove(path)
    os.rename(tmpPath, path)
    return


def sessionRoot(preferencesPath, version):
    global _sessionID
    if _sessionID is None:
        _sessionID = stableDigest(os.urandom(32) + '|pid=' + str(os.getpid()) + '|clock=' + str(time.clock()), 32)
    roots = cachePaths(preferencesPath, version)
    sessions = roots['sessions']
    if sessions not in _cleanedSessionBases:
        if os.path.isdir(sessions):
            shutil.rmtree(sessions, ignore_errors=True)
        _cleanedSessionBases.add(sessions)
    root = os.path.join(sessions, _sessionID)
    ensureDir(root)
    return root


def sessionModelPaths(sessionPath, key):
    base = os.path.join(sessionPath, key)
    return {'key': key,
       'base': base,
       'model': (base + '.model'),
       'visual': (base + '.visual'),
       'primitives': (base + '.primitives')}


def validModelFiles(paths):
    for key in ('model', 'visual', 'primitives'):
        if not os.path.isfile(paths[key]) or os.path.getsize(paths[key]) <= 0:
            return False

    return True


def removeSessionRoot(path):
    if path and os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)
    return


def elapsedMilliseconds(started):
    return int(round((time.clock() - started) * 1000.0))
