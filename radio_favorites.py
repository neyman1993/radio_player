import wx
import time
import threading
from station_info import StationInfoDialog
from nvda_announcer import nvda_announcer
from radio_now_playing import RadioNowPlaying
from hotkey_config import get_hotkey, format_hotkey

try:
    from russian_locale import _
except ImportError:
    def _(text):
        return text


class EditStationDialog(wx.Dialog):
    def __init__(self, parent, name, url):
        super().__init__(parent, title=_("İstasyonu Düzenle"), size=(400, 200))

        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        name_sizer = wx.BoxSizer(wx.HORIZONTAL)
        name_label = wx.StaticText(panel, label=_("İstasyon Adı:"))
        self.name_input = wx.TextCtrl(panel, value=name)
        name_sizer.Add(name_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
        name_sizer.Add(self.name_input, 1, wx.EXPAND)

        url_sizer = wx.BoxSizer(wx.HORIZONTAL)
        url_label = wx.StaticText(panel, label=_("Yayın URL'si:"))
        self.url_input = wx.TextCtrl(panel, value=url)
        url_sizer.Add(url_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 12)
        url_sizer.Add(self.url_input, 1, wx.EXPAND)

        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
        save_btn = wx.Button(panel, wx.ID_OK, label=_("Kaydet"))
        cancel_btn = wx.Button(panel, wx.ID_CANCEL, label=_("İptal"))
        btn_sizer.Add(save_btn, 0, wx.RIGHT, 10)
        btn_sizer.Add(cancel_btn, 0)

        sizer.Add(name_sizer, 0, wx.EXPAND | wx.ALL, 10)
        sizer.Add(url_sizer, 0, wx.EXPAND | wx.ALL, 10)
        sizer.Add(btn_sizer, 0, wx.ALIGN_CENTER | wx.ALL, 10)

        panel.SetSizer(sizer)
        self.name_input.SetFocus()

    def get_data(self):
        return self.name_input.GetValue(), self.url_input.GetValue()


class RadioFavorites:
    def __init__(self, parent):
        self.parent = parent
        self.moving_station = None
        self.moving_source = None
        self.moving_index = None
        self.now_playing = RadioNowPlaying(self)
        self.rebind_events()
        self.parent.Bind(wx.EVT_WINDOW_DESTROY, self.on_window_destroy)

    def get_accelerator_entries(self):
        entries = []
        fav_hotkeys_map = {
            'COPY_SONG': self.on_copy_song_hotkey,
            'STATION_INFO': self.on_show_info_hotkey,
            'TOGGLE_FAVORITE': self.on_favorite_toggle_hotkey,
            'COPY_STREAM_URL': self.on_copy_stream_hotkey,
            'MARK_FOR_MOVE': self.on_mark_for_move_hotkey,
            'PASTE_STATION': self.on_paste_station_hotkey,
            'CANCEL_MOVE': self.on_cancel_move_hotkey,
            'EDIT_STATION': self.on_edit_station_hotkey,
            'REMOVE_FROM_PLAYLIST': self.on_remove_from_playlist_hotkey
        }
        for key_id, handler in fav_hotkeys_map.items():
            mod, key = get_hotkey(key_id)
            if mod or key:
                command_id = wx.NewIdRef()
                entries.append(wx.AcceleratorEntry(mod, key, command_id))
                self.parent.Bind(wx.EVT_MENU, handler, id=command_id)
        return entries

    def on_window_destroy(self, event):
        event.Skip()

    def rebind_events(self):
        if hasattr(self.parent, 'station_list') and self.parent.station_list:
            try:
                self.parent.station_list.Unbind(wx.EVT_LIST_ITEM_RIGHT_CLICK)
                self.parent.station_list.Unbind(wx.EVT_LIST_KEY_DOWN)
            except Exception:
                pass
            self.parent.station_list.Bind(wx.EVT_LIST_ITEM_RIGHT_CLICK, self.show_context_menu)
            self.parent.station_list.Bind(wx.EVT_LIST_KEY_DOWN, self.on_key_down)

    def is_station_in_favorites(self, station):
        return any(s.get('stationuuid') == station.get('stationuuid') for s in self.parent.favorites)

    def delayed_speak(self, message):
        def speak():
            time.sleep(0.3)
            nvda_announcer.speak_unicode(message)
        threading.Thread(target=speak, daemon=True).start()

    def on_key_down(self, event):
        if event.GetKeyCode() == wx.WXK_WINDOWS_MENU:
            self.show_context_menu()
        else:
            event.Skip()

    def _get_reorderable_context(self):
        tree_sel = self.parent.tree.GetSelection()
        if tree_sel == self.parent.favorites_root:
            return ('favorites', None, self.parent.favorites)
        if hasattr(self.parent, 'radio_playlists') and \
                self.parent.radio_playlists.playlist_root and \
                self.parent.tree.GetItemParent(tree_sel) == self.parent.radio_playlists.playlist_root:
            playlist_name = self.parent.tree.GetItemText(tree_sel)
            stations = list(self.parent.radio_playlists.get_playlist_stations(playlist_name) or [])
            return ('playlist', playlist_name, stations)
        return (None, None, None)

    def on_mark_for_move_hotkey(self, event):
        selected = self.parent.station_list.GetFirstSelected()
        if selected == -1:
            return
        kind, name, stations = self._get_reorderable_context()
        if kind is None or selected >= len(stations):
            self.delayed_speak(_("Bu liste desteklenmiyor"))
            return
        self.moving_station = stations[selected]
        self.moving_source = (kind, name)
        self.moving_index = selected
        station_name = self.moving_station.get("name", "")
        self.delayed_speak(_("Taşınacak istasyon seçildi: ") + station_name)

    def on_paste_station_hotkey(self, event):
        if not self.moving_station:
            self.delayed_speak(_("Taşınacak istasyon seçilmedi"))
            return
        kind, name, stations = self._get_reorderable_context()
        if kind is None:
            self.delayed_speak(_("Sadece favoriler veya çalma listesinde taşınabilir"))
            return
        if (kind, name) != self.moving_source:
            self.delayed_speak(_("İstasyon yalnızca seçildiği liste içinde taşınabilir"))
            return

        selected = self.parent.station_list.GetFirstSelected()
        if selected == -1:
            selected = len(stations)

        if kind == 'favorites':
            self.parent.favorites = [
                s for s in self.parent.favorites if s.get("stationuuid") != self.moving_station.get("stationuuid")
            ]
            target_idx = min(selected, len(self.parent.favorites))
            self.parent.favorites.insert(target_idx, self.moving_station)
            self.parent.save_favorites()
            updated_stations = self.parent.favorites
        else:
            remove_idx = None
            if self.moving_index is not None and 0 <= self.moving_index < len(stations):
                if stations[self.moving_index] == self.moving_station:
                    remove_idx = self.moving_index
            if remove_idx is None:
                moving_url = self.moving_station.get('url_resolved') or self.moving_station.get('url')
                for idx, s in enumerate(stations):
                    if (s.get('url_resolved') or s.get('url')) == moving_url and s.get('name') == self.moving_station.get('name'):
                        remove_idx = idx
                        break
            if remove_idx is not None:
                del stations[remove_idx]
            target_idx = min(selected, len(stations))
            stations.insert(target_idx, self.moving_station)
            self.parent.radio_playlists.update_playlist_stations(name, stations)
            updated_stations = stations

        self.parent.display_stations_in_list(updated_stations)
        self.parent.station_list.Select(target_idx)
        self.parent.station_list.EnsureVisible(target_idx)
        self.parent.station_list.SetFocus()

        station_name = self.moving_station.get("name", "")
        self.delayed_speak(_("Taşındı: ") + station_name)
        self.moving_station = None
        self.moving_source = None
        self.moving_index = None

    def on_cancel_move_hotkey(self, event):
        if self.moving_station:
            name = self.moving_station.get("name", "")
            self.moving_station = None
            self.moving_source = None
            self.moving_index = None
            self.delayed_speak(_("Taşıma iptal edildi: ") + name)
        else:
            self.delayed_speak(_("Taşıma işlemi zaten boş"))

    def on_edit_station(self, event):
        selected = self.parent.station_list.GetFirstSelected()
        if selected == -1:
            return

        current_stations = self.parent.stations
        station = current_stations[selected]

        dlg = EditStationDialog(self.parent, station['name'], station['url_resolved'])
        if dlg.ShowModal() == wx.ID_OK:
            new_name, new_url = dlg.get_data()

            station['name'] = new_name
            station['url_resolved'] = new_url
            station['url'] = new_url

            self.parent.station_list.SetItemText(selected, new_name)

            tree_selection = self.parent.tree.GetSelection()

            if tree_selection == self.parent.favorites_root:
                self.parent.save_favorites()
                self.delayed_speak(_("Değişiklikler kaydedildi"))

            elif hasattr(self.parent, 'radio_playlists') and \
                 self.parent.tree.GetItemParent(tree_selection) == self.parent.radio_playlists.playlist_root:
                playlist_name = self.parent.tree.GetItemText(tree_selection)
                if self.parent.radio_playlists.update_playlist_stations(playlist_name, current_stations):
                    self.delayed_speak(_("Değişiklikler kaydedildi"))
                else:
                    self.delayed_speak(_("Kaydetme hatası"))
            else:
                self.delayed_speak(_("Geçici olarak düzenlendi (Kaydedilemedi)"))
        dlg.Destroy()

    def on_edit_station_hotkey(self, event):
        tree_selection = self.parent.tree.GetSelection()
        is_editable = (tree_selection == self.parent.favorites_root) or \
                      (hasattr(self.parent, 'radio_playlists') and \
                       self.parent.tree.GetItemParent(tree_selection) == self.parent.radio_playlists.playlist_root)

        if is_editable:
            self.on_edit_station(event)
        else:
            self.delayed_speak(_("Bu liste düzenlenemez"))

    def on_remove_from_playlist_hotkey(self, event):
        tree_selection = self.parent.tree.GetSelection()
        is_playlist_list = hasattr(self.parent, 'radio_playlists') and \
                           self.parent.radio_playlists.playlist_root and \
                           self.parent.tree.GetItemParent(tree_selection) == self.parent.radio_playlists.playlist_root
        if not is_playlist_list:
            self.delayed_speak(_("Bu liste desteklenmiyor"))
            return
        self.on_remove_from_playlist(event)

    def on_remove_from_playlist(self, event):
        selected = self.parent.station_list.GetFirstSelected()
        if selected == -1:
            return
        tree_selection = self.parent.tree.GetSelection()
        playlist_name = self.parent.tree.GetItemText(tree_selection)
        if hasattr(self.parent, 'radio_playlists'):
            if self.parent.radio_playlists.remove_station_from_playlist(playlist_name, selected):
                self.delayed_speak(_("İstasyon playlist'ten silindi"))
            else:
                self.delayed_speak(_("Kaydetme hatası"))

    def show_context_menu(self, event=None):
        selected = self.parent.station_list.GetFirstSelected()
        if selected != -1:
            station = self.parent.stations[selected]
            context_menu = wx.Menu()

            info_text = f"{_('istasyon hakkında')}\t{format_hotkey(*get_hotkey('STATION_INFO'))}"
            copy_url_translated = _("Akış URL'sini Kopyala")
            copy_stream_text = f"{copy_url_translated}\t{format_hotkey(*get_hotkey('COPY_STREAM_URL'))}"
            copy_song_text = f"{_('Geçerli şarkının adını kopyala')}\t{format_hotkey(*get_hotkey('COPY_SONG'))}"

            if self.is_station_in_favorites(station):
                fav_text = f"{_('Favorilerden Çıkar')}\t{format_hotkey(*get_hotkey('TOGGLE_FAVORITE'))}"
            else:
                fav_text = f"{_('Favorilere Ekle')}\t{format_hotkey(*get_hotkey('TOGGLE_FAVORITE'))}"

            info_menu_item = context_menu.Append(-1, info_text)
            copy_stream_menu_item = context_menu.Append(-1, copy_stream_text)
            copy_song_menu_item = context_menu.Append(-1, copy_song_text)
            fav_menu_item = context_menu.Append(-1, fav_text)

            tree_selection = self.parent.tree.GetSelection()
            is_playlist_list = hasattr(self.parent, 'radio_playlists') and \
                               self.parent.radio_playlists.playlist_root and \
                               self.parent.tree.GetItemParent(tree_selection) == self.parent.radio_playlists.playlist_root
            is_editable_list = (tree_selection == self.parent.favorites_root) or is_playlist_list

            if is_editable_list:
                context_menu.AppendSeparator()
                edit_text = f"{_('İstasyonu Düzenle')}\t{format_hotkey(*get_hotkey('EDIT_STATION'))}"
                edit_menu_item = context_menu.Append(-1, edit_text)
                self.parent.Bind(wx.EVT_MENU, self.on_edit_station, edit_menu_item)

            if is_playlist_list:
                remove_pl_text = _("Playlist'ten sil\t%s") % format_hotkey(*get_hotkey('REMOVE_FROM_PLAYLIST'))
                remove_pl_item = context_menu.Append(-1, remove_pl_text)
                self.parent.Bind(wx.EVT_MENU, self.on_remove_from_playlist, remove_pl_item)

            self.parent.Bind(wx.EVT_MENU, self.on_show_info, info_menu_item)
            self.parent.Bind(wx.EVT_MENU, self.on_copy_stream, copy_stream_menu_item)
            self.parent.Bind(wx.EVT_MENU, lambda evt: self.on_copy_song(station), copy_song_menu_item)
            self.parent.Bind(wx.EVT_MENU, lambda evt: self.on_favorite_toggle(station), fav_menu_item)

            if event is not None and isinstance(event, wx.ListEvent):
                self.parent.station_list.PopupMenu(context_menu, event.GetPoint())
            else:
                pos = self.parent.station_list.GetItemPosition(selected)
                self.parent.station_list.PopupMenu(context_menu, pos)

            context_menu.Destroy()

    def _get_target_station_for_hotkey(self):
        selected = self.parent.station_list.GetFirstSelected()
        list_focused = (wx.Window.FindFocus() == self.parent.station_list)
        if list_focused and selected != -1:
            return self.parent.stations[selected]
        if getattr(self.parent, 'current_station', None):
            return self.parent.current_station
        if selected != -1:
            return self.parent.stations[selected]
        return None

    def on_show_info(self, event):
        selected = self.parent.station_list.GetFirstSelected()
        if selected != -1:
            station = self.parent.stations[selected]
            dialog = StationInfoDialog(self.parent, station)
            dialog.ShowModal()
            dialog.Destroy()

    def on_show_info_hotkey(self, event):
        station = self._get_target_station_for_hotkey()
        if station:
            dialog = StationInfoDialog(self.parent, station)
            dialog.ShowModal()
            dialog.Destroy()

    def on_copy_stream(self, event):
        selected = self.parent.station_list.GetFirstSelected()
        if selected != -1:
            station = self.parent.stations[selected]
            self._copy_station_url(station)

    def _copy_station_url(self, station):
        url = station.get('url_resolved') or station.get('url')
        if not url:
            return
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(url))
            wx.TheClipboard.Flush()
            wx.TheClipboard.Close()
            self.delayed_speak(_("Bağlantı kopyalandı"))

    def on_copy_stream_hotkey(self, event):
        station = self._get_target_station_for_hotkey()
        if station:
            self._copy_station_url(station)

    def on_copy_song(self, station):
        if station.get('track_title'):
            self.now_playing._copy_to_clipboard(station['track_title'])
        else:
            self.now_playing.copy_current_song(station.get('url_resolved') or station.get('url'))

    def on_copy_song_hotkey(self, event):
        station = self._get_target_station_for_hotkey()
        if station:
            self.on_copy_song(station)

    def on_favorite_toggle(self, station):
        if self.is_station_in_favorites(station):
            self.remove_from_favorites(station)
        else:
            self.add_to_favorites(station)

    def on_favorite_toggle_hotkey(self, event):
        station = self._get_target_station_for_hotkey()
        if station:
            self.on_favorite_toggle(station)

    def add_to_favorites(self, station):
        if not self.is_station_in_favorites(station):
            self.parent.favorites.append(station)
            self.parent.save_favorites()
            self.delayed_speak(_("İstasyon favorilere eklendi"))

    def remove_from_favorites(self, station):
        self.parent.favorites = [s for s in self.parent.favorites if s.get('stationuuid') != station.get('stationuuid')]
        self.parent.save_favorites()
        if self.parent.tree.GetSelection() == self.parent.favorites_root:
            self.parent.display_stations_in_list(self.parent.favorites)
        self.delayed_speak(_("İstasyon favorilerden çıkarıldı"))
