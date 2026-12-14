import os, time, ResMgr
from .densityCache import VegetationDensityCache
from .runtimeCache import colliderCachePaths, elapsedMilliseconds, protectedContext, readBinary, readProtected, removeSessionRoot, sessionModelPaths, sessionRoot, textureResourceForDensity, validModelFiles, writeBinary, writeProtected
from .unpack.srtCollisionUnpacker import parseSrtBinary
from .unpack.wotModelExporter import exportColliderModel, writeColliderModel
from ..utils.logger import log
_x_911068b57df917 = lambda *a: None
_x_040cc488332dd4 = lambda *a: None

def _checkpoint(stage, authorizationContext):
    if authorizationContext is None:
        _x_911068b57df917(stage)
    else:
        _x_040cc488332dd4(stage)
    return


COLLIDER_CACHE_STATUS_READY = 'ready'
COLLIDER_CACHE_STATUS_NO_COLLIDER = 'no_collider'
NO_COLLIDER_REASON = 'no COLLISION mesh found'

class VegetationColliderCache(object):

    def __init__(self, preferencesPath, version, authorizationContext=None):
        self.preferencesPath = preferencesPath
        self.version = version
        self.authorizationContext = authorizationContext
        self.densities = VegetationDensityCache()
        self._modelPathByVariant = {}
        self._sessionPath = None
        self._metrics = {'generated': 0,
           'generatedMs': 0,
           'protectedHits': 0,
           'protectedHitMs': 0,
           'noColliderHits': 0}
        return

    def ensureColliderModel(self, assetPath, densityMetadata):
        _checkpoint('collider-cache-entry', self.authorizationContext)
        density = densityMetadata['camouflageDensity']
        cachePaths = colliderCachePaths(self.preferencesPath, self.version, assetPath, density)
        texture = textureResourceForDensity(density)
        modelKey = cachePaths['key']
        materialized = self._materializedPaths(modelKey)
        cachedPath = self._modelPathByVariant.get(modelKey)
        if cachedPath is None and modelKey in self._modelPathByVariant:
            return
        else:
            if cachedPath is not None and validModelFiles(materialized):
                return cachedPath
            context = protectedContext('collider', modelKey)
            readStarted = time.clock()
            bundle = _readColliderBundle(cachePaths, context, assetPath, texture)
            if bundle is not None:
                status = bundle.get('status')
                if status == COLLIDER_CACHE_STATUS_NO_COLLIDER:
                    self._metrics['noColliderHits'] += 1
                    self._modelPathByVariant[modelKey] = None
                    return
                self._materializeBundle(materialized, bundle)
                elapsed = elapsedMilliseconds(readStarted)
                self._metrics['protectedHits'] += 1
                self._metrics['protectedHitMs'] += elapsed
                modelPath = materialized['model'].encode('utf-8')
                self._modelPathByVariant[modelKey] = modelPath
                log('protected collider cache hit: key=' + modelKey[:12] + ' elapsed_ms=' + str(elapsed))
                return modelPath
            generationStarted = time.clock()
            try:
                modelPath = self._generateCollider(assetPath, densityMetadata, texture, cachePaths, materialized, context)
            except ValueError as error:
                if str(error) != NO_COLLIDER_REASON:
                    raise
                _writeNoColliderCache(cachePaths, context, assetPath, densityMetadata, texture, str(error))
                elapsed = elapsedMilliseconds(generationStarted)
                self._metrics['generated'] += 1
                self._metrics['generatedMs'] += elapsed
                self._modelPathByVariant[modelKey] = None
                log('generated protected no-collider entry: key=' + modelKey[:12] + ' elapsed_ms=' + str(elapsed))
                return

            elapsed = elapsedMilliseconds(generationStarted)
            self._metrics['generated'] += 1
            self._metrics['generatedMs'] += elapsed
            self._modelPathByVariant[modelKey] = modelPath
            log('generated protected collider: key=' + modelKey[:12] + ' elapsed_ms=' + str(elapsed))
            return modelPath

    def _generateCollider(self, assetPath, densityMetadata, texture, cachePaths, materialized, context):
        _checkpoint('collider-resource-read', self.authorizationContext)
        if not ResMgr.isFile(assetPath):
            raise IOError('resource not found: ' + assetPath)
        data = ResMgr.openSection(assetPath).asBinary
        geometry = parseSrtBinary(data, assetPath)
        _checkpoint('collider-geometry-parsed', self.authorizationContext)
        meshes = geometry.collisionMeshes()
        if not meshes:
            raise ValueError(NO_COLLIDER_REASON)
        for mesh in meshes:
            mesh.triangles = [(a, c, b) for a, b, c in mesh.triangles]

        resourceBase = os.path.splitext(materialized['model'])[0].replace('\\', '/')
        _checkpoint('collider-cache-export', self.authorizationContext)
        result = exportColliderModel(materialized['model'], meshes, texture, resourceBase)
        metadata = {'status': COLLIDER_CACHE_STATUS_READY,
           'asset': assetPath,
           'density': (densityMetadata['camouflageDensity']),
           'destructiblesDensity': (densityMetadata['destructiblesDensity']),
           'camouflageAffects': (densityMetadata['camouflageAffects']),
           'camouflageDensity': (densityMetadata['camouflageDensity']),
           'camouflageReason': (densityMetadata['camouflageReason']),
           'texture': texture,
           'lods': (sorted(list(set([mesh.lod for mesh in meshes])))),
           'meshCount': (len(meshes)),
           'vertices': (result['vertices']),
           'triangles': (result['triangles']),
           'bbox': (result['bbox']),
           'visual': (readBinary(materialized['visual'])),
           'primitives': (readBinary(materialized['primitives']))}
        _checkpoint('collider-cache-protect', self.authorizationContext)
        writeProtected(cachePaths['blob'], metadata, context)
        return materialized['model'].encode('utf-8')

    def _materializeBundle(self, paths, bundle):
        _checkpoint('collider-cache-materialize', self.authorizationContext)
        writeBinary(paths['visual'], bundle['visual'])
        writeBinary(paths['primitives'], bundle['primitives'])
        resourceBase = os.path.splitext(paths['model'])[0].replace('\\', '/')
        writeColliderModel(paths['model'], resourceBase, bundle['bbox'])
        return

    def _materializedPaths(self, modelKey):
        if self._sessionPath is None:
            self._sessionPath = sessionRoot(self.preferencesPath, self.version)
        return sessionModelPaths(self._sessionPath, modelKey)

    def purgeMaterializedFiles(self):
        if self._sessionPath is None:
            return {'files': 0, 'bytes': 0}
        else:
            files = 0
            totalBytes = 0
            if os.path.isdir(self._sessionPath):
                for _root, _dirs, names in os.walk(self._sessionPath):
                    for name in names:
                        path = os.path.join(_root, name)
                        files += 1
                        try:
                            totalBytes += os.path.getsize(path)
                        except OSError:
                            pass

            removeSessionRoot(self._sessionPath)
            self._sessionPath = None
            self._modelPathByVariant = {}
            return {'files': files, 'bytes': totalBytes}

    def metrics(self):
        return dict(self._metrics)

    def resetMetrics(self):
        for key in self._metrics:
            self._metrics[key] = 0

        return

    def dispose(self):
        self.purgeMaterializedFiles()
        return


