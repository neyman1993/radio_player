import wx
import os
import sys
import json
import pickle

# Çeviri fonksiyonu
try:
    from russian_locale import _
except ImportError:
    def _(text):
        return text

try:
    from nvda_announcer import nvda_announcer
except ImportError:
    nvda_announcer = None

DEFAULT_HOTKEYS = {
    "main_window": {
        "title": _("Ana pencere kısayolları"),
        "keys": {
            "MAIN_PLAY_PAUSE": {"desc": _("Oynat/Duraklat"), "mod": wx.ACCEL_CTRL, "key": wx.WXK_SPACE},
            "MAIN_PREV": {"desc": _("Önceki istasyon"), "mod": wx.ACCEL_CTRL, "key": wx.WXK_LEFT},
            "MAIN_NEXT": {"desc": _("Sonraki istasyon"), "mod": wx.ACCEL_CTRL, "key": wx.WXK_RIGHT},
            "MAIN_VOL_UP": {"desc": _("Sesi artır"), "mod": wx.ACCEL_CTRL, "key": wx.WXK_UP},
            "MAIN_VOL_DOWN": {"desc": _("Sesi azalt"), "mod": wx.ACCEL_CTRL, "key": wx.WXK_DOWN},
            "FILTER_STATIONS": {"desc": _("İstasyon listesini filtrele"), "mod": wx.ACCEL_CTRL | wx.ACCEL_SHIFT, "key": ord('F')},
            "RANDOM_STATION": {"desc": _("Rastgele istasyon (dünya turu)"), "mod": 0, "key": wx.WXK_F5},
        }
    },
    "favorites_menu": {
        "title": _("içerik menü öğeleri"),
        "keys": {
            "COPY_SONG": {"desc": _("Şarkı adını kopyala"), "mod": wx.ACCEL_CTRL, "key": ord('T')},
            "STATION_INFO": {"desc": _("İstasyon bilgisi"), "mod": wx.ACCEL_CTRL, "key": ord('I')},
            "TOGGLE_FAVORITE": {"desc": _("Favorilere ekle/kaldır"), "mod": wx.ACCEL_CTRL, "key": ord('F')},
            "COPY_STREAM_URL": {"desc": _("Yayın URL'sini kopyala"), "mod": wx.ACCEL_CTRL, "key": ord('U')},
            "MARK_FOR_MOVE": {"desc": _("Taşımak için işaretle"), "mod": wx.ACCEL_ALT, "key": ord('X')},
            "PASTE_STATION": {"desc": _("İstasyonu yapıştır"), "mod": wx.ACCEL_ALT, "key": ord('V')},
            "CANCEL_MOVE": {"desc": _("Taşımayı iptal et"), "mod": wx.ACCEL_ALT, "key": ord('Z')},
            "EDIT_STATION": {"desc": _("İstasyonu düzenle"), "mod": wx.ACCEL_CTRL, "key": ord('E')},
            "REMOVE_FROM_PLAYLIST": {    "desc": _("Playlist'ten sil"),    "mod": 0,    "key": wx.WXK_DELETE},
        }
    },
    "alt_menu": {
        "title": _("Ana Menü Kısayolları"),
        "keys": {
            "SEARCH_STATION": {"desc": _("İstasyon ara"), "mod": 0, "key": wx.WXK_F3},
            "OPEN_URL": {"desc": _("URL aç"), "mod": wx.ACCEL_ALT, "key": ord('U')},
            "OPEN_SETTINGS": {"desc": _("Ayarlar"), "mod": 0, "key": wx.WXK_F4},
            "EXIT_APP": {"desc": _("Çıkış"), "mod": wx.ACCEL_ALT, "key": wx.WXK_F4},
            "START_STOP_RECORD": {"desc": _("Kaydı başlat/durdur"), "mod": wx.ACCEL_CTRL, "key": ord('R')},
            "PAUSE_RESUME_RECORD": {"desc": _("Kaydı duraklat/devam ettir"), "mod": wx.ACCEL_CTRL | wx.ACCEL_SHIFT, "key": ord('R')},
            "HELP": {"desc": _("Yardım"), "mod": 0, "key": wx.WXK_F1},
            "ABOUT": {"desc": _("Hakkında"), "mod": wx.ACCEL_CTRL, "key": wx.WXK_F1},
            "SLEEP_TIMER": {"desc": _("Uyku Zamanlayıcısı"), "mod": wx.ACCEL_ALT, "key": ord('T')},
            "SCHEDULE_RECORD": {"desc": _("Kayıt Zamanlayıcısı"), "mod": wx.ACCEL_ALT | wx.ACCEL_SHIFT, "key": ord('R')},
            "OPEN_EQUALIZER": {"desc": _("Ekolayzır"), "mod": wx.ACCEL_CTRL | wx.ACCEL_SHIFT, "key": ord('E')},
            "SORT_DEFAULT": {"desc": _("Sıralama: Varsayılan"), "mod": wx.ACCEL_CTRL, "key": ord('1')},
            "SORT_NAME_ASC": {"desc": _("Sıralama: Ada göre (A-Z)"), "mod": wx.ACCEL_CTRL, "key": ord('2')},
            "SORT_NAME_DESC": {"desc": _("Sıralama: Ada göre (Z-A)"), "mod": wx.ACCEL_CTRL, "key": ord('3')},
            "SORT_POPULAR": {"desc": _("Sıralama: Popülerliğe göre"), "mod": wx.ACCEL_CTRL, "key": ord('4')},
            "SORT_BITRATE": {"desc": _("Sıralama: Bit hızına göre"), "mod": wx.ACCEL_CTRL, "key": ord('5')},
            "SORT_GENRE": {"desc": _("Sıralama: Türe göre"), "mod": wx.ACCEL_CTRL, "key": ord('6')},
            "SORT_COUNTRY": {"desc": _("Sıralama: Ülkeye göre"), "mod": wx.ACCEL_CTRL, "key": ord('7')},
        }
    },
    "global": {
        "title": _("Global kısayol tuşları"),
        "keys": {
            "GLOBAL_TOGGLE_WINDOW": {"desc": _("Pencereyi göster/gizle"), "mod": wx.MOD_CONTROL | wx.MOD_SHIFT, "key": ord('T')},
            "GLOBAL_PLAY_PAUSE": {"desc": _("Oynat/Duraklat"), "mod": wx.MOD_CONTROL | wx.MOD_SHIFT, "key": wx.WXK_SPACE},
            "GLOBAL_NEXT": {"desc": _("Sonraki istasyon"), "mod": wx.MOD_ALT | wx.MOD_SHIFT, "key": wx.WXK_RIGHT},
            "GLOBAL_PREV": {"desc": _("Önceki istasyon"), "mod": wx.MOD_ALT | wx.MOD_SHIFT, "key": wx.WXK_LEFT},
            "GLOBAL_VOL_UP": {"desc": _("Sesi artır"), "mod": wx.MOD_ALT | wx.MOD_SHIFT, "key": wx.WXK_UP},
            "GLOBAL_VOL_DOWN": {"desc": _("Sesi azalt"), "mod": wx.MOD_ALT | wx.MOD_SHIFT, "key": wx.WXK_DOWN},
        }
    }
}

