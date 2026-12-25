import wx
import wx.adv
import threading
from russian_locale import _
from hotkey_config import get_hotkey
# Импортируем класс получения метаданных
from radio_now_playing import RadioNowPlaying 

# --- Виртуальные коды клавиш Windows для мультимедиа ---
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_MEDIA_STOP = 0xB2
# -------------------------------------------------------

class RadioTrayManager:
    def __init__(self, main_frame):
        self.frame = main_frame
        self.is_minimized = False
        self.hotkey_map = {}
        self.tray_icon = wx.adv.TaskBarIcon()
        self.default_icon = self.create_icon() 
        self.tray_icon.SetIcon(self.default_icon, _("Radio Player"))
        
        self.tray_icon.Bind(wx.adv.EVT_TASKBAR_LEFT_DCLICK, self.on_left_dclick)
        self.frame.Bind(wx.EVT_ICONIZE, self.on_iconize)
        self.frame.Bind(wx.EVT_CLOSE, self.on_close)
        self.register_hotkeys()
        self.tray_icon.Bind(wx.adv.EVT_TASKBAR_RIGHT_DOWN, self.on_right_down)
        self.frame.tray_manager = self

        # --- Инициализация для обновления метаданных ---
        self.meta_fetcher = RadioNowPlaying(self.frame)
        self.update_timer = wx.Timer(self.frame)
        self.frame.Bind(wx.EVT_TIMER, self.on_update_timer, self.update_timer)
        self.is_updating = False

    def start_tooltip_updates(self):
        if not self.update_timer.IsRunning():
            self.update_timer.Start(10000) 
            self.on_update_timer(None) 

    def stop_tooltip_updates(self):
        if self.update_timer.IsRunning():
            self.update_timer.Stop()
        self.tray_icon.SetIcon(self.default_icon, _("Radio Player"))

    def on_update_timer(self, event):
        if not getattr(self.frame, 'is_playing', False):
            self.stop_tooltip_updates()
            return

        if not self.is_updating:
            threading.Thread(target=self._update_tooltip_thread, daemon=True).start()

    def _update_tooltip_thread(self):
        self.is_updating = True
        try:
            url = getattr(self.frame, 'current_url', None) or getattr(self.frame, 'stream_url', None)
            station_name = getattr(self.frame, 'station_name', _("Радио"))
            tooltip_text = station_name

            if url:
                song_title = self.meta_fetcher.get_title_only(url)
                if song_title:
                    tooltip_text = f"{song_title} - {station_name}"
            
            if len(tooltip_text) > 120:
                tooltip_text = tooltip_text[:117] + "..."

            wx.CallAfter(self.tray_icon.SetIcon, self.default_icon, tooltip_text)
            
        except Exception as e:
            print(f"Tray update error: {e}")
        finally:
            self.is_updating = False

    def reregister_hotkeys(self):
        # Удаляем старые
        if hasattr(self, 'hotkeys_registered') and self.hotkeys_registered:
            for num_id in list(self.hotkey_map.keys()):
                try:
                    self.frame.UnregisterHotKey(num_id)
                except:
                    pass
            # Удаляем мультимедийные
            for media_id in [200, 201, 202, 203]:
                try:
                    self.frame.UnregisterHotKey(media_id)
                except:
                    pass
                    
        self.register_hotkeys()

    def create_icon(self):
        bitmap = wx.Bitmap(16, 16)
        dc = wx.MemoryDC(bitmap)
        dc.SetBackground(wx.Brush(wx.Colour(0, 120, 215)))
        dc.Clear()
        dc.SetTextForeground(wx.WHITE)
        font = wx.Font(10, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        dc.SetFont(font)
        dc.DrawText("R", 3, 1)
        dc.SelectObject(wx.NullBitmap)
        icon = wx.Icon()
        icon.CopyFromBitmap(bitmap)
        return icon

    def register_hotkeys(self):
        try:
            # 1. Регистрация пользовательских горячих клавиш из конфига
            self.hotkey_map = {
                100: 'GLOBAL_TOGGLE_WINDOW',
                101: 'GLOBAL_PLAY_PAUSE',
                102: 'GLOBAL_NEXT',
                103: 'GLOBAL_PREV',
                104: 'GLOBAL_VOL_UP',
                105: 'GLOBAL_VOL_DOWN',
            }

            for num_id, key_id in self.hotkey_map.items():
                mod, key = get_hotkey(key_id)
                if mod or key:
                    self.frame.RegisterHotKey(num_id, mod, key)
            
            # 2. Регистрация глобальных мультимедийных клавиш (без модификаторов)
            # ID начинаем с 200, чтобы не пересекаться
            try:
                self.frame.RegisterHotKey(200, 0, VK_MEDIA_PLAY_PAUSE)
                self.frame.RegisterHotKey(201, 0, VK_MEDIA_NEXT_TRACK)
                self.frame.RegisterHotKey(202, 0, VK_MEDIA_PREV_TRACK)
                self.frame.RegisterHotKey(203, 0, VK_MEDIA_STOP)
            except Exception as e:
                print(f"Media keys registration warning: {e}")

            self.frame.Bind(wx.EVT_HOTKEY, self.on_hotkey)
            self.hotkeys_registered = True

        except Exception as e:
            print("Hotkey registration failed:", e)
            self.hotkeys_registered = False

    def on_hotkey(self, event):
        hotkey_id = event.GetId()
        
        # Обработка пользовательских сочетаний
        if hotkey_id == 100:
            if self.frame.IsShown():
                self.frame.Hide()
            else:
                self.restore_window()
        elif hotkey_id == 101:
            self.frame.on_play_pause(None)
        elif hotkey_id == 102:
            self.frame.play_next(None)
        elif hotkey_id == 103:
            self.frame.play_previous(None)
        elif hotkey_id == 104:
            self.frame.change_volume(5)
        elif hotkey_id == 105:
            self.frame.change_volume(-5)
            
        # Обработка мультимедийных клавиш
        elif hotkey_id == 200: # Play/Pause
            self.frame.on_play_pause(None)
        elif hotkey_id == 201: # Next
            self.frame.play_next(None)
        elif hotkey_id == 202: # Prev
            self.frame.play_previous(None)
        elif hotkey_id == 203: # Stop
            if getattr(self.frame, 'is_playing', False):
                self.frame.on_play_pause(None)

    def on_left_dclick(self, event):
        if self.frame.IsShown():
            self.frame.Hide()
        else:
            self.restore_window()

    def on_right_down(self, event):
        menu = wx.Menu()
        restore_item = menu.Append(wx.ID_ANY, _("Geri Yükle"))
        self.tray_icon.Bind(wx.EVT_MENU, self.on_restore, restore_item)
        menu.AppendSeparator()
        
        is_playing = getattr(self.frame, 'is_playing', False)
        play_pause_text = _("Duraklat") if is_playing else _("Oynat")
        play_pause_item = menu.Append(wx.ID_ANY, play_pause_text)
        self.tray_icon.Bind(wx.EVT_MENU, lambda e: self.frame.on_play_pause(e), play_pause_item)
        
        menu.AppendSeparator()
        exit_item = menu.Append(wx.ID_ANY, _("Çıkış"))
        self.tray_icon.Bind(wx.EVT_MENU, self.on_exit, exit_item)
        self.tray_icon.PopupMenu(menu)
        menu.Destroy()

    def on_restore(self, event):
        self.restore_window()

    def restore_window(self):
        self.frame.Show()
        self.frame.Raise()
        if self.frame.IsIconized():
            self.frame.Iconize(False)

    def on_iconize(self, event):
        if event.IsIconized():
            if getattr(self.frame, 'settings', {}).get('minimize_to_tray', False):
                self.frame.Hide()
        event.Skip()

    def on_exit(self, event):
        self.cleanup()
        self.frame.Close(True)

    def cleanup(self):
        if self.update_timer.IsRunning():
            self.update_timer.Stop()
            
        if hasattr(self, 'hotkeys_registered') and self.hotkeys_registered:
            # Отменяем конфигурируемые
            for hotkey_id in self.hotkey_map.keys():
                try:
                    self.frame.UnregisterHotKey(hotkey_id)
                except:
                    pass
            # Отменяем мультимедийные
            for media_id in [200, 201, 202, 203]:
                try:
                    self.frame.UnregisterHotKey(media_id)
                except:
                    pass
                    
        if hasattr(self, 'tray_icon'):
            self.tray_icon.RemoveIcon()
            self.tray_icon.Destroy()

    def on_close(self, event):
        self.cleanup()
        event.Skip()