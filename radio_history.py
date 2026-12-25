import os
import json
import pickle
import wx

try:
    from russian_locale import _
except ImportError:
    def _(text):
        return text


class RadioHistory:
    def __init__(self, parent):
        self.parent = parent
        self.history_file = os.path.join(parent.current_dir, "history.json")
        self.legacy_history_file = os.path.join(parent.current_dir, "history.pkl")
        self.history_root = None
        self.history = self.load_history()

    def load_history(self):
        try:
            if os.path.exists(self.history_file):
                with open(self.history_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        return data
            elif os.path.exists(self.legacy_history_file):
                with open(self.legacy_history_file, "rb") as f:
                    data = pickle.load(f)
                    if isinstance(data, list):
                        self.history = data
                        self.save_history()
                        try:
                            os.remove(self.legacy_history_file)
                        except Exception:
                            pass
                        return data
        except Exception:
            pass
        return []

    def save_history(self):
        try:
            tmp_file = self.history_file + ".tmp"
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(self.history, f, ensure_ascii=False, indent=2)
            os.replace(tmp_file, self.history_file)
        except Exception as e:
            try:
                from nvda_announcer import nvda_announcer
                nvda_announcer.announce_error(_("Dinleme geçmişi kaydedilemedi: {error}").format(error=str(e)))
            except Exception:
                pass

    def get_limit(self):
        value = self.parent.settings.get("history_limit", "50")
        if value == "unlimited":
            return None
        try:
            return int(value)
        except Exception:
            return 50

    def add_station(self, station):
        if not self.parent.settings.get("history_enabled", False):
            return
        if not isinstance(station, dict):
            return

        station_url = station.get("url_resolved") or station.get("url")
        if not station_url:
            return

        new_history = []
        for item in self.history:
            item_url = item.get("url_resolved") or item.get("url")
            if item_url != station_url:
                new_history.append(item)

        clean_station = dict(station)
        new_history.insert(0, clean_station)

        limit = self.get_limit()
        if limit is not None:
            new_history = new_history[:limit]

        self.history = new_history
        self.save_history()

        if self.history_root and self.history_root.IsOk():
            current_item = self.parent.tree.GetSelection()
            if current_item and current_item.IsOk() and current_item == self.history_root:
                wx.CallAfter(self.parent.display_stations_in_list, self.history)

    def ensure_tree_item(self):
        enabled = self.parent.settings.get("history_enabled", False)

        if enabled:
            if not self.history_root or not self.history_root.IsOk():
                self.history_root = self.parent.tree.AppendItem(
                    self.parent.root, _("Son dinlenenler")
                )
                self.parent.tree.Expand(self.parent.root)
        else:
            if self.history_root and self.history_root.IsOk():
                try:
                    self.parent.tree.Delete(self.history_root)
                except Exception:
                    pass
                self.history_root = None

    def show_history(self):
        self.parent.display_stations_in_list(self.history)

    def clear_history(self):
        self.history = []
        self.save_history()
        if self.history_root and self.history_root.IsOk():
            current_item = self.parent.tree.GetSelection()
            if current_item and current_item.IsOk() and current_item == self.history_root:
                self.parent.display_stations_in_list([])
