import traceback
from .vegetation_pyd import bootstrap
VERSION = '1.10.0'


def init():
    try:
        bootstrap.init(VERSION)
    except Exception:
        print '[VEGETATION] startup failed: ' + traceback.format_exc()


def fini():
    try:
        bootstrap.fini()
    except Exception:
        print '[VEGETATION] shutdown failed: ' + traceback.format_exc()
