import importlib
import logging

from .recorder import BaseRecordHandler

logger = logging.getLogger(__name__)


class BasePlugin:
    RECORD_HANDLER = None

    def get_record_handlers(self) -> list[BaseRecordHandler]:
        if self.RECORD_HANDLER:
            return [self.RECORD_HANDLER]
        return []


def import_module_attr(path):
    """
    Import a specific attribute from within a module at the given path.
    Example path: "mypkg.mymod.PluginClass".
    """
    mod_path, cls_name = path.rsplit(".", 1)
    mod = importlib.import_module(mod_path)
    attr = getattr(mod, cls_name)

    return attr


def validate_plugins(plugins):
    """
    Plugin classes from a class, an import path ("mypkg.mymod.Plugin"), a
    comma-separated string of paths, or a list of classes and paths.
    """
    if isinstance(plugins, str):
        plugins = [s.strip() for s in plugins.split(",") if s.strip()]
    if not isinstance(plugins, (list, tuple)):
        plugins = [plugins]

    classes = []
    for plugin in plugins:
        if isinstance(plugin, str):
            try:
                plugin = import_module_attr(plugin)
            except (ImportError, AttributeError, ValueError) as e:
                raise ImportError(f"Failed to import plugin {plugin!r}: {e}")
        classes.append(plugin)

    if not all(isinstance(c, type) and issubclass(c, BasePlugin)
               for c in classes):  # fmt: skip
        raise TypeError("List of BasePlugin subclasses expected")

    return classes
