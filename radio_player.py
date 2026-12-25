import wx
import json
import requests
import ctypes
import threading
import pickle
import os
import sys
from urllib3.exceptions import InsecureRequestWarning
import urllib3
urllib3.disable_warnings(InsecureRequestWarning)
from radio_tray import RadioTrayManager
from station_info import StationInfoDialog
from radio_favorites import RadioFavorites
from menu_manager import MenuManager
from nvda_announcer import nvda_announcer
from radio_now_playing import RadioNowPlaying
from russian_locale import _
from radio_playlists import RadioPlaylists
from settings_dialog import SettingsDialog
from station_deduplicator import StationDeduplicator
from radio_recorder import RadioRecorder
from radio_history import RadioHistory
from radio_database import RadioDatabaseManager
from update_checker import check_for_updates, replace_updater_if_needed
import time
from functools import lru_cache
from hotkey_config import get_hotkey, reload_hotkeys
from record_scheduler import ScheduledRecordingManager
from equalizer import EqualizerManager, CompressorManager
from track_history import TrackHistoryManager
from settings_dialog import normalize_tree_order
from catalog_i18n import translate_country, translate_genre
from app_logger import setup_logging, set_logging_enabled
import random

logger = setup_logging(enabled=False)

# --- Список серверов API Radio Browser ---
API_SERVERS = [
    "all.api.radio-browser.info",  
    "de2.api.radio-browser.info",  
    "de1.api.radio-browser.info",  
    "nl1.api.radio-browser.info",  
    "at1.api.radio-browser.info",  
    "fi1.api.radio-browser.info"   
]
# -----------------------------------------

GENRE_STATIONS_COUNT = {}
GENRE_COUNT_LOCK = threading.Lock()

MAIN_GENRES = sorted([
    "60s", "70s", "80s", "90s", "2000s",
    "acoustic", "adult", "adult contemporary", "alternative", "ambient",
    "blues", "chillout", "classic hits", "classic rock", "classical",
    "community radio", "country", "dance", "deep house",
    "disco", "easy listening", "electronic", "folk", "funk",
    "gospel", "hard rock", "hip hop", "hits", "house",
    "indie", "jazz", "latin", "lofi", "lounge",
    "love", "metal", "oldies", "pop", "public radio",
    "punk", "rap", "reggae", "retro", "rnb",
    "rock", "soul", "soundtrack", "techno", "top 40", "trance",
    "african", "arabic", "asian", "bollywood",
    "christian", "christmas", "contemporary",
    "instrumental", "irish", "islamic",
    "japanese", "jewish", "korean", "meditation",
    "minimal", "nature", "news", "opera",
    "polish", "portuguese", "russian", "salsa",
    "smooth jazz", "spanish", "sports", "swing",
    "talk", "tango", "tropical", "turkish",
    "urban", "variety", "world"
])

@lru_cache(maxsize=100)
def get_genre_stations(genre):
    headers = {'User-Agent': 'Mozilla/5.0'}
    for server in API_SERVERS:
        try:
            # Используем bytagexact и hidebroken=true для совпадения со счётчиком /json/tags
            url = f'https://{server}/json/stations/bytagexact/{genre}?hidebroken=true&limit=100000'
            response = requests.get(url, headers=headers, verify=False, timeout=10)
            if response.status_code == 200:
                stations = json.loads(response.text)
                return [s for s in stations if 'url_resolved' in s]
        except Exception:
            continue
    return []

