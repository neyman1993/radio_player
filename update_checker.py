import os
import sys
import json
import tempfile
import subprocess
import threading
from pathlib import Path

import wx
import requests

try:
    from russian_locale import _
except ImportError:
    def _(text):
        return text

CURRENT_VERSION = "v5.1"
GITHUB_OWNER = "neyman1993"
GITHUB_REPO = "radio_player"
GITHUB_TOKEN_FILE = "github_token.txt"
MAIN_EXE_NAME = "radio_player.exe"
UPDATER_EXE_NAME = "updater.exe"


def get_app_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent


def read_github_token():
    token_path = get_app_dir() / GITHUB_TOKEN_FILE
    if token_path.exists():
        return token_path.read_text(encoding="utf-8").strip()
    return ""


def parse_version(v):
    v = str(v).strip().lower()
    if v.startswith("v"):
        v = v[1:]
    v = v.split("-")[0]
    parts = []
    for part in v.split("."):
        try:
            parts.append(int(part))
        except Exception:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def is_newer_version(latest, current):
    return parse_version(latest) > parse_version(current)


def get_current_language(parent=None):
    try:
        if parent and hasattr(parent, "settings"):
            lang = parent.settings.get("language", "system")
            if lang and lang != "system":
                return lang
    except Exception:
        pass
    try:
        import locale
        loc = locale.getdefaultlocale()[0]
        if loc:
            return loc[:2].lower()
    except Exception:
        pass
    return "en"


def extract_release_notes(body, language):
    """
    В Release description можно вставить JSON:
    {
      "ru": {"title": "Что нового", "body": "<h2>...</h2>"},
      "tr": {"title": "Yenilikler", "body": "<h2>...</h2>"},
      "en": {"title": "What's new", "body": "<h2>...</h2>"}
    }
    Если это не JSON, будет показан обычный текст release description.
    """
    body = body or ""
    try:
        data = json.loads(body)
        lang = language if language in data else "en"
        item = data.get(lang) or data.get("en") or {}
        if isinstance(item, dict):
            return item.get("title", _("Yenilikler")), item.get("body", "")
        if isinstance(item, str):
            return _("Yenilikler"), item
    except Exception:
        pass
    return _("Yenilikler"), body


def github_headers():
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "RadioPlayer-Updater",
    }
    token = read_github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def fetch_newer_releases(current_version, include_prerelease=False):
    url = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases?per_page=15"
    response = requests.get(url, headers=github_headers(), timeout=20)
    response.raise_for_status()
    newer = []
    for release in response.json():
        if release.get("draft"):
            continue
        is_pre = bool(release.get("prerelease"))
        if include_prerelease:
            if not is_pre:
                continue
        elif is_pre:
            continue
        tag = str(release.get("tag_name", "")).strip()
        if tag.lower().startswith("android-"):
            continue
        if find_zip_asset(release) is None:
            continue
        if is_newer_version(tag, current_version):
            newer.append(release)
    return newer


def fetch_latest_release(include_prerelease=False):
    url = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases?per_page=15"
    response = requests.get(url, headers=github_headers(), timeout=20)
    response.raise_for_status()
    for release in response.json():
        if release.get("draft"):
            continue
        is_pre = bool(release.get("prerelease"))
        if include_prerelease:
            if not is_pre:
                continue
        elif is_pre:
            continue
        tag = str(release.get("tag_name", "")).strip().lower()
        if tag.startswith("android-"):
            continue
        if find_zip_asset(release) is not None:
            return release
    return None


def find_zip_asset(release):
    zips = [a for a in release.get("assets", []) if a.get("name", "").lower().endswith(".zip")]
    if not zips:
        return None
    is_64bit = sys.maxsize > 2**32
    if not is_64bit:
        for asset in zips:
            name = asset.get("name", "").lower()
            if "x86" in name or "32bit" in name or "win32" in name:
                return asset
    else:
        for asset in zips:
            name = asset.get("name", "").lower()
            if "x86" not in name and "32bit" not in name and "win32" not in name:
                return asset
    return zips[0]


