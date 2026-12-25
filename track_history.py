import json
import os
from datetime import datetime
import wx

try:
    from russian_locale import _
except ImportError:
    def _(text):
        return text


class TrackHistoryManager:
    """Manages played track history (disabled by default)."""

    def __init__(self, parent):
        self.parent = parent
        self.history_file = os.path.join(parent.current_dir, "track_history.json")
        self.track_history_root = None
        self.tracks = self.load_history()

    def load_history(self):
        try:
            if os.path.exists(self.history_file):
                with open(self.history_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        return data
        except Exception:
            pass
        return []

    def save_history(self):
        try:
            tmp_file = self.history_file + ".tmp"
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(self.tracks, f, ensure_ascii=False, indent=2)
            os.replace(tmp_file, self.history_file)
        except Exception:
            pass

    def get_limit(self):
        value = self.parent.settings.get("track_history_limit", "50")
        if value == "unlimited":
            return None
        try:
            return int(value)
        except Exception:
            return 50

    def add_track(self, station, track_title):
        if not self.parent.settings.get("track_history_enabled", False):
            return
        if not isinstance(station, dict):
            return
        title = (track_title or "").strip()
        if not title:
            return

        station_name = (station.get("name") or _("Bilinmeyen istasyon")).strip()
        station_url = station.get("url_resolved") or station.get("url") or ""

        if self.tracks:
            latest = self.tracks[0]
            if (
                latest.get("track_title", "").lower() == title.lower()
                and (latest.get("url_resolved") or latest.get("url") or latest.get("station_name", "").lower()) == (station_url or station_name.lower())
            ):
                return

        self.tracks = [
            item for item in self.tracks
            if not (
                item.get("track_title", "").lower() == title.lower()
                and (item.get("url_resolved") or item.get("url") or item.get("station_name", "").lower()) == (station_url or station_name.lower())
            )
        ]

        played_at = datetime.now().strftime("%Y-%m-%d %H:%M")
        entry = {
            "name": f"{title} — {station_name} ({played_at})",
            "track_title": title,
            "station_name": station_name,
            "played_at": played_at,
            "url": station_url,
            "url_resolved": station_url,
            "country": station.get("country", ""),
            "tags": station.get("tags", ""),
            "stationuuid": station.get("stationuuid", ""),
        }

        self.tracks.insert(0, entry)
        limit = self.get_limit()
        if limit is not None:
            self.tracks = self.tracks[:limit]
        self.save_history()

        if self.track_history_root and self.track_history_root.IsOk():
            current_item = self.parent.tree.GetSelection()
            if current_item and current_item.IsOk() and current_item == self.track_history_root:
                wx.CallAfter(self.parent.display_stations_in_list, self.tracks)

    def ensure_tree_item(self):
        enabled = self.parent.settings.get("track_history_enabled", False)
        if enabled:
            if not self.track_history_root or not self.track_history_root.IsOk():
                self.track_history_root = self.parent.tree.AppendItem(
                    self.parent.root, _("Parça geçmişi")
                )
                self.parent.tree.Expand(self.parent.root)
        else:
            if self.track_history_root and self.track_history_root.IsOk():
                try:
                    self.parent.tree.Delete(self.track_history_root)
                except Exception:
                    pass
            self.track_history_root = None

    def show_history(self):
        self.parent.display_stations_in_list(self.tracks)