_hotkey_cache = None

def get_hotkey(key_id):
    global _hotkey_cache
    if _hotkey_cache is None:
        defaults = {}
        for category in DEFAULT_HOTKEYS.values():
            for k_id, data in category['keys'].items():
                defaults[k_id] = (data['mod'], data['key'])
        try:
            base_dir = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
            json_file = os.path.join(base_dir, "settings.json")
            pkl_file = os.path.join(base_dir, "settings.pkl")
            all_settings = None
            if os.path.exists(json_file):
                with open(json_file, 'r', encoding='utf-8') as f:
                    all_settings = json.load(f)
            elif os.path.exists(pkl_file):
                with open(pkl_file, 'rb') as f:
                    all_settings = pickle.load(f)
            if isinstance(all_settings, dict):
                saved_hotkeys = all_settings.get('hotkeys', {})
                for k_id, pair in saved_hotkeys.items():
                    if isinstance(pair, (list, tuple)) and len(pair) == 2:
                        defaults[k_id] = (int(pair[0]), int(pair[1]))
        except Exception as e:
            print(f"Hotkey load error: {e}")
        _hotkey_cache = defaults
    return _hotkey_cache.get(key_id, (0, 0))

def update_hotkey_cache(new_hotkeys):
    global _hotkey_cache
    if _hotkey_cache is not None:
        _hotkey_cache.update(new_hotkeys)
    else:
        reload_hotkeys()
        if _hotkey_cache:
             _hotkey_cache.update(new_hotkeys)

