# SPDX-License-Identifier:  GPL-3.0-or-later

#
#       SAC - Source Address Client
#
#	Plugin stuff
#
#       Copyright 2023, 2026 Ian Pilcher <arequipeno@gmail.com>
#


import abc
import importlib
import logging
import os.path
import sys
import time

from . import util


_LOG = logging.getLogger(__name__)


class PluginException(Exception):

    def __init__(self, plugin, msg, transient=False):
        super().__init__(f'{plugin.name}: {msg}')
        self.plugin = plugin
        self.transient = transient

    def handle(self):
        p = self.plugin
        _LOG.error(self)
        if self.transient:
            p._retry_after = time.time() + p._retry_delay
            _LOG.warning(f'Will retry plugin {p.name} '
                         f'in {p._retry_delay} seconds')
        else:
            p.disabled = True
            _LOG.notice(f'Disabling plugin: {p.name}')


class Plugin(abc.ABC):

    __classes = {}
    __plugins = []

    def __init_subclass__(cls):
        Plugin.__classes[f'{cls.__module__}.{cls.__qualname__}'] = cls

    @staticmethod
    def __load_plugin_file(fpath):
        mod_name, _ = os.path.splitext(os.path.basename(fpath))
        mod_name = '_sac_file_plugins_.' + mod_name
        spec = importlib.util.spec_from_file_location(mod_name, fpath)
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        spec.loader.exec_module(module)

    @classmethod
    def _load(cls, cfg):
        cls._default_retry_delay = util.get_nested(
                cfg, 'retry', 'delay', default=60
            )
        for m in util.get_nested(cfg, 'plugins', 'modules', default=[]):
            importlib.import_module(m)
        for f in util.get_nested(cfg, 'plugins', 'files', default=[]):
            cls.__load_plugin_file(f)
        for pname, pcfg in cfg.get('plugin', {}).items():
            if (clsname := pcfg.get('class')) is None:
                raise Exception(f'Plugin class not specified: {pname}')
            if (pcls := cls.__classes.get(clsname)) is None:
                raise Exception(f'Plugin class not found: {clsname}')
            p = pcls(pname, pcfg)
            p._retry_delay = pcfg.get('retry_delay', cls._default_retry_delay)
            cls.__plugins.append(p)
            _LOG.info(f'Loaded plugin: {pname}')
        if not cls.__plugins:
            _LOG.warning("No plugins configured; won't do anything")

    @classmethod
    def _init(cls):
        for p in cls.__plugins:
            try:
                p.init()
                p._initialized = True
            except PluginException as e:
                e.handle()

    _default_retry_delay = 60

    def __init__(self, name, cfg=None):
        self.name = name
        self.disabled = False
        self._initialized = False
        self._retry_after = None
        self._retry_delay = None

    @classmethod
    def _process(cls, newsrc, *, plugins=None):
        if plugins is None:
            plugins = cls.__plugins
        for p in plugins:
            if p.disabled:
                _LOG.debug(f'Skipping disabled plugin: {p.name}')
                continue
            if p._retry_after is not None:
                _LOG.debug(f'Skipping plugin pending retry: {p.name}')
                continue
            try:
                if p.check(newsrc):
                    _LOG.info(f'{p.name}: already using new source address')
                    continue
                _LOG.info(f'{p.name}: not using new source address; updating')
                p.update(newsrc)
                _LOG.info(f'{p.name}: updated with new source address')
            except PluginException as e:
                e.handle()

    def init(self):
        pass

    @abc.abstractmethod
    def check(self, ip_str):
        pass

    @abc.abstractmethod
    def update(self, ip_str):
        pass

    def cleanup(self):
        pass

    @classmethod
    def _retry(cls):
        now = time.time()
        retried = []
        for p in cls.__plugins:
            if p.disabled or p._retry_after is None:
                continue
            if now < p._retry_after:
                continue
            p._retry_after = None
            try:
                if not p._initialized:
                    _LOG.info(f'Retrying initialization of plugin: {p.name}')
                    p.init()
                    p._initialized = True
                    _LOG.info(f'Plugin {p.name} initialized successfully')
                retried.append(p)
            except PluginException as e:
                e.handle()
        return retried

    @classmethod
    def _next_retry_timeout(cls):
        now = time.time()
        earliest = None
        for p in cls.__plugins:
            if p.disabled or p._retry_after is None:
                continue
            remaining = p._retry_after - now
            if remaining < 0:
                return 0
            if earliest is None or remaining < earliest:
                earliest = remaining
        return earliest


def load(cfg):
    Plugin._load(cfg)

def init():
    Plugin._init()

def process(newsrc, *, plugins=None):
    Plugin._process(newsrc, plugins=plugins)

def retry():
    return Plugin._retry()

def next_retry_timeout():
    return Plugin._next_retry_timeout()


# kate: indent-width 4; replace-tabs on;
