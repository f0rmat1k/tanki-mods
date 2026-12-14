import ResMgr, time
from .unpack.spaceBinUnpacker import SpaceBinUnpackError, unpackVegetationFromSpaceBin
from .runtimeCache import MAP_CACHE_FORMAT_VERSION, elapsedMilliseconds, mapCachePath, protectedContext, readProtected, writeProtected
from ..utils.logger import log
_x_911068b57df917 = lambda *a: None
_x_040cc488332dd4 = lambda *a: None

def _checkpoint(stage, authorizationContext):
    if authorizationContext is None:
        _x_911068b57df917(stage)
    else:
        _x_040cc488332dd4(stage)
    return


def loadMapVegetation(arenaName, preferencesPath, version, authorizationContext=None):
    started = time.clock()
    _checkpoint('map-load-entry', authorizationContext)
    log('load map vegetation: map=' + arenaName)
    spacePath = 'spaces/' + arenaName + '/space.bin'
    cachePath = mapCachePath(preferencesPath, version, arenaName)
    context = protectedContext('map', arenaName.lower())
    payload = _readCachedMap(cachePath, arenaName, context)
    if payload is not None:
        vegetation = payload['vegetation']
        cacheState = 'protected-hit'
    else:
        generationStarted = time.clock()
        _checkpoint('map-resource-read', authorizationContext)
        if not ResMgr.isFile(spacePath):
            log('space.bin not found for map: ' + arenaName)
            return
        try:
            section = ResMgr.openSection(spacePath)
            vegetation = unpackVegetationFromSpaceBin(section.asBinary, sourcePath=spacePath)
        except SpaceBinUnpackError as error:
            log('failed to parse space.bin for ' + arenaName + ': ' + str(error))
            return

        _checkpoint('map-cache-write', authorizationContext)
        writeProtected(cachePath, {'mapCacheFormatVersion': MAP_CACHE_FORMAT_VERSION,
           'version': version,
           'arena': arenaName,
           'spacePath': spacePath,
           'vegetation': vegetation}, context)
        cacheState = 'generated-' + str(elapsedMilliseconds(generationStarted)) + 'ms'
    _checkpoint('map-load-complete', authorizationContext)
    uniqueAssets = set([entry['asset'].lower() for entry in vegetation])
    log('loaded map vegetation: map=' + arenaName + ' count=' + str(len(vegetation)) + ' unique_srt=' + str(len(uniqueAssets)) + ' cache=' + cacheState + ' elapsed_ms=' + str(elapsedMilliseconds(started)))
    return vegetation


def _readCachedMap(cachePath, arenaName, context):
    try:
        payload = readProtected(cachePath, context)
    except IOError:
        return
    except Exception as error:
        log('protected map cache rejected, regenerating: ' + str(error))
        return

    if not isinstance(payload, dict):
        log('map cache payload invalid, regenerating ' + cachePath)
        return
    else:
        if payload.get('mapCacheFormatVersion') != MAP_CACHE_FORMAT_VERSION:
            log('map cache format changed, regenerating ' + cachePath)
            return
        if payload.get('arena') != arenaName:
            log('map cache arena mismatch, regenerating ' + cachePath)
            return
        vegetation = payload.get('vegetation')
        if not isinstance(vegetation, list):
            log('map cache vegetation payload invalid, regenerating ' + cachePath)
            return
        for entry in vegetation:
            if not isinstance(entry, dict):
                log('map cache vegetation entry invalid, regenerating ' + cachePath)
                return
            if 'destrIndex' not in entry:
                log('map cache missing destrIndex, regenerating ' + cachePath)
                return

        return payload
