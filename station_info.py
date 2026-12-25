import ctypes
import wx
from russian_locale import _
from catalog_i18n import translate_country


class _BASS_CHANNELINFO(ctypes.Structure):
    _fields_ = [
        ("freq", ctypes.c_ulong),
        ("chans", ctypes.c_ulong),
        ("flags", ctypes.c_ulong),
        ("ctype", ctypes.c_ulong),
        ("origres", ctypes.c_ulong),
        ("plugin", ctypes.c_ulong),
        ("sample", ctypes.c_ulong),
        ("filename", ctypes.c_char_p),
    ]


_BASS_CTYPE_MAP = {
    0x10002: "OGG",
    0x10003: "WAV",
    0x10005: "MP3",
    0x10500: "WMA",
    0x10900: "FLAC",
    0x10b00: "AAC",
    0x10b01: "AAC / MP4",
    0x11200: "Opus",
}


def _get_live_stream_details(parent, station):
    owner = parent
    if not hasattr(owner, 'bass') and hasattr(owner, 'parent'):
        owner = owner.parent
    if not owner or not hasattr(owner, 'bass'):
        return None
    stream = getattr(owner, 'current_stream', None)
    if not stream or not getattr(owner, 'is_playing', False):
        return None
    station_url = station.get('url_resolved') or station.get('url')
    if not station_url or station_url != getattr(owner, 'current_url', None):
        return None

    bass = owner.bass
    info = _BASS_CHANNELINFO()
    if not bass.BASS_ChannelGetInfo(stream, ctypes.byref(info)):
        return None

    br = ctypes.c_float(0.0)
    bitrate = None
    if bass.BASS_ChannelGetAttribute(stream, 12, ctypes.byref(br)) and br.value > 0:
        bitrate = int(round(br.value))

    return {
        "freq": int(info.freq) if info.freq else None,
        "chans": int(info.chans) if info.chans else None,
        "codec": _BASS_CTYPE_MAP.get(int(info.ctype), ""),
        "bitrate": bitrate,
    }


class StationInfoDialog(wx.Dialog):
    def __init__(self, parent, station):
        super().__init__(parent, title=_("İstasyon  hakkında"), size=(500, 400))
        self.station = station
        
        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)
        info_sizer = wx.BoxSizer(wx.VERTICAL)

        live = _get_live_stream_details(parent, station)
        bitrate_val = live["bitrate"] if (live and live.get("bitrate")) else station.get('bitrate', '')
        codec_val = (live["codec"] if (live and live.get("codec")) else None) or station.get('codec', '')
        owner = parent if hasattr(parent, 'settings') else getattr(parent, 'parent', None)
        translate_names = bool(getattr(owner, 'settings', {}).get('translate_catalog_names', False))
        country_val = translate_country(station.get('country', ''), enabled=translate_names)

        details = [
            (_("Ad:"), station.get('name', '')),
            (_("Ülke:"), country_val),
            (_("Dil:"), station.get('language', '')),
            (_("Bit Hızı:"), f"{bitrate_val} kbps" if bitrate_val else ""),
            (_("Format:"), codec_val),
        ]

        if live and live.get("freq"):
            details.append((_("Örnekleme Hızı:"), f"{live['freq']} Hz"))
        if live and live.get("chans"):
            if live["chans"] == 1:
                ch_text = _("Mono")
            elif live["chans"] == 2:
                ch_text = _("Stereo")
            else:
                ch_text = str(live["chans"])
            details.append((_("Kanallar:"), ch_text))

        details.extend([
            (_("Etiketler:"), station.get('tags', '')),
            (_("Web Sitesi:"), station.get('homepage', ''))
        ])

        info_text = "\n".join([f"{label} {value}" for label, value in details])
        self.text_ctrl = wx.TextCtrl(panel, value=info_text, style=wx.TE_MULTILINE | wx.TE_READONLY)
        info_sizer.Add(self.text_ctrl, 1, wx.EXPAND | wx.ALL, 5)
        main_sizer.Add(info_sizer, 1, wx.EXPAND | wx.ALL, 5)
        panel.SetSizer(main_sizer)

        # Проверяем настройки темы из родительского окна
        # или из родителя родительского окна (для случая SearchDialog)
        dark_mode = False
        if hasattr(parent, 'settings'):
            dark_mode = parent.settings.get('dark_mode', False)
        elif hasattr(parent, 'parent') and hasattr(parent.parent, 'settings'):
            dark_mode = parent.parent.settings.get('dark_mode', False)
            
        if dark_mode:
            self.SetBackgroundColour(wx.Colour(40, 40, 40))
            panel.SetBackgroundColour(wx.Colour(40, 40, 40))
            self.text_ctrl.SetBackgroundColour(wx.Colour(40, 40, 40))
            self.text_ctrl.SetForegroundColour(wx.Colour(255, 255, 255))
            self.Refresh()

        self.Bind(wx.EVT_CHAR_HOOK, self.on_key_press)

    def on_key_press(self, event):
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            self.EndModal(wx.ID_CANCEL)
        else:
            event.Skip()