import BigWorld, Math, Keys, time, AreaDestructibles
from PlayerEvents import g_playerEvents
from adisp import adisp_process
from shared_utils import awaitNextFrame
from helpers.CallbackDelayer import CallbackDelayer
from helpers import isPlayerAvatar
from gui import InputHandler
from gui.Scaleform.genConsts.BATTLE_MESSAGES_CONSTS import BATTLE_MESSAGES_CONSTS
_x_d8b6ab926f0a95 = lambda *a: None
from .utils.i18n import t
from .utils.logger import log
from .utils import BigWorldCompat
from .utils.battleMessages import showPlayerMessage
from .utils.visibilityMask import currentVisibilityMask, filterVegetationByVisibility
from .utils.Restriction import Restriction
from .core.colliderCache import VegetationColliderCache
from .core.mapCache import loadMapVegetation
from .core.treeFallRuntime import fallenTrees
from .core.treeFallTransform import fallenTreeMatrixRows, solvedRestingTreePose
try:
    from gui.debugUtils import ui, gizmos, drawer
except ImportError:
    ui = None
    gizmos = None
    drawer = None

_x_8946422db5daa8 = lambda *a: True
_x_acab31076dd042 = BigWorld.addModel
_x_b26c656ff2a53a = BigWorld.Model
_x_40c871db4b893e = lambda *a: None


