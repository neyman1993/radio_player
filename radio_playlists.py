import os
import sys
import wx
from nvda_announcer import nvda_announcer
from russian_locale import _
from app_logger import get_logger

logger = get_logger('radio_player.playlists')


class RadioPlaylists:
    def __init__(self, parent):
        self.parent = parent
        self.playlists = []
        self.playlist_root = None

    def get_base_path(self):
        if getattr(sys, 'frozen', False):
            return os.path.dirname(sys.executable)
        return os.path.dirname(os.path.abspath(__file__))

    def get_playlist_dir(self):
        base_path = self.get_base_path()
        return os.path.join(base_path, 'playlist')

    def has_valid_playlists(self):
        playlist_dir = self.get_playlist_dir()
        if not os.path.exists(playlist_dir) or not os.path.isdir(playlist_dir):
            return False
        return any(file.endswith('.m3u') for file in os.listdir(playlist_dir))

    def parse_m3u(self, file_path):
        stations = []
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()

            current_station = {}
            for line in lines:
                line = line.strip()
                if not line or line.startswith('#EXTM3U'):
                    continue

                if line.startswith('#EXTINF:'):
                    info = line.split(',', 1)
                    if len(info) > 1:
                        current_station = {'name': info[1].strip()}
                elif not line.startswith('#'):
                    if current_station:
                        current_station['url_resolved'] = line
                        current_station['url'] = line
                        current_station['stationuuid'] = f"playlist_{hash(line)}"
                        stations.append(current_station.copy())
                        current_station = {}
                    else:
                        stations.append({
                            'name': os.path.basename(line),
                            'url_resolved': line,
                            'url': line,
                            'stationuuid': f"playlist_{hash(line)}"
                        })
        except Exception as e:
            nvda_announcer.announce_error(_("M3U dosyası okuma hatası: {error}").format(error=str(e)))

        return stations

    def load_playlists(self):
        try:
            self.playlists = []
            playlist_dir = self.get_playlist_dir()
            if not os.path.isdir(playlist_dir):
                return

            if self.playlist_root:
                child, cookie = self.parent.tree.GetFirstChild(self.playlist_root)
                to_delete = []
                while child.IsOk():
                    to_delete.append(child)
                    child, cookie = self.parent.tree.GetNextChild(self.playlist_root, cookie)
                for item in to_delete:
                    self.parent.tree.Delete(item)

            for file in os.listdir(playlist_dir):
                if file.endswith('.m3u'):
                    file_path = os.path.join(playlist_dir, file)
                    playlist_name = os.path.splitext(file)[0]
                    stations = self.parse_m3u(file_path)
                    self.playlists.append({
                        'name': playlist_name,
                        'stations': stations
                    })
                    if not self.playlist_root:
                        self.playlist_root = self.parent.tree.AppendItem(self.parent.root, _("Benim İstasyonlarım"))
                    self.parent.tree.AppendItem(self.playlist_root, playlist_name)

            if not self.playlists and self.playlist_root:
                self.parent.tree.Delete(self.playlist_root)
                self.playlist_root = None

            logger.info('Loaded %d playlists from %s', len(self.playlists), playlist_dir)

        except Exception as e:
            logger.exception('Error loading playlists')
            nvda_announcer.announce_error(_("Playlist yükleme hatası: {error}").format(error=str(e)))

    def get_playlist_stations(self, playlist_name):
        for playlist in self.playlists:
            if playlist['name'] == playlist_name:
                return playlist['stations']
        return []

    def _save_playlist_to_file(self, playlist_name, stations):
        try:
            playlist_dir = self.get_playlist_dir()
            os.makedirs(playlist_dir, exist_ok=True)
            file_path = os.path.join(playlist_dir, f"{playlist_name}.m3u")

            with open(file_path, 'w', encoding='utf-8') as f:
                f.write("#EXTM3U\n")
                for station in stations:
                    name = station.get('name', 'Unknown')
                    url = station.get('url_resolved') or station.get('url')
                    if not url:
                        continue
                    f.write(f"#EXTINF:-1,{name}\n")
                    f.write(f"{url}\n")
            return True
        except Exception as e:
            nvda_announcer.announce_error(_("Dosya kaydetme hatası: {error}").format(error=str(e)))
            return False

    def update_playlist_stations(self, playlist_name, stations):
        for playlist in self.playlists:
            if playlist['name'] == playlist_name:
                playlist['stations'] = list(stations)
                success = self._save_playlist_to_file(playlist_name, stations)
                if success:
                    tree_selection = self.parent.tree.GetSelection()
                    if tree_selection and tree_selection.IsOk():
                        if self.parent.tree.GetItemText(tree_selection) == playlist_name:
                            self.parent.stations = list(stations)
                            self.parent.display_stations_in_list(self.parent.stations)
                return success
        return False

    def create_playlist(self, playlist_name):
        try:
            playlist_name = (playlist_name or "").strip()
            if not playlist_name:
                return False

            playlist_dir = self.get_playlist_dir()
            os.makedirs(playlist_dir, exist_ok=True)

            file_path = os.path.join(playlist_dir, f"{playlist_name}.m3u")
            if not os.path.exists(file_path):
                with open(file_path, 'w', encoding='utf-8') as f:
                    f.write("#EXTM3U\n")

            if not any(p['name'] == playlist_name for p in self.playlists):
                self.playlists.append({
                    'name': playlist_name,
                    'stations': []
                })

            if not self.playlist_root:
                self.playlist_root = self.parent.tree.AppendItem(self.parent.root, _("Benim İstasyonlarım"))

            exists_in_tree = False
            child, cookie = self.parent.tree.GetFirstChild(self.playlist_root)
            while child.IsOk():
                if self.parent.tree.GetItemText(child) == playlist_name:
                    exists_in_tree = True
                    break
                child, cookie = self.parent.tree.GetNextChild(self.playlist_root, cookie)

            if not exists_in_tree:
                self.parent.tree.AppendItem(self.playlist_root, playlist_name)

            return True
        except Exception as e:
            nvda_announcer.announce_error(_("Dosya kaydetme hatası: {error}").format(error=str(e)))
            return False

    def add_station_to_playlist(self, playlist_name, station):
        stations = list(self.get_playlist_stations(playlist_name) or [])
        url = station.get('url_resolved') or station.get('url')
        if any((s.get('url_resolved') or s.get('url')) == url for s in stations):
            return True
        stations.append(dict(station))
        return self.update_playlist_stations(playlist_name, stations)

    def remove_station_from_playlist(self, playlist_name, index):
        stations = list(self.get_playlist_stations(playlist_name) or [])
        if index < 0 or index >= len(stations):
            return False
        del stations[index]
        return self.update_playlist_stations(playlist_name, stations)
