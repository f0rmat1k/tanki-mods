from Singleton import Singleton
from Event import SafeEvent

class Restriction(Singleton):
    @staticmethod
    def instance():
        return Restriction()

    def _singleton_init(self):
        self.onRestrictionChange = SafeEvent()

    def isAllowed(self):
        return True

    def _setAllowed(self, value):
        pass


def allowed():
    return True