def reload_hotkeys():
    global _hotkey_cache
    _hotkey_cache = None
    get_hotkey("DUMMY")

# --- КАРТА ВИРТУАЛЬНЫХ КЛАВИШ ДЛЯ ГЛОБАЛЬНЫХ И ЛОКАЛЬНЫХ ХОТКЕЕВ ---
KEY_MAP = {
    wx.WXK_BACK: "Backspace",
    wx.WXK_TAB: "Tab",
    wx.WXK_RETURN: "Enter",
    wx.WXK_ESCAPE: "Esc",
    wx.WXK_SPACE: "Space",
    wx.WXK_DELETE: "Delete",
    wx.WXK_SHIFT: "Shift",
    wx.WXK_ALT: "Alt",
    wx.WXK_CONTROL: "Ctrl",
    wx.WXK_LEFT: "Left",
    wx.WXK_UP: "Up",
    wx.WXK_RIGHT: "Right",
    wx.WXK_DOWN: "Down",
    wx.WXK_INSERT: "Insert",
    wx.WXK_PAGEUP: "PageUp",
    wx.WXK_PAGEDOWN: "PageDown",
    # Специальные символы (Коды Windows Virtual Keys для стабильной работы GLOBAL hotkeys)
    186: ";",
    187: "=",
    188: ",",
    189: "-",
    190: ".",
    191: "/",
    192: "`",
    219: "[",
    220: "\\",
    221: "]",
    222: "'",
    # Обычные коды (для совместимости)
    ord(';'): ";", ord('='): "=", ord(','): ",", ord('-'): "-",
    ord('.'): ".", ord('/'): "/", ord('`'): "`", ord('['): "[",
    ord('\\'): "\\", ord(']'): "]", ord("'"): "'",
}

# Добавляем цифры и буквы
for i in range(48, 58): KEY_MAP[i] = chr(i)
for i in range(65, 91): KEY_MAP[i] = chr(i)
# Добавляем F-клавиши
for i in range(1, 25):
    KEY_MAP[getattr(wx, f'WXK_F{i}')] = f'F{i}'

def format_hotkey(mod, key):
    if not mod and not key:
        return _("Atanmamış")
    parts = []
    
    # Модификаторы для отображения
    # В Windows для RegisterHotKey и AcceleratorTable значения Ctrl/Alt обычно совпадают или маппятся
    if mod & (wx.MOD_CONTROL | wx.ACCEL_CTRL): parts.append("Ctrl")
    if mod & (wx.MOD_ALT | wx.ACCEL_ALT): parts.append("Alt")
    if mod & (wx.MOD_SHIFT | wx.ACCEL_SHIFT): parts.append("Shift")
    
    if key in KEY_MAP:
        key_str = KEY_MAP[key]
    elif 32 < key < 127:
        key_str = chr(key).upper()
    else:
        key_str = f"Code({key})"
    
    parts.append(key_str)
    return "+".join(parts)

class KeyCaptureDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(parent, title=_("Kısayol tuşu atama"))
        self.hotkey = None
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.instructions = _("Lütfen istediğiniz tuş kombinasyonuna basın. İptal etmek için Esc tuşuna basın.")
        label = wx.StaticText(panel, label=self.instructions)
        sizer.Add(label, 1, wx.ALL | wx.EXPAND, 15)
        panel.SetSizer(sizer)
        
        self.Bind(wx.EVT_CHAR_HOOK, self.on_key_down)
        panel.SetFocus()
        wx.CallAfter(self.speak_instructions)

    def speak_instructions(self):
        if nvda_announcer:
            nvda_announcer.speak_unicode(self.instructions)

    def on_key_down(self, event):
        key = event.GetKeyCode()
        mod = event.GetModifiers()
        
        # Если это только клавиша модификатора, ничего не делаем
        if key in (0, wx.WXK_CONTROL, wx.WXK_ALT, wx.WXK_SHIFT, wx.WXK_WINDOWS_LEFT, wx.WXK_WINDOWS_RIGHT):
            return

        if key == wx.WXK_ESCAPE and mod == wx.MOD_NONE:
            self.EndModal(wx.ID_CANCEL)
            return

        # Специальная обработка для символов (чтобы захватить Virtual Key для глобальных функций)
        # На Windows GetRawKeyCode часто возвращает именно системный код клавиши
        raw_key = event.GetRawKeyCode()
        if raw_key in (186, 187, 188, 189, 190, 191, 192, 219, 220, 221, 222):
            key = raw_key

        allowed_single = [getattr(wx, f'WXK_F{i}') for i in range(1, 13)]
        if mod == wx.MOD_NONE and key not in allowed_single:
            warning = _("Atama için bir değiştirici tuş (Ctrl, Alt, Shift) kullanın. Tek tuş atamasına sadece F1-F12 tuşları için izin verilir.")
            wx.MessageBox(warning, _("Uyarı"), wx.OK | wx.ICON_WARNING, self)
            return

        self.hotkey = (mod, key)
        self.EndModal(wx.ID_OK)

