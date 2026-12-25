import wx
import requests
import json
from radio_favorites import RadioFavorites
from nvda_announcer import nvda_announcer
import time
from radio_now_playing import RadioNowPlaying
from settings_dialog import SettingsDialog
from station_info import StationInfoDialog
import concurrent.futures
from typing import List, Dict, Any
from station_deduplicator import StationDeduplicator
from hotkey_config import get_hotkey, format_hotkey

# Подключаем перевод
try:
    from russian_locale import _
except ImportError:
    def _(text):
        return text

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

class SearchDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(parent, title=_("Radyo istasyonunu Ara"), size=(600, 500))
        self.parent = parent
        self.page = 1
        self.stations = []
        self.current_search = ""
        self.search_type = "name"
        self.now_playing = RadioNowPlaying(self)
        self.parent_original_stations = self.parent.stations.copy() if self.parent.stations else []
        self.parent_original_index = self.parent.current_station_index
        
        self.panel = wx.Panel(self)
        
        search_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.search_type_combo = wx.ComboBox(self.panel, choices=[
            _("Tümü"), _("Tür"), _("Ülke")
        ], style=wx.CB_DROPDOWN | wx.CB_READONLY)
        self.search_type_combo.SetSelection(0)
        
        self.search_ctrl = wx.SearchCtrl(self.panel, style=wx.TE_PROCESS_ENTER)
        self.search_ctrl.SetDescriptiveText(_("İstasyon ara..."))
        
        self.search_button = wx.Button(self.panel, label=_("Ara"))
        
        search_sizer.Add(self.search_type_combo, 0, wx.ALL | wx.EXPAND, 5)
        search_sizer.Add(self.search_ctrl, 1, wx.ALL | wx.EXPAND, 5)
        search_sizer.Add(self.search_button, 0, wx.ALL | wx.EXPAND, 5)
        
        self.station_list = wx.ListCtrl(self.panel, style=wx.LC_REPORT)
        self.station_list.InsertColumn(0, _("İstasyon Adı"))
        self.station_list.InsertColumn(1, _("Ülke"))
        self.station_list.InsertColumn(2, _("Tür"))
        
        self.load_more_btn = wx.Button(self.panel, label=_("Daha Fazla Yükle"))
        self.load_more_btn.Hide()
        
        self.status_text = wx.StaticText(self.panel, label="")
        
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(search_sizer, 0, wx.EXPAND)
        sizer.Add(self.station_list, 1, wx.EXPAND | wx.ALL, 5)
        sizer.Add(self.load_more_btn, 0, wx.EXPAND | wx.ALL, 5)
        sizer.Add(self.status_text, 0, wx.EXPAND | wx.ALL, 5)
        
        self.panel.SetSizer(sizer)
        
        self.radio_favorites = RadioFavorites(parent)
        
        # --- Настройка горячих клавиш ---
        self.accel_entries = []
        
        # Список ID клавиш, которые мы хотим добавить в таблицу акселераторов
        # (Копирование, Инфо, Избранное)
        hotkey_actions = [
            ('COPY_SONG', self.on_copy_song_hotkey),
            ('COPY_STREAM_URL', self.on_copy_url_hotkey),
            ('STATION_INFO', self.on_show_info_hotkey),
            ('TOGGLE_FAVORITE', self.on_favorite_hotkey) # Добавлено сюда, чтобы работало переназначение
        ]

        for key_id, handler in hotkey_actions:
            mod, key = get_hotkey(key_id)
            if mod or key:
                cmd_id = wx.NewIdRef(count=1)
                self.accel_entries.append(wx.AcceleratorEntry(mod, key, cmd_id))
                self.Bind(wx.EVT_MENU, handler, id=cmd_id)
        
        if self.accel_entries:
            accel_table = wx.AcceleratorTable(self.accel_entries)
            self.SetAcceleratorTable(accel_table)
        
        self.apply_theme()
        self.bind_events()
        
        wx.CallAfter(self.search_ctrl.SetFocus)

    def apply_theme(self):
        if self.parent.settings.get('dark_mode', False):
            bg_color = wx.Colour(40, 40, 40)
            text_color = wx.Colour(255, 255, 255)
            
            for item in [self, self.panel, self.station_list, self.search_type_combo,
                         self.search_ctrl, self.search_button, self.load_more_btn,
                         self.status_text]:
                if hasattr(item, 'SetBackgroundColour'):
                    item.SetBackgroundColour(bg_color)
                if hasattr(item, 'SetForegroundColour'):
                    item.SetForegroundColour(text_color)
            
            self.Refresh()        

    def bind_events(self):
        self.search_ctrl.Bind(wx.EVT_TEXT_ENTER, self.on_search)
        self.search_ctrl.Bind(wx.EVT_SEARCHCTRL_SEARCH_BTN, self.on_search)
        self.search_button.Bind(wx.EVT_BUTTON, self.on_search)
        self.load_more_btn.Bind(wx.EVT_BUTTON, self.load_more_stations)
        self.station_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.on_station_activated)
        self.station_list.Bind(wx.EVT_CONTEXT_MENU, self.on_context_menu)
        self.station_list.Bind(wx.EVT_CHAR_HOOK, self.on_char_hook)
        
        # Привязываем глобальные хуки для навигации и громкости
        self.Bind(wx.EVT_CHAR_HOOK, self.on_global_hotkey)
        self.panel.Bind(wx.EVT_CHAR_HOOK, self.on_global_hotkey)
        self.search_ctrl.Bind(wx.EVT_CHAR_HOOK, self.on_global_hotkey)
        self.search_button.Bind(wx.EVT_CHAR_HOOK, self.on_global_hotkey)
        self.search_type_combo.Bind(wx.EVT_CHAR_HOOK, self.on_global_hotkey)
        self.load_more_btn.Bind(wx.EVT_CHAR_HOOK, self.on_global_hotkey)
        self.Bind(wx.EVT_CLOSE, self.on_close)

    def delayed_speak(self, message):
        def speak():
            time.sleep(0.3)
            nvda_announcer.speak_unicode(message)
        wx.CallAfter(speak)

    def on_copy_song_hotkey(self, event):
        selected = self.station_list.GetFirstSelected()
        if selected != -1:
            station = self.stations[selected]
            self.now_playing.copy_current_song(station['url_resolved'])

    def on_copy_url_hotkey(self, event):
        selected = self.station_list.GetFirstSelected()
        if selected != -1:
            station = self.stations[selected]
            if wx.TheClipboard.Open():
                wx.TheClipboard.SetData(wx.TextDataObject(station['url_resolved']))
                wx.TheClipboard.Flush()
                wx.TheClipboard.Close()
                self.delayed_speak(_("Bağlantı kopyalandı"))

    def on_show_info_hotkey(self, event):
        selected = self.station_list.GetFirstSelected()
        if selected != -1:
            station = self.stations[selected]
            dialog = StationInfoDialog(self, station)
            dialog.ShowModal()
            dialog.Destroy()
            
    def on_favorite_hotkey(self, event):
        selected = self.station_list.GetFirstSelected()
        if selected != -1:
            station = self.stations[selected]
            self.radio_favorites.on_favorite_toggle(station)
            
    def on_char_hook(self, event):
        if event.GetKeyCode() == wx.WXK_F10 and event.ShiftDown():
            if self.station_list.GetFirstSelected() != -1:
                self.show_context_menu()
        else:
            event.Skip()

    def on_global_hotkey(self, event):
        # Эта функция обрабатывает навигацию и громкость
        keycode = event.GetKeyCode()
        
        if keycode == wx.WXK_ESCAPE:
            self.on_close(None)
            return

        # 1. Определяем, какие модификаторы (Ctrl, Alt, Shift) нажаты в событии
        evt_mod = 0
        if event.ControlDown(): evt_mod |= wx.ACCEL_CTRL
        if event.AltDown(): evt_mod |= wx.ACCEL_ALT
        if event.ShiftDown(): evt_mod |= wx.ACCEL_SHIFT

        # 2. Функция для проверки совпадения с настройками
        def is_key(key_id):
            conf_mod, conf_key = get_hotkey(key_id)
            return conf_mod == evt_mod and conf_key == keycode

        # 3. Проверяем действия динамически
        if is_key('MAIN_PLAY_PAUSE'):
            self.parent.on_play_pause(None)
        
        elif is_key('MAIN_PREV'):
            self.play_previous(None)
            
        elif is_key('MAIN_NEXT'):
            self.play_next(None)
            
        elif is_key('MAIN_VOL_UP'):
            current_volume = self.parent.volume_slider.GetValue()
            new_volume = min(100, current_volume + 5)
            self.parent.volume_slider.SetValue(new_volume)
            self.parent.on_volume_change(None)
            
        elif is_key('MAIN_VOL_DOWN'):
            current_volume = self.parent.volume_slider.GetValue()
            new_volume = max(0, current_volume - 5)
            self.parent.volume_slider.SetValue(new_volume)
            self.parent.on_volume_change(None)
            
        else:
            # Если клавиша не совпала ни с одной из наших горячих клавиш,
            # пропускаем событие (чтобы можно было печатать в поиске)
            event.Skip()

    def on_search(self, event):
        self.page = 1
        # ИСПРАВЛЕНИЕ: приводим к нижнему регистру и убираем пробелы
        # Также меняем турецкую I
        raw_text = self.search_ctrl.GetValue().strip()
        processed_text = raw_text.replace("İ", "i").lower()
        
        self.current_search = processed_text
        
        if not self.current_search:
            return
            
        search_type = self.search_type_combo.GetSelection()
        self.search_type = ["name", "tag", "country"][search_type]
        
        self.search_stations()

    def search_stations(self):
        try:
            raw_search_limit = self.parent.settings.get('search_limit', 50)
            unlimited_search = raw_search_limit == 'unlimited'

            if unlimited_search:
                search_limit = None
                params = {
                    'hidebroken': True
                }
            else:
                try:
                    search_limit = int(raw_search_limit)
                except (TypeError, ValueError):
                    search_limit = 50

                params = {
                    'limit': search_limit,
                    'offset': (self.page - 1) * search_limit,
                    'hidebroken': True
                }

            raw_stations = []
            success = False

            if getattr(self.parent, 'radio_database', None) and self.parent.radio_database.is_enabled():
                if not self.parent.radio_database.ensure_database(self):
                    raise Exception(_("Yerel veritabanı bulunamadı"))
                if unlimited_search:
                    raw_stations = self.parent.radio_database.search_stations(
                        self.search_type, self.current_search, limit=None, offset=0
                    )
                else:
                    raw_stations = self.parent.radio_database.search_stations(
                        self.search_type, self.current_search,
                        limit=search_limit,
                        offset=(self.page - 1) * search_limit
                    )
                success = True
            else:
                # Перебор серверов API
                for server in API_SERVERS:
                    try:
                        url = f"https://{server}/json/stations/by{self.search_type}/{self.current_search}"
                        response = requests.get(url, params=params, verify=False, timeout=10)
                        
                        if response.status_code == 200:
                            raw_stations = json.loads(response.text)
                            success = True
                            break # Если загрузка удалась, выходим из цикла
                    except Exception:
                        continue # Пробуем следующий сервер

            if not success:
                raise Exception(_("Sunucu bağlantı hatası (tüm sunucular denendi)"))

            remove_duplicates = self.parent.settings.get('remove_duplicates', True)
            new_stations = StationDeduplicator.process_stations_response(raw_stations, remove_duplicates)
            
            if self.page == 1:
                self.stations = []
                self.station_list.DeleteAllItems()
            
            self.stations.extend(new_stations)
            
            for station in new_stations:
                index = self.station_list.GetItemCount()
                self.station_list.InsertItem(index, station['name'])
                self.station_list.SetItem(index, 1, station.get('country', ''))
                self.station_list.SetItem(index, 2, station.get('tags', ''))
            
            total_stations = len(self.stations)
            self.SetTitle(_("Arama Sonuçları ({} istasyon)").format(total_stations))
            
            if unlimited_search:
                self.load_more_btn.Hide()
            elif len(new_stations) == search_limit:
                self.load_more_btn.Show()
            else:
                self.load_more_btn.Hide()
            
            if total_stations == 0:
                self.status_text.SetLabel(_("İstasyon bulunamadı"))
                nvda_announcer.announce_error(_("İstasyon bulunamadı"))
            else:
                self.status_text.SetLabel("")
                nvda_announcer.speak_unicode(_("{} istasyon bulundu").format(total_stations))
                if self.station_list.GetItemCount() > 0:
                    self.station_list.Select(0)
                    self.station_list.Focus(0)
                    self.station_list.SetFocus()
            
            self.Layout()
            
        except Exception as e:
            error_message = str(e)
            self.status_text.SetLabel(_("Arama Hatası: {}").format(error_message))
            nvda_announcer.announce_error(error_message)

    def load_more_stations(self, event):
        self.page += 1
        self.search_stations()

    def on_station_activated(self, event):
        index = event.GetIndex()
        if 0 <= index < len(self.stations):
            station = self.stations[index]
            self.parent.stations = self.stations.copy()
            self.parent.current_station_index = index
            self.parent.play_station(station)
            nvda_announcer.speak_unicode(_("Oynatılıyor: {}").format(station['name']))
            
    def play_next(self, event):
        if not self.stations:
            return
        current_index = self.station_list.GetFirstSelected()
        next_index = (current_index + 1) % len(self.stations)
        self.station_list.Select(next_index)
        self.parent.stations = self.stations.copy()
        self.parent.current_station_index = next_index
        self.parent.play_station(self.stations[next_index])
        
    def play_previous(self, event):
        if not self.stations:
            return
        current_index = self.station_list.GetFirstSelected()
        prev_index = (current_index - 1) % len(self.stations)
        self.station_list.Select(prev_index)
        self.parent.stations = self.stations.copy()
        self.parent.current_station_index = prev_index
        self.parent.play_station(self.stations[prev_index])
    
    # --- КОНТЕКСТНОЕ МЕНЮ ---
    def show_context_menu(self):
        selected = self.station_list.GetFirstSelected()
        if selected != -1:
            station = self.stations[selected]
            context_menu = wx.Menu()
            
            # 1. Избранное
            if self.radio_favorites.is_station_in_favorites(station):
                fav_text = _('Favorilerden Çıkar')
            else:
                fav_text = _('Favorilere Ekle')
            
            favorite_item = context_menu.Append(1, fav_text)
            favorite_item.SetItemLabel(f"{fav_text}\t{format_hotkey(*get_hotkey('TOGGLE_FAVORITE'))}")
                
            # 2. Информация
            info_text = _('istasyon hakkında')
            info_item = context_menu.Append(2, info_text)
            info_item.SetItemLabel(f"{info_text}\t{format_hotkey(*get_hotkey('STATION_INFO'))}")
            
            # 3. URL
            url_text = _("Akış URL'sini Kopyala")
            url_item = context_menu.Append(3, url_text)
            url_item.SetItemLabel(f"{url_text}\t{format_hotkey(*get_hotkey('COPY_STREAM_URL'))}")
            
            # 4. Песня
            song_text = _('Geçerli şarkının adını kopyala')
            song_item = context_menu.Append(4, song_text)
            song_item.SetItemLabel(f"{song_text}\t{format_hotkey(*get_hotkey('COPY_SONG'))}")
            
            self.Bind(wx.EVT_MENU, self.on_context_menu_selected)
            
            self.PopupMenu(context_menu)
            context_menu.Destroy()
            
    def on_context_menu(self, event):
        if self.station_list.GetFirstSelected() != -1:
            self.show_context_menu()
            
    def on_context_menu_selected(self, event):
        menu_id = event.GetId()
        selected = self.station_list.GetFirstSelected()
        if selected != -1:
            station = self.stations[selected]
            if menu_id == 1:
                time.sleep(0.3)
                self.radio_favorites.on_favorite_toggle(station)
            elif menu_id == 2:
                time.sleep(0.3)
                dialog = StationInfoDialog(self, station)
                dialog.ShowModal()
                dialog.Destroy()
            elif menu_id == 3:
                time.sleep(0.3)
                if wx.TheClipboard.Open():
                    wx.TheClipboard.SetData(wx.TextDataObject(station['url_resolved']))
                    wx.TheClipboard.Flush()
                    wx.TheClipboard.Close()
                    self.delayed_speak(_("Bağlantı kopyalandı"))
            elif menu_id == 4:
                time.sleep(0.3)
                self.now_playing.copy_current_song(station['url_resolved'])
                
    def on_close(self, event):
        if not self.stations:
            self.parent.stations = self.parent_original_stations
            self.parent.current_station_index = self.parent_original_index
        self.Destroy()