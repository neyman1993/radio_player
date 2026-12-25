import wx
import json
import pickle
import os
import sys
import subprocess
import locale
import ctypes
from hotkey_config import HotkeySettingsPanel, reload_hotkeys, update_hotkey_cache
from equalizer import (
    EQ_BANDS_HZ,
    EQ_PRESET_KEYS,
    get_eq_preset_names,
    CustomEqualizerDialog,
)
from app_logger import set_logging_enabled

# Çeviri fonksiyonu
try:
    from russian_locale import _
except ImportError:
    def _(text):
        return text

LANGUAGES = {
    'system': _("Varsayılan"),
    'az': _("Azerbaycan"),
    'en': _("İngilizce"),
    'ru': _("Rusça"),
    'tr': _("Türkçe")
}

DEFAULT_TREE_ORDER = [
    'favorites',
    'history',
    'track_history',
    'playlists',
    'countries',
    'genres',
    'popular',
]


def get_tree_section_names():
    return {
        'favorites': _("Favoriler"),
        'history': _("Son dinlenenler"),
        'track_history': _("Parça geçmişi"),
        'playlists': _("Çalma Listeleri"),
        'countries': _("Ülkeler"),
        'genres': _("Türler"),
        'popular': _("Popüler istasyonlar"),
    }


def normalize_tree_order(order):
    if not isinstance(order, list):
        return list(DEFAULT_TREE_ORDER)
    cleaned = [k for k in order if k in DEFAULT_TREE_ORDER]
    for k in DEFAULT_TREE_ORDER:
        if k not in cleaned:
            cleaned.append(k)
    return cleaned

class BASS_DEVICEINFO(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p),
                ("driver", ctypes.c_char_p), 
                ("flags", ctypes.c_ulong)]

def get_system_language():
    try:
        sys_lang = locale.getdefaultlocale()[0]
        if sys_lang:
            sys_lang = sys_lang.split('_')[0].lower()
            if sys_lang in LANGUAGES.keys():
                return sys_lang
        return 'tr'
    except:
        return 'tr'

def get_executable_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    else:
        return os.path.dirname(os.path.abspath(__file__))

def load_settings(settings_file):
    default_settings = {
        'volume': 50,
        'buffer': 3,
        'dark_mode': False,
        'remove_duplicates': False,
        'autoplay': False,  # --- YENİ: Otomatik oynatma ayarı ---
        'auto_reconnect': True,
        'auto_next_on_error': False,
        'fade_enabled': False,
        'volume_normalization': False,
        'minimize_to_tray': False,
        'allow_multiple_instances': False,
        'auto_check_updates': True,
        'translate_catalog_names': False,
        'logging_enabled': False,
        'speech_enabled': True,
        'speech_playback': True,
        'speech_errors': True,
        'speech_navigation': True,
        'tree_order': list(DEFAULT_TREE_ORDER),
        'eq_preset': 'off',
        'eq_custom_bands': [0.0] * len(EQ_BANDS_HZ),
        'last_station': None, # --- YENİ: Son istasyon bilgisi ---
        'search_limit': 50,
        'history_enabled': False,
        'history_limit': '50',
        'track_history_enabled': False,
        'track_history_limit': '50',
        'local_database_enabled': False,
        'language': 'system',
        'audio_device': -1,
        'recording': {
            'folder': os.path.join(get_executable_dir(), 'Recordings'),
            'format': 'original',
            'quality': '192',
            'auto_create_folders': False,
            'split_by_tracks': False,
        }
    }
    try:
        loaded_settings = None
        migrated_from_pkl = False
        if os.path.exists(settings_file):
            with open(settings_file, 'r', encoding='utf-8') as f:
                loaded_settings = json.load(f)
        else:
            legacy_pkl = os.path.splitext(settings_file)[0] + '.pkl'
            if os.path.exists(legacy_pkl):
                with open(legacy_pkl, 'rb') as f:
                    loaded_settings = pickle.load(f)
                    migrated_from_pkl = True

        if isinstance(loaded_settings, dict):
            # Merge nested recording dict safely
            if isinstance(loaded_settings.get('recording'), dict):
                rec = dict(default_settings['recording'])
                rec.update(loaded_settings['recording'])
                loaded_settings = dict(loaded_settings)
                loaded_settings['recording'] = rec
            # Normalize hotkeys tuples from JSON lists
            if isinstance(loaded_settings.get('hotkeys'), dict):
                norm_hk = {}
                for k, v in loaded_settings['hotkeys'].items():
                    if isinstance(v, (list, tuple)) and len(v) == 2:
                        norm_hk[k] = (int(v[0]), int(v[1]))
                loaded_settings['hotkeys'] = norm_hk
            default_settings.update(loaded_settings)
            if migrated_from_pkl:
                if save_settings(settings_file, default_settings):
                    try:
                        os.remove(legacy_pkl)
                    except Exception:
                        pass
        return default_settings
    except Exception as e:
        print(f"Ayarlar yüklenemedi: {str(e)}")
        return default_settings

def save_settings(settings_file, settings):
    try:
        if not isinstance(settings, dict):
            return False
        tmp_file = settings_file + ".tmp"
        with open(tmp_file, 'w', encoding='utf-8') as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, settings_file)
        return True
    except Exception as e:
        print(f"Ayarlar kaydedilemedi: {str(e)}")
        return False

