import os
import json
import time
import threading

import wx
import requests

try:
    from russian_locale import _
except ImportError:
    def _(text):
        return text

from station_deduplicator import StationDeduplicator


API_SERVERS = [
    "all.api.radio-browser.info",
    "de2.api.radio-browser.info",
    "de1.api.radio-browser.info",
    "nl1.api.radio-browser.info",
    "at1.api.radio-browser.info",
    "fi1.api.radio-browser.info",
]

USER_AGENT = "Radio Player Local Database/1.0"
DATABASE_FILE_NAME = "radio_database.json"
DATABASE_VERSION = 1


class RadioDatabaseManager:
    def __init__(self, parent):
        self.parent = parent
        self.current_dir = getattr(parent, "current_dir", os.path.dirname(os.path.abspath(__file__)))
        self.database_file = os.path.join(self.current_dir, DATABASE_FILE_NAME)
        self._database = None
        self._cancel_requested = False

    def is_enabled(self):
        return bool(getattr(self.parent, "settings", {}).get("local_database_enabled", False))

    def has_database(self):
        return os.path.exists(self.database_file)

    def unload(self):
        self._database = None

    def cancel_download(self):
        self._cancel_requested = True

    def load_database(self):
        if self._database is not None:
            return self._database
        if not self.has_database():
            return None
        with open(self.database_file, "r", encoding="utf-8") as f:
            self._database = json.load(f)
        return self._database

    def ensure_database(self, parent_window=None):
        if not self.is_enabled():
            return False
        if self.has_database():
            try:
                self.load_database()
                return True
            except Exception:
                self._database = None
        dlg = RadioDatabaseUpdateDialog(parent_window or self.parent, self, auto_start=True)
        dlg.ShowModal()
        dlg.Destroy()
        return self.has_database()

    def show_update_dialog(self, parent_window=None):
        dlg = RadioDatabaseUpdateDialog(parent_window or self.parent, self, auto_start=True)
        dlg.ShowModal()
        dlg.Destroy()
        return self.has_database()

    def get_stations(self):
        data = self.load_database()
        if not data:
            return []
        stations = data.get("stations", [])
        if isinstance(stations, list):
            return stations
        return []

    def get_stats_text(self):
        data = self.load_database()
        if not data:
            return _("Yerel veritabanı bulunamadı")
        stats = data.get("stats", {})
        return _("İstasyon: {stations}, ülke: {countries}, tür: {genres}").format(
            stations=stats.get("stations", len(data.get("stations", []))),
            countries=stats.get("countries", len(data.get("countries", []))),
            genres=stats.get("genres", len(data.get("genres", []))),
        )

    def get_countries(self):
        data = self.load_database()
        if not data:
            return []
        countries = data.get("countries")
        if isinstance(countries, list):
            return countries
        return self._build_countries(
            self.get_stations(),
            remove_duplicates=self._should_remove_duplicates()
        )

    def get_genre_count(self, genre):
        genre = (genre or "").strip().lower()
        if not genre:
            return 0
        stations = []
        for station in self.get_stations():
            tags = self._split_tags(station.get("tags", ""))
            if genre in tags:
                stations.append(station)
        stations = self._deduplicate_if_needed(stations)
        return len(stations)

    def get_stations_by_country(self, country_name):
        target = (country_name or "").strip().lower()
        stations = [
            station for station in self.get_stations()
            if (station.get("country") or "").strip().lower() == target
        ]
        return self._deduplicate_if_needed(stations)

    def get_stations_by_genre(self, genre):
        target = (genre or "").strip().lower()
        result = []
        for station in self.get_stations():
            if target in self._split_tags(station.get("tags", "")):
                result.append(station)
        return self._deduplicate_if_needed(result)

    def get_popular_stations(self, limit=100):
        stations = self._deduplicate_if_needed(list(self.get_stations()))

        def score(st):
            total = 0
            for key in ("clickcount", "votes", "clicktrend"):
                try:
                    total += int(st.get(key, 0) or 0)
                except Exception:
                    pass
            return total

        stations.sort(key=score, reverse=True)
        return stations[:limit]

    def search_stations(self, search_type, text, limit=None, offset=0):
        query = (text or "").strip().lower()
        if not query:
            return []

        result = []
        for station in self.get_stations():
            if search_type == "country":
                value = station.get("country", "")
            elif search_type == "tag":
                value = station.get("tags", "")
            else:
                value = station.get("name", "")

            if query in str(value).lower():
                result.append(station)

        result = self._deduplicate_if_needed(result)

        if limit is None:
            return result
        return result[offset:offset + limit]

    def build_database(self, log_callback=None, remove_duplicates=False):
        self._cancel_requested = False

        def log(message):
            if log_callback:
                log_callback(message)

        log(_("Radio Browser sunucusuna bağlanılıyor..."))

        raw_stations = []
        last_error = None
        headers = {"User-Agent": USER_AGENT}
        page_limit = 1000
        offset = 0
        active_server_index = 0

        # Скачиваем постранично.
        # При нормальном соединении держимся за один рабочий сервер.
        # На другой сервер переключаемся только если текущий реально не смог отдать страницу.
        while True:
            if self._cancel_requested:
                raise Exception(_("İşlem kullanıcı tarafından iptal edildi."))

            page = None
            switched_server = False

            for server_shift in range(len(API_SERVERS)):
                server_index = (active_server_index + server_shift) % len(API_SERVERS)
                server = API_SERVERS[server_index]
                url = f"https://{server}/json/stations"
                params = {
                    "hidebroken": "true",
                    "limit": page_limit,
                    "offset": offset,
                }

                for attempt in range(3):
                    if self._cancel_requested:
                        raise Exception(_("İşlem kullanıcı tarafından iptal edildi."))

                    try:
                        response = requests.get(
                            url,
                            headers=headers,
                            params=params,
                            verify=False,
                            timeout=120
                        )

                        if response.status_code != 200:
                            last_error = f"HTTP {response.status_code}"
                            time.sleep(1)
                            continue

                        candidate = response.json()
                        if not isinstance(candidate, list):
                            last_error = _("Sunucudan geçersiz cevap alındı")
                            time.sleep(1)
                            continue

                        page = candidate
                        active_server_index = server_index
                        break

                    except Exception as e:
                        last_error = str(e)
                        time.sleep(1)

                if page is not None:
                    break

                switched_server = True

            if page is None:
                raise Exception(_("Veritabanı indirilemedi: {error}").format(error=last_error or "unknown"))

            if switched_server:
                log(_("Bağlantı hatası, başka sunucu ile devam edildi."))

            if not page:
                break

            raw_stations.extend(page)
            log(_("Alınan istasyon sayısı: {count}").format(count=len(raw_stations)))

            if len(page) < page_limit:
                break

            offset += page_limit
            time.sleep(0.3)

        if not raw_stations:
            raise Exception(_("Veritabanı indirilemedi: {error}").format(error=last_error or "unknown"))

        log(_("Sunucudan toplam alınan istasyon sayısı: {count}").format(count=len(raw_stations)))

        stations = self._normalize_stations(raw_stations)
        log(_("Geçerli istasyon sayısı: {count}").format(count=len(stations)))

        if remove_duplicates:
            log(_("Tekrarlanan istasyonları gizle: açık"))
            log(_("Tekrarlar ülke, tür ve arama sonuçlarında ayrı ayrı gizlenecek."))
        else:
            log(_("Tekrarlanan istasyonları gizle: kapalı"))

        countries = self._build_countries(stations, remove_duplicates=remove_duplicates)
        genres = self._build_genres(stations, remove_duplicates=remove_duplicates)

        log(_("Bulunan ülke sayısı: {count}").format(count=len(countries)))
        log(_("Bulunan tür sayısı: {count}").format(count=len(genres)))

        data = {
            "version": DATABASE_VERSION,
            "created_at": int(time.time()),
            "source": "radio-browser.info",
            "stations": stations,
            "countries": countries,
            "genres": genres,
            "stats": {
                "stations": len(stations),
                "countries": len(countries),
                "genres": len(genres),
                "remove_duplicates": bool(remove_duplicates),
            }
        }

        tmp_file = self.database_file + ".tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, self.database_file)
        self._database = data

        log(_("Veritabanı kaydedildi: {file}").format(file=self.database_file))
        log(_("Bitti."))
        return data

    def _normalize_stations(self, raw_stations):
        stations = []
        if not isinstance(raw_stations, list):
            return stations
        for station in raw_stations:
            if not isinstance(station, dict):
                continue
            url = station.get("url_resolved") or station.get("url")
            name = (station.get("name") or "").strip()
            if not url or not name:
                continue
            item = dict(station)
            item["name"] = name
            item["url_resolved"] = url
            item["country"] = item.get("country") or ""
            item["tags"] = item.get("tags") or ""
            stations.append(item)
        return stations

    def _should_remove_duplicates(self):
        return bool(getattr(self.parent, "settings", {}).get("remove_duplicates", False))

    def _deduplicate(self, stations):
        deduplicator = StationDeduplicator()
        return deduplicator.remove_duplicates(stations)

    def _deduplicate_if_needed(self, stations):
        if self._should_remove_duplicates():
            return self._deduplicate(stations)
        return stations

    def _build_countries(self, stations, remove_duplicates=False):
        grouped = {}
        for station in stations:
            country = (station.get("country") or "").strip()
            if country:
                grouped.setdefault(country, []).append(station)

        result = []
        for country, items in grouped.items():
            if remove_duplicates:
                items = self._deduplicate(items)
            result.append({"name": country, "stationcount": len(items)})

        return sorted(result, key=lambda x: x["name"].lower())

    def _build_genres(self, stations, remove_duplicates=False):
        grouped = {}
        for station in stations:
            for tag in self._split_tags(station.get("tags", "")):
                grouped.setdefault(tag, []).append(station)

        result = []
        for tag, items in grouped.items():
            if remove_duplicates:
                items = self._deduplicate(items)
            result.append({"name": tag, "stationcount": len(items)})

        return sorted(result, key=lambda x: x["name"].lower())

    def _split_tags(self, tags):
        if not tags:
            return []
        return [tag.strip().lower() for tag in str(tags).split(",") if tag.strip()]


