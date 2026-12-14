# coding: utf-8
from helpers import getClientLanguage
from Singleton import Singleton
EN = {'viewer.camouflaging': 'Camouflaging vegetation',
   'viewer.nonCamouflaging': 'Non-camouflaging vegetation',
   'viewer.camouflagingHelp': 'Bushes and trees that provide camouflage and affect spotting. Green means 50% camouflage; yellow means 25%.',
   'viewer.nonCamouflagingHelp': 'Vegetation with colliders that provide no camouflage. Shown in red: these bushes and trees do not conceal vehicles.',
   'viewer.help': 'Vegetation colliders used by the spotting system. The two categories can be shown independently. Hold Ctrl and hover a checkbox for details.',
   'viewer.red': 'Red — 0% camouflage',
   'viewer.yellow': 'Yellow — 25% camouflage',
   'viewer.green': 'Green — 50% camouflage',
   'title': 'Vegetation',
   'showPositions': 'Show positions (30m)',
   'showColliders': 'Show collisions',
   'onlyCamouflaging': '  Only camouflaging',
   'message.showColliders': 'Show collisions: ',
   'message.onlyCamouflaging': 'Only camouflaging: ',
   'message.True': 'On',
   'message.False': 'Off',
   'message.modUnavailable': 'Mod unavailable in this battle mode'}
RU = dict(EN)
RU.update({
   'title': u'Растительность',
   'showPositions': u'Отображать позиции (30м)',
   'showColliders': u'Отображать колижены',
   'onlyCamouflaging': u'  Только маскирующие',
   'message.showColliders': u'Отображение колиженов: ',
   'message.onlyCamouflaging': u'Только маскирующие: ',
   'message.True': u'Вкл',
   'message.False': u'Выкл',
   'message.modUnavailable': u'Мод недоступен в этом режиме боя'})

class I18n(Singleton):

    @staticmethod
    def instance():
        return I18n()

    def __init__(self):
        language = getClientLanguage()
        if language == 'ru':
            self.current_localizations = RU
        else:
            self.current_localizations = EN
        return

    def t(self, key):
        if key in self.current_localizations:
            return self.current_localizations[key]
        return key

    def has(self, key):
        return key in self.current_localizations

    def translate(self, key):
        return self.t(key)


def t(key):
    return I18n.instance().t(key)


def prefix(prefix):
    return (lambda key: t(prefix + '.' + key))


def has(key):
    return I18n.instance().has(key)