class HotkeySettingsPanel(wx.Panel):
    def __init__(self, parent, settings):
        super().__init__(parent)
        self.settings = settings
        self.current_hotkeys = self.settings.get('hotkeys', {}).copy()
        self.tree_item_map = {}
        
        main_sizer = wx.BoxSizer(wx.VERTICAL)
        self.tree = wx.TreeCtrl(self, style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT)
        self.populate_tree()
        main_sizer.Add(self.tree, 1, wx.EXPAND | wx.ALL, 5)
        
        self.button_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.add_button = wx.Button(self, label=_("Ekle"))
        self.change_button = wx.Button(self, label=_("Değiştir"))
        self.delete_button = wx.Button(self, label=_("Kaldır"))
        self.reset_button = wx.Button(self, label=_("Kısayol tuşlarını varsayılana sıfırla"))
        
        self.button_sizer.Add(self.add_button, 0, wx.ALL, 5)
        self.button_sizer.Add(self.change_button, 0, wx.ALL, 5)
        self.button_sizer.Add(self.delete_button, 0, wx.ALL, 5)
        self.button_sizer.Add(self.reset_button, 0, wx.ALL, 5)
        main_sizer.Add(self.button_sizer, 0, wx.ALIGN_LEFT | wx.ALL, 5)
        self.SetSizer(main_sizer)

        self.tree.Bind(wx.EVT_TREE_SEL_CHANGED, self.on_selection_changed)
        self.add_button.Bind(wx.EVT_BUTTON, self.on_change)
        self.change_button.Bind(wx.EVT_BUTTON, self.on_change)
        self.delete_button.Bind(wx.EVT_BUTTON, self.on_delete)
        self.reset_button.Bind(wx.EVT_BUTTON, self.on_reset)
        
        self.on_selection_changed(None)
        self.set_initial_selection()

    def set_initial_selection(self):
        root_item = self.tree.GetRootItem()
        if root_item.IsOk():
            first_category, _ = self.tree.GetFirstChild(root_item)
            if first_category.IsOk():
                self.tree.SelectItem(first_category)

    def populate_tree(self):
        self.tree.DeleteAllItems()
        self.tree_item_map.clear()
        
        root = self.tree.AddRoot("Hotkeys")
        for cat_id, category in DEFAULT_HOTKEYS.items():
            cat_node = self.tree.AppendItem(root, category['title'])
            for key_id, data in category['keys'].items():
                mod, key = self.current_hotkeys.get(key_id, get_hotkey(key_id))
                label = f"{data['desc']}: {format_hotkey(mod, key)}"
                item = self.tree.AppendItem(cat_node, label)
                self.tree.SetItemData(item, key_id)
                self.tree_item_map[key_id] = item
            self.tree.Expand(cat_node)

    def on_selection_changed(self, event):
        selected_item = self.tree.GetSelection()
        is_hotkey_item = selected_item.IsOk() and self.tree.GetItemData(selected_item) is not None
        
        if not is_hotkey_item:
            self.add_button.Hide()
            self.change_button.Hide()
            self.delete_button.Hide()
        else:
            key_id = self.tree.GetItemData(selected_item)
            mod, key = self.current_hotkeys.get(key_id, get_hotkey(key_id))
            is_assigned = bool(mod or key)
            self.add_button.Show(not is_assigned)
            self.change_button.Show(is_assigned)
            self.delete_button.Show(is_assigned)
        self.Layout()

    def on_change(self, event):
        selected_item = self.tree.GetSelection()
        if not selected_item.IsOk(): return
        key_id_to_change = self.tree.GetItemData(selected_item)
        if key_id_to_change is None: return

        with KeyCaptureDialog(self) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                new_mod, new_key = dlg.hotkey
                
                # Проверка на дубликаты
                all_assigned = {}
                for cat in DEFAULT_HOTKEYS.values():
                    for k_id, data in cat['keys'].items():
                        m, k = self.current_hotkeys.get(k_id, get_hotkey(k_id))
                        if (m or k) and k_id != key_id_to_change:
                            all_assigned[(m, k)] = data['desc']

                if (new_mod, new_key) in all_assigned:
                    wx.MessageBox(_("Bu kombinasyon zaten kullanılıyor: {}").format(all_assigned[(new_mod, new_key)]), 
                                 _("Tuş çakışması"), wx.OK | wx.ICON_ERROR)
                    return
                
                is_global = key_id_to_change.startswith("GLOBAL_")
                final_mod = new_mod
                
                # Если это НЕ глобальный хоткей, конвертируем MOD_* в ACCEL_*
                if not is_global:
                    final_mod = 0
                    if new_mod & wx.MOD_CONTROL: final_mod |= wx.ACCEL_CTRL
                    if new_mod & wx.MOD_ALT: final_mod |= wx.ACCEL_ALT
                    if new_mod & wx.MOD_SHIFT: final_mod |= wx.ACCEL_SHIFT
                
                self.current_hotkeys[key_id_to_change] = (final_mod, new_key)
                self.update_tree_item(key_id_to_change)
                self.on_selection_changed(None)

    def on_delete(self, event):
        selected_item = self.tree.GetSelection()
        if not selected_item.IsOk(): return
        key_id = self.tree.GetItemData(selected_item)
        if key_id:
            self.current_hotkeys[key_id] = (0, 0)
            self.update_tree_item(key_id)
            self.on_selection_changed(None)

    def on_reset(self, event):
        if wx.MessageBox(
            _("Tüm kısayol tuşlarını varsayılan ayarlara sıfırlamak istediğinize emin misiniz? Bu işlem geri alınamaz."),
            _("Sıfırlama onayı"),
            wx.YES_NO
        ) == wx.YES:
            self.current_hotkeys.clear()
            reload_hotkeys()
            self.populate_tree()
            self.on_selection_changed(None)

    def update_tree_item(self, key_id):
        item = self.tree_item_map.get(key_id)
        if not item: return
        desc = ""
        for category in DEFAULT_HOTKEYS.values():
            if key_id in category['keys']:
                desc = category['keys'][key_id]['desc']
                break
        mod, key = self.current_hotkeys.get(key_id, get_hotkey(key_id))
        self.tree.SetItemText(item, f"{desc}: {format_hotkey(mod, key)}")
            
    def get_hotkeys_for_saving(self):
        return self.current_hotkeys