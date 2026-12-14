from gui.Scaleform.genConsts.BATTLE_MESSAGES_CONSTS import BATTLE_MESSAGES_CONSTS
from gui.Scaleform.genConsts.BATTLE_VIEW_ALIASES import BATTLE_VIEW_ALIASES
from gui.Scaleform.framework import WindowLayer
from gui.shared.personality import ServicesLocator
from gui.Scaleform.daapi.view.battle.shared.messages.fading_messages import _COLOR_TO_METHOD

def showPlayerMessage(message, color=BATTLE_MESSAGES_CONSTS.COLOR_YELLOW):
    _showMessage(BATTLE_VIEW_ALIASES.PLAYER_MESSAGES, color, message)
    return


def showVehicleMessage(message, color=BATTLE_MESSAGES_CONSTS.COLOR_YELLOW):
    _showMessage(BATTLE_VIEW_ALIASES.VEHICLE_MESSAGES, color, message)
    return


def _showMessage(viewName, color, message):
    view = _getView(viewName)
    if not view:
        return
    else:
        fnName = _COLOR_TO_METHOD.get(color)
        fn = getattr(view, fnName, None)
        if not fn:
            return
        fn('key', message)
        return


def _getView(name):
    app = ServicesLocator.appLoader.getDefBattleApp()
    if not app:
        return
    else:
        battlePage = app.containerManager.getContainer(WindowLayer.VIEW).getView()
        if not battlePage:
            return
        return battlePage.components.get(name, None)
