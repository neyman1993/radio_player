import ctypes
import wx

try:
    from russian_locale import _
except ImportError:
    def _(text):
        return text

try:
    from nvda_announcer import nvda_announcer
except ImportError:
    nvda_announcer = None

BASS_FX_DX8_PARAMEQ = 7
BASS_FX_DX8_COMPRESSOR = 4

EQ_BANDS_HZ = [80, 170, 310, 600, 1000, 3000, 6000, 10000, 12000, 14000]
EQ_BAND_LABELS = [
    "80 Hz",
    "170 Hz",
    "310 Hz",
    "600 Hz",
    "1 kHz",
    "3 kHz",
    "6 kHz",
    "10 kHz",
    "12 kHz",
    "14 kHz",
]

EQ_PRESETS = {
    'off': [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    'flat': [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    'pop': [-1.0, 2.0, 4.0, 5.0, 3.0, 0.0, -1.0, -1.0, 1.0, 2.0],
    'rock': [5.0, 4.0, 2.0, -2.0, -1.0, 1.0, 3.0, 5.0, 5.0, 5.0],
    'jazz': [3.0, 2.0, 1.0, 2.0, -1.0, -1.0, 0.0, 2.0, 3.0, 4.0],
    'classical': [4.0, 3.0, 2.0, 1.0, -1.0, -1.0, 0.0, 2.0, 3.0, 4.0],
    'vocal': [-3.0, -2.0, 0.0, 3.0, 5.0, 5.0, 3.0, 1.0, 0.0, -1.0],
    'electronic': [5.0, 4.0, 1.0, 0.0, -2.0, 2.0, 1.0, 3.0, 4.0, 5.0],
    'bass_boost': [7.0, 6.0, 4.0, 2.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
}

EQ_PRESET_KEYS = [
    'off',
    'flat',
    'pop',
    'rock',
    'jazz',
    'classical',
    'vocal',
    'electronic',
    'bass_boost',
    'custom',
]


def get_eq_preset_names():
    return {
        'off': _("Kapalı"),
        'flat': _("Normal (Düz)"),
        'pop': _("Pop"),
        'rock': _("Rock"),
        'jazz': _("Caz"),
        'classical': _("Klasik"),
        'vocal': _("Vokal / Konuşma"),
        'electronic': _("Elektronik"),
        'bass_boost': _("Bas Güçlendirme"),
        'custom': _("Özel"),
    }


class BASS_DX8_PARAMEQ(ctypes.Structure):
    _fields_ = [
        ("fCenter", ctypes.c_float),
        ("fBandwidth", ctypes.c_float),
        ("fGain", ctypes.c_float),
    ]


class BASS_DX8_COMPRESSOR(ctypes.Structure):
    _fields_ = [
        ("fGain", ctypes.c_float),
        ("fAttack", ctypes.c_float),
        ("fRelease", ctypes.c_float),
        ("fThreshold", ctypes.c_float),
        ("fRatio", ctypes.c_float),
        ("fPredelay", ctypes.c_float),
    ]


class CompressorManager:
    """Manages DX8 compressor/limiter FX handle for volume normalization."""

    def __init__(self, bass):
        self.bass = bass
        self.fx_handle = 0
        self.applied_stream = None

    def clear(self, stream=None):
        target = stream if stream is not None else self.applied_stream
        if target and self.fx_handle and self.bass:
            try:
                self.bass.BASS_ChannelRemoveFX(target, self.fx_handle)
            except Exception:
                pass
        self.fx_handle = 0
        self.applied_stream = None

    def apply(self, stream, settings):
        if not stream or not self.bass:
            self.fx_handle = 0
            self.applied_stream = None
            return

        if not settings.get('volume_normalization', False):
            self.clear(stream)
            return

        if self.applied_stream != stream or not self.fx_handle:
            self.clear(self.applied_stream)
            self.applied_stream = stream
            try:
                self.fx_handle = self.bass.BASS_ChannelSetFX(stream, BASS_FX_DX8_COMPRESSOR, 1)
            except Exception:
                self.fx_handle = 0

        if self.fx_handle:
            try:
                params = BASS_DX8_COMPRESSOR(
                    fGain=ctypes.c_float(4.0),
                    fAttack=ctypes.c_float(10.0),
                    fRelease=ctypes.c_float(200.0),
                    fThreshold=ctypes.c_float(-18.0),
                    fRatio=ctypes.c_float(4.0),
                    fPredelay=ctypes.c_float(4.0),
                )
                self.bass.BASS_FXSetParameters(self.fx_handle, ctypes.byref(params))
            except Exception:
                pass


class EqualizerManager:
    """Manages 10-band DX8 parametric equalizer FX handles on a BASS stream."""

    def __init__(self, bass):
        self.bass = bass
        self.fx_handles = []
        self.applied_stream = None

    def clear(self, stream=None):
        target_stream = stream if stream is not None else self.applied_stream
        if target_stream and self.fx_handles and self.bass:
            for hfx in self.fx_handles:
                try:
                    if hfx:
                        self.bass.BASS_ChannelRemoveFX(target_stream, hfx)
                except Exception:
                    pass
        self.fx_handles = []
        self.applied_stream = None

    def get_gains(self, settings):
        preset = settings.get('eq_preset', 'off')
        if preset == 'custom':
            bands = settings.get('eq_custom_bands', [0.0] * len(EQ_BANDS_HZ))
            if not isinstance(bands, list) or len(bands) != len(EQ_BANDS_HZ):
                return [0.0] * len(EQ_BANDS_HZ)
            return [max(-15.0, min(15.0, float(v))) for v in bands]
        return list(EQ_PRESETS.get(preset, EQ_PRESETS['off']))

    def apply(self, stream, settings):
        if not stream or not self.bass:
            self.fx_handles = []
            self.applied_stream = None
            return

        preset = settings.get('eq_preset', 'off')
        if preset == 'off':
            self.clear(stream)
            return

        gains = self.get_gains(settings)

        if self.applied_stream != stream or len(self.fx_handles) != len(EQ_BANDS_HZ):
            self.clear(self.applied_stream)
            self.fx_handles = []
            self.applied_stream = stream
            for _band in EQ_BANDS_HZ:
                try:
                    hfx = self.bass.BASS_ChannelSetFX(stream, BASS_FX_DX8_PARAMEQ, 0)
                    self.fx_handles.append(hfx)
                except Exception:
                    self.fx_handles.append(0)

        for freq, gain, hfx in zip(EQ_BANDS_HZ, gains, self.fx_handles):
            if not hfx:
                continue
            try:
                params = BASS_DX8_PARAMEQ(
                    fCenter=ctypes.c_float(float(freq)),
                    fBandwidth=ctypes.c_float(12.0),
                    fGain=ctypes.c_float(max(-15.0, min(15.0, float(gain)))),
                )
                self.bass.BASS_FXSetParameters(hfx, ctypes.byref(params))
            except Exception:
                pass


class CustomEqualizerDialog(wx.Dialog):
    """Accessible 10-band custom equalizer dialog for NVDA users."""

    def __init__(self, parent, bands, dark_mode=False, on_live_change=None):
        super().__init__(parent, title=_("Özel Ekolayzır Ayarları"), size=(520, 480))
        self.on_live_change = on_live_change
        self.sliders = []
        self.value_labels = []

        if not isinstance(bands, list) or len(bands) != len(EQ_BANDS_HZ):
            bands = [0.0] * len(EQ_BANDS_HZ)

        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        info_text = wx.StaticText(
            panel,
            label=_("Her frekans bandını -15 dB ile +15 dB arasında ayarlayın:")
        )
        main_sizer.Add(info_text, 0, wx.ALL, 8)

        grid = wx.FlexGridSizer(rows=len(EQ_BANDS_HZ), cols=3, vgap=6, hgap=10)
        grid.AddGrowableCol(1, 1)

        for idx, (freq_label, val) in enumerate(zip(EQ_BAND_LABELS, bands)):
            int_val = max(-15, min(15, int(round(float(val)))))
            lbl = wx.StaticText(panel, label=freq_label)
            slider = wx.Slider(
                panel,
                value=int_val,
                minValue=-15,
                maxValue=15,
                style=wx.SL_HORIZONTAL,
                name=f"{freq_label} ({int_val:+d} dB)" if int_val != 0 else f"{freq_label} (0 dB)",
            )
            val_lbl = wx.StaticText(panel, label=self._format_db(int_val), size=(65, -1))

            slider.Bind(wx.EVT_SLIDER, lambda e, i=idx: self._on_slider_change(i))
            slider.Bind(wx.EVT_SET_FOCUS, lambda e, i=idx: (self._announce_band(i), e.Skip()))

            grid.Add(lbl, 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(slider, 1, wx.EXPAND)
            grid.Add(val_lbl, 0, wx.ALIGN_CENTER_VERTICAL)

            self.sliders.append(slider)
            self.value_labels.append(val_lbl)

        main_sizer.Add(grid, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
        reset_btn = wx.Button(panel, label=_("Sıfırla"))
        ok_btn = wx.Button(panel, wx.ID_OK, _("Tamam"))
        ok_btn.SetDefault()
        cancel_btn = wx.Button(panel, wx.ID_CANCEL, _("İptal"))

        reset_btn.Bind(wx.EVT_BUTTON, self.on_reset)

        btn_sizer.Add(reset_btn, 0, wx.ALL, 5)
        btn_sizer.AddStretchSpacer()
        btn_sizer.Add(ok_btn, 0, wx.ALL, 5)
        btn_sizer.Add(cancel_btn, 0, wx.ALL, 5)

        main_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.ALL, 6)
        panel.SetSizer(main_sizer)

        if dark_mode:
            dark_bg = wx.Colour(40, 40, 40)
            light_fg = wx.Colour(255, 255, 255)
            self.SetBackgroundColour(dark_bg)
            panel.SetBackgroundColour(dark_bg)
            for child in panel.GetChildren():
                if not isinstance(child, wx.Button):
                    child.SetBackgroundColour(dark_bg)
                    child.SetForegroundColour(light_fg)

        self.CentreOnParent()
        if self.sliders:
            self.sliders[0].SetFocus()

    def _format_db(self, val):
        if val > 0:
            return f"+{val} dB"
        return f"{val} dB"

    def _announce_band(self, idx):
        if nvda_announcer:
            val = self.sliders[idx].GetValue()
            nvda_announcer.speak_unicode(f"{EQ_BAND_LABELS[idx]}: {self._format_db(val)}")

    def _on_slider_change(self, idx):
        val = self.sliders[idx].GetValue()
        text = self._format_db(val)
        self.value_labels[idx].SetLabel(text)
        self.sliders[idx].SetName(f"{EQ_BAND_LABELS[idx]} ({text})")
        if self.on_live_change:
            self.on_live_change(self.get_bands())

    def on_reset(self, event):
        for idx, slider in enumerate(self.sliders):
            slider.SetValue(0)
            self.value_labels[idx].SetLabel("0 dB")
            slider.SetName(f"{EQ_BAND_LABELS[idx]} (0 dB)")
        if self.on_live_change:
            self.on_live_change(self.get_bands())
        if nvda_announcer:
            nvda_announcer.speak_unicode(_("Ekolayzır sıfırlandı"))

    def get_bands(self):
        return [float(s.GetValue()) for s in self.sliders]


class QuickEqualizerDialog(wx.Dialog):
    """Standalone equalizer dialog opened via Ctrl+Shift+E or menu."""

    def __init__(self, parent):
        super().__init__(parent, title=_("Ekolayzır"), size=(420, 200))
        self.parent = parent
        self.settings = parent.settings
        self.orig_preset = self.settings.get('eq_preset', 'off')
        self.orig_bands = list(self.settings.get('eq_custom_bands', [0.0] * len(EQ_BANDS_HZ)))
        self.custom_bands = list(self.orig_bands)

        self.panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        lbl = wx.StaticText(self.panel, label=_("Ekolayzır:"))
        preset_names = get_eq_preset_names()
        self.preset_keys = list(EQ_PRESET_KEYS)
        choices = [preset_names[k] for k in self.preset_keys]
        self.eq_combo = wx.ComboBox(self.panel, choices=choices, style=wx.CB_DROPDOWN | wx.CB_READONLY)

        cur_preset = self.orig_preset if self.orig_preset in self.preset_keys else 'off'
        self.eq_combo.SetSelection(self.preset_keys.index(cur_preset))
        self.eq_combo.Bind(wx.EVT_COMBOBOX, self.on_preset_change)

        self.custom_btn = wx.Button(self.panel, label=_("Özel ekolayzırı ayarla..."))
        self.custom_btn.Bind(wx.EVT_BUTTON, self.on_configure_custom)

        sizer.Add(lbl, 0, wx.ALL, 8)
        sizer.Add(self.eq_combo, 0, wx.LEFT | wx.RIGHT | wx.EXPAND, 8)
        sizer.Add(self.custom_btn, 0, wx.ALL | wx.EXPAND, 8)

        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
        ok_btn = wx.Button(self.panel, wx.ID_OK, _("Tamam"))
        ok_btn.SetDefault()
        cancel_btn = wx.Button(self.panel, wx.ID_CANCEL, _("İptal"))
        btn_sizer.AddStretchSpacer()
        btn_sizer.Add(ok_btn, 0, wx.ALL, 5)
        btn_sizer.Add(cancel_btn, 0, wx.ALL, 5)

        sizer.AddStretchSpacer()
        sizer.Add(btn_sizer, 0, wx.EXPAND | wx.ALL, 5)
        self.panel.SetSizer(sizer)

        if self.settings.get('dark_mode', False):
            dark_bg = wx.Colour(40, 40, 40)
            light_fg = wx.Colour(255, 255, 255)
            control_bg = wx.Colour(60, 60, 60)
            self.SetBackgroundColour(dark_bg)
            self.panel.SetBackgroundColour(dark_bg)
            lbl.SetForegroundColour(light_fg)
            self.eq_combo.SetBackgroundColour(control_bg)
            self.eq_combo.SetForegroundColour(light_fg)

        self.Bind(wx.EVT_BUTTON, self.on_ok, id=wx.ID_OK)
        self.Bind(wx.EVT_BUTTON, self.on_cancel, id=wx.ID_CANCEL)
        self.Bind(wx.EVT_CLOSE, self.on_cancel)

        self._update_custom_button_visibility()
        self.CentreOnParent()
        self.eq_combo.SetFocus()

    def _current_preset_key(self):
        idx = self.eq_combo.GetSelection()
        if 0 <= idx < len(self.preset_keys):
            return self.preset_keys[idx]
        return 'off'

    def _update_custom_button_visibility(self):
        is_custom = (self._current_preset_key() == 'custom')
        self.custom_btn.Show(is_custom)
        self.panel.Layout()

    def _apply_live(self, preset_key, bands):
        if hasattr(self.parent, 'equalizer') and getattr(self.parent, 'current_stream', None):
            temp_settings = dict(self.settings)
            temp_settings['eq_preset'] = preset_key
            temp_settings['eq_custom_bands'] = bands
            self.parent.equalizer.apply(self.parent.current_stream, temp_settings)

    def on_preset_change(self, event):
        self._update_custom_button_visibility()
        self._apply_live(self._current_preset_key(), self.custom_bands)
        event.Skip()

    def on_configure_custom(self, event):
        dlg = CustomEqualizerDialog(
            self,
            self.custom_bands,
            dark_mode=self.settings.get('dark_mode', False),
            on_live_change=lambda bands: self._apply_live('custom', bands),
        )
        if dlg.ShowModal() == wx.ID_OK:
            self.custom_bands = dlg.get_bands()
        else:
            self._apply_live('custom', self.custom_bands)
        dlg.Destroy()

    def on_ok(self, event):
        self.settings['eq_preset'] = self._current_preset_key()
        self.settings['eq_custom_bands'] = list(self.custom_bands)
        if hasattr(self.parent, 'save_settings'):
            self.parent.save_settings()
        if hasattr(self.parent, 'apply_equalizer'):
            self.parent.apply_equalizer()
        self.EndModal(wx.ID_OK)

    def on_cancel(self, event):
        self.settings['eq_preset'] = self.orig_preset
        self.settings['eq_custom_bands'] = list(self.orig_bands)
        if hasattr(self.parent, 'apply_equalizer'):
            self.parent.apply_equalizer()
        self.EndModal(wx.ID_CANCEL)
