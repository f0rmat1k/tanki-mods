import BigWorld, ArenaType
SERVER_VISIBILITY_MASK = 1048575
ALL_VISIBILITY_MASK = 4294967295L

def currentVisibilityMask():
    return int(ArenaType.getVisibilityMask(int(BigWorld.player().arenaTypeID))) & SERVER_VISIBILITY_MASK


def filterVegetationByVisibility(vegetation, activeMask):
    activeMask = int(activeMask) & ALL_VISIBILITY_MASK
    return [entry for entry in vegetation if int(entry['visibilityMask']) & activeMask]