def download_asset(asset, on_progress=None):
    temp_dir = Path(tempfile.gettempdir()) / "radio_player_update"
    temp_dir.mkdir(parents=True, exist_ok=True)
    out_file = temp_dir / asset.get("name", "update.zip")

    asset_url = asset.get("url") or asset.get("browser_download_url")
    headers = github_headers()
    headers["Accept"] = "application/octet-stream"

    with requests.get(asset_url, headers=headers, stream=True, timeout=60) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length", "0") or 0)
        downloaded = 0
        with open(out_file, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 256):
                if not chunk:
                    continue
                f.write(chunk)
                downloaded += len(chunk)
                if on_progress and total:
                    on_progress(downloaded, total)
    return out_file


class UpdateDialog(wx.Dialog):
    def __init__(self, parent, release, asset, notes_title, notes_html):
        super().__init__(parent, title=_("Güncelleme bulundu"), size=(700, 520))
        self.parent = parent
        self.release = release
        self.asset = asset
        self.download_started = False
        self.download_finished = False
        self.zip_path = None

        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        version_text = _("Yeni sürüm bulundu: {version}").format(version=release.get("tag_name", ""))
        main_sizer.Add(wx.StaticText(panel, label=version_text), 0, wx.ALL | wx.EXPAND, 8)

        self.notes = wx.TextCtrl(
            panel,
            value=self._html_to_plain_text(notes_html),
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2
        )
        main_sizer.Add(self.notes, 1, wx.ALL | wx.EXPAND, 8)

        self.status_label = wx.StaticText(panel, label="")
        main_sizer.Add(self.status_label, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 8)

        self.gauge = wx.Gauge(panel, range=100)
        self.gauge.Hide()
        main_sizer.Add(self.gauge, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 8)

        button_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.update_btn = wx.Button(panel, wx.ID_OK, _("Güncelle"))
        self.cancel_btn = wx.Button(panel, wx.ID_CANCEL, _("İptal"))
        button_sizer.AddStretchSpacer()
        button_sizer.Add(self.update_btn, 0, wx.ALL, 5)
        button_sizer.Add(self.cancel_btn, 0, wx.ALL, 5)
        main_sizer.Add(button_sizer, 0, wx.EXPAND | wx.ALL, 5)

        panel.SetSizer(main_sizer)

        self.Bind(wx.EVT_BUTTON, self.on_update, id=wx.ID_OK)
        self.Bind(wx.EVT_BUTTON, self.on_cancel, id=wx.ID_CANCEL)
        self.Bind(wx.EVT_CLOSE, self.on_close)

        wx.CallAfter(self.notes.SetFocus)

    def _html_to_plain_text(self, html):
        import re
        text = html or ""
        text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
        text = re.sub(r"</li>", "\n", text, flags=re.I)
        text = re.sub(r"</h[1-6]>", "\n", text, flags=re.I)
        text = re.sub(r"<[^>]+>", "", text)
        text = text.replace("&nbsp;", " ")
        text = text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
        return text.strip()

    def on_update(self, event):
        if self.download_started:
            return

        self.download_started = True
        self.update_btn.Disable()
        self.cancel_btn.Disable()
        self.status_label.SetLabel(_("Dosya indiriliyor..."))
        self.gauge.Show()
        self.gauge.SetValue(0)
        self.Layout()

        thread = threading.Thread(target=self._download_worker, daemon=True)
        thread.start()

    def _download_worker(self):
        try:
            def on_progress(downloaded, total):
                if total:
                    percent = int(downloaded * 100 / total)
                    wx.CallAfter(self._set_progress, percent)

            zip_path = download_asset(self.asset, on_progress=on_progress)
            wx.CallAfter(self._download_success, zip_path)

        except Exception as e:
            wx.CallAfter(self._download_error, str(e))

    def _set_progress(self, percent):
        percent = max(0, min(100, int(percent)))
        self.gauge.SetValue(percent)
        self.status_label.SetLabel(_("Dosya indiriliyor... {percent}%").format(percent=percent))

    def _download_success(self, zip_path):
        self.zip_path = zip_path
        self.download_finished = True
        self.gauge.SetValue(100)
        self.status_label.SetLabel(_("Güncelleme indirildi. Program yeniden başlatılacak."))

        if run_updater(zip_path):
            try:
                if self.parent:
                    self.parent.Close()
                else:
                    wx.GetApp().ExitMainLoop()
            except Exception:
                wx.GetApp().ExitMainLoop()
            self.EndModal(wx.ID_OK)
        else:
            self.update_btn.Enable()
            self.cancel_btn.Enable()

    def _download_error(self, error):
        self.download_started = False
        self.update_btn.Enable()
        self.cancel_btn.Enable()
        self.status_label.SetLabel("")
        self.gauge.Hide()
        self.Layout()
        wx.MessageBox(
            _("Güncelleme indirme hatası: {error}").format(error=error),
            _("Hata"),
            wx.OK | wx.ICON_ERROR
        )

    def on_cancel(self, event):
        if self.download_started and not self.download_finished:
            wx.MessageBox(
                _("İndirme devam ediyor, lütfen bitmesini bekleyin."),
                _("Güncelleme"),
                wx.OK | wx.ICON_INFORMATION
            )
            return
        self.EndModal(wx.ID_CANCEL)

    def on_close(self, event):
        if self.download_started and not self.download_finished:
            wx.MessageBox(
                _("İndirme devam ediyor, lütfen bitmesini bekleyin."),
                _("Güncelleme"),
                wx.OK | wx.ICON_INFORMATION
            )
            return
        event.Skip()