class SettingsDialog(wx.Dialog):
    def __init__(self, parent):
        reload_hotkeys()
        super().__init__(parent, title=_("Ayarlar"), size=(600, 500))
        
        self.parent = parent
        self.settings = parent.settings
        self.audio_devices = []
        
        self.panel = wx.Panel(self)
        
        main_sizer = wx.BoxSizer(wx.VERTICAL)
        self.notebook = wx.Notebook(self.panel)
        
        self.general_panel = self.create_general_panel()
        self.notebook.AddPage(self.general_panel, _("Genel"))

        self.playback_panel = self.create_playback_panel()
        self.notebook.AddPage(self.playback_panel, _("Oynatma"))
        
        self.record_panel = self.create_record_panel()
        self.notebook.AddPage(self.record_panel, _("Kayıt Ayarları"))

        self.accessibility_panel = self.create_accessibility_panel()
        self.notebook.AddPage(self.accessibility_panel, _("Erişilebilirlik"))

        self.hotkey_panel = HotkeySettingsPanel(self.notebook, self.settings)
        self.notebook.AddPage(self.hotkey_panel, _("Kısayol Tuşları"))
        
        main_sizer.Add(self.notebook, 1, wx.EXPAND | wx.ALL, 5)
        
        button_sizer = wx.BoxSizer(wx.HORIZONTAL)
        ok_button = wx.Button(self.panel, wx.ID_OK, _("Tamam"))
        ok_button.SetDefault()
        
        cancel_button = wx.Button(self.panel, wx.ID_CANCEL, _("İptal"))
        
        button_sizer.AddStretchSpacer()
        button_sizer.Add(ok_button, 0, wx.ALL, 5)
        button_sizer.Add(cancel_button, 0, wx.ALL, 5)
        
        main_sizer.Add(button_sizer, 0, wx.EXPAND | wx.ALL, 5)
        
        self.panel.SetSizer(main_sizer)
        
        self.Bind(wx.EVT_BUTTON, self.on_ok, id=wx.ID_OK)
        self.notebook.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self.on_tab_changed)
        
        if self.settings.get('dark_mode', False):
            self.apply_dark_theme_to_dialog()

        self.dark_mode.SetFocus()

    def apply_dark_theme_to_dialog(self):
        dark_bg = wx.Colour(40, 40, 40)
        light_fg = wx.Colour(255, 255, 255)
        control_bg = wx.Colour(60, 60, 60)

        self.SetBackgroundColour(dark_bg)
        self.panel.SetBackgroundColour(dark_bg)
        self.notebook.SetBackgroundColour(dark_bg)

        def color_children(window):
            children = window.GetChildren()
            for child in children:
                if isinstance(child, (wx.Button, wx.CheckBox)):
                    continue
                
                child.SetBackgroundColour(dark_bg)
                child.SetForegroundColour(light_fg)

                if isinstance(child, (wx.TextCtrl, wx.ComboBox, wx.ListBox, wx.ListCtrl)):
                    child.SetBackgroundColour(control_bg)
                    child.SetForegroundColour(light_fg)
                
                if child.GetChildren():
                    color_children(child)
        
        color_children(self.panel)
        self.Refresh()

    def on_tab_changed(self, event):
        event.Skip()

    def on_history_toggle(self, event):
        self.update_history_limit_visibility()
        event.Skip()

    def update_history_limit_visibility(self):
        show = self.history_enabled.GetValue()
        self.history_limit_label.Show(show)
        self.history_limit_combo.Show(show)
        if hasattr(self, 'general_panel') and self.general_panel:
            self.general_panel.Layout()

    def on_track_history_toggle(self, event):
        self.update_track_history_limit_visibility()
        event.Skip()

    def update_track_history_limit_visibility(self):
        show = self.track_history_enabled.GetValue()
        self.track_history_limit_label.Show(show)
        self.track_history_limit_combo.Show(show)
        if hasattr(self, 'general_panel') and self.general_panel:
            self.general_panel.Layout()

    def on_local_database_toggle(self, event):
        self.update_local_database_button_visibility()
        event.Skip()

    def update_local_database_button_visibility(self):
        show = self.local_database_enabled.GetValue()
        self.local_database_button.Show(show)
        if hasattr(self, 'general_panel') and self.general_panel:
            self.general_panel.Layout()

    def get_audio_devices(self):
        devices = []
        device_ids = []
        system_encoding = locale.getpreferredencoding(False)
        try:
            if hasattr(self.parent, 'bass'):
                bass = self.parent.bass
                device_info = BASS_DEVICEINFO()
                device_id = 0
                while True:
                    result = bass.BASS_GetDeviceInfo(device_id, ctypes.byref(device_info))
                    if not result:
                        break
                    if device_info.flags & 1:
                        if device_id == 0:
                            device_name = _("Varsayılan cihaz")
                        else:
                            device_name = device_info.name.decode(system_encoding, errors='ignore')
                        
                        if device_name == "Default":
                            device_id += 1
                            continue
                            
                        devices.append(device_name)
                        if device_id == 0:
                            device_ids.append(-1)
                        else:
                            device_ids.append(device_id)
                    device_id += 1
                    if device_id > 100:
                        break
        except Exception as e:
            print(f"Ses cihazları alınırken hata: {str(e)}")
        if not devices:
            devices = [_("Varsayılan cihaz")]
            device_ids = [-1]
        self.audio_devices = device_ids
        return devices

    def create_general_panel(self):
        panel = wx.Panel(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)
        
        self.dark_mode = wx.CheckBox(panel, label=_("Karanlık tema"))
        self.dark_mode.SetValue(self.settings.get('dark_mode', False))

        self.minimize_to_tray = wx.CheckBox(panel, label=_("Sistem tepsisine küçült"))
        self.minimize_to_tray.SetValue(self.settings.get('minimize_to_tray', False))

        self.auto_check_updates = wx.CheckBox(panel, label=_("Açılışta güncellemeleri otomatik kontrol et"))
        self.auto_check_updates.SetValue(self.settings.get('auto_check_updates', True))

        self.allow_multiple_instances = wx.CheckBox(panel, label=_("Birden fazla kopya çalıştırmaya izin ver"))
        self.allow_multiple_instances.SetValue(self.settings.get('allow_multiple_instances', False))

        self.translate_catalog_names = wx.CheckBox(panel, label=_("Ülke ve tür adlarını arayüz diline çevir"))
        self.initial_translate_catalog = bool(self.settings.get('translate_catalog_names', False))
        self.translate_catalog_names.SetValue(self.initial_translate_catalog)

        self.logging_enabled = wx.CheckBox(panel, label=_("Günlük kaydını (log) etkinleştir"))
        self.logging_enabled.SetValue(self.settings.get('logging_enabled', False))
        
        self.remove_duplicates = wx.CheckBox(panel, label=_("Tekrarlanan istasyonları gizle"))
        self.remove_duplicates.SetValue(self.settings.get('remove_duplicates', False))

        self.history_enabled = wx.CheckBox(panel, label=_("Dinleme geçmişini etkinleştir"))
        self.history_enabled.SetValue(self.settings.get('history_enabled', False))
        self.history_enabled.Bind(wx.EVT_CHECKBOX, self.on_history_toggle)

        self.history_limit_label = wx.StaticText(panel, label=_("Geçmiş limiti:"))

        history_choices = ['50', '100', '250', '500', _("Sınırsız")]
        self.history_limit_combo = wx.ComboBox(
            panel,
            choices=history_choices,
            style=wx.CB_DROPDOWN | wx.CB_READONLY
        )

        saved_limit = self.settings.get('history_limit', '50')
        if saved_limit == 'unlimited':
            self.history_limit_combo.SetValue(_("Sınırsız"))
        else:
            self.history_limit_combo.SetValue(str(saved_limit))

        self.track_history_enabled = wx.CheckBox(panel, label=_("Parça geçmişini etkinleştir"))
        self.track_history_enabled.SetValue(self.settings.get('track_history_enabled', False))
        self.track_history_enabled.Bind(wx.EVT_CHECKBOX, self.on_track_history_toggle)

        self.track_history_limit_label = wx.StaticText(panel, label=_("Parça geçmişi limiti:"))
        self.track_history_limit_combo = wx.ComboBox(
            panel,
            choices=history_choices,
            style=wx.CB_DROPDOWN | wx.CB_READONLY
        )
        saved_track_limit = self.settings.get('track_history_limit', '50')
        if saved_track_limit == 'unlimited':
            self.track_history_limit_combo.SetValue(_("Sınırsız"))
        else:
            self.track_history_limit_combo.SetValue(str(saved_track_limit))
        
        sizer.Add(self.dark_mode, 0, wx.ALL, 5)
        sizer.Add(self.minimize_to_tray, 0, wx.ALL, 5)
        sizer.Add(self.auto_check_updates, 0, wx.ALL, 5)
        sizer.Add(self.allow_multiple_instances, 0, wx.ALL, 5)
        sizer.Add(self.translate_catalog_names, 0, wx.ALL, 5)
        sizer.Add(self.logging_enabled, 0, wx.ALL, 5)
        sizer.Add(self.remove_duplicates, 0, wx.ALL, 5)
        sizer.Add(self.history_enabled, 0, wx.ALL, 5)
        sizer.Add(self.history_limit_label, 0, wx.ALL, 5)
        sizer.Add(self.history_limit_combo, 0, wx.ALL | wx.EXPAND, 5)
        sizer.Add(self.track_history_enabled, 0, wx.ALL, 5)
        sizer.Add(self.track_history_limit_label, 0, wx.ALL, 5)
        sizer.Add(self.track_history_limit_combo, 0, wx.ALL | wx.EXPAND, 5)

        self.update_history_limit_visibility()
        self.update_track_history_limit_visibility()

        self.local_database_enabled = wx.CheckBox(panel, label=_("Yerel Radio Browser veritabanını kullan"))
        self.local_database_enabled.SetValue(self.settings.get('local_database_enabled', False))
        self.local_database_enabled.Bind(wx.EVT_CHECKBOX, self.on_local_database_toggle)

        self.local_database_button = wx.Button(panel, label=_("Yerel veritabanını indir / güncelle"))
        self.local_database_button.Bind(wx.EVT_BUTTON, self.on_update_local_database)

        sizer.Add(self.local_database_enabled, 0, wx.ALL, 5)
        sizer.Add(self.local_database_button, 0, wx.ALL | wx.EXPAND, 5)

        self.update_local_database_button_visibility()
        
        lang_label = wx.StaticText(panel, label=_("Dil seçin:"))
        self.language_combo = wx.ComboBox(panel, choices=list(LANGUAGES.values()), style=wx.CB_DROPDOWN | wx.CB_READONLY)
        current_language = self.settings.get('language', 'system')
        try:
            lang_index = list(LANGUAGES.keys()).index(current_language)
        except ValueError:
            lang_index = 0
        self.language_combo.SetSelection(lang_index)
        self.initial_language = lang_index
        
        self.tree_order = normalize_tree_order(self.settings.get('tree_order'))
        self.initial_tree_order = list(self.tree_order)
        self.tree_order_btn = wx.Button(panel, label=_("Ağaç menüsü sırasını düzenle..."))
        self.tree_order_btn.Bind(wx.EVT_BUTTON, self.on_edit_tree_order)

        sizer.Add(lang_label, 0, wx.ALL, 5)
        sizer.Add(self.language_combo, 0, wx.ALL | wx.EXPAND, 5)
        sizer.Add(self.tree_order_btn, 0, wx.ALL | wx.EXPAND, 5)

        limit_label = wx.StaticText(panel, label=_("Arama limiti:"))
        limit_choices = ['50', '100', '150', '200', '250', '500', _("Sınırsız")]
        self.limit_combo = wx.ComboBox(panel, choices=limit_choices, style=wx.CB_DROPDOWN | wx.CB_READONLY)

        saved_search_limit = self.settings.get('search_limit', 50)
        if saved_search_limit == 'unlimited':
            self.limit_combo.SetValue(_("Sınırsız"))
        else:
            self.limit_combo.SetValue(str(saved_search_limit))

        sizer.Add(limit_label, 0, wx.ALL, 5)
        sizer.Add(self.limit_combo, 0, wx.ALL | wx.EXPAND, 5)
        
        panel.SetSizer(sizer)
        return panel

    def create_accessibility_panel(self):
        panel = wx.Panel(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self.speech_enabled = wx.CheckBox(panel, label=_("Ekran okuyucu seslendirmesini etkinleştir"))
        self.speech_enabled.SetValue(self.settings.get('speech_enabled', True))
        self.speech_enabled.Bind(wx.EVT_CHECKBOX, self.on_speech_master_toggle)

        self.speech_playback = wx.CheckBox(panel, label=_("Oynatma ve bağlantı durumu"))
        self.speech_playback.SetValue(self.settings.get('speech_playback', True))

        self.speech_errors = wx.CheckBox(panel, label=_("Hatalar ve uyarılar"))
        self.speech_errors.SetValue(self.settings.get('speech_errors', True))

        self.speech_navigation = wx.CheckBox(panel, label=_("Liste işlemleri, filtreleme, sıralama ve kısayollar"))
        self.speech_navigation.SetValue(self.settings.get('speech_navigation', True))

        sizer.Add(self.speech_enabled, 0, wx.ALL, 8)
        sizer.Add(self.speech_playback, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        sizer.Add(self.speech_errors, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        sizer.Add(self.speech_navigation, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        panel.SetSizer(sizer)
        self._update_speech_categories_visibility(panel)
        return panel

    def on_speech_master_toggle(self, event):
        self._update_speech_categories_visibility()
        event.Skip()

    def _update_speech_categories_visibility(self, panel=None):
        show = self.speech_enabled.GetValue()
        self.speech_playback.Show(show)
        self.speech_errors.Show(show)
        self.speech_navigation.Show(show)
        target = panel or getattr(self, 'accessibility_panel', None)
        if target:
            target.Layout()

    def create_playback_panel(self):
        panel = wx.Panel(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self.autoplay = wx.CheckBox(panel, label=_("Program açıldığında son istasyonu otomatik oynat"))
        self.autoplay.SetValue(self.settings.get('autoplay', False))

        self.auto_reconnect = wx.CheckBox(panel, label=_("Yayın kesildiğinde otomatik yeniden bağlan"))
        self.auto_reconnect.SetValue(self.settings.get('auto_reconnect', True))

        self.auto_next_on_error = wx.CheckBox(panel, label=_("İstasyon çalışmazsa otomatik olarak sonrakine geç"))
        self.auto_next_on_error.SetValue(self.settings.get('auto_next_on_error', False))

        self.fade_enabled = wx.CheckBox(panel, label=_("Yumuşak ses geçişi"))
        self.fade_enabled.SetValue(self.settings.get('fade_enabled', False))

        self.volume_normalization = wx.CheckBox(panel, label=_("Ses seviyesini dengele"))
        self.volume_normalization.SetValue(self.settings.get('volume_normalization', False))

        sizer.Add(self.autoplay, 0, wx.ALL, 5)
        sizer.Add(self.auto_reconnect, 0, wx.ALL, 5)
        sizer.Add(self.auto_next_on_error, 0, wx.ALL, 5)
        sizer.Add(self.fade_enabled, 0, wx.ALL, 5)
        sizer.Add(self.volume_normalization, 0, wx.ALL, 5)

        audio_label = wx.StaticText(panel, label=_("Ses çıkış cihazı:"))
        audio_devices = self.get_audio_devices()
        self.audio_combo = wx.ComboBox(panel, choices=audio_devices, style=wx.CB_DROPDOWN | wx.CB_READONLY)
        current_device = self.settings.get('audio_device', -1)
        try:
            device_index = self.audio_devices.index(current_device)
        except ValueError:
            device_index = 0
        self.audio_combo.SetSelection(device_index)
        self.initial_audio_device = device_index

        buffer_label = wx.StaticText(panel, label=_("Ağ önbelleği (sn):"))
        self.buffer_ctrl = wx.TextCtrl(panel, value=str(self.settings.get('buffer', 3)))

        sizer.Add(audio_label, 0, wx.ALL, 5)
        sizer.Add(self.audio_combo, 0, wx.ALL | wx.EXPAND, 5)
        sizer.Add(buffer_label, 0, wx.ALL, 5)
        sizer.Add(self.buffer_ctrl, 0, wx.ALL | wx.EXPAND, 5)

        eq_label = wx.StaticText(panel, label=_("Ekolayzır:"))
        preset_names = get_eq_preset_names()
        self.eq_preset_keys = list(EQ_PRESET_KEYS)
        eq_choices = [preset_names[k] for k in self.eq_preset_keys]
        self.eq_combo = wx.ComboBox(panel, choices=eq_choices, style=wx.CB_DROPDOWN | wx.CB_READONLY)

        saved_preset = self.settings.get('eq_preset', 'off')
        if saved_preset not in self.eq_preset_keys:
            saved_preset = 'off'
        self.eq_combo.SetSelection(self.eq_preset_keys.index(saved_preset))
        self.eq_combo.Bind(wx.EVT_COMBOBOX, self.on_eq_preset_change)

        self.eq_custom_bands = list(self.settings.get('eq_custom_bands', [0.0] * len(EQ_BANDS_HZ)))
        self.eq_custom_btn = wx.Button(panel, label=_("Özel ekolayzırı ayarla..."))
        self.eq_custom_btn.Bind(wx.EVT_BUTTON, self.on_configure_custom_eq)

        sizer.Add(eq_label, 0, wx.ALL, 5)
        sizer.Add(self.eq_combo, 0, wx.ALL | wx.EXPAND, 5)
        sizer.Add(self.eq_custom_btn, 0, wx.ALL | wx.EXPAND, 5)

        panel.SetSizer(sizer)
        self._update_eq_custom_button_visibility(panel)
        return panel

    def on_eq_preset_change(self, event):
        self._update_eq_custom_button_visibility()
        event.Skip()

    def _update_eq_custom_button_visibility(self, panel=None):
        idx = self.eq_combo.GetSelection()
        is_custom = (0 <= idx < len(self.eq_preset_keys) and self.eq_preset_keys[idx] == 'custom')
        self.eq_custom_btn.Show(is_custom)
        target_panel = panel or getattr(self, 'playback_panel', None)
        if target_panel:
            target_panel.Layout()

    def on_configure_custom_eq(self, event):
        def on_live(bands):
            if hasattr(self.parent, 'equalizer') and getattr(self.parent, 'current_stream', None):
                temp_settings = dict(self.settings)
                temp_settings['eq_preset'] = 'custom'
                temp_settings['eq_custom_bands'] = bands
                self.parent.equalizer.apply(self.parent.current_stream, temp_settings)

        dlg = CustomEqualizerDialog(
            self,
            self.eq_custom_bands,
            dark_mode=self.dark_mode.GetValue(),
            on_live_change=on_live,
        )
        if dlg.ShowModal() == wx.ID_OK:
            self.eq_custom_bands = dlg.get_bands()
        else:
            if hasattr(self.parent, 'apply_equalizer'):
                self.parent.apply_equalizer()
        dlg.Destroy()

    def on_edit_tree_order(self, event):
        dlg = TreeOrderDialog(self, self.tree_order, dark_mode=self.dark_mode.GetValue())
        if dlg.ShowModal() == wx.ID_OK:
            self.tree_order = dlg.get_order()
        dlg.Destroy()

    def on_update_local_database(self, event):
        try:
            if not self.local_database_enabled.GetValue():
                return
            # Сохраняем текущее состояние флажка перед загрузкой базы
            self.settings['local_database_enabled'] = self.local_database_enabled.GetValue()
            if hasattr(self.parent, 'save_settings'):
                self.parent.save_settings()

            try:
                from nvda_announcer import nvda_announcer
                nvda_announcer.set_settings(self.settings)
            except Exception:
                pass
            from radio_database import RadioDatabaseManager
            manager = getattr(self.parent, 'radio_database', None)
            if manager is None:
                manager = RadioDatabaseManager(self.parent)
                self.parent.radio_database = manager
            manager.show_update_dialog(self)
        except Exception as e:
            wx.MessageBox(str(e), _("Hata"), wx.OK | wx.ICON_ERROR)

    def create_record_panel(self):
        panel = wx.Panel(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)
        recording_settings = self.settings.get('recording', {})
        
        path_label = wx.StaticText(panel, label=_("Kayıt klasörü:"))
        path_sizer = wx.BoxSizer(wx.HORIZONTAL)
        default_path = os.path.join(get_executable_dir(), 'Recordings')
        self.record_path = wx.TextCtrl(panel, value=recording_settings.get('folder', default_path))
        browse_button = wx.Button(panel, label=_("Gözat"))
        browse_button.Bind(wx.EVT_BUTTON, self.on_browse_folder)
        
        path_sizer.Add(self.record_path, 1, wx.EXPAND | wx.RIGHT, 5)
        path_sizer.Add(browse_button, 0)
        
        sizer.Add(path_label, 0, wx.ALL, 5)
        sizer.Add(path_sizer, 0, wx.EXPAND | wx.ALL, 5)
        
        format_label = wx.StaticText(panel, label=_("Kayıt formatı:"))
        self.record_format_keys = ['mp3', 'wav', 'ogg', 'aac', 'original']
        format_choices = ['mp3', 'wav', 'ogg', 'aac', _("Orijinal (kaynak akış)")]
        self.format_combo = wx.ComboBox(panel, choices=format_choices, style=wx.CB_DROPDOWN | wx.CB_READONLY)
        saved_fmt = recording_settings.get('format', 'original')
        if saved_fmt not in self.record_format_keys:
            saved_fmt = 'original'
        self.format_combo.SetSelection(self.record_format_keys.index(saved_fmt))
        self.format_combo.Bind(wx.EVT_COMBOBOX, self.on_format_change)
        
        sizer.Add(format_label, 0, wx.ALL, 5)
        sizer.Add(self.format_combo, 0, wx.ALL | wx.EXPAND, 5)
        
        self.quality_label = wx.StaticText(panel, label=_("Kayıt kalitesi (kbps):"))
        self.quality_combo = wx.ComboBox(panel, choices=['128', '192', '256', '320'], style=wx.CB_DROPDOWN | wx.CB_READONLY)
        self.quality_combo.SetValue(recording_settings.get('quality', '192'))
        
        sizer.Add(self.quality_label, 0, wx.ALL, 5)
        sizer.Add(self.quality_combo, 0, wx.ALL | wx.EXPAND, 5)
        
        self.update_quality_visibility()
        
        self.auto_create_folders = wx.CheckBox(panel, label=_("Her radyo istasyonunun kayıtlarını ayrı klasörlerde tut."))
        self.auto_create_folders.SetValue(recording_settings.get('auto_create_folders', False))
        sizer.Add(self.auto_create_folders, 0, wx.ALL, 5)

        self.split_by_tracks = wx.CheckBox(panel, label=_("Parçalara göre kaydet (meta verilere göre)"))
        self.split_by_tracks.SetValue(recording_settings.get('split_by_tracks', False))
        sizer.Add(self.split_by_tracks, 0, wx.ALL, 5)
        
        panel.SetSizer(sizer)
        return panel

    def on_format_change(self, event):
        self.update_quality_visibility()

    def _selected_record_format(self):
        idx = self.format_combo.GetSelection()
        if 0 <= idx < len(self.record_format_keys):
            return self.record_format_keys[idx]
        return 'mp3'

    def update_quality_visibility(self):
        selected_format = self._selected_record_format()
        hide_quality = selected_format in ['wav', 'original']
        self.quality_label.Show(not hide_quality)
        self.quality_combo.Show(not hide_quality)
        if hasattr(self, 'record_panel'):
            self.record_panel.Layout()

    def on_browse_folder(self, event):
        dlg = wx.DirDialog(self, _("Kayıt klasörü seçin:"))
        if dlg.ShowModal() == wx.ID_OK:
            self.record_path.SetValue(dlg.GetPath())
        dlg.Destroy()

    def change_audio_device(self, new_device_id):
        try:
            if not hasattr(self.parent, 'bass'):
                return False
            bass = self.parent.bass
            was_playing = getattr(self.parent, 'is_playing', False)
            current_station = getattr(self.parent, 'current_station', None)
            current_volume = 0.5
            if hasattr(self.parent, 'volume_slider'):
                current_volume = self.parent.volume_slider.GetValue() / 100.0
            if hasattr(self.parent, 'current_stream') and self.parent.current_stream:
                bass.BASS_StreamFree(self.parent.current_stream)
                self.parent.current_stream = None
            bass.BASS_Free()
            result = bass.BASS_Init(new_device_id, 44100, 0, 0, 0)
            if not result:
                bass.BASS_Init(-1, 44100, 0, 0, 0)
                return False
            if was_playing and current_station and hasattr(self.parent, 'play_station'):
                self.parent.play_station(current_station)
                if hasattr(self.parent, 'current_stream') and self.parent.current_stream:
                    bass.BASS_ChannelSetAttribute(self.parent.current_stream, 2, ctypes.c_float(current_volume))
            return True
        except Exception as e:
            print(f"Ses cihazı değiştirme hatası: {str(e)}")
            try:
                if hasattr(self.parent, 'bass'):
                    self.parent.bass.BASS_Free()
                    self.parent.bass.BASS_Init(-1, 44100, 0, 0, 0)
            except:
                pass
            return False

    def restart_application(self):
        try:
            if hasattr(self.parent, 'save_settings'):
                self.parent.save_settings()

            try:
                from nvda_announcer import nvda_announcer
                nvda_announcer.set_settings(self.settings)
            except Exception:
                pass
            if getattr(sys, 'frozen', False):
                executable = sys.executable
                args = [executable]
            else:
                executable = sys.executable
                script = os.path.abspath(sys.argv[0])
                args = [executable, script]
            args.extend(sys.argv[1:])
            subprocess.Popen(args)
            if hasattr(self.parent, 'Close'):
                self.parent.Close()
        except Exception as e:
            print(f"Uygulama yeniden başlatma hatası: {str(e)}")

    def on_ok(self, event):
        try:
            new_hotkeys = self.hotkey_panel.get_hotkeys_for_saving()
            hotkeys_changed = (self.settings.get('hotkeys', {}) != new_hotkeys)

            self.settings['dark_mode'] = self.dark_mode.GetValue()
            self.settings['minimize_to_tray'] = self.minimize_to_tray.GetValue()
            self.settings['auto_check_updates'] = self.auto_check_updates.GetValue()
            self.settings['allow_multiple_instances'] = self.allow_multiple_instances.GetValue()
            self.settings['translate_catalog_names'] = self.translate_catalog_names.GetValue()
            self.settings['logging_enabled'] = self.logging_enabled.GetValue()
            set_logging_enabled(bool(self.settings['logging_enabled']))
            self.settings['speech_enabled'] = self.speech_enabled.GetValue()
            self.settings['speech_playback'] = self.speech_playback.GetValue()
            self.settings['speech_errors'] = self.speech_errors.GetValue()
            self.settings['speech_navigation'] = self.speech_navigation.GetValue()
            self.settings['remove_duplicates'] = self.remove_duplicates.GetValue()
            # --- YENİ: Oynatma ayarlarını kaydet ---
            self.settings['autoplay'] = self.autoplay.GetValue()
            self.settings['auto_reconnect'] = self.auto_reconnect.GetValue()
            self.settings['auto_next_on_error'] = self.auto_next_on_error.GetValue()
            self.settings['fade_enabled'] = self.fade_enabled.GetValue()
            self.settings['volume_normalization'] = self.volume_normalization.GetValue()
            self.settings['tree_order'] = list(self.tree_order)

            eq_idx = self.eq_combo.GetSelection()
            if 0 <= eq_idx < len(self.eq_preset_keys):
                self.settings['eq_preset'] = self.eq_preset_keys[eq_idx]
            else:
                self.settings['eq_preset'] = 'off'
            self.settings['eq_custom_bands'] = list(self.eq_custom_bands)

            self.settings['history_enabled'] = self.history_enabled.GetValue()
            self.settings['track_history_enabled'] = self.track_history_enabled.GetValue()
            self.settings['local_database_enabled'] = self.local_database_enabled.GetValue()
            limit_value = self.history_limit_combo.GetValue()
            if limit_value == _("Sınırsız"):
                self.settings['history_limit'] = 'unlimited'
            else:
                self.settings['history_limit'] = limit_value

            track_limit_value = self.track_history_limit_combo.GetValue()
            if track_limit_value == _("Sınırsız"):
                self.settings['track_history_limit'] = 'unlimited'
            else:
                self.settings['track_history_limit'] = track_limit_value
            
            self.settings['hotkeys'] = new_hotkeys
            
            search_limit_value = self.limit_combo.GetValue()
            if search_limit_value == _("Sınırsız"):
                self.settings['search_limit'] = 'unlimited'
            else:
                try:
                    self.settings['search_limit'] = int(search_limit_value)
                except ValueError:
                    self.settings['search_limit'] = 50
            
            # Ağ önbelleği (sn)
            try:
                buf_sec = int(self.buffer_ctrl.GetValue().strip())
                if buf_sec < 1:
                    buf_sec = 1
                if buf_sec > 60:
                    buf_sec = 60
                self.settings['buffer'] = buf_sec
            except ValueError:
                self.settings['buffer'] = 3

            selected_audio_index = self.audio_combo.GetSelection()
            audio_device_changed = selected_audio_index != self.initial_audio_device
            
            if audio_device_changed:
                new_device_id = self.audio_devices[selected_audio_index]
                self.settings['audio_device'] = new_device_id
                if not self.change_audio_device(new_device_id):
                    wx.MessageBox(_("Ses cihazı değiştirilemedi. Eski cihaz kullanılmaya devam ediliyor."), _("Uyarı"), wx.OK | wx.ICON_WARNING)
            
            if 'recording' not in self.settings:
                self.settings['recording'] = {}
            
            self.settings['recording']['folder'] = self.record_path.GetValue()
            self.settings['recording']['format'] = self._selected_record_format()
            self.settings['recording']['quality'] = self.quality_combo.GetValue()
            self.settings['recording']['auto_create_folders'] = self.auto_create_folders.GetValue()
            self.settings['recording']['split_by_tracks'] = self.split_by_tracks.GetValue()
            
            if hasattr(self.parent, 'radio_recorder') and self.parent.radio_recorder:
                self.parent.radio_recorder.save_record_settings(self.settings['recording'])
            
            if hasattr(self.parent, 'save_settings'):
                self.parent.save_settings()

            try:
                from nvda_announcer import nvda_announcer
                nvda_announcer.set_settings(self.settings)
            except Exception:
                pass

            if hasattr(self.parent, 'apply_equalizer'):
                wx.CallAfter(self.parent.apply_equalizer)

            if hasattr(self.parent, 'refresh_history_tree'):
                wx.CallAfter(self.parent.refresh_history_tree)

            if hasattr(self.parent, 'refresh_track_history_tree'):
                wx.CallAfter(self.parent.refresh_track_history_tree)

            if self.tree_order != self.initial_tree_order and hasattr(self.parent, 'rebuild_tree_sections'):
                wx.CallAfter(self.parent.rebuild_tree_sections)

            if (
                self.settings['translate_catalog_names'] != self.initial_translate_catalog
            ) and hasattr(self.parent, 'refresh_catalog_translations'):
                wx.CallAfter(self.parent.refresh_catalog_translations)

            if hasattr(self.parent, 'refresh_local_database_mode'):
                wx.CallAfter(self.parent.refresh_local_database_mode)

            if hotkeys_changed:
                update_hotkey_cache(new_hotkeys)
                if hasattr(self.parent, 'reapply_hotkeys'):
                    wx.CallAfter(self.parent.reapply_hotkeys)
            
            selected_language_index = self.language_combo.GetSelection()
            language_changed = selected_language_index != self.initial_language
            
            if language_changed:
                selected_language = list(LANGUAGES.keys())[selected_language_index]
                self.settings['language'] = selected_language
                
                dlg = wx.MessageDialog(self, _("Dil değişikliklerinin uygulanması için programı yeniden başlatmak gerekiyor. Şimdi yeniden başlatmak ister misiniz?"), _("Dil değişikliği"), wx.YES_NO | wx.ICON_QUESTION)
                if dlg.ShowModal() == wx.ID_YES:
                    self.restart_application()
                dlg.Destroy()
            else:
                self.apply_theme()
            
            event.Skip()
        except Exception as e:
            print(f"On_ok hatası: {str(e)}")
            event.Skip()
        
    def apply_theme(self):
        try:
            if self.settings.get('dark_mode', False):
                dark_bg = wx.Colour(40, 40, 40)
                light_fg = wx.Colour(255, 255, 255)
                
                if hasattr(self.parent, 'SetBackgroundColour'):
                    self.parent.SetBackgroundColour(dark_bg)
                
                for child in self.parent.GetChildren():
                    if isinstance(child, wx.Panel):
                        child.SetBackgroundColour(dark_bg)

                if hasattr(self.parent, 'station_list'):
                    self.parent.station_list.SetBackgroundColour(dark_bg)
                    self.parent.station_list.SetForegroundColour(light_fg)
                if hasattr(self.parent, 'tree'):
                    self.parent.tree.SetBackgroundColour(dark_bg)
                    self.parent.tree.SetForegroundColour(light_fg)
                
                if hasattr(self.parent, 'volume_label'):
                     self.parent.volume_label.SetForegroundColour(light_fg)

            else:
                sys_bg = wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNFACE)
                sys_window = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW)
                sys_text = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT)
                
                if hasattr(self.parent, 'SetBackgroundColour'):
                    self.parent.SetBackgroundColour(sys_bg)
                
                for child in self.parent.GetChildren():
                    if isinstance(child, wx.Panel):
                        child.SetBackgroundColour(sys_bg)

                if hasattr(self.parent, 'station_list'):
                    self.parent.station_list.SetBackgroundColour(sys_window)
                    self.parent.station_list.SetForegroundColour(sys_text)
                if hasattr(self.parent, 'tree'):
                    self.parent.tree.SetBackgroundColour(sys_window)
                    self.parent.tree.SetForegroundColour(sys_text)
                
                if hasattr(self.parent, 'volume_label'):
                     self.parent.volume_label.SetForegroundColour(sys_text)
            
            if hasattr(self.parent, 'Refresh'):
                self.parent.Refresh()
            if hasattr(self.parent, 'Update'):
                self.parent.Update()

        except Exception as e:
            print(f"Tema uygulama hatası: {str(e)}")


class TreeOrderDialog(wx.Dialog):
    """Accessible dialog for reordering root tree sections."""

    def __init__(self, parent, order, dark_mode=False):
        super().__init__(parent, title=_("Ağaç menüsü sırası"), size=(420, 360))
        self.order = normalize_tree_order(order)
        self.names = get_tree_section_names()

        panel = wx.Panel(self)
        main = wx.BoxSizer(wx.VERTICAL)

        main.Add(wx.StaticText(panel, label=_("Bölümleri yukarı veya aşağı taşıyın:")), 0, wx.ALL, 8)

        body = wx.BoxSizer(wx.HORIZONTAL)
        self.listbox = wx.ListBox(panel)
        self._refresh_list(0)
        body.Add(self.listbox, 1, wx.EXPAND | wx.RIGHT, 8)

        move_btns = wx.BoxSizer(wx.VERTICAL)
        up_btn = wx.Button(panel, label=_("Yukarı"))
        down_btn = wx.Button(panel, label=_("Aşağı"))
        reset_btn = wx.Button(panel, label=_("Sıfırla"))
        up_btn.Bind(wx.EVT_BUTTON, lambda e: self._move(-1))
        down_btn.Bind(wx.EVT_BUTTON, lambda e: self._move(1))
        reset_btn.Bind(wx.EVT_BUTTON, self._on_reset)
        move_btns.Add(up_btn, 0, wx.BOTTOM | wx.EXPAND, 6)
        move_btns.Add(down_btn, 0, wx.BOTTOM | wx.EXPAND, 6)
        move_btns.Add(reset_btn, 0, wx.EXPAND)
        body.Add(move_btns, 0)

        main.Add(body, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        bottom = wx.BoxSizer(wx.HORIZONTAL)
        ok_btn = wx.Button(panel, wx.ID_OK, _("Tamam"))
        ok_btn.SetDefault()
        cancel_btn = wx.Button(panel, wx.ID_CANCEL, _("İptal"))
        bottom.AddStretchSpacer()
        bottom.Add(ok_btn, 0, wx.ALL, 5)
        bottom.Add(cancel_btn, 0, wx.ALL, 5)
        main.Add(bottom, 0, wx.EXPAND | wx.ALL, 6)

        panel.SetSizer(main)
        if dark_mode:
            dark_bg = wx.Colour(40, 40, 40)
            light_fg = wx.Colour(255, 255, 255)
            control_bg = wx.Colour(60, 60, 60)
            self.SetBackgroundColour(dark_bg)
            panel.SetBackgroundColour(dark_bg)
            self.listbox.SetBackgroundColour(control_bg)
            self.listbox.SetForegroundColour(light_fg)

        self.CentreOnParent()
        self.listbox.SetFocus()

    def _refresh_list(self, select_idx=0):
        self.listbox.Clear()
        for key in self.order:
            self.listbox.Append(self.names.get(key, key))
        if 0 <= select_idx < len(self.order):
            self.listbox.SetSelection(select_idx)

    def _move(self, delta):
        idx = self.listbox.GetSelection()
        if idx == wx.NOT_FOUND:
            return
        new_idx = idx + delta
        if not (0 <= new_idx < len(self.order)):
            return
        self.order[idx], self.order[new_idx] = self.order[new_idx], self.order[idx]
        self._refresh_list(new_idx)
        try:
            from nvda_announcer import nvda_announcer
            nvda_announcer.speak_unicode(f"{self.names.get(self.order[new_idx], '')} ({new_idx + 1}/{len(self.order)})")
        except Exception:
            pass

    def _on_reset(self, event):
        self.order = list(DEFAULT_TREE_ORDER)
        self._refresh_list(0)

    def get_order(self):
        return list(self.order)