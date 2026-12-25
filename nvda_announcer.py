import threading

try:
    from russian_locale import _
except ImportError:
    def _(text):
        return text

try:
    import accessible_output2.outputs.auto as auto_output
    AO2_AVAILABLE = True
except ImportError:
    AO2_AVAILABLE = False


class NVDAAnnouncer:
    def __init__(self):
        self.ao2_output = None
        self.sapi_voice = None
        self.settings = {}

        # 1. Accessible Output 2: NVDA / JAWS / другие поддерживаемые выводы
        if AO2_AVAILABLE:
            try:
                self.ao2_output = auto_output.Auto()
            except Exception:
                self.ao2_output = None

        # 2. Резерв: SAPI
        try:
            import win32com.client
            self.sapi_voice = win32com.client.Dispatch("SAPI.SpVoice")
        except Exception:
            self.sapi_voice = None

    def set_settings(self, settings):
        if isinstance(settings, dict):
            self.settings = settings

    def is_category_enabled(self, category='navigation'):
        if not self.settings.get('speech_enabled', True):
            return False
        if category == 'playback':
            return bool(self.settings.get('speech_playback', True))
        if category == 'errors':
            return bool(self.settings.get('speech_errors', True))
        if category == 'navigation':
            return bool(self.settings.get('speech_navigation', True))
        return True

    def speak_unicode(self, text, category='navigation'):
        if not text:
            return False
        if not self.is_category_enabled(category):
            return False

        threading.Thread(target=self._speak_worker, args=(text,), daemon=True).start()
        return True

    def _speak_worker(self, text):
        # Приоритет: AO2
        if self.ao2_output:
            try:
                # output() пытается и speech, и braille через первый доступный output
                self.ao2_output.output(text)
                return
            except Exception:
                pass

        # Резерв: SAPI
        if self.sapi_voice:
            try:
                self.sapi_voice.Speak(text)
                return
            except Exception:
                pass

    def announce_error(self, error_message):
        try:
            self.speak_unicode(_("Hata: {error_message}").format(error_message=error_message), category='errors')
        except Exception:
            pass


nvda_announcer = NVDAAnnouncer()