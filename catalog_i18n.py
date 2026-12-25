import gettext
import os
import sys
from pathlib import Path

from russian_locale import SUPPORTED_LANGUAGES, get_settings_language, get_system_language

_catalog_trans = None


def _get_locales_dir():
    if getattr(sys, "frozen", False):
        exe_locales = os.path.join(os.path.dirname(sys.executable), "locales")
        if os.path.exists(exe_locales):
            return exe_locales
        return os.path.join(sys._MEIPASS, "locales")
    return os.path.join(Path(__file__).parent, "locales")


def _detect_language():
    lang = get_settings_language()
    if lang and lang != "system" and lang in SUPPORTED_LANGUAGES:
        return lang
    sys_lang = get_system_language()
    if sys_lang in SUPPORTED_LANGUAGES:
        return sys_lang
    return "en"


def get_catalog_translation():
    global _catalog_trans
    if _catalog_trans is None:
        lang = _detect_language()
        localedir = _get_locales_dir()
        _catalog_trans = gettext.translation(
            "catalog",
            localedir,
            languages=[lang],
            fallback=True,
        )
    return _catalog_trans


def reload_catalog_translations():
    global _catalog_trans
    _catalog_trans = None
    return get_catalog_translation()


def translate_country(name, enabled=True):
    if not enabled or not name:
        return name
    trans = get_catalog_translation()
    return trans.gettext(name)


def translate_genre(name, enabled=True):
    if not enabled or not name:
        return name
    trans = get_catalog_translation()
    return trans.gettext(name.lower())