class _x_bcda6076e71867(CallbackDelayer):

    def __init__(self, version):
        self.version = version
        CallbackDelayer.__init__(self)
        self.vegetationData = []
        self.visibleVegetationData = []
        self.vegetationDataArena = ''
        self.activeVisibilityMask = None
        self.visibilityFilterApplied = False
        self.showPositions = False
        self.showColliders = False
        self.onlyCamouflable = True
        self.colliders = []
        self.colliderInstances = []
        self.collidersArena = ''
        self.collidersVisibilityMask = None
        self.collidersOnlyCamouflable = None
        self.collidersProcessing = False
        self.collidersVisible = False
        self.colliderCaches = {}
        self.treeChunks = set()
        self.treeColliderByID = {}
        self.treeColliderStates = {}
        self.treeFallHookRegistered = False
        self.lastPosition = Math.Vector3(0, 0, 0)
        self.markers = []
        if ui is not None:
            self.panel = ui.createPanel(t('title'))
            self.checkboxShowPositions = self.panel.addCheckboxLine(t('showPositions'), self.showPositions, onToggleCallback=self.onShowPositions)
            self.checkboxShowColliders = self.panel.addCheckboxLine(t('showColliders'), self.showColliders, onToggleCallback=self.onShowColliders)
            self.checkboxOnlyCamuflagable = self.panel.addCheckboxLine(t('onlyCamouflaging'), self.onlyCamouflable, onToggleCallback=self.onOnlyCamouflable)
        else:
            self.panel = self.checkboxShowPositions = self.checkboxShowColliders = self.checkboxOnlyCamuflagable = None
        from .localViewer import _x_aad0bea3e5f065
        self.localViewer = _x_aad0bea3e5f065(self, version)
        self.restriction = Restriction.instance()
        self.restriction.onRestrictionChange += self.onRestrictionChange
        try:
            g_playerEvents.onAvatarBecomeNonPlayer += self.onAvatarBecomeNonPlayer
            try:
                InputHandler.g_instance.onKeyUp += self.handleKeyUpEvent
            except Exception:
                g_playerEvents.onAvatarBecomeNonPlayer -= self.onAvatarBecomeNonPlayer
                raise
        except Exception:
            self.restriction.onRestrictionChange -= self.onRestrictionChange
            raise

    def dispose(self):
        InputHandler.g_instance.onKeyUp -= self.handleKeyUpEvent
        g_playerEvents.onAvatarBecomeNonPlayer -= self.onAvatarBecomeNonPlayer
        self.restriction.onRestrictionChange -= self.onRestrictionChange
        self.resetArenaRuntimeState('shutdown')
        self.localViewer.dispose()
        for cache in self.colliderCaches.values():
            cache.dispose()
        self.colliderCaches = {}

    def handleKeyUpEvent(self, event):
        if event.key not in (Keys.KEY_F2, Keys.KEY_F3, Keys.KEY_F) or not isPlayerAvatar():
            return
        if event.key == Keys.KEY_F and not (
                BigWorld.isKeyDown(Keys.KEY_LCONTROL) or BigWorld.isKeyDown(Keys.KEY_RCONTROL)):
            return
        if event.key == Keys.KEY_F3:
            self.onOnlyCamouflable(not self.onlyCamouflable)
            message, value = 'message.onlyCamouflaging', self.onlyCamouflable
        else:
            self.onShowColliders(not self.showColliders)
            message, value = 'message.showColliders', self.showColliders
        showPlayerMessage(t(message) + t('message.' + str(value)), BATTLE_MESSAGES_CONSTS.COLOR_GOLD)

    def onRestrictionChange(self, allowed):
        if self.panel is not None:
            self.panel.enabled = True
        return

    def onAvatarBecomeNonPlayer(self):
        self.resetArenaRuntimeState('avatar become non-player')
        return

    def resetArenaRuntimeState(self, reason):
        self.showColliders = False
        self.showPositions = False
        self.markers = []
        self.stopCallback(self.update)
        self.unregisterTreeFallHook()
        self.forceRemoveAllColliders()
        self.vegetationData = []
        self.visibleVegetationData = []
        self.vegetationDataArena = ''
        self.activeVisibilityMask = None
        self.visibilityFilterApplied = False
        if self.checkboxShowColliders is not None:
            self.checkboxShowColliders.isChecked = False
        if self.checkboxShowPositions is not None:
            self.checkboxShowPositions.isChecked = False
        self.purgeMaterializedColliderFiles('battle')
        log('arena runtime state reset: ' + str(reason))
        return

    def getColliderCache(self, authorizationContext=None):
        preferencesPath = BigWorldCompat.getPreferencesFilePath()
        cacheKey = 'local' if authorizationContext is not None else 'battle'
        colliderCache = self.colliderCaches.get(cacheKey)
        if colliderCache is None or colliderCache.preferencesPath != preferencesPath:
            colliderCache = VegetationColliderCache(preferencesPath, self.version, authorizationContext)
            self.colliderCaches[cacheKey] = colliderCache
        colliderCache.authorizationContext = authorizationContext
        return colliderCache

    def purgeMaterializedColliderFiles(self, cacheKey=None):
        removed = {'files': 0, 'bytes': 0}
        items = self.colliderCaches.items()
        for key, colliderCache in items:
            if cacheKey is not None and key != cacheKey:
                continue
            result = colliderCache.purgeMaterializedFiles()
            removed['files'] += result['files']
            removed['bytes'] += result['bytes']

        if removed['files']:
            log('removed temporary collider resources: files=' + str(removed['files']) + ' bytes=' + str(removed['bytes']))
        return removed

    def loadMapFromSpaceBin(self, mapName):
        _x_d8b6ab926f0a95('battle-map-load')
        if self.vegetationDataArena == mapName:
            return
        else:
            vegetation = loadMapVegetation(mapName, BigWorldCompat.getPreferencesFilePath(), self.version, None)
            if vegetation is None:
                self.vegetationData = []
                self.visibleVegetationData = []
                self.visibilityFilterApplied = False
                self.vegetationDataArena = ''
                return
            self.vegetationData = vegetation
            self.visibleVegetationData = vegetation
            self.visibilityFilterApplied = False
            self.vegetationDataArena = mapName
            return

    def updateVisibilityFilter(self):
        _x_d8b6ab926f0a95('battle-visibility-filter')
        self.activeVisibilityMask = currentVisibilityMask()
        self.visibleVegetationData = filterVegetationByVisibility(self.vegetationData, self.activeVisibilityMask)
        self.visibilityFilterApplied = True
        return

    def loadColliders(self):
        started = time.clock()
        _x_d8b6ab926f0a95('battle-collider-prepare')
        # Keep attached models until the space is released. F3 only needs
        # a second pass for non-camouflaging assets on first use.
        if self.collidersOnlyCamouflable is False or self.collidersOnlyCamouflable == self.onlyCamouflable:
            return
        extending = self.collidersOnlyCamouflable is True
        self.collidersArena = self.vegetationDataArena
        self.collidersVisibilityMask = self.activeVisibilityMask
        colliderCache = self.getColliderCache()
        colliderCache.resetMetrics()
        modelPathByVariant = {}
        failedVariants = {}
        skippedNonCamouflaging = 0
        vegetation = self.visibleVegetationData if self.visibilityFilterApplied else self.vegetationData
        for index, v in enumerate(vegetation):
            if index % 50 == 0:
                _x_d8b6ab926f0a95('battle-collider-prepare-batch')
            asset = v['asset']
            assetKey = asset.lower()
            destrIndex = v.get('destrIndex')
            densityMetadata = colliderCache.densities.metadataFor(asset, destrIndex)
            modelVariantKey = assetKey + '|density=' + str(densityMetadata.get('camouflageDensity'))
            if modelVariantKey in failedVariants:
                continue
            if extending and densityMetadata.get('camouflageAffects'):
                continue
            if self.onlyCamouflable and not densityMetadata.get('camouflageAffects'):
                skippedNonCamouflaging += 1
                continue
            if modelVariantKey not in modelPathByVariant:
                modelPath = colliderCache.ensureColliderModel(asset, densityMetadata)
                if not modelPath:
                    failedVariants[modelVariantKey] = True
                    continue
                modelPathByVariant[modelVariantKey] = modelPath
            else:
                modelPath = modelPathByVariant[modelVariantKey]
            model = _x_b26c656ff2a53a(modelPath)
            model.castsShadow = False
            matrixRows = [list(row) for row in v['matrix']]
            matrix = toMatrix(matrixRows)
            servo = BigWorld.Servo(matrix)
            model.addMotor(servo)
            self.colliders.append(model)
            instance = {'model': model, 'attached': False,
               'servo': servo,
               'asset': asset,
               'standingMatrixRows': matrixRows,
               'currentMatrixRows': matrixRows,
               'chunkID': (v.get('chunkID')),
               'destrIndex': destrIndex,
               'camouflageAffects': (densityMetadata.get('camouflageAffects')),
               'camouflageDensity': (densityMetadata.get('camouflageDensity')),
               'fallen': False}
            self.colliderInstances.append(instance)
            self.addTreeColliderIndex(instance)

        self.collidersOnlyCamouflable = self.onlyCamouflable
        purged = colliderCache.purgeMaterializedFiles()
        metrics = colliderCache.metrics()
        log('prepared collider instances: instances=' + str(len(self.colliders)) + ' unique_models=' + str(len(modelPathByVariant)) + ' failed_variants=' + str(len(failedVariants)) + ' skipped_non_camouflaging=' + str(skippedNonCamouflaging) + ' only_camuflagable=' + str(self.onlyCamouflable) + ' tree_ids=' + str(len(self.treeColliderByID)) + ' generated=' + str(metrics['generated']) + ' generated_ms=' + str(metrics['generatedMs']) + ' protected_hits=' + str(metrics['protectedHits']) + ' protected_hit_ms=' + str(metrics['protectedHitMs']) + ' temp_files_removed=' + str(purged['files']) + ' elapsed_ms=' + str(int(round((time.clock() - started) * 1000.0))))
        return

    def clearColliderInstances(self):
        self.colliders = []
        self.colliderInstances = []
        self.collidersArena = ''
        self.collidersVisibilityMask = None
        self.collidersOnlyCamouflable = None
        self.collidersVisible = False
        self.treeChunks = set()
        self.treeColliderByID = {}
        self.treeColliderStates = {}
        return

    def treeIDText(self, key):
        return 'chunkID=' + str(key[0]) + ' destrIndex=' + str(key[1])

    def addTreeColliderIndex(self, instance):
        if instance.get('chunkID') is None or instance.get('destrIndex') is None:
            return
        key = (
         int(instance['chunkID']), int(instance['destrIndex']))
        self.treeChunks.add(key[0])
        entries = self.treeColliderByID.setdefault(key, [])
        entries.append(instance)
        return

    def registerTreeFallHook(self):
        if self.treeColliderByID and not self.treeFallHookRegistered:
            self.treeFallHookRegistered = True
            self.delayCallback(0.5, self.syncFallenTreeStates)

    def unregisterTreeFallHook(self):
        if self.treeFallHookRegistered:
            self.stopCallback(self.syncFallenTreeStates)
            self.treeFallHookRegistered = False

    def syncFallenTreeStates(self):
        if not self.showColliders or not isPlayerAvatar():
            return
        for data in fallenTrees(self.treeChunks):
            self.onTreeFall(*data)
        return 0.5

    def onTreeFall(self, chunkID, destrIndex, fallYaw, fallPitchConstr, fallSpeed):
        key = (
         int(chunkID), int(destrIndex))
        instances = self.treeColliderByID.get(key)
        if not instances:
            return False
        else:
            state = (
             fallYaw, fallPitchConstr, fallSpeed)
            if self.treeColliderStates.get(key) == state:
                return False
            spaceID = AreaDestructibles.g_destructiblesManager.getSpaceID()
            if BigWorldCompat.checkDestructibleIsBush(spaceID, key[0], key[1]):
                self.treeColliderStates[key] = state
                return False
            fallingParams = BigWorldCompat.getFallingParams(spaceID, key[0], key[1])
            for instance in instances:
                finalPitch, buryDepth = solvedRestingTreePose(instance['standingMatrixRows'], fallPitchConstr, fallingParams, BigWorldCompat.solveDestructibleFallPitch)
                matrixRows = fallenTreeMatrixRows(instance['standingMatrixRows'], fallYaw, fallPitchConstr, finalPitch=finalPitch, buryDepth=buryDepth)
                self.setColliderTransform(instance, matrixRows)

            self.treeColliderStates[key] = state
            return True

    def setColliderTransform(self, instance, matrixRows):
        _x_d8b6ab926f0a95('battle-tree-transform')
        model = instance['model']
        model.delMotor(instance['servo'])
        matrix = toMatrix(matrixRows)
        servo = BigWorld.Servo(matrix)
        model.addMotor(servo)
        instance['servo'] = servo
        instance['currentMatrixRows'] = matrixRows
        instance['fallen'] = True
        return

    @adisp_process
    def displayColliders(self):
        if self.collidersProcessing:
            return
        instances = self.colliderInstances
        self.collidersProcessing = True
        try:
            while True:
                state = (self.showColliders, self.onlyCamouflable)
                for index, item in enumerate(instances):
                    model = item['model']
                    visible = state[0] and (not state[1] or item['camouflageAffects'])
                    if visible and not item['attached']:
                        _x_acab31076dd042(model)
                        item['attached'] = True
                    if item['attached']:
                        model.visible = visible
                    if index % 100 == 99:
                        yield awaitNextFrame()
                        # A battle may have ended while waiting for the frame.
                        if instances is not self.colliderInstances or not isPlayerAvatar():
                            return
                        if state != (self.showColliders, self.onlyCamouflable):
                            break
                else:
                    self.collidersVisible = state[0]
                    return
        finally:
            if instances is self.colliderInstances:
                self.collidersProcessing = False

    def clearMarkers(self):
        for marker in self.markers:
            marker.destroy()

        self.markers = []
        return

    def update(self):
        if not self.showPositions or not isPlayerAvatar():
            return
        pos = BigWorld.camera().position
        if pos.distSqrTo(self.lastPosition) < 1:
            return 0.0
        else:
            self.lastPosition = pos
            self.clearMarkers()
            i = -1
            vegetation = self.visibleVegetationData if self.visibilityFilterApplied else self.vegetationData
            for v in vegetation:
                i += 1
                matrix = v['matrix']
                vPos = Math.Vector3(matrix[3][0], matrix[3][1], matrix[3][2])
                if pos.distSqrTo(vPos) > 900:
                    continue
                modelName = v['asset'].replace('.srt', '') + ' [' + str(i) + ']'
                if gizmos is not None:
                    self.markers.append(gizmos.createMarker(vPos, size=5, text=modelName))
                if drawer is not None:
                    for line in drawBasis(matrix, 1):
                        self.markers.append(line)

            return 0.0

    def onShowPositions(self, isEnabled):
        if isEnabled and not self.prepareColliders():
            self.showPositions = False
            return
        self.showPositions = isEnabled
        if isEnabled:
            self.delayCallback(0.0, self.update)
        else:
            self.stopCallback(self.update)
            self.clearMarkers()
        return

    def onShowColliders(self, isEnabled):
        if isEnabled and not self.prepareColliders():
            return
        self.showColliders = bool(isEnabled)
        if self.showColliders:
            try:
                self.loadColliders()
                self.registerTreeFallHook()
                self.syncFallenTreeStates()
            except Exception:
                self.showColliders = False
                self.unregisterTreeFallHook()
                raise
        else:
            self.unregisterTreeFallHook()
        self.displayColliders()

    def onOnlyCamouflable(self, isEnabled):
        self.onlyCamouflable = bool(isEnabled)
        if self.showColliders:
            self.onShowColliders(True)

    def prepareColliders(self):
        try:
            _x_d8b6ab926f0a95('battle-prepare-entry')
            if not isPlayerAvatar():
                return False
            arenaName = BigWorld.player().arena.arenaType.geometryName
            if arenaName != self.vegetationDataArena:
                self.loadMapFromSpaceBin(arenaName)
            if arenaName != self.vegetationDataArena:
                return False
            self.updateVisibilityFilter()
        except RuntimeError:
            self.resetArenaRuntimeState('collider preparation failed')
            return False

        return True

    def forceRemoveAllColliders(self):
        self.clearColliderInstances()
        self.collidersProcessing = False


def toMatrix(dm):
    m = Math.Matrix()
    for x in range(4):
        for y in range(4):
            m.setElement(x, y, dm[x][y])

    return m


def drawBasis(matrix, scale=3.0):

    def add(a, b):
        return Math.Vector3(a.x + b.x, a.y + b.y, a.z + b.z)

    def mul(a, s):
        return Math.Vector3(a.x * s, a.y * s, a.z * s)

    origin = Math.Vector3(matrix[3][0], matrix[3][1], matrix[3][2])
    x_axis = Math.Vector3(matrix[0][0], matrix[0][1], matrix[0][2])
    y_axis = Math.Vector3(matrix[1][0], matrix[1][1], matrix[1][2])
    z_axis = Math.Vector3(matrix[2][0], matrix[2][1], matrix[2][2])
    x_end = add(origin, mul(x_axis, scale))
    y_end = add(origin, mul(y_axis, scale))
    z_end = add(origin, mul(z_axis, scale))
    return (
     drawer.createLine(points=[origin, x_end], color=16711680, backColor=16711680),
     drawer.createLine(points=[origin, y_end], color=65280, backColor=65280),
     drawer.createLine(points=[origin, z_end], color=255, backColor=255))
