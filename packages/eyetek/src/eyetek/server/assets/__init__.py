import json
import os


ASSET_DIR = os.path.dirname(__file__)


def get_asset_path(name):
    return os.path.join(ASSET_DIR, name)


def get_base_model_path():
    return get_asset_path('base.pt')


def get_camera_specs():
    path = get_asset_path('cameras.json')
    with open(path, 'r') as f:
        data = json.load(f)
    return data
