import wx
import os
import platform
import threading
import time
from nvda_announcer import nvda_announcer

# Çeviri fonksiyonu
try:
    from russian_locale import _
except ImportError:
    def _(text):
        return text

# --- Zamanlayıcı Yöneticisi ---
class SleepTimerManager(wx.EvtHandler):
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_tick, self.timer)
        self.remaining_seconds = 0
        self.action_index = 0
        self.is_active = False

    def start(self, seconds, action_index):
        self.stop()
        self.remaining_seconds = seconds
        self.action_index = action_index
        self.is_active = True
        self.timer.Start(1000)

    def stop(self):
        self.is_active = False
        self.remaining_seconds = 0
        if self.timer.IsRunning():
            self.timer.Stop()

    def on_tick(self, event):
        if not self.is_active:
            return
        self.remaining_seconds -= 1
        if self.remaining_seconds <= 0:
            self.stop()
            self.execute_action()

    def execute_action(self):
        if self.action_index == 1:
            nvda_announcer.speak_unicode(_("Süre doldu. Bilgisayar kapatılıyor."))
        else:
            nvda_announcer.speak_unicode(_("Süre doldu. Program kapatılıyor."))
        wx.CallLater(2500, self._finalize)

    def _finalize(self):
        if hasattr(self.main_window, 'on_play_pause') and self.main_window.is_playing:
            self.main_window.on_play_pause(None)
        
        if self.action_index == 1:
            try:
                if platform.system() == "Windows":
                    # DEĞİŞİKLİK BURADA YAPILDI / ИЗМЕНЕНИЕ ЗДЕСЬ:
                    # /s = shutdown (kapat)
                    # /f = force (zorla kapat, uygulamaları bekleme)
                    # /t 0 = time 0 (hemen şimdi)
                    os.system("shutdown /s /f /t 0")
                else:
                    os.system("shutdown -h now")
            except:
                pass
        
        self.main_window.Close(force=True)