def _readColliderBundle(paths, context, assetPath, texture):
    try:
        payload = readProtected(paths['blob'], context)
    except IOError:
        return
    except Exception as error:
        log('protected collider cache rejected: ' + str(error))
        return

    if not isinstance(payload, dict):
        return
    else:
        if payload.get('asset') != assetPath or payload.get('texture') != texture:
            return
        status = payload.get('status')
        if status == COLLIDER_CACHE_STATUS_NO_COLLIDER:
            return payload
        if status != COLLIDER_CACHE_STATUS_READY:
            return
        if not isinstance(payload.get('visual'), str):
            return
        if not isinstance(payload.get('primitives'), str):
            return
        bbox = payload.get('bbox')
        if not isinstance(bbox, dict) or 'min' not in bbox or 'max' not in bbox:
            return
        return payload


def _writeNoColliderCache(paths, context, assetPath, densityMetadata, texture, reason):
    metadata = {'status': COLLIDER_CACHE_STATUS_NO_COLLIDER,
       'asset': assetPath,
       'density': (densityMetadata['camouflageDensity']),
       'destructiblesDensity': (densityMetadata['destructiblesDensity']),
       'camouflageAffects': (densityMetadata['camouflageAffects']),
       'camouflageDensity': (densityMetadata['camouflageDensity']),
       'camouflageReason': (densityMetadata['camouflageReason']),
       'texture': texture,
       'reason': reason}
    writeProtected(paths['blob'], metadata, context)
    return