class RadioPlayer(wx.Frame):
    def __init__(self):
        super().__init__(parent=None, title="Radio Player", size=(800, 600))
        replace_updater_if_needed()
        self.menu_manager = MenuManager(self)

        if getattr(sys, 'frozen', False):
            self.current_dir = os.path.dirname(sys.executable)
        else:
            self.current_dir = os.path.dirname(os.path.abspath(__file__))

        self.settings_file = os.path.join(self.current_dir, 'settings.json')
        self.favorites_file = os.path.join(self.current_dir, 'favorites.json')
        self.legacy_favorites_file = os.path.join(self.current_dir, 'favorites.pkl')
        self.settings = self.load_settings()
        nvda_announcer.set_settings(self.settings)
        set_logging_enabled(bool(self.settings.get('logging_enabled', False)))

        def _find_lib(filename):
            lib_candidate = os.path.join(self.current_dir, 'lib', filename)
            if os.path.exists(lib_candidate):
                return lib_candidate
            return os.path.join(self.current_dir, filename)

        bass_path = _find_lib('bass.dll')
        basshls_path = _find_lib('basshls.dll')
        bassaac_path = _find_lib('bass_aac.dll')

        self.bass = ctypes.CDLL(bass_path)
        self.basshls = ctypes.CDLL(basshls_path)

        try:
            audio_device = self.settings.get('audio_device', -1)
            if not self.bass.BASS_Init(audio_device, 44100, 0, 0, 0):
                self.bass.BASS_Init(-1, 44100, 0, 0, 0)
            if os.path.exists(bassaac_path):
                self.bass.BASS_PluginLoad(ctypes.c_wchar_p(bassaac_path), 0x80000000)
            self.bass.BASS_SetConfig(11, 10000)   
            self.bass.BASS_SetConfig(14, 10000)   
            self.bass.BASS_SetConfig(18, 1)       
        except Exception as e:
            nvda_announcer.announce_error(_("BASS başlatma hatası: {error}").format(error=str(e)))

        self.is_shutting_down = False
        
        self.current_stream = None
        self.is_playing = False
        self.stations = []
        self.current_station = None
        self.is_connecting = False
        self.connecting_station = None
        self.connect_request_id = 0
        self._consecutive_fail_count = 0
        self._stall_ticks = 0
        self._stall_announced = False
        self._unfiltered_stations = []
        self._is_filtered = False
        self._current_sort_mode = 'default'
        self.equalizer = EqualizerManager(self.bass)
        self.compressor = CompressorManager(self.bass)
        self.stream_monitor_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_stream_monitor_tick, self.stream_monitor_timer)
        
        self.current_url = None
        self.station_name = None
        
        self.metadata_checker = None
        self.radio_now_playing = RadioNowPlaying(self)
        self.radio_history = RadioHistory(self)
        self.track_history = TrackHistoryManager(self)
        self.radio_database = RadioDatabaseManager(self)
        self.record_schedule_manager = ScheduledRecordingManager(self)
        self.deduplicator = StationDeduplicator()
        self.favorites = self.load_favorites()
        self.current_station_index = -1
        panel = wx.Panel(self)
        self.tree = wx.TreeCtrl(panel)
        self.root = self.tree.AddRoot("Radio Browser")
        self.radio_recorder = RadioRecorder(self)
        self.radio_playlists = RadioPlaylists(self)
        self.favorites_root = None
        self.countries_root = None
        self.genres_root = None
        self.popular_root = None
        self.rebuild_tree_sections(initial=True)

        self.station_list = wx.ListCtrl(panel, style=wx.LC_REPORT)
        self.station_list.InsertColumn(0, _("İstasyon Adı"))
        
        self.prev_button = wx.Button(panel, label=_("önceki"))
        self.play_button = wx.Button(panel, label=_("Oynat"))
        self.next_button = wx.Button(panel, label=_("sonraki"))
        
        self.volume_slider = wx.Slider(panel, value=self.settings.get('volume', 50))
        self.volume_slider.Bind(wx.EVT_SET_FOCUS, lambda e: (nvda_announcer.speak_unicode(_("Ses Düzeyi:")), e.Skip()))
        
        self.volume_label = wx.StaticText(panel, label=_("Ses Düzeyi:"))
        self.radio_favorites = RadioFavorites(self)
        
        controls = wx.BoxSizer(wx.HORIZONTAL)
        controls.Add(self.prev_button, 0, wx.ALL, 20)
        controls.Add(self.play_button, 0, wx.ALL, 20)
        controls.Add(self.next_button, 0, wx.ALL, 20)
        controls.Add(self.volume_label, 0, wx.ALL | wx.CENTER, 20)
        controls.Add(self.volume_slider, 1, wx.ALL | wx.EXPAND, 20)
        
        right_panel = wx.BoxSizer(wx.VERTICAL)
        right_panel.Add(self.station_list, 1, wx.EXPAND)
        right_panel.Add(controls, 0, wx.EXPAND)
        
        if self.settings.get('dark_mode', False):
            dark_bg = wx.Colour(40, 40, 40)
            light_fg = wx.Colour(255, 255, 255)

            self.SetBackgroundColour(dark_bg)
            panel.SetBackgroundColour(dark_bg)

            self.station_list.SetBackgroundColour(dark_bg)
            self.station_list.SetForegroundColour(light_fg)

            self.tree.SetBackgroundColour(dark_bg)
            self.tree.SetForegroundColour(light_fg)

            self.volume_label.SetForegroundColour(light_fg)
            
            self.Refresh()

        main_sizer = wx.BoxSizer(wx.HORIZONTAL)
        main_sizer.Add(self.tree, 1, wx.EXPAND)
        main_sizer.Add(right_panel, 2, wx.EXPAND)
        panel.SetSizer(main_sizer)
        self.bind_events()
        self.load_countries()
        self.load_genres()
        self.tray_manager = RadioTrayManager(self)
        self.Center()
        self.setup_main_accelerators()
        if self.settings.get('local_database_enabled', False):
            wx.CallAfter(self.radio_database.ensure_database, self)

        if self.settings.get('autoplay', False) and self.settings.get('last_station'):
            last_station = self.settings['last_station']
            wx.CallAfter(self.play_station, last_station)

        if self.settings.get('auto_check_updates', True):
            wx.CallAfter(check_for_updates, self, False, True)

        self.Bind(wx.EVT_HOTKEY, self.on_global_hotkey)
        self.HK_PLAY_PAUSE = wx.NewIdRef()
        self.HK_NEXT = wx.NewIdRef()
        self.HK_PREV = wx.NewIdRef()
        
        try:
            self.RegisterHotKey(self.HK_PLAY_PAUSE, wx.MOD_NONE, 179)
            self.RegisterHotKey(self.HK_NEXT, wx.MOD_NONE, 176)
            self.RegisterHotKey(self.HK_PREV, wx.MOD_NONE, 177)
        except Exception:
            pass

    def on_global_hotkey(self, event):
        hk_id = event.GetId()
        if hk_id == self.HK_PLAY_PAUSE:
            self.on_play_pause(None)
        elif hk_id == self.HK_NEXT:
            self.play_next(None)
        elif hk_id == self.HK_PREV:
            self.play_previous(None)
        else:
            event.Skip()

    def _translate_catalog_enabled(self):
        return bool(self.settings.get('translate_catalog_names', False))

    def _format_country_label(self, original_name, count=None):
        disp = translate_country(original_name, enabled=self._translate_catalog_enabled())
        return f"{disp} ({count})" if count is not None else disp

    def _format_genre_label(self, original_genre, count=None):
        disp = translate_genre(original_genre, enabled=self._translate_catalog_enabled())
        return f"{disp} ({count})" if count is not None else disp

    def load_genres(self):
        try:
            enabled = self._translate_catalog_enabled()
            sorted_genres = sorted(MAIN_GENRES, key=lambda g: translate_genre(g, enabled=enabled).lower())
            for genre in sorted_genres:
                item = self.tree.AppendItem(self.genres_root, self._format_genre_label(genre))
                self.tree.SetItemData(item, genre)
            threading.Thread(target=self.update_genre_counts, daemon=True).start()
        except Exception as e:
            nvda_announcer.announce_error(_("Müzik türleri yükleme hatası: {error}").format(error=str(e)))

    def update_genre_counts(self):
        if getattr(self, 'radio_database', None) and self.radio_database.is_enabled():
            if not self.radio_database.ensure_database(self):
                return
            for genre in MAIN_GENRES:
                if self.is_shutting_down:
                    return
                try:
                    count = self.radio_database.get_genre_count(genre)
                    wx.CallAfter(self.update_single_genre_in_tree, genre, count)
                except Exception:
                    continue
            return

        success = False
        tags_data = []
        headers = {'User-Agent': 'Mozilla/5.0'}
        
        for server in API_SERVERS:
            if self.is_shutting_down: return
            try:
                url = f'https://{server}/json/tags?hidebroken=true'
                response = requests.get(url, headers=headers, verify=False, timeout=10)
                if response.status_code == 200:
                    tags_data = json.loads(response.text)
                    success = True
                    break
            except Exception:
                continue
                
        if success:
            tag_counts = {}
            for t in tags_data:
                name = t.get('name', '').strip().lower()
                count = t.get('stationcount', 0)
                tag_counts[name] = tag_counts.get(name, 0) + count
            
            for genre in MAIN_GENRES:
                if self.is_shutting_down: return
                count = tag_counts.get(genre.lower(), 0)
                wx.CallAfter(self.update_single_genre_in_tree, genre, count)

    def update_single_genre_in_tree(self, genre_name, count):
        if self.is_shutting_down:
            return
        
        try:
            genre_item = self.find_genre_item(genre_name)
            if genre_item and genre_item.IsOk():
                self.tree.SetItemText(genre_item, self._format_genre_label(genre_name, count))
        except RuntimeError:
            pass

    def on_close_window(self, event):
        self.is_shutting_down = True
        self.stop_sleep_timer = True 
        if hasattr(self, 'stream_monitor_timer'):
            self.stream_monitor_timer.Stop()
        
        try:
            self.UnregisterHotKey(self.HK_PLAY_PAUSE)
            self.UnregisterHotKey(self.HK_NEXT)
            self.UnregisterHotKey(self.HK_PREV)
        except Exception:
            pass
            
        if hasattr(self, 'sleep_manager'):
            self.sleep_manager.stop()

        if hasattr(self, 'tray_manager'):
            self.tray_manager.stop_tooltip_updates()
        try:
            if wx.TheClipboard.Open():
                wx.TheClipboard.Flush()
                wx.TheClipboard.Close()
        except Exception:
            pass
        self.Destroy()

    def load_stations_by_genre(self, genre):
        try:
            genre_name = genre.split(" (")[0]
            if getattr(self, 'radio_database', None) and self.radio_database.is_enabled():
                if not self.radio_database.ensure_database(self):
                    return
                valid_stations = self.radio_database.get_stations_by_genre(genre_name)
                
                # Честно обновляем цифру в дереве
                genre_item = self.find_genre_item(genre_name)
                if genre_item and genre_item.IsOk():
                    wx.CallAfter(self.tree.SetItemText, genre_item, self._format_genre_label(genre_name, len(valid_stations)))
                    
                self.display_stations_in_list(valid_stations)
                return
                
            get_genre_stations.cache_clear()
            stations = get_genre_stations(genre_name)
            
            # Отбрасываем мертвые станции
            valid_stations = [s for s in stations if 'url_resolved' in s]
            
            # Удаляем дубликаты, если стоит галочка
            if self.settings.get('remove_duplicates', False):
                valid_stations = self.deduplicator.remove_duplicates(valid_stations)
            
            # ЧЕСТНО ОБНОВЛЯЕМ ЦИФРУ:
            # Так как мы используем bytagexact, цифра станет только меньше, 
            # показав реальное очищенное число (совсем как в странах).
            genre_item = self.find_genre_item(genre_name)
            if genre_item and genre_item.IsOk():
                wx.CallAfter(self.tree.SetItemText, genre_item, self._format_genre_label(genre_name, len(valid_stations)))
            
            self.display_stations_in_list(valid_stations)
            
        except Exception as e:
            nvda_announcer.announce_error(_("İstasyon yükleme hatası: {error}").format(error=str(e)))

    def bind_events(self):
        self.Bind(wx.EVT_CLOSE, self.on_close_window)
        self.tree.Bind(wx.EVT_TREE_SEL_CHANGED, self.on_tree_select)
        self.tree.Bind(wx.EVT_TREE_ITEM_ACTIVATED, self.on_tree_activated)
        self.tree.Bind(wx.EVT_KEY_DOWN, self.on_tree_key_down)
        self.station_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.on_station_activated)
        self.station_list.Bind(wx.EVT_CHAR_HOOK, self.on_char_hook)
        self.play_button.Bind(wx.EVT_BUTTON, self.on_play_pause)
        self.prev_button.Bind(wx.EVT_BUTTON, self.play_previous)
        self.next_button.Bind(wx.EVT_BUTTON, self.play_next)
        self.volume_slider.Bind(wx.EVT_SLIDER, self.on_volume_change)

    def on_char_hook(self, event):
        if event.GetKeyCode() == wx.WXK_F10 and event.ShiftDown():
            self.radio_favorites.show_context_menu()
        elif event.GetKeyCode() == wx.WXK_ESCAPE and getattr(self, '_is_filtered', False):
            self.reset_station_filter()
        else:
            event.Skip()

    def _append_country_items(self, countries):
        if self.is_shutting_down or not self.countries_root or not self.countries_root.IsOk():
            return
        enabled = self._translate_catalog_enabled()
        items = []
        for country in countries:
            orig_name = country.get('name')
            cnt = country.get('stationcount', 0)
            if orig_name and cnt > 0:
                disp = translate_country(orig_name, enabled=enabled)
                items.append((disp, orig_name, cnt))
        items.sort(key=lambda x: x[0].lower())
        for disp, orig_name, cnt in items:
            if self.is_shutting_down:
                return
            item = self.tree.AppendItem(self.countries_root, f"{disp} ({cnt})")
            self.tree.SetItemData(item, orig_name)

    def load_countries(self):
        if getattr(self, 'radio_database', None) and self.radio_database.is_enabled():
            def local_task():
                if not self.radio_database.ensure_database(self):
                    return
                try:
                    countries = self.radio_database.get_countries()
                    wx.CallAfter(self._append_country_items, countries)
                except Exception as e:
                    wx.CallAfter(nvda_announcer.announce_error, _("Yerel veritabanı hatası: {error}").format(error=str(e)))
            threading.Thread(target=local_task, daemon=True).start()
            return

        def task():
            success = False
            for server in API_SERVERS:
                if self.is_shutting_down: return
                try:
                    url = f'https://{server}/json/countries?hidebroken=true'
                    response = requests.get(url, verify=False, timeout=10)
                    if response.status_code == 200:
                        countries = json.loads(response.text)
                        wx.CallAfter(self._append_country_items, countries)
                        success = True
                        break 
                except Exception:
                    continue
            
            if not success and not self.is_shutting_down:
                nvda_announcer.announce_error(_("Ülkelerin yükleme hatası (tüm sunucular denendi)."))

        threading.Thread(target=task, daemon=True).start()

    def on_tree_select(self, event):
        item = event.GetItem()
        if item == self.favorites_root:
            self.display_stations_in_list(self.favorites)
        elif hasattr(self, 'radio_history') and self.radio_history.history_root and item == self.radio_history.history_root:
            self.radio_history.show_history()
        elif hasattr(self, 'track_history') and self.track_history.track_history_root and item == self.track_history.track_history_root:
            self.track_history.show_history()
        elif self.radio_playlists.playlist_root and self.tree.GetItemParent(item) == self.radio_playlists.playlist_root:
            playlist_name = self.tree.GetItemText(item)
            stations = self.radio_playlists.get_playlist_stations(playlist_name)
            self.display_stations_in_list(stations)
        event.Skip()

    def on_tree_activated(self, event):
        item = event.GetItem()
        if self.tree.GetItemParent(item) == self.countries_root:
            country_name = self.tree.GetItemData(item) or self.tree.GetItemText(item).split(" (")[0]
            self.load_stations_for_country(country_name)
        elif self.tree.GetItemParent(item) == self.genres_root:
            genre_name = self.tree.GetItemData(item) or self.tree.GetItemText(item).split(" (")[0]
            self.load_stations_by_genre(genre_name)
        elif item == self.popular_root:
            self.load_popular_stations()
        event.Skip()

    def load_popular_stations(self):
        if getattr(self, 'radio_database', None) and self.radio_database.is_enabled():
            if not self.radio_database.ensure_database(self):
                return
            self.display_stations_in_list(self.radio_database.get_popular_stations(100))
            return

        def task():
            wx.CallAfter(self.station_list.DeleteAllItems)
            wx.CallAfter(self.station_list.InsertItem, 0, _("Yükleniyor..."))
            
            headers = {'User-Agent': 'Mozilla/5.0'}
            stations = []
            success = False

            for server in API_SERVERS:
                if self.is_shutting_down: return
                try:
                    url = f'https://{server}/json/stations/topclick/100?hidebroken=true'
                    response = requests.get(url, headers=headers, verify=False, timeout=5)
                    if response.status_code == 200:
                        stations = json.loads(response.text)
                        success = True
                        break
                except Exception:
                    continue

            if success:
                valid_stations = [s for s in stations if 'url_resolved' in s]
                if self.settings.get('remove_duplicates', False):
                    valid_stations = self.deduplicator.remove_duplicates(valid_stations)
                wx.CallAfter(self.display_stations_in_list, valid_stations)
            else:
                if not self.is_shutting_down:
                    wx.CallAfter(self.station_list.DeleteAllItems)
                    error_msg = _("Popüler istasyonları yükleme hatası (tüm sunucular denendi).")
                    wx.CallAfter(nvda_announcer.announce_error, error_msg)

        threading.Thread(target=task, daemon=True).start()

    def load_stations_for_country(self, country_name):
        if getattr(self, 'radio_database', None) and self.radio_database.is_enabled():
            if not self.radio_database.ensure_database(self):
                return
            valid_stations = self.radio_database.get_stations_by_country(country_name)
            country_item = self.find_country_item(country_name)
            if country_item.IsOk():
                wx.CallAfter(self.tree.SetItemText, country_item, self._format_country_label(country_name, len(valid_stations)))
            self.display_stations_in_list(valid_stations)
            return

        headers = {'User-Agent': 'Mozilla/5.0'}
        stations = []
        success = False
        
        for server in API_SERVERS:
            try:
                url = f'https://{server}/json/stations/bycountry/{country_name}?hidebroken=true&limit=100000'
                response = requests.get(url, headers=headers, verify=False, timeout=5)
                if response.status_code == 200:
                    stations = json.loads(response.text)
                    success = True
                    break
            except Exception:
                continue

        if success:
            valid_stations = [s for s in stations if 'url_resolved' in s]
            
            if self.settings.get('remove_duplicates', False):
                valid_stations = self.deduplicator.remove_duplicates(valid_stations)
            
            country_item = self.find_country_item(country_name)
            if country_item.IsOk():
                wx.CallAfter(self.tree.SetItemText, country_item, 
                            self._format_country_label(country_name, len(valid_stations)))
            
            self.display_stations_in_list(valid_stations)
        else:
            nvda_announcer.announce_error(_("İstasyon yükleme hatası (tüm sunucular denendi)."))

    def find_country_item(self, country_name):
        item, cookie = self.tree.GetFirstChild(self.countries_root)
        while item.IsOk():
            data = self.tree.GetItemData(item)
            text = self.tree.GetItemText(item)
            if data == country_name or text.startswith(country_name + " ("):
                return item
            item = self.tree.GetNextSibling(item)
        return wx.TreeItemId()

    def find_genre_item(self, genre):
        item, cookie = self.tree.GetFirstChild(self.genres_root)
        while item.IsOk():
            data = self.tree.GetItemData(item)
            text = self.tree.GetItemText(item)
            if data == genre or text == genre or text.startswith(genre + " ("):
                return item
            item = self.tree.GetNextSibling(item)
        return wx.TreeItemId()

    def on_station_activated(self, event):
        selected = self.station_list.GetFirstSelected()
        if selected != -1:
            self.current_station_index = selected
            station = self.stations[selected]
            self.play_station(station)

    def _get_station_primary_genre(self, station):
        tags_raw = str(station.get('tags') or '')
        parts = [t.strip() for t in tags_raw.split(',') if t.strip()]
        if not parts:
            return ''
        chosen = parts[0]
        if self.settings.get('translate_catalog_names', False):
            try:
                from catalog_i18n import translate_genre
                lang = self.settings.get('language', 'system')
                return translate_genre(chosen, lang)
            except Exception:
                pass
        return chosen[:1].upper() + chosen[1:] if chosen else ''

    def _get_station_country(self, station):
        raw = str(station.get('country') or '').strip()
        if not raw:
            return ''
        if self.settings.get('translate_catalog_names', False):
            try:
                from catalog_i18n import translate_country
                lang = self.settings.get('language', 'system')
                return translate_country(raw, lang)
            except Exception:
                pass
        return raw

    def _format_station_display_name(self, station):
        name = station.get('name', '')
        mode = getattr(self, '_current_sort_mode', 'default')
        if mode == 'genre':
            g = self._get_station_primary_genre(station)
            return f"{name} ({g})" if g else name
        if mode == 'country':
            c = self._get_station_country(station)
            return f"{name} ({c})" if c else name
        if mode == 'bitrate':
            try:
                br = int(station.get('bitrate', 0) or 0)
                return f"{name} ({br} kbps)" if br > 0 else name
            except Exception:
                return name
        return name

    def display_stations_in_list(self, stations, is_filtered=False, preserve_sort=False):
        if not is_filtered and not preserve_sort:
            self._unfiltered_stations = list(stations)
            self._is_filtered = False
            self._current_sort_mode = 'default'
            if hasattr(self, 'menu_manager') and hasattr(self.menu_manager, 'update_sort_menu_state'):
                self.menu_manager.update_sort_menu_state()
        elif is_filtered:
            self._is_filtered = True
        self.station_list.DeleteAllItems()
        self.stations = list(stations)
        for station in self.stations:
            if 'url_resolved' in station:
                self.station_list.InsertItem(self.station_list.GetItemCount(), self._format_station_display_name(station))

    def open_filter_dialog(self):
        if not self._unfiltered_stations and not self.stations:
            nvda_announcer.speak_unicode(_("Filtrelenecek istasyon listesi boş"))
            return
        if not self._unfiltered_stations:
            self._unfiltered_stations = list(self.stations)

        dlg = wx.TextEntryDialog(
            self,
            _("İstasyon adı, ülke veya tür girin (temizlemek için boş bırakın):"),
            _("Listeyi filtrele"),
            ""
        )
        if dlg.ShowModal() == wx.ID_OK:
            query = dlg.GetValue().strip().lower()
            if not query:
                self.reset_station_filter()
            else:
                filtered = [
                    s for s in self._unfiltered_stations
                    if query in (s.get('name') or '').lower()
                    or query in (s.get('country') or '').lower()
                    or query in (s.get('tags') or '').lower()
                    or query in (s.get('track_title') or '').lower()
                ]
                self.display_stations_in_list(filtered, is_filtered=True)
                nvda_announcer.speak_unicode(_("{count} istasyon bulundu").format(count=len(filtered)))
        dlg.Destroy()

    def reset_station_filter(self):
        if not self._is_filtered:
            return
        self.display_stations_in_list(self._unfiltered_stations, is_filtered=False)
        nvda_announcer.speak_unicode(_("Filtre temizlendi"))

    def sort_stations(self, mode='default'):
        source = list(self._unfiltered_stations) if (not self._is_filtered and self._unfiltered_stations) else list(self.stations)
        if not source:
            return
        self._current_sort_mode = mode
        if mode == 'name_asc':
            sorted_list = sorted(source, key=lambda s: (s.get('name') or '').lower())
            msg = _("Ada göre sıralandı (A-Z)")
        elif mode == 'name_desc':
            sorted_list = sorted(source, key=lambda s: (s.get('name') or '').lower(), reverse=True)
            msg = _("Ada göre sıralandı (Z-A)")
        elif mode == 'popular':
            def _pop_score(s):
                try:
                    return int(s.get('clickcount', 0) or 0) + int(s.get('votes', 0) or 0)
                except Exception:
                    return 0
            sorted_list = sorted(source, key=_pop_score, reverse=True)
            msg = _("Popülerliğe göre sıralandı")
        elif mode == 'bitrate':
            def _bitrate(s):
                try:
                    return int(s.get('bitrate', 0) or 0)
                except Exception:
                    return 0
            sorted_list = sorted(source, key=_bitrate, reverse=True)
            msg = _("Bit hızına göre sıralandı")
        elif mode == 'genre':
            def _genre_key(s):
                g = self._get_station_primary_genre(s)
                return (0 if g else 1, g.lower(), (s.get('name') or '').lower())
            sorted_list = sorted(source, key=_genre_key)
            msg = _("Türe göre sıralandı")
        elif mode == 'country':
            def _country_key(s):
                c = self._get_station_country(s)
                return (0 if c else 1, c.lower(), (s.get('name') or '').lower())
            sorted_list = sorted(source, key=_country_key)
            msg = _("Ülkeye göre sıralandı")
        else:
            sorted_list = list(self._unfiltered_stations) if self._unfiltered_stations else source
            msg = _("Varsayılan sıralama")

        self.display_stations_in_list(sorted_list, is_filtered=self._is_filtered, preserve_sort=True)
        self._current_sort_mode = mode
        if hasattr(self, 'menu_manager') and hasattr(self.menu_manager, 'update_sort_menu_state'):
            self.menu_manager.update_sort_menu_state()
        nvda_announcer.speak_unicode(msg)

    def play_random_station(self):
        nvda_announcer.speak_unicode(_("Rastgele istasyon aranıyor..."))

        def worker():
            try:
                if getattr(self, 'radio_database', None) and self.radio_database.is_enabled():
                    if self.radio_database.ensure_database(self):
                        countries = [c.get('name') for c in self.radio_database.get_countries() if c.get('name') and c.get('stationcount', 0) > 0]
                        if countries:
                            chosen_country = random.choice(countries)
                            stations = self.radio_database.get_stations_by_country(chosen_country)
                            valid = [s for s in stations if s.get('url_resolved') or s.get('url')]
                            if valid:
                                station = random.choice(valid)
                                wx.CallAfter(self._play_random_result, chosen_country, station)
                                return

                headers = {'User-Agent': 'Mozilla/5.0'}
                countries = []
                for server in API_SERVERS:
                    if self.is_shutting_down:
                        return
                    try:
                        r = requests.get(f'https://{server}/json/countries?hidebroken=true', headers=headers, verify=False, timeout=8)
                        if r.status_code == 200:
                            countries = [c['name'] for c in r.json() if c.get('name') and c.get('stationcount', 0) > 0]
                            if countries:
                                break
                    except Exception:
                        continue

                if countries:
                    random.shuffle(countries)
                    for chosen_country in countries[:5]:
                        for server in API_SERVERS:
                            if self.is_shutting_down:
                                return
                            try:
                                r = requests.get(
                                    f'https://{server}/json/stations/bycountry/{chosen_country}?hidebroken=true&limit=200',
                                    headers=headers,
                                    verify=False,
                                    timeout=8,
                                )
                                if r.status_code == 200:
                                    valid = [s for s in r.json() if s.get('url_resolved') or s.get('url')]
                                    if valid:
                                        station = random.choice(valid)
                                        wx.CallAfter(self._play_random_result, chosen_country, station)
                                        return
                            except Exception:
                                continue

                if self.stations:
                    station = random.choice(self.stations)
                    wx.CallAfter(self._play_random_result, station.get('country') or '', station)
                else:
                    wx.CallAfter(nvda_announcer.announce_error, _("Rastgele istasyon bulunamadı."))
            except Exception as e:
                wx.CallAfter(nvda_announcer.announce_error, _("Rastgele istasyon hatası: {error}").format(error=str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def _play_random_result(self, country_name, station):
        if country_name:
            nvda_announcer.speak_unicode(_("Rastgele ülke: {country}").format(country=country_name))
        self.play_station(station)

    def _get_tree_section_map(self):
        return {
            'favorites': self.favorites_root,
            'history': getattr(self.radio_history, 'history_root', None),
            'track_history': getattr(self.track_history, 'track_history_root', None),
            'playlists': getattr(self.radio_playlists, 'playlist_root', None),
            'countries': self.countries_root,
            'genres': self.genres_root,
            'popular': self.popular_root,
        }

    def _read_tree_children_with_data(self, parent_item):
        items = []
        if not parent_item or not parent_item.IsOk():
            return items
        child, _cookie = self.tree.GetFirstChild(parent_item)
        while child.IsOk():
            items.append((self.tree.GetItemText(child), self.tree.GetItemData(child)))
            child = self.tree.GetNextSibling(child)
        return items

    def refresh_catalog_translations(self):
        for root_item, formatter in (
            (getattr(self, 'countries_root', None), self._format_country_label),
            (getattr(self, 'genres_root', None), self._format_genre_label),
        ):
            if not root_item or not root_item.IsOk():
                continue
            children = self._read_tree_children_with_data(root_item)
            if not children:
                continue
            was_expanded = self.tree.IsExpanded(root_item)
            updated = []
            for text, data in children:
                count = None
                head = text
                if text.endswith(")") and " (" in text:
                    cand_head, tail = text.rsplit(" (", 1)
                    if tail[:-1].isdigit():
                        count = int(tail[:-1])
                        head = cand_head
                orig = data or head
                new_label = formatter(orig, count)
                updated.append((new_label, orig))
            updated.sort(key=lambda pair: pair[0].lower())
            self.tree.DeleteChildren(root_item)
            for label, orig in updated:
                item = self.tree.AppendItem(root_item, label)
                self.tree.SetItemData(item, orig)
            if was_expanded:
                self.tree.Expand(root_item)

    def rebuild_tree_sections(self, initial=False):
        saved_countries = [] if initial else self._read_tree_children_with_data(self.countries_root)
        saved_genres = [] if initial else self._read_tree_children_with_data(self.genres_root)

        selected_key = None
        if not initial:
            sel = self.tree.GetSelection()
            if sel and sel.IsOk():
                for k, item in self._get_tree_section_map().items():
                    if item and item.IsOk() and sel == item:
                        selected_key = k
                        break
            self.tree.DeleteChildren(self.root)
            self.radio_history.history_root = None
            self.track_history.track_history_root = None
            self.radio_playlists.playlist_root = None

        self.favorites_root = None
        self.countries_root = None
        self.genres_root = None
        self.popular_root = None

        order = normalize_tree_order(self.settings.get('tree_order'))
        for key in order:
            if key == 'favorites':
                self.favorites_root = self.tree.AppendItem(self.root, _("Favoriler"))
            elif key == 'history':
                self.radio_history.ensure_tree_item()
            elif key == 'track_history':
                self.track_history.ensure_tree_item()
            elif key == 'playlists':
                if self.radio_playlists.has_valid_playlists():
                    if not (self.radio_playlists.playlist_root and self.radio_playlists.playlist_root.IsOk()):
                        self.radio_playlists.playlist_root = self.tree.AppendItem(self.root, _("Benim İstasyonlarım"))
                    self.radio_playlists.load_playlists()
            elif key == 'countries':
                self.countries_root = self.tree.AppendItem(self.root, _("Ülkeler"))
                for c_text, c_data in saved_countries:
                    item = self.tree.AppendItem(self.countries_root, c_text)
                    if c_data is not None:
                        self.tree.SetItemData(item, c_data)
            elif key == 'genres':
                self.genres_root = self.tree.AppendItem(self.root, _("Türler"))
                for g_text, g_data in saved_genres:
                    item = self.tree.AppendItem(self.genres_root, g_text)
                    if g_data is not None:
                        self.tree.SetItemData(item, g_data)
            elif key == 'popular':
                self.popular_root = self.tree.AppendItem(self.root, _("Popüler istasyonlar"))

        self.tree.Expand(self.root)
        if selected_key:
            new_item = self._get_tree_section_map().get(selected_key)
            if new_item and new_item.IsOk():
                self.tree.SelectItem(new_item)

    def on_tree_key_down(self, event):
        if event.AltDown() and event.GetKeyCode() in (wx.WXK_UP, wx.WXK_DOWN):
            sel = self.tree.GetSelection()
            if sel and sel.IsOk() and self.tree.GetItemParent(sel) == self.root:
                selected_key = None
                for k, item in self._get_tree_section_map().items():
                    if item and item.IsOk() and sel == item:
                        selected_key = k
                        break
                if selected_key:
                    order = normalize_tree_order(self.settings.get('tree_order'))
                    idx = order.index(selected_key)
                    delta = -1 if event.GetKeyCode() == wx.WXK_UP else 1
                    new_idx = idx + delta
                    if 0 <= new_idx < len(order):
                        order[idx], order[new_idx] = order[new_idx], order[idx]
                        self.settings['tree_order'] = order
                        self.save_settings()
                        self.rebuild_tree_sections(initial=False)
                        label = self.tree.GetItemText(self._get_tree_section_map().get(selected_key))
                        nvda_announcer.speak_unicode(_("{section} taşındı").format(section=label))
                    return
        event.Skip()

    def update_title_with_metadata(self):
        if not self.current_station or not self.is_playing:
            return

        def check_metadata():
            while self.is_playing and self.current_station and not self.is_shutting_down:
                try:
                    metadata = self.radio_now_playing.stream_metadata.get_stream_title(
                        self.current_station['url_resolved']
                    )
                    wx.CallAfter(self.update_window_title, metadata)
                    time.sleep(5)
                except:
                    time.sleep(5)
                    continue

        if self.metadata_checker and self.metadata_checker.is_alive():
            return

        self.metadata_checker = threading.Thread(target=check_metadata, daemon=True)
        self.metadata_checker.start()

    def update_window_title(self, metadata):
        if not self.current_station or self.is_shutting_down:
            return

        station_name = self.current_station['name'].strip()

        if not metadata:
            self.SetTitle(_("Radio Player - {station_name}").format(station_name=station_name))
            return

        if hasattr(self, 'track_history'):
            self.track_history.add_track(self.current_station, metadata)

        clean_station = station_name.lower().replace('-', ' ').strip()
        clean_metadata = metadata.lower().replace('-', ' ').strip()

        if clean_station in clean_metadata:
            self.SetTitle(_("Radio Player - {metadata}").format(metadata=metadata))
        else:
            self.SetTitle(_("Radio Player - {station_name} - {metadata}").format(station_name=station_name, metadata=metadata))

    def apply_equalizer(self):
        if hasattr(self, 'equalizer') and self.current_stream:
            self.equalizer.apply(self.current_stream, self.settings)
        if hasattr(self, 'compressor') and self.current_stream:
            self.compressor.apply(self.current_stream, self.settings)

    def _fade_in_stream(self, stream, target_volume):
        if self.settings.get('fade_enabled', False):
            self.bass.BASS_ChannelSetAttribute(stream, 2, ctypes.c_float(0.0))
            self.bass.BASS_ChannelPlay(stream, True)
            self.bass.BASS_ChannelSlideAttribute(stream, 2, ctypes.c_float(target_volume), 450)
        else:
            self.bass.BASS_ChannelSetAttribute(stream, 2, ctypes.c_float(target_volume))
            self.bass.BASS_ChannelPlay(stream, True)

    def _fade_out_current_stream(self, duration_ms=250):
        if self.current_stream and self.is_playing and self.settings.get('fade_enabled', False):
            try:
                self.bass.BASS_ChannelSlideAttribute(self.current_stream, 2, ctypes.c_float(0.0), duration_ms)
                time.sleep(duration_ms / 1000.0)
            except Exception:
                pass

    def _stop_current_stream(self):
        if hasattr(self, 'stream_monitor_timer'):
            self.stream_monitor_timer.Stop()
        self._stall_ticks = 0
        self._stall_announced = False
        self._fade_out_current_stream(250)
        try:
            if hasattr(self, 'equalizer') and self.current_stream:
                self.equalizer.clear(self.current_stream)
            if hasattr(self, 'compressor') and self.current_stream:
                self.compressor.clear(self.current_stream)
        except Exception:
            pass
        try:
            if self.current_stream:
                self.bass.BASS_StreamFree(self.current_stream)
        except Exception:
            pass
        self.current_stream = None
        self.is_playing = False
        if hasattr(self, 'tray_manager'):
            self.tray_manager.stop_tooltip_updates()

    def _set_connecting_ui(self, station_name=None):
        self.play_button.SetLabel(_("İptal"))
        if station_name:
            self.SetTitle(_("Radio Player - bağlanılıyor: {station_name}").format(station_name=station_name))
        else:
            self.SetTitle(_("Radio Player - bağlanılıyor..."))

    def cancel_connection(self):
        if not self.is_connecting:
            return
        self.connect_request_id += 1
        self.is_connecting = False
        self.connecting_station = None
        self.play_button.SetLabel(_("Oynat"))
        self.SetTitle(_("Radio Player"))
        nvda_announcer.speak_unicode(_("Bağlantı iptal edildi"), category='playback')

    def _open_bass_stream(self, url_value, request_id):
        url = url_value.encode()
        headers = ctypes.c_char_p(b"User-Agent: Mozilla/5.0\r\n")
        self.bass.BASS_SetConfigPtr(0x10600, headers)
        try:
            buf_sec = int(self.settings.get('buffer', 3))
        except Exception:
            buf_sec = 3
        buf_sec = max(1, min(60, buf_sec))
        self.bass.BASS_SetConfig(12, buf_sec * 1000)

        stream = self.bass.BASS_StreamCreateURL(url, 0, 0, 0, 0)
        if stream or self.is_shutting_down or request_id != self.connect_request_id:
            return stream

        err = self.bass.BASS_ErrorGetCode()
        logger.warning('BASS_StreamCreateURL failed (err=%s) for %s', err, url_value)
        target_url = url
        if err == 40:  # BASS_ERROR_TIMEOUT (e.g. cold CDN / 302 redirect)
            try:
                r = requests.get(url_value, headers={'User-Agent': 'Mozilla/5.0'}, stream=True, timeout=6, verify=False)
                final_url = r.url
                r.close()
                if final_url:
                    target_url = final_url.encode()
            except Exception:
                pass
            if self.is_shutting_down or request_id != self.connect_request_id:
                return 0
            stream = self.bass.BASS_StreamCreateURL(target_url, 0, 0, 0, 0)

        if not stream and not self.is_shutting_down and request_id == self.connect_request_id:
            stream = self.basshls.BASS_HLS_StreamCreateURL(target_url, 0, 0, 0, 0)
        return stream

    def _create_stream_worker(self, station, request_id):
        try:
            url_value = station.get('url_resolved') or station.get('url')
            if not url_value:
                wx.CallAfter(self._finish_connect_error, request_id, _("Geçersiz yayın adresi"))
                return
            stream = self._open_bass_stream(url_value, request_id)
            wx.CallAfter(self._finish_connect_success, request_id, station, stream)
        except Exception as e:
            wx.CallAfter(self._finish_connect_error, request_id, str(e))

    def _finish_connect_success(self, request_id, station, stream):
        if request_id != self.connect_request_id:
            try:
                if stream:
                    self.bass.BASS_StreamFree(stream)
            except Exception:
                pass
            return
        self.is_connecting = False
        self.connecting_station = None
        if not stream:
            self.play_button.SetLabel(_("Oynat"))
            self.SetTitle(_("Radio Player"))
            if self._try_auto_next_station(_("İstasyon çalışmıyor, sonraki istasyona geçiliyor...")):
                return
            nvda_announcer.announce_error(_("İstasyon oynatma hatası"))
            return

        self._consecutive_fail_count = 0
        self._stall_ticks = 0
        self._stall_announced = False
        self.current_stream = stream
        self.current_station = station
        self.is_playing = True
        self.play_button.SetLabel(_("Duraklat"))
        self.settings['last_station'] = station
        self.save_settings()
        if hasattr(self, 'radio_history'):
            self.radio_history.add_station(station)
        self.current_url = station.get('url_resolved') or station.get('url')
        self.station_name = station.get('name', '')
        if hasattr(self, 'tray_manager'):
            self.tray_manager.start_tooltip_updates()
        self.SetTitle(_("Radio Player - {station_name}").format(station_name=station['name']))
        volume = self.volume_slider.GetValue() / 100.0
        self.apply_equalizer()
        self._fade_in_stream(self.current_stream, volume)
        self.stream_monitor_timer.Start(2000)
        nvda_announcer.speak_unicode(_("Oynatma: {station_name}").format(station_name=station['name']), category='playback')
        self.update_title_with_metadata()

    def _finish_connect_error(self, request_id, error_text):
        if request_id != self.connect_request_id:
            return
        self.is_connecting = False
        self.connecting_station = None
        self.play_button.SetLabel(_("Oynat"))
        self.SetTitle(_("Radio Player"))
        if self._try_auto_next_station(_("İstasyon çalışmıyor, sonraki istasyona geçiliyor...")):
            return
        nvda_announcer.announce_error(_("Oynatma hatası: {error}").format(error=str(error_text)))

    def _try_auto_next_station(self, message=None):
        if not self.settings.get('auto_next_on_error', False):
            return False
        if not self.stations or len(self.stations) <= 1:
            return False
        max_attempts = min(len(self.stations) - 1, 10)
        if self._consecutive_fail_count >= max_attempts:
            nvda_announcer.announce_error(_("Çalışan istasyon bulunamadı."))
            return True
        self._consecutive_fail_count += 1
        if message:
            nvda_announcer.speak_unicode(message, category='playback')
        self.current_station_index = (self.current_station_index + 1) % len(self.stations)
        self.station_list.Select(self.current_station_index)
        self._start_station_connection(self.stations[self.current_station_index], reset_fail_count=False)
        return True

    def _on_stream_monitor_tick(self, event):
        if self.is_shutting_down or self.is_connecting or not self.is_playing or not self.current_stream:
            return
        try:
            state = self.bass.BASS_ChannelIsActive(self.current_stream)
        except Exception:
            return

        if state == 1:  # BASS_ACTIVE_PLAYING
            self._stall_ticks = 0
            self._stall_announced = False
        elif state == 2:  # BASS_ACTIVE_STALLED
            self._stall_ticks += 1
            if self._stall_ticks == 5 and not self._stall_announced:
                self._stall_announced = True
                nvda_announcer.speak_unicode(_("Yayın tamponlanıyor, bağlantı yavaş..."), category='playback')
            elif self._stall_ticks >= 15:
                self._handle_stream_drop()
        elif state == 0:  # BASS_ACTIVE_STOPPED
            self._handle_stream_drop()

    def _handle_stream_drop(self):
        if self.is_shutting_down or self.is_connecting:
            return
        station = self.current_station
        self._stop_current_stream()
        self.play_button.SetLabel(_("Oynat"))

        if self.settings.get('auto_reconnect', True) and station:
            self.is_connecting = True
            self.connecting_station = station
            self.connect_request_id += 1
            req_id = self.connect_request_id
            station_name = station.get('name', '')
            self._set_connecting_ui(station_name)
            nvda_announcer.speak_unicode(_("Yayın bağlantısı kesildi, yeniden bağlanılıyor..."), category='playback')
            threading.Thread(target=self._reconnect_worker, args=(station, req_id), daemon=True).start()
        else:
            self.SetTitle(_("Radio Player"))
            if self._try_auto_next_station(_("Yayın bağlantısı kesildi, sonraki istasyona geçiliyor...")):
                return
            nvda_announcer.announce_error(_("Yayın bağlantısı kesildi."))

    def _reconnect_worker(self, station, request_id):
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            if self.is_shutting_down or request_id != self.connect_request_id:
                return
            if attempt > 1:
                wx.CallAfter(
                    nvda_announcer.speak_unicode,
                    _("Yeniden bağlanma denemesi {attempt}/{total}...").format(attempt=attempt, total=max_attempts),
                    'playback',
                )
            try:
                url_value = station.get('url_resolved') or station.get('url')
                if not url_value:
                    break
                stream = self._open_bass_stream(url_value, request_id)

                if stream:
                    wx.CallAfter(self._finish_reconnect_success, request_id, station, stream)
                    return
            except Exception:
                pass

            for _ in range(30):
                if self.is_shutting_down or request_id != self.connect_request_id:
                    return
                time.sleep(0.1)

        wx.CallAfter(self._finish_reconnect_failed, request_id)

    def _finish_reconnect_success(self, request_id, station, stream):
        if request_id != self.connect_request_id or self.is_shutting_down:
            try:
                if stream:
                    self.bass.BASS_StreamFree(stream)
            except Exception:
                pass
            return
        self.is_connecting = False
        self.connecting_station = None
        self._consecutive_fail_count = 0
        self._stall_ticks = 0
        self._stall_announced = False
        self.current_stream = stream
        self.current_station = station
        self.is_playing = True
        self.play_button.SetLabel(_("Duraklat"))
        self.current_url = station.get('url_resolved') or station.get('url')
        self.station_name = station.get('name', '')
        if hasattr(self, 'tray_manager'):
            self.tray_manager.start_tooltip_updates()
        self.SetTitle(_("Radio Player - {station_name}").format(station_name=station['name']))
        volume = self.volume_slider.GetValue() / 100.0
        self.apply_equalizer()
        self._fade_in_stream(self.current_stream, volume)
        self.stream_monitor_timer.Start(2000)
        nvda_announcer.speak_unicode(_("Yeniden bağlanıldı: {station_name}").format(station_name=station['name']), category='playback')
        self.update_title_with_metadata()

    def _finish_reconnect_failed(self, request_id):
        if request_id != self.connect_request_id or self.is_shutting_down:
            return
        self.is_connecting = False
        self.connecting_station = None
        self.play_button.SetLabel(_("Oynat"))
        self.SetTitle(_("Radio Player"))
        if self._try_auto_next_station(_("Yeniden bağlanma başarısız oldu, sonraki istasyona geçiliyor...")):
            return
        nvda_announcer.announce_error(_("Yeniden bağlanma başarısız oldu."))

    def play_station(self, station):
        self._start_station_connection(station, reset_fail_count=True)

    def _start_station_connection(self, station, reset_fail_count=True):
        try:
            if not station:
                return
            if reset_fail_count:
                self._consecutive_fail_count = 0
            self.cancel_connection()
            self._stop_current_stream()
            self.current_station = None
            self.current_url = None
            self.station_name = None
            self.is_connecting = True
            self.connecting_station = station
            self.connect_request_id += 1
            station_name = station.get('name', '')
            logger.info('Connecting to station: %s (%s)', station_name, station.get('url_resolved') or station.get('url'))
            self._set_connecting_ui(station_name)
            threading.Thread(target=self._create_stream_worker, args=(station, self.connect_request_id), daemon=True).start()
        except Exception as e:
            self.is_connecting = False
            self.play_button.SetLabel(_("Oynat"))
            nvda_announcer.announce_error(_("Oynatma hatası: {error}").format(error=str(e)))

    def on_play_pause(self, event):
        if self.is_connecting:
            self.cancel_connection()
            return
        if not self.current_stream:
            return
        if self.is_playing:
            self.stream_monitor_timer.Stop()
            self._fade_out_current_stream(250)
            self.bass.BASS_ChannelPause(self.current_stream)
            self.play_button.SetLabel(_("Oynat"))
            self.is_playing = False
            self.SetTitle(_("Radio Player"))
            if hasattr(self, 'tray_manager'):
                self.tray_manager.stop_tooltip_updates()
        else:
            volume = self.volume_slider.GetValue() / 100.0
            if self.settings.get('fade_enabled', False):
                self.bass.BASS_ChannelSetAttribute(self.current_stream, 2, ctypes.c_float(0.0))
                self.bass.BASS_ChannelPlay(self.current_stream, False)
                self.bass.BASS_ChannelSlideAttribute(self.current_stream, 2, ctypes.c_float(volume), 400)
            else:
                self.bass.BASS_ChannelSetAttribute(self.current_stream, 2, ctypes.c_float(volume))
                self.bass.BASS_ChannelPlay(self.current_stream, False)
            self.play_button.SetLabel(_("Duraklat"))
            self.is_playing = True
            self.stream_monitor_timer.Start(2000)
            if hasattr(self, 'tray_manager'):
                self.tray_manager.start_tooltip_updates()
            if self.current_station:
                self.SetTitle(_("Radio Player - {station_name}").format(station_name=self.current_station['name']))
                self.update_title_with_metadata()

    def load_settings(self):
        from settings_dialog import load_settings
        return load_settings(self.settings_file)

    def save_settings(self):
        from settings_dialog import save_settings
        return save_settings(self.settings_file, self.settings)

    def on_volume_change(self, event):
        volume = self.volume_slider.GetValue()
        self.settings['volume'] = volume
        self.save_settings()
        if self.current_stream:
            volume = volume / 100.0
            self.bass.BASS_ChannelSetAttribute(self.current_stream, 2, ctypes.c_float(volume))

    def play_next(self, event):
        if not self.stations:
            return
        self.current_station_index = (self.current_station_index + 1) % len(self.stations)
        self.station_list.Select(self.current_station_index)
        self.play_station(self.stations[self.current_station_index])

    def play_previous(self, event):
        if not self.stations:
            return
        self.current_station_index = (self.current_station_index - 1) % len(self.stations)
        self.station_list.Select(self.current_station_index)
        self.play_station(self.stations[self.current_station_index])

    def load_favorites(self):
        try:
            if os.path.exists(self.favorites_file):
                with open(self.favorites_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        return data
            elif hasattr(self, 'legacy_favorites_file') and os.path.exists(self.legacy_favorites_file):
                with open(self.legacy_favorites_file, 'rb') as f:
                    data = pickle.load(f)
                    if isinstance(data, list):
                        self.favorites = data
                        self.save_favorites()
                        try:
                            os.remove(self.legacy_favorites_file)
                        except Exception:
                            pass
                        return data
            return []
        except Exception:
            return []

    def save_favorites(self):
        try:
            tmp_file = self.favorites_file + '.tmp'
            with open(tmp_file, 'w', encoding='utf-8') as f:
                json.dump(self.favorites, f, ensure_ascii=False, indent=2)
            os.replace(tmp_file, self.favorites_file)
        except Exception as e:
            nvda_announcer.announce_error(_("Favorilerin kaydetme hatası: {error}").format(error=str(e)))

    def __del__(self):
        try:
            if hasattr(self, 'record_schedule_manager'):
                self.record_schedule_manager.stop()
        except Exception:
            pass
        if hasattr(self, 'current_stream') and self.current_stream:
            self.bass.BASS_StreamFree(self.current_stream)
        self.bass.BASS_Free()
        
    def reapply_hotkeys(self):
        reload_hotkeys()
        
        all_entries = []
        all_entries.extend(self.get_main_accelerator_entries())
        if hasattr(self, 'radio_favorites'):
            all_entries.extend(self.radio_favorites.get_accelerator_entries())
            
        accel_table = wx.AcceleratorTable(all_entries)
        self.SetAcceleratorTable(accel_table)
        
        if hasattr(self, 'tray_manager'):
            self.tray_manager.reregister_hotkeys()
        if hasattr(self, 'menu_manager'):
            self.menu_manager.setup_menu()
            
        if nvda_announcer:
            nvda_announcer.speak_unicode(_("Kısayol tuşları güncellendi."))

    def setup_main_accelerators(self):
        all_entries = []
        all_entries.extend(self.get_main_accelerator_entries())
        if hasattr(self, 'radio_favorites'):
            all_entries.extend(self.radio_favorites.get_accelerator_entries())

        accel_table = wx.AcceleratorTable(all_entries)
        self.SetAcceleratorTable(accel_table)

    def get_main_accelerator_entries(self):
        entries = []
        
        main_hotkeys_map = {
            'MAIN_PLAY_PAUSE': self.on_play_pause,
            'MAIN_PREV': self.play_previous,
            'MAIN_NEXT': self.play_next,
            'MAIN_VOL_UP': lambda event: self.change_volume(5),
            'MAIN_VOL_DOWN': lambda event: self.change_volume(-5),
            'START_STOP_RECORD': self.menu_manager.on_start_stop_record,
            'PAUSE_RESUME_RECORD': self.menu_manager.on_pause_resume_record,
            'SEARCH_STATION': self.menu_manager.on_search,
            'OPEN_URL': self.menu_manager.on_open_url,
            'OPEN_SETTINGS': self.menu_manager.on_settings,
            'SLEEP_TIMER': self.menu_manager.on_sleep_timer,
            'SCHEDULE_RECORD': self.menu_manager.on_record_scheduler,
            'OPEN_EQUALIZER': self.menu_manager.on_equalizer,
            'FILTER_STATIONS': self.menu_manager.on_filter_stations,
            'RANDOM_STATION': self.menu_manager.on_random_station,
        }
        for key_id, handler in main_hotkeys_map.items():
            mod, key = get_hotkey(key_id)
            if mod or key:
                command_id = wx.NewIdRef()
                entries.append(wx.AcceleratorEntry(mod, key, command_id))
                self.Bind(wx.EVT_MENU, handler, id=command_id)
        
        media_keys = [
            (wx.WXK_MEDIA_PLAY_PAUSE, self.on_play_pause),
            (wx.WXK_MEDIA_NEXT_TRACK, self.play_next), 
            (wx.WXK_MEDIA_PREV_TRACK, self.play_previous), 
            (wx.WXK_MEDIA_STOP, lambda e: self.on_play_pause(e) if self.is_playing else None),
            (wx.WXK_VOLUME_UP, lambda e: self.change_volume(5)),
            (wx.WXK_VOLUME_DOWN, lambda e: self.change_volume(-5)),
        ]
        
        for key, handler in media_keys:
            command_id = wx.NewIdRef()
            entries.append(wx.AcceleratorEntry(wx.ACCEL_NORMAL, key, command_id))
            self.Bind(wx.EVT_MENU, handler, id=command_id)

        return entries

    def change_volume(self, delta, event=None):
        current_volume = self.volume_slider.GetValue()
        new_volume = max(0, min(100, current_volume + delta))
        self.volume_slider.SetValue(new_volume)
        self.on_volume_change(None)

    def refresh_history_tree(self):
        if hasattr(self, 'radio_history'):
            self.radio_history.ensure_tree_item()

    def refresh_track_history_tree(self):
        if hasattr(self, 'track_history'):
            self.track_history.ensure_tree_item()

    def refresh_local_database_mode(self):
        if hasattr(self, 'radio_database'):
            self.radio_database.unload()
            if self.settings.get('local_database_enabled', False):
                self.radio_database.ensure_database(self)

if __name__ == '__main__':
    app = wx.App()
    from settings_dialog import load_settings as _load_app_settings
    _base_dir = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
    _startup_settings = _load_app_settings(os.path.join(_base_dir, 'settings.json'))
    _instance_checker = None
    if not _startup_settings.get('allow_multiple_instances', False):
        _instance_checker = wx.SingleInstanceChecker("RadioPlayer_SingleInstance_Mutex")
        if _instance_checker.IsAnotherRunning():
            wx.MessageBox(_("Program zaten çalışıyor."), _("Radio Player"), wx.OK | wx.ICON_INFORMATION)
            sys.exit(0)
    app._instance_checker = _instance_checker
    frame = RadioPlayer()
    frame.Show()
    app.MainLoop()