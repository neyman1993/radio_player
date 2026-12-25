import requests
import threading
import time
from urllib.parse import urlparse
import wx
import socket
import re
import urllib3
import base64
from russian_locale import _ # Добавляем импорт, если он нужен для delayed_speak

class StreamMetadata:
    def __init__(self):
        self.icy_metaint = None
        self.buffer = b""
        self.metadata = ""
        self.session = requests.Session()
        self.user_agents = [
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:89.0) Gecko/20100101 Firefox/89.0",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Edge/91.0.864.59"
        ]
        
    def get_stream_title(self, url):
        for method in [
            self._try_icy_metadata,
            self._try_shoutcast_v2,
            self._try_shoutcast_v1,
            self._try_icecast,
            self._try_direct_stream
        ]:
            try:
                title = method(url)
                if title and len(title.strip()) > 0:
                    return title.strip()
            except:
                continue
        return None

    def _try_icy_metadata(self, url):
        headers = {
            "Icy-MetaData": "1",
            "User-Agent": self.user_agents[0],
            "Accept": "*/*",
            "Connection": "close"
        }
        
        try:
            response = self.session.get(url, headers=headers, stream=True, timeout=5, verify=False)
            if "icy-metaint" in response.headers:
                self.icy_metaint = int(response.headers["icy-metaint"])
                chunk = response.raw.read(self.icy_metaint)
                metadata_length = response.raw.read(1)
                
                if metadata_length:
                    length = ord(metadata_length) * 16
                    if length > 0:
                        metadata = response.raw.read(length)
                        return self._parse_icy_metadata(metadata)
        except:
            pass
        return None

    def _try_shoutcast_v2(self, url):
        parsed = urlparse(url)
        admin_url = f"http://{parsed.netloc}/admin.cgi?mode=viewxml"
        try:
            response = self.session.get(admin_url, timeout=5, verify=False)
            if response.status_code == 200:
                match = re.search(r"<SONGTITLE>(.*?)</SONGTITLE>", response.text)
                if match:
                    return match.group(1)
        except:
            pass
        return None

    def _try_shoutcast_v1(self, url):
        parsed = urlparse(url)
        stats_url = f"http://{parsed.netloc}/stats?json=1"
        try:
            response = self.session.get(stats_url, timeout=5, verify=False)
            if response.status_code == 200:
                data = response.json()
                if "songtitle" in data:
                    return data["songtitle"]
        except:
            pass
        return None

    def _try_icecast(self, url):
        parsed = urlparse(url)
        status_url = f"http://{parsed.netloc}/status-json.xsl"
        try:
            response = self.session.get(status_url, timeout=5, verify=False)
            if response.status_code == 200:
                data = response.json()
                if "icestats" in data and "source" in data["icestats"]:
                    sources = data["icestats"]["source"]
                    if isinstance(sources, list):
                        for source in sources:
                            if "title" in source:
                                return source["title"]
                    elif isinstance(sources, dict) and "title" in sources:
                        return sources["title"]
        except:
            pass
        return None

    def _try_direct_stream(self, url):
        try:
            parsed = urlparse(url)
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(5)
            
            if parsed.scheme == "https":
                port = 443 if parsed.port is None else parsed.port
            else:
                port = 80 if parsed.port is None else parsed.port
                
            sock.connect((parsed.hostname, port))
            
            request = (
                f"GET {parsed.path or '/'} HTTP/1.0\r\n"
                f"Host: {parsed.netloc}\r\n"
                "Icy-MetaData: 1\r\n"
                f"User-Agent: {self.user_agents[0]}\r\n"
                "Accept: */*\r\n"
                "Connection: close\r\n\r\n"
            )
            
            sock.send(request.encode())
            data = sock.recv(8192)
            sock.close()
            
            if b"ICY" in data or b"icy-metaint" in data.lower():
                meta_match = re.search(b"StreamTitle='([^']*)';", data)
                if meta_match:
                    return meta_match.group(1).decode('utf-8', errors='ignore')
        except:
            pass
        return None

    def _parse_icy_metadata(self, metadata):
        try:
            metadata = metadata.decode('utf-8', errors='ignore')
            if "StreamTitle=" in metadata:
                title = re.search("StreamTitle='([^']*)'", metadata)
                if title:
                    return title.group(1)
        except:
            pass
        return None

class RadioNowPlaying:
    def __init__(self, parent):
        self.parent = parent
        self.stream_metadata = StreamMetadata()
        urllib3.disable_warnings()
        
    def copy_current_song(self, url):
        def get_and_copy():
            title = self.stream_metadata.get_stream_title(url)
            wx.CallAfter(self._copy_to_clipboard, title)
            
        thread = threading.Thread(target=get_and_copy, daemon=True)
        thread.start()

    # --- НОВЫЙ МЕТОД: Просто возвращает название (для трея) ---
    def get_title_only(self, url):
        """Синхронно получает название трека. Вызывать только в отдельном потоке!"""
        return self.stream_metadata.get_stream_title(url)
        
    def _copy_to_clipboard(self, title):
        if title:
            if wx.TheClipboard.Open():
                wx.TheClipboard.SetData(wx.TextDataObject(title))
                wx.TheClipboard.Flush()
                wx.TheClipboard.Close()
                self.parent.delayed_speak(_("Şimdi oynatılan Şarkının adı kopyalandı"))
        else:
            self.parent.delayed_speak(_("Şarkı hakkında bilgi mevcut değil"))