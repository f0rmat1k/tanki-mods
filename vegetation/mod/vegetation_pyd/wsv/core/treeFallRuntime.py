import AreaDestructibles, DestructiblesCache

_x_d8b6ab926f0a95 = lambda *a: None


def fallenTrees(chunks):
    manager = AreaDestructibles.g_destructiblesManager
    if manager is None:
        return
    for chunk in chunks:
        controller = manager.getController(chunk)
        if controller is not None:
            for data in controller.fallenTrees:
                yield (chunk,) + tuple(DestructiblesCache.decodeFallenTree(data))
