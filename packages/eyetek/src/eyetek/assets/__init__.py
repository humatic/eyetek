import os


ASSET_DIR = os.path.dirname(__file__)
MEDIAPIPE_DIR = os.path.join(ASSET_DIR, "mediapipe")


def get_asset_path(name):
    return os.path.join(ASSET_DIR, name)


def get_base_model_path():
    return get_asset_path("base.pt")


def get_mediapipe_model_path(file_name):
    return os.path.join(MEDIAPIPE_DIR, file_name)
