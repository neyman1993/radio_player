import os
import gettext
import locale
import sys
from pathlib import Path

SUPPORTED_LANGUAGES = ['ru', 'tr', 'az', 'en']


def get_app_path():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def get_settings_language():
    try:
        import json
        json_file = os.path.join(get_app_path(), 'settings.json')
        if os.path.exists(json_file):
            with open(json_file, 'r', encoding='utf-8') as f:
                settings = json.load(f)
                if isinstance(settings, dict):
                    return settings.get('language', None)
    except Exception as e:
        print(f"Error loading settings.json: {e}")
    try:
        import pickle
        settings_file = os.path.join(get_app_path(), 'settings.pkl')
        if os.path.exists(settings_file):
            with open(settings_file, 'rb') as f:
                settings = pickle.load(f)
                return settings.get('language', None)
    except Exception as e:
        print(f"Error loading settings: {e}")
    return None


def get_system_language():
    try:
        locale.setlocale(locale.LC_ALL, '')
        system_locale = locale.getdefaultlocale()[0]
        if system_locale:
            return system_locale[:2].lower()
    except Exception as e:
        print(f"Error detecting system language: {e}")
    return None


def setup_locale(default_language='en'):
    try:
        settings_language = get_settings_language()

        # 1. Если пользователь выбрал язык вручную
        if settings_language and settings_language != 'system':
            if settings_language in SUPPORTED_LANGUAGES:
                return load_translation(settings_language)
            return load_translation(default_language)

        # 2. Если выбран "системный язык"
        system_language = get_system_language()

        if system_language in SUPPORTED_LANGUAGES:
            return load_translation(system_language)

        # 3. Если ничего не подошло → английский
        return load_translation(default_language)

    except Exception as e:
        print(f"Error setting up locale: {e}")
        return load_translation(default_language)


def load_translation(language):
    if getattr(sys, 'frozen', False):
        exe_locales = os.path.join(os.path.dirname(sys.executable), 'locales')
        if os.path.exists(exe_locales):
            localedir = exe_locales
        else:
            localedir = os.path.join(sys._MEIPASS, 'locales')
    else:
        localedir = os.path.join(Path(__file__).parent, 'locales')

    print(f"Loading translations from: {localedir} for language: {language}")

    try:
        trans = gettext.translation(
            'radio_player',
            localedir,
            languages=[language],
            fallback=True
        )
        trans.install()
        return trans.gettext
    except Exception as e:
        print(f"Translation error: {e}")
        return gettext.gettext


def reload_language(language):
    global _

    if language == 'system':
        system_language = get_system_language()
        if system_language in SUPPORTED_LANGUAGES:
            _ = load_translation(system_language)
        else:
            _ = load_translation('en')

    elif language in SUPPORTED_LANGUAGES:
        _ = load_translation(language)

    else:
        _ = load_translation('en')

    return _


_ = setup_locale()