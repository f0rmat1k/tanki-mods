import BigWorld

def _clientMethod(name):
    wargamingName = 'wg_' + name
    if hasattr(BigWorld, wargamingName):
        return getattr(BigWorld, wargamingName)
    return getattr(BigWorld, name)


getPreferencesFilePath = _clientMethod('getPreferencesFilePath')
getSpaceItemsVisibilityMask = _clientMethod('getSpaceItemsVisibilityMask')
getFallingParams = _clientMethod('getFallingParams')
solveDestructibleFallPitch = _clientMethod('solveDestructibleFallPitch')
checkDestructibleIsBush = _clientMethod('checkDestructibleIsBush')