class RadioDatabaseUpdateDialog(wx.Dialog):
    def __init__(self, parent, manager, auto_start=True):
        super().__init__(parent, title=_("Yerel veritabanı"), size=(700, 500))
        self.manager = manager
        self.started = False
        self.finished = False
        self.cancel_requested = False

        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self.log_ctrl = wx.TextCtrl(
            panel,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2
        )

        button_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.cancel_button = wx.Button(panel, wx.ID_CANCEL, _("İptal"))
        self.close_button = wx.Button(panel, wx.ID_CLOSE, _("Kapat"))
        self.close_button.Disable()

        button_sizer.AddStretchSpacer()
        button_sizer.Add(self.cancel_button, 0, wx.ALL, 5)
        button_sizer.Add(self.close_button, 0, wx.ALL, 5)

        sizer.Add(self.log_ctrl, 1, wx.EXPAND | wx.ALL, 5)
        sizer.Add(button_sizer, 0, wx.EXPAND | wx.ALL, 5)
        panel.SetSizer(sizer)

        self.cancel_button.Bind(wx.EVT_BUTTON, self.on_cancel)
        self.close_button.Bind(wx.EVT_BUTTON, self.on_close)
        self.Bind(wx.EVT_CLOSE, self.on_window_close)

        if auto_start:
            wx.CallAfter(self.start)

    def append_log(self, message):
        self.log_ctrl.AppendText(str(message) + "\n")

    def start(self):
        if self.started:
            return
        self.started = True
        self.append_log(_("Yerel veritabanı hazırlanıyor..."))
        remove_duplicates = bool(getattr(self.manager.parent, "settings", {}).get("remove_duplicates", False))
        thread = threading.Thread(target=self.worker, args=(remove_duplicates,), daemon=True)
        thread.start()

    def worker(self, remove_duplicates):
        try:
            self.manager.build_database(
                log_callback=lambda msg: wx.CallAfter(self.append_log, msg),
                remove_duplicates=remove_duplicates
            )
            wx.CallAfter(self.finish, True)
        except Exception as e:
            wx.CallAfter(self.append_log, _("Hata: {error}").format(error=str(e)))
            wx.CallAfter(self.finish, False)

    def finish(self, success):
        self.finished = True
        self.cancel_button.Disable()
        if success:
            self.append_log(_("Yerel veritabanı kullanıma hazır."))
        else:
            if self.cancel_requested:
                self.append_log(_("İşlem kullanıcı tarafından iptal edildi."))
            else:
                self.append_log(_("Yerel veritabanı güncellenemedi. Eski veritabanı varsa kullanılmaya devam eder."))
        self.close_button.Enable()
        self.close_button.SetFocus()

    def on_cancel(self, event):
        if self.finished:
            self.EndModal(wx.ID_CANCEL)
            return
        self.cancel_requested = True
        self.manager.cancel_download()
        self.cancel_button.Disable()
        self.append_log(_("İptal ediliyor..."))

    def on_close(self, event):
        self.EndModal(wx.ID_OK)

    def on_window_close(self, event):
        if self.finished:
            self.EndModal(wx.ID_OK)
        else:
            self.append_log(_("İşlem devam ediyor, lütfen bitmesini bekleyin."))
