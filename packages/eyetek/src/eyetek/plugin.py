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
    mod_path, cls_name = path.rsplit('.', 1)
    mod = importlib.import_module(mod_path)
    attr = getattr(mod, cls_name)

    return attr


def validate_plugins(plugins):

    if isinstance(plugins, str):

        # Split comma-separated list of python paths
        plugin_paths = [s.strip() for s in plugins.split(',')]

        # Import plugin classes
        plugins = []
        for i, path in enumerate(plugin_paths):
            try:
                plugins.append(import_module_attr(path))
            except (ImportError, AttributeError) as e:
                raise ImportError('Failed to import plugin: %s' % e)

    if not isinstance(plugins, (list, tuple)):
        plugins = [plugins]

    if not all(issubclass(x, BasePlugin) for x in plugins):
        raise TypeError('List of BasePlugin subclasses expected')

    return plugins