def run_updater(zip_path):
    app_dir = get_app_dir()
    updater = app_dir / UPDATER_EXE_NAME
    if not updater.exists():
        wx.MessageBox(_("updater.exe bulunamadı."), _("Hata"), wx.OK | wx.ICON_ERROR)
        return False

    subprocess.Popen([str(updater), str(zip_path), str(app_dir), MAIN_EXE_NAME], cwd=str(app_dir))
    return True


def replace_updater_if_needed():
    app_dir = get_app_dir()
    old = app_dir / UPDATER_EXE_NAME
    new = app_dir / "updater_new.exe"
    if not new.exists():
        return
    try:
        if old.exists():
            old.unlink()
        new.rename(old)
    except Exception:
        pass


def check_for_updates(parent, include_prerelease=False, silent=False):
    try:
        newer_releases = fetch_newer_releases(CURRENT_VERSION, include_prerelease=include_prerelease)
        if not newer_releases:
            if not silent:
                wx.MessageBox(_("Güncelleme bulunamadı."), _("Güncelleme"), wx.OK | wx.ICON_INFORMATION)
            return

        release = newer_releases[0]
        asset = find_zip_asset(release)
        if not asset:
            wx.MessageBox(_("Güncelleme ZIP dosyası bulunamadı."), _("Hata"), wx.OK | wx.ICON_ERROR)
            return

        language = get_current_language(parent)
        if len(newer_releases) == 1:
            notes_title, notes_html = extract_release_notes(release.get("body", ""), language)
        else:
            combined_parts = []
            notes_title = _("Yenilikler")
            for idx, rel in enumerate(newer_releases):
                t, body_html = extract_release_notes(rel.get("body", ""), language)
                if idx == 0 and t:
                    notes_title = t
                tag = rel.get("tag_name", "")
                combined_parts.append(f"<h3>{tag}</h3>{body_html}")
            notes_html = "<hr>".join(combined_parts)
        dlg = UpdateDialog(parent, release, asset, notes_title, notes_html)
        dlg.ShowModal()
        dlg.Destroy()
    except Exception as e:
        if not silent:
            wx.MessageBox(_("Güncelleme kontrol hatası: {error}").format(error=str(e)), _("Hata"), wx.OK | wx.ICON_ERROR)
