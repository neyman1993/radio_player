import wx
import wx.adv
import os
import sys
import locale
import webbrowser
import time
import threading
import uuid

from search_dialog import SearchDialog
from settings_dialog import SettingsDialog
from nvda_announcer import nvda_announcer
from hotkey_config import get_hotkey, format_hotkey
from sleep_timer import SleepTimerDialog
from record_scheduler import RecordSchedulerDialog

try:
    from russian_locale import _
except ImportError:
    def _(text):
        return text


class OpenUrlDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(parent, title=_("URL aç"), size=(560, 230))
        self.parent = parent
        self.result_action = None
        self.result_station = None

        panel = wx.Panel(self)
        main = wx.BoxSizer(wx.VERTICAL)

        name_row = wx.BoxSizer(wx.HORIZONTAL)
        name_row.Add(wx.StaticText(panel, label=_("İstasyon adı:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.name_text = wx.TextCtrl(panel, name=_("İstasyon adı"))
        name_row.Add(self.name_text, 1, wx.EXPAND)
        main.Add(name_row, 0, wx.EXPAND | wx.ALL, 8)

        url_row = wx.BoxSizer(wx.HORIZONTAL)
        url_row.Add(wx.StaticText(panel, label=_("Yayın URL'si:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.url_text = wx.TextCtrl(panel, name=_("Yayın URL'si"))
        url_row.Add(self.url_text, 1, wx.EXPAND)
        main.Add(url_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        hint = wx.StaticText(panel, label=_("İstasyon adı boş bırakılırsa bağlantıdan ad oluşturulur."))
        main.Add(hint, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.play_btn = wx.Button(panel, label=_("Oynat"), name=_("Oynat"))
        self.favorite_btn = wx.Button(panel, label=_("Favorilere ekle"), name=_("Favorilere ekle"))
        self.playlist_btn = wx.Button(panel, label=_("Playlist'e ekle"), name=_("Playlist'e ekle"))
        self.cancel_btn = wx.Button(panel, wx.ID_CANCEL, label=_("İptal"))
        self.play_btn.SetDefault()

        for btn in [self.play_btn, self.favorite_btn, self.playlist_btn, self.cancel_btn]:
            btns.Add(btn, 0, wx.ALL, 6)

        main.Add(btns, 0, wx.ALIGN_RIGHT | wx.ALL, 4)

        panel.SetSizer(main)

        self.play_btn.Bind(wx.EVT_BUTTON, lambda e: self._finish("play"))
        self.favorite_btn.Bind(wx.EVT_BUTTON, lambda e: self._finish("favorite"))
        self.playlist_btn.Bind(wx.EVT_BUTTON, lambda e: self._finish("playlist"))
        self.cancel_btn.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_CANCEL))

        self.CentreOnParent()
        self.url_text.SetFocus()

    def _build_station(self):
        url = self.url_text.GetValue().strip()
        if not url:
            raise ValueError(_("Yayın URL'si gerekli"))
        if not (url.startswith("http://") or url.startswith("https://")):
            raise ValueError(_("Geçerli bir URL girin"))

        name = self.name_text.GetValue().strip()
        if not name:
            tail = url.rstrip("/").split("/")[-1] or "Stream"
            name = tail[:80]

        return {
            "name": name,
            "url": url,
            "url_resolved": url,
            "stationuuid": f"manual_{uuid.uuid4()}",
            "country": "",
            "tags": "",
        }

    def _finish(self, action):
        try:
            self.result_station = self._build_station()
        except Exception as e:
            wx.MessageBox(str(e), _("Hata"), wx.OK | wx.ICON_ERROR)
            return

        self.result_action = action
        self.EndModal(wx.ID_OK)


class PlaylistSelectDialog(wx.Dialog):
    def __init__(self, parent, playlist_names):
        super().__init__(parent, title=_("Playlist seçin"), size=(420, 320))
        self.selected_playlist = None
        self.create_new = False

        panel = wx.Panel(self)
        main = wx.BoxSizer(wx.VERTICAL)

        main.Add(wx.StaticText(panel, label=_("Playlist seçin")), 0, wx.ALL, 8)

        self.listbox = wx.ListBox(panel)
        self.listbox.AppendItems(playlist_names)
        main.Add(self.listbox, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.select_btn = wx.Button(panel, label=_("Seç"))
        self.new_btn = wx.Button(panel, label=_("Yeni playlist oluştur"))
        self.cancel_btn = wx.Button(panel, label=_("İptal"))

        btns.Add(self.select_btn, 0, wx.ALL, 6)
        btns.Add(self.new_btn, 0, wx.ALL, 6)
        btns.AddStretchSpacer()
        btns.Add(self.cancel_btn, 0, wx.ALL, 6)

        main.Add(btns, 0, wx.EXPAND)

        panel.SetSizer(main)

        self.select_btn.Bind(wx.EVT_BUTTON, self.on_select)
        self.new_btn.Bind(wx.EVT_BUTTON, self.on_new)
        self.cancel_btn.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_CANCEL))

        if playlist_names:
            self.listbox.SetSelection(0)
        self.CentreOnParent()

    def on_select(self, event):
        if self.listbox.GetSelection() == wx.NOT_FOUND:
            return
        self.selected_playlist = self.listbox.GetStringSelection()
        self.create_new = False
        self.EndModal(wx.ID_OK)

    def on_new(self, event):
        self.create_new = True
        self.EndModal(wx.ID_OK)


class NewPlaylistDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(parent, title=_("Yeni playlist oluştur"), size=(420, 160))
        self.playlist_name = ""

        panel = wx.Panel(self)
        main = wx.BoxSizer(wx.VERTICAL)

        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(panel, label=_("Yeni playlist adı")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.name_text = wx.TextCtrl(panel, name=_("Yeni playlist adı"))
        row.Add(self.name_text, 1, wx.EXPAND)

        main.Add(row, 0, wx.EXPAND | wx.ALL, 10)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.create_btn = wx.Button(panel, label=_("Oluştur"))
        self.cancel_btn = wx.Button(panel, label=_("İptal"))
        self.create_btn.SetDefault()

        btns.AddStretchSpacer()
        btns.Add(self.create_btn, 0, wx.ALL, 6)
        btns.Add(self.cancel_btn, 0, wx.ALL, 6)

        main.Add(btns, 0, wx.EXPAND)

        panel.SetSizer(main)

        self.create_btn.Bind(wx.EVT_BUTTON, self.on_create)
        self.cancel_btn.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_CANCEL))

        self.CentreOnParent()
        self.name_text.SetFocus()

    def on_create(self, event):
        name = self.name_text.GetValue().strip()
        if not name:
            wx.MessageBox(_("Playlist adı boş olamaz"), _("Hata"), wx.OK | wx.ICON_ERROR)
            return
        self.playlist_name = name
        self.EndModal(wx.ID_OK)


class AboutDialog(wx.Dialog):
    def __init__(self, parent, version="5.1"):
        super().__init__(
            parent,
            title=_("Hakkında"),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER
        )

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        title = wx.StaticText(panel, label=_("Radio Player"))
        title.SetFont(wx.Font(14, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))

        ver = wx.StaticText(panel, label=_("Sürüm: %s") % version)

        desc = wx.StaticText(
            panel,
            label=_(
                "Görme engelliler için erişilebilir radyo dinleme programı. "
                "Geliştirici Neyman Agayev. E-posta neyman.agayev@gmail.com"
            )
        )
        desc.Wrap(520)

        vbox.Add(title, 0, wx.ALL, 10)
        vbox.Add(ver, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        vbox.Add(desc, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        ok_btn = wx.Button(panel, wx.ID_OK, label=_("Tamam"))
        ok_btn.SetDefault()
        vbox.Add(ok_btn, 0, wx.ALL | wx.ALIGN_RIGHT, 10)

        panel.SetSizer(vbox)
        self.Fit()
        self.CentreOnParent()


class MenuManager:
    def __init__(self, parent):
        self.parent = parent
        self.setup_menu()

    def delayed_speak(self, message):
        def speak():
            time.sleep(0.3)
            nvda_announcer.speak_unicode(message)
        threading.Thread(target=speak, daemon=True).start()

    def setup_menu(self):
        menubar = wx.MenuBar()

        file_menu = wx.Menu()
        search_item = file_menu.Append(-1, _("İstasyon Ara\t%s") % format_hotkey(*get_hotkey('SEARCH_STATION')))
        open_url_item = file_menu.Append(-1, _("URL aç...\t%s") % format_hotkey(*get_hotkey('OPEN_URL')))
        settings_item = file_menu.Append(-1, _("Ayarlar\t%s") % format_hotkey(*get_hotkey('OPEN_SETTINGS')))
        file_menu.AppendSeparator()
        exit_item = file_menu.Append(-1, _("Çıkış\t%s") % format_hotkey(*get_hotkey('EXIT_APP')))

        record_menu = wx.Menu()
        start_stop_hotkey = format_hotkey(*get_hotkey('START_STOP_RECORD'))
        pause_resume_hotkey = format_hotkey(*get_hotkey('PAUSE_RESUME_RECORD'))
        schedule_hotkey = format_hotkey(*get_hotkey('SCHEDULE_RECORD'))

        self.start_stop_record_item = record_menu.Append(-1, _("Kaydı Başlat\t%s") % start_stop_hotkey)
        self.pause_resume_record_item = record_menu.Append(-1, _("Kaydı Duraklat\t%s") % pause_resume_hotkey)
        self.pause_resume_record_item.Enable(False)
        self.schedule_record_item = record_menu.Append(-1, _("Kayıt Zamanlayıcısı...\t%s") % schedule_hotkey)

        tools_menu = wx.Menu()
        sleep_timer_item = tools_menu.Append(-1, _("&Uyku Zamanlayıcısı...\t%s") % format_hotkey(*get_hotkey('SLEEP_TIMER')))
        equalizer_item = tools_menu.Append(-1, _("Ekolayzır...\t%s") % format_hotkey(*get_hotkey('OPEN_EQUALIZER')))
        tools_menu.AppendSeparator()
        random_station_item = tools_menu.Append(-1, _("Rastgele istasyon\t%s") % format_hotkey(*get_hotkey('RANDOM_STATION')))
        filter_item = tools_menu.Append(-1, _("Listeyi filtrele...\t%s") % format_hotkey(*get_hotkey('FILTER_STATIONS')))

        sort_menu = wx.Menu()
        sort_default_item = sort_menu.AppendRadioItem(-1, _("Varsayılan\t%s") % format_hotkey(*get_hotkey('SORT_DEFAULT')))
        sort_az_item = sort_menu.AppendRadioItem(-1, _("Ada göre (A-Z)\t%s") % format_hotkey(*get_hotkey('SORT_NAME_ASC')))
        sort_za_item = sort_menu.AppendRadioItem(-1, _("Ada göre (Z-A)\t%s") % format_hotkey(*get_hotkey('SORT_NAME_DESC')))
        sort_pop_item = sort_menu.AppendRadioItem(-1, _("Popülerliğe göre\t%s") % format_hotkey(*get_hotkey('SORT_POPULAR')))
        sort_bitrate_item = sort_menu.AppendRadioItem(-1, _("Bit hızına göre\t%s") % format_hotkey(*get_hotkey('SORT_BITRATE')))
        sort_genre_item = sort_menu.AppendRadioItem(-1, _("Türe göre\t%s") % format_hotkey(*get_hotkey('SORT_GENRE')))
        sort_country_item = sort_menu.AppendRadioItem(-1, _("Ülkeye göre\t%s") % format_hotkey(*get_hotkey('SORT_COUNTRY')))
        self.sort_menu_items = {
            'default': sort_default_item,
            'name_asc': sort_az_item,
            'name_desc': sort_za_item,
            'popular': sort_pop_item,
            'bitrate': sort_bitrate_item,
            'genre': sort_genre_item,
            'country': sort_country_item,
        }
        tools_menu.AppendSubMenu(sort_menu, _("Sıralama"))

        help_menu = wx.Menu()
        help_item = help_menu.Append(-1, _("Yardım\t%s") % format_hotkey(*get_hotkey('HELP')))
        about_item = help_menu.Append(-1, _("Hakkında\t%s") % format_hotkey(*get_hotkey('ABOUT')))
        check_updates_item = help_menu.Append(wx.ID_ANY, _("Güncellemeleri denetle"))

        menubar.Append(file_menu, _("Dosya"))
        menubar.Append(record_menu, _("Kayıt"))
        menubar.Append(tools_menu, _("A&raçlar"))
        menubar.Append(help_menu, _("Yardım"))
        self.parent.SetMenuBar(menubar)

        self.parent.Bind(wx.EVT_MENU, self.on_search, search_item)
        self.parent.Bind(wx.EVT_MENU, self.on_open_url, open_url_item)
        self.parent.Bind(wx.EVT_MENU, self.on_settings, settings_item)
        self.parent.Bind(wx.EVT_MENU, self.on_exit, exit_item)
        self.parent.Bind(wx.EVT_MENU, self.on_record_scheduler, self.schedule_record_item)
        self.parent.Bind(wx.EVT_MENU, self.on_sleep_timer, sleep_timer_item)
        self.parent.Bind(wx.EVT_MENU, self.on_equalizer, equalizer_item)
        self.parent.Bind(wx.EVT_MENU, self.on_random_station, random_station_item)
        self.parent.Bind(wx.EVT_MENU, self.on_filter_stations, filter_item)
        self.parent.Bind(wx.EVT_MENU, lambda e: self.parent.sort_stations('default'), sort_default_item)
        self.parent.Bind(wx.EVT_MENU, lambda e: self.parent.sort_stations('name_asc'), sort_az_item)
        self.parent.Bind(wx.EVT_MENU, lambda e: self.parent.sort_stations('name_desc'), sort_za_item)
        self.parent.Bind(wx.EVT_MENU, lambda e: self.parent.sort_stations('popular'), sort_pop_item)
        self.parent.Bind(wx.EVT_MENU, lambda e: self.parent.sort_stations('bitrate'), sort_bitrate_item)
        self.parent.Bind(wx.EVT_MENU, lambda e: self.parent.sort_stations('genre'), sort_genre_item)
        self.parent.Bind(wx.EVT_MENU, lambda e: self.parent.sort_stations('country'), sort_country_item)
        self.parent.Bind(wx.EVT_MENU, self.on_help, help_item)
        self.parent.Bind(wx.EVT_MENU, self.on_about, about_item)
        self.parent.Bind(wx.EVT_MENU, self.on_check_updates, check_updates_item)
        self.parent.Bind(wx.EVT_MENU, self.on_start_stop_record, self.start_stop_record_item)
        self.parent.Bind(wx.EVT_MENU, self.on_pause_resume_record, self.pause_resume_record_item)
        self.update_sort_menu_state()

    def update_sort_menu_state(self):
        if not hasattr(self, 'sort_menu_items'):
            return
        mode = getattr(self.parent, '_current_sort_mode', 'default')
        item = self.sort_menu_items.get(mode) or self.sort_menu_items.get('default')
        if item:
            item.Check(True)

    def update_record_menu_state(self):
        if not hasattr(self.parent, 'radio_recorder'):
            return

        recorder = self.parent.radio_recorder
        is_recording = recorder.is_recording
        is_paused = recorder.paused
        can_record = (
            self.parent.current_stream is not None and
            self.parent.is_playing and
            os.path.exists(recorder.ffmpeg_path)
        )

        start_stop_hotkey = format_hotkey(*get_hotkey('START_STOP_RECORD'))
        pause_resume_hotkey = format_hotkey(*get_hotkey('PAUSE_RESUME_RECORD'))

        if is_recording:
            self.start_stop_record_item.SetItemLabel(_("Kaydı Durdur\t%s") % start_stop_hotkey)
        else:
            self.start_stop_record_item.SetItemLabel(_("Kaydı Başlat\t%s") % start_stop_hotkey)

        if is_paused:
            self.pause_resume_record_item.SetItemLabel(_("Kaydı Devam Et\t%s") % pause_resume_hotkey)
        else:
            self.pause_resume_record_item.SetItemLabel(_("Kaydı Duraklat\t%s") % pause_resume_hotkey)

        self.start_stop_record_item.Enable(can_record or is_recording)
        self.pause_resume_record_item.Enable(is_recording)

    def on_search(self, event):
        dialog = SearchDialog(self.parent)
        dialog.ShowModal()
        dialog.Destroy()

    def _append_station_to_playlist(self, station, playlist_name):
        if not hasattr(self.parent, 'radio_playlists'):
            return False
        return self.parent.radio_playlists.add_station_to_playlist(playlist_name, station)

    def _create_new_playlist_and_add(self, station):
        if not hasattr(self.parent, 'radio_playlists'):
            wx.MessageBox(_("Playlist sistemi bulunamadı"), _("Hata"), wx.OK | wx.ICON_ERROR)
            return

        dlg = NewPlaylistDialog(self.parent)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            playlist_name = dlg.playlist_name.strip()
        finally:
            dlg.Destroy()

        ok = self.parent.radio_playlists.create_playlist(playlist_name)
        if not ok:
            wx.MessageBox(_("Playlist'e eklenemedi"), _("Hata"), wx.OK | wx.ICON_ERROR)
            return

        ok = self._append_station_to_playlist(station, playlist_name)
        if ok:
            self.delayed_speak(_("Playlist'e eklendi"))
        else:
            wx.MessageBox(_("Playlist'e eklenemedi"), _("Hata"), wx.OK | wx.ICON_ERROR)

    def on_open_url(self, event):
        dlg = OpenUrlDialog(self.parent)
        try:
            if dlg.ShowModal() != wx.ID_OK or not dlg.result_station:
                return

            station = dlg.result_station
            action = dlg.result_action

            if action == 'play':
                self.parent.play_station(station)

            elif action == 'favorite':
                # radio_favorites modülü zaten kendi seslendirmesini yapıyor
                self.parent.radio_favorites.add_to_favorites(station)

            elif action == 'playlist':
                if not hasattr(self.parent, 'radio_playlists'):
                    wx.MessageBox(_("Playlist sistemi bulunamadı"), _("Hata"), wx.OK | wx.ICON_ERROR)
                    return

                playlists = [p.get('name') for p in getattr(self.parent.radio_playlists, 'playlists', [])]

                choose = PlaylistSelectDialog(self.parent, playlists)
                try:
                    if choose.ShowModal() != wx.ID_OK:
                        return

                    if choose.create_new:
                        self._create_new_playlist_and_add(station)
                        return

                    playlist_name = choose.selected_playlist
                    if not playlist_name:
                        return
                finally:
                    choose.Destroy()

                ok = self._append_station_to_playlist(station, playlist_name)
                if ok:
                    self.delayed_speak(_("Playlist'e eklendi"))
                else:
                    wx.MessageBox(_("Playlist'e eklenemedi"), _("Hata"), wx.OK | wx.ICON_ERROR)
        finally:
            dlg.Destroy()

    def on_settings(self, event):
        dialog = SettingsDialog(self.parent)
        dialog.ShowModal()
        dialog.Destroy()

    def on_check_updates(self, event):
        from update_checker import check_for_updates
        check_for_updates(self.parent, include_prerelease=False, silent=False)

    def on_sleep_timer(self, event):
        dlg = SleepTimerDialog(self.parent)
        dlg.ShowModal()
        dlg.Destroy()

    def on_equalizer(self, event):
        from equalizer import QuickEqualizerDialog
        dlg = QuickEqualizerDialog(self.parent)
        dlg.ShowModal()
        dlg.Destroy()

    def on_random_station(self, event):
        if hasattr(self.parent, 'play_random_station'):
            self.parent.play_random_station()

    def on_filter_stations(self, event):
        if hasattr(self.parent, 'open_filter_dialog'):
            self.parent.open_filter_dialog()

    def on_record_scheduler(self, event):
        try:
            dlg = RecordSchedulerDialog(self.parent)
            dlg.ShowModal()
            dlg.Destroy()
        except Exception as e:
            wx.MessageBox(str(e), _("Hata"), wx.OK | wx.ICON_ERROR)

    def on_exit(self, event):
        self.parent.Close()

    def on_help(self, event):
        try:
            lang = 'en'

            if hasattr(self.parent, 'settings'):
                selected_lang = self.parent.settings.get('language', 'system')

                if selected_lang != 'system':
                    lang = selected_lang
                else:
                    try:
                        from russian_locale import get_system_language
                        system_lang = get_system_language()
                        if system_lang:
                            lang = system_lang
                    except Exception:
                        try:
                            system_locale = locale.getdefaultlocale()[0]
                            if system_locale:
                                lang = system_locale[:2].lower()
                        except Exception:
                            lang = 'en'

            if lang not in ['ru', 'tr', 'az', 'en']:
                lang = 'en'

        except Exception as e:
            print(f"Dil belirleme hatası: {e}")
            lang = 'en'

        help_files = {
            'ru': 'help_ru.html',
            'tr': 'help_tr.html',
            'az': 'help_az.html',
            'en': 'help_en.html'
        }

        help_file = help_files.get(lang, 'help_en.html')
        help_path = os.path.join('documents', help_file)

        if os.path.exists(help_path):
            webbrowser.open('file://' + os.path.abspath(help_path))
        else:
            wx.MessageBox(_("Yardım dosyası bulunamadı"), _("Hata"), wx.OK | wx.ICON_ERROR)

    def on_about(self, event):
        dlg = AboutDialog(self.parent, version="5.1")
        dlg.ShowModal()
        dlg.Destroy()

    def speak_if_nvda_available(self, message):
        try:
            nvda_announcer.speak_unicode(message)
        except Exception:
            pass

    def on_start_stop_record(self, event):
        if hasattr(self.parent, 'radio_recorder'):
            recorder = self.parent.radio_recorder
            if recorder.is_recording:
                success = recorder.stop_recording()
                if success:
                    self.delayed_speak(_("Kayıt durduruldu"))
                else:
                    nvda_announcer.announce_error(_("Kayıt durdurma hatası"))
            else:
                if not self.parent.current_stream or not self.parent.is_playing:
                    nvda_announcer.announce_error(_("Kayıt için önce bir istasyon başlatın"))
                    return

                if not os.path.exists(recorder.ffmpeg_path):
                    nvda_announcer.announce_error(_("FFmpeg bulunamadı"))
                    return

                success = recorder.start_recording()
                if success:
                    self.delayed_speak(_("Kayıt başlatıldı"))
                else:
                    nvda_announcer.announce_error(_("Kayıt başlatma hatası"))

            self.update_record_menu_state()

    def on_pause_resume_record(self, event):
        if hasattr(self.parent, 'radio_recorder'):
            recorder = self.parent.radio_recorder
            if not recorder.is_recording:
                nvda_announcer.announce_error(_("Kayıt yapılmıyor"))
                return

            was_paused = recorder.paused
            success = recorder.pause_recording()

            if success:
                if was_paused:
                    self.delayed_speak(_("Kayıt devam ettiriliyor"))
                else:
                    self.delayed_speak(_("Kayıt duraklatıldı"))
            else:
                nvda_announcer.announce_error(_("Duraklama/devam ettirme hatası"))

            self.update_record_menu_state()