# --- Arayüz Sınıfı ---
class SleepTimerDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(parent, title=_("Uyku Zamanlayıcısı"), size=(400, 320))
        self.parent = parent
        self.Center()
        
        if not hasattr(self.parent, 'sleep_manager'):
            self.parent.sleep_manager = SleepTimerManager(self.parent)
        self.manager = self.parent.sleep_manager
        
        # Ana Sizer
        self.main_sizer = wx.BoxSizer(wx.VERTICAL)
        
        # --- PANEL 1: GİRİŞ EKRANI (Zamanlayıcı Kapalıyken) ---
        self.input_panel = wx.Panel(self)
        input_sizer = wx.BoxSizer(wx.VERTICAL)
        
        # Süre Kutusu
        time_box = wx.StaticBoxSizer(wx.VERTICAL, self.input_panel, label=_("Süre Ayarla"))
        t_sizer = wx.BoxSizer(wx.HORIZONTAL)
        
        t_sizer.Add(wx.StaticText(self.input_panel, label=_("Saat:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
        self.hour_input = wx.SpinCtrl(self.input_panel, value="0", min=0, max=23, name=_("Saat"))
        t_sizer.Add(self.hour_input, 1, wx.RIGHT, 15)
        
        t_sizer.Add(wx.StaticText(self.input_panel, label=_("Dakika:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
        self.min_input = wx.SpinCtrl(self.input_panel, value="30", min=0, max=59, name=_("Dakika"))
        t_sizer.Add(self.min_input, 1)
        
        time_box.Add(t_sizer, 0, wx.EXPAND | wx.ALL, 5)
        input_sizer.Add(time_box, 0, wx.EXPAND | wx.ALL, 10)
        
        # İşlem Seçimi
        act_box = wx.StaticBoxSizer(wx.VERTICAL, self.input_panel, label=_("Süre dolunca ne yapılsın?"))
        self.action_choice = wx.Choice(self.input_panel, choices=[
            _("Programı Kapat"),
            _("Bilgisayarı Kapat")
        ], name=_("Süre dolunca ne yapılsın?"))
        last_action = getattr(self.parent, 'last_sleep_action', 0)
        self.action_choice.SetSelection(last_action)
        act_box.Add(self.action_choice, 0, wx.EXPAND | wx.ALL, 5)
        input_sizer.Add(act_box, 0, wx.EXPAND | wx.ALL, 10)
        
        # Başlat Butonu
        self.start_btn = wx.Button(self.input_panel, label=_("Başlat"))
        self.start_btn.Bind(wx.EVT_BUTTON, self.on_start)
        input_sizer.Add(self.start_btn, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        
        self.input_panel.SetSizer(input_sizer)

        # --- PANEL 2: BİLGİ EKRANI (Zamanlayıcı Açıkken) ---
        self.info_panel = wx.Panel(self)
        info_sizer = wx.BoxSizer(wx.VERTICAL)
        
        # Tek bir büyük metin alanı
        self.status_display = wx.TextCtrl(self.info_panel, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_CENTER)
        
        # Yazı tipini büyüt
        font = self.status_display.GetFont()
        font.SetPointSize(12) 
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        self.status_display.SetFont(font)
        
        info_sizer.Add(self.status_display, 1, wx.EXPAND | wx.ALL, 15)
        
        # İptal Butonu
        self.stop_btn = wx.Button(self.info_panel, label=_("Zamanlayıcıyı İptal Et"))
        self.stop_btn.Bind(wx.EVT_BUTTON, self.on_stop)
        info_sizer.Add(self.stop_btn, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 15)
        
        self.info_panel.SetSizer(info_sizer)

        # --- ANA SIZER'A EKLEME ---
        self.main_sizer.Add(self.input_panel, 1, wx.EXPAND)
        self.main_sizer.Add(self.info_panel, 1, wx.EXPAND)
        self.SetSizer(self.main_sizer)

        # Tema Uygula
        if hasattr(parent, 'settings') and parent.settings.get('dark_mode', False):
            self.apply_dark_mode()

        # UI Zamanlayıcısı
        self.ui_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_ui_tick, self.ui_timer)
        self.ui_timer.Start(1000)
        
        # Kapatma Olayları
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_key_down)

        # Başlangıç Durumunu Ayarla
        self.refresh_layout_state()

    def apply_dark_mode(self):
        dark_bg = wx.Colour(40, 40, 40)
        light_fg = wx.Colour(255, 255, 255)
        self.SetBackgroundColour(dark_bg)
        
        for panel in [self.input_panel, self.info_panel]:
            panel.SetBackgroundColour(dark_bg)
            for child in panel.GetChildren():
                if not isinstance(child, (wx.Button, wx.SpinCtrl, wx.Choice, wx.TextCtrl)):
                    child.SetForegroundColour(light_fg)
                if isinstance(child, wx.TextCtrl):
                    child.SetBackgroundColour(wx.Colour(60, 60, 60))
                    child.SetForegroundColour(light_fg)

    def refresh_layout_state(self):
        """Hangi panelin gösterileceğini belirler ve odağı ayarlar."""
        if self.manager.is_active:
            # Zamanlayıcı çalışıyor -> Bilgi ekranını göster
            self.input_panel.Hide()
            self.info_panel.Show()
            self.update_status_text()
            self.status_display.SetFocus()
        else:
            # Zamanlayıcı durdu -> Giriş ekranını göster
            self.info_panel.Hide()
            self.input_panel.Show()
            self.hour_input.SetFocus()
            
        self.Layout()

    def update_status_text(self):
        """Metin kutusundaki bilgiyi günceller."""
        if not self.manager.is_active:
            return

        # 1. Satır: Eylem Adı
        action_name = _("Bilgisayar Kapatılıyor") if self.manager.action_index == 1 else _("Program Kapatılıyor")
        
        # 2. Satır: Süre
        rem = self.manager.remaining_seconds
        h = rem // 3600
        m = (rem % 3600) // 60
        s = rem % 60
        time_str = "{:02d}:{:02d}:{:02d}".format(h, m, s)
        
        full_text = f"{action_name}\n\n{_('Kalan:')} {time_str}"
        
        if self.status_display.GetValue() != full_text:
            self.status_display.SetValue(full_text)

    def on_ui_tick(self, event):
        if self.manager.is_active:
            self.update_status_text()
        else:
            if self.info_panel.IsShown():
                self.refresh_layout_state()

    def cleanup(self):
        if hasattr(self, 'ui_timer') and self.ui_timer.IsRunning():
            self.ui_timer.Stop()

    def on_close(self, event):
        self.cleanup()
        self.EndModal(wx.ID_CANCEL)

    def on_key_down(self, event):
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            self.cleanup()
            self.EndModal(wx.ID_CANCEL)
        else:
            event.Skip()

    def delayed_speak(self, message):
        def speak():
            time.sleep(0.3)
            nvda_announcer.speak_unicode(message)
        threading.Thread(target=speak, daemon=True).start()

    def on_start(self, event):
        h = self.hour_input.GetValue()
        m = self.min_input.GetValue()
        total_seconds = (h * 3600) + (m * 60)
        
        if total_seconds <= 0:
            nvda_announcer.announce_error(_("Lütfen bir süre girin."))
            return
            
        action = self.action_choice.GetSelection()
        self.parent.last_sleep_action = action
        
        self.manager.start(total_seconds, action)
        
        msg = _("Zamanlayıcı başlatıldı: {h} saat {m} dakika.").format(h=h, m=m)
        self.delayed_speak(msg)
        
        self.cleanup()
        self.EndModal(wx.ID_OK)

    def on_stop(self, event):
        self.manager.stop()
        self.delayed_speak(_("Zamanlayıcı iptal edildi."))
        self.refresh_layout_state()