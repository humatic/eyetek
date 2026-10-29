import os


ASSET_DIR = os.path.dirname(__file__)


def get_asset_path(name):
    return os.path.join(ASSET_DIR, name)
