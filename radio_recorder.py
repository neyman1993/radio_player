import wx
import os
import re
import subprocess
import tempfile
import threading
import sys
from datetime import datetime
import shutil


class RadioRecorder:
    def __init__(self, parent):
        self.parent = parent

        if getattr(sys, 'frozen', False):
            base_path = os.path.dirname(sys.executable)
        else:
            base_path = os.path.dirname(os.path.abspath(__file__))

        lib_ffmpeg = os.path.join(base_path, 'lib', 'ffmpeg', 'bin', 'ffmpeg.exe')
        if os.path.exists(lib_ffmpeg):
            self.ffmpeg_path = lib_ffmpeg
        else:
            self.ffmpeg_path = os.path.join(base_path, 'ffmpeg', 'bin', 'ffmpeg.exe')

        self.is_recording = False
        self.current_filename = None
        self.paused = False

        self.ffmpeg_process = None
        self.recording_parts = []
        self.current_part = 0
        self.temp_dir = None
        self._split_lock = threading.Lock()
        self._split_stop_event = None
        self._split_thread = None
        self._current_track_title = None
        self._station_folder = None
        self._split_stream_url = None

    # ---------- settings ----------
    def get_record_settings(self):
        settings = self.parent.settings.get('recording', {})
        if 'folder' not in settings:
            if getattr(sys, 'frozen', False):
                base_path = os.path.dirname(sys.executable)
            else:
                base_path = self.parent.current_dir
            settings['folder'] = os.path.join(base_path, 'recordings')

        if 'format' not in settings:
            settings['format'] = 'original'
        if 'auto_create_folders' not in settings:
            settings['auto_create_folders'] = True
        if 'quality' not in settings:
            settings['quality'] = '192'
        if 'split_by_tracks' not in settings:
            settings['split_by_tracks'] = False

        return settings

    def save_record_settings(self, settings):
        self.parent.settings['recording'] = settings
        self.parent.save_settings()

    # ---------- folders ----------
    def get_station_folder(self, station_name, base_folder):
        settings = self.get_record_settings()

        if settings.get('auto_create_folders', True):
            safe_station_name = "".join(
                c for c in station_name if c.isalnum() or c in (' ', '-', '_')
            ).strip().replace(" ", "_")

            if not safe_station_name:
                safe_station_name = "Unknown_Station"

            station_folder = os.path.join(base_folder, safe_station_name)
            os.makedirs(station_folder, exist_ok=True)
            return station_folder
        else:
            return base_folder

    # ---------- ffmpeg params ----------
    def _detect_original_ext(self, station):
        codec = str((station or {}).get('codec', '') or '').lower()
        url = str((station or {}).get('url_resolved') or (station or {}).get('url') or '').lower()
        if 'aac' in codec or '.aac' in url or '.m4a' in url:
            return 'aac'
        if 'ogg' in codec or 'opus' in codec or '.ogg' in url or '.opus' in url:
            return 'ogg'
        if 'wav' in codec or '.wav' in url:
            return 'wav'
        return 'mp3'

    def _effective_format(self, settings, station=None):
        fmt = (settings.get('format') or 'original').lower()
        if fmt == 'original':
            return self._detect_original_ext(station or getattr(self.parent, 'current_station', None))
        return fmt

    def get_codec_params(self, format_name, quality='192'):
        format_lower = (format_name or "").lower()

        if format_lower == 'original':
            return ['-c:a', 'copy']
        if format_lower == 'mp3':
            return ['-c:a', 'libmp3lame', '-b:a', f'{quality}k']
        elif format_lower == 'wav':
            return ['-c:a', 'pcm_s16le', '-ar', '44100']
        elif format_lower == 'ogg':
            return ['-c:a', 'libvorbis', '-q:a', str(quality)]
        elif format_lower == 'aac':
            return ['-c:a', 'aac', '-b:a', f'{quality}k']
        else:
            return ['-c:a', 'pcm_s16le', '-ar', '44100']

    def _get_format_name(self, format_ext):
        return {
            'mp3': 'mp3',
            'wav': 'wav',
            'ogg': 'ogg',
            'aac': 'adts',
        }.get((format_ext or '').lower(), 'wav')

    def _sanitize_filename(self, text):
        cleaned = re.sub(r'[\\/:*?"<>|]+', '_', (text or '').strip())
        cleaned = re.sub(r'\s+', ' ', cleaned).strip('. ')
        return cleaned[:120] if cleaned else "Track"

    def _build_unique_track_filename(self, folder, title, ext):
        base = self._sanitize_filename(title)
        candidate = os.path.join(folder, f"{base}.{ext}")
        counter = 1
        while os.path.exists(candidate):
            candidate = os.path.join(folder, f"{base}_{counter}.{ext}")
            counter += 1
        return candidate

    def _get_current_stream_title(self, stream_url):
        try:
            if hasattr(self.parent, 'radio_now_playing'):
                return self.parent.radio_now_playing.stream_metadata.get_stream_title(stream_url)
        except Exception:
            pass
        return None

    def _track_split_monitor(self):
        stop_event = self._split_stop_event
        while stop_event and not stop_event.is_set():
            if stop_event.wait(1.2):
                break
            if not self.is_recording or self.paused:
                continue
            stream_url = self._split_stream_url
            if not stream_url:
                continue
            new_title = self._get_current_stream_title(stream_url)
            if not new_title:
                continue
            new_title = new_title.strip()
            if not new_title or new_title == self._current_track_title:
                continue

            with self._split_lock:
                if not self.is_recording or self.paused or (stop_event and stop_event.is_set()):
                    continue
                try:
                    settings = self.get_record_settings()
                    eff_ext = self._effective_format(settings)
                    if self.ffmpeg_process:
                        self.ffmpeg_process.terminate()
                        self.ffmpeg_process.wait(timeout=3)
                        self.ffmpeg_process = None

                    success = self._merge_recording_parts()
                    if success and self.current_filename and eff_ext == 'mp3':
                        self._fix_mp3_header(self.current_filename)

                    self._cleanup_temp_files()
                    self.recording_parts.clear()
                    self.current_part = 0
                    self.temp_dir = tempfile.mkdtemp(prefix="radio_rec_")

                    self._current_track_title = new_title
                    self.current_filename = self._build_unique_track_filename(
                        self._station_folder, new_title, eff_ext
                    )
                    self._start_recording_part(settings)
                except Exception:
                    pass

    # ---------- public API ----------
    def start_recording(self, filename=None):
        if not self.parent.current_stream or not self.parent.is_playing:
            return False
        if self.is_recording:
            return False
        if not os.path.exists(self.ffmpeg_path):
            return False

        try:
            settings = self.get_record_settings()
            base_folder = settings['folder']
            os.makedirs(base_folder, exist_ok=True)

            station = self.parent.current_station or {}
            station_name = station.get('name', 'Station')
            station_folder = self.get_station_folder(station_name, base_folder)
            self._station_folder = station_folder
            self._split_stream_url = station.get('url_resolved') or station.get('url')
            self._current_track_title = None
            eff_ext = self._effective_format(settings, station)

            if not filename:
                if settings.get('split_by_tracks', False) and self._split_stream_url:
                    initial_title = self._get_current_stream_title(self._split_stream_url)
                    if initial_title:
                        self._current_track_title = initial_title.strip()
                        self.current_filename = self._build_unique_track_filename(
                            station_folder, self._current_track_title, eff_ext
                        )
                    else:
                        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                        safe_station = "".join(
                            c for c in station_name if c.isalnum() or c in (' ', '-', '_')
                        ).strip().replace(" ", "_")
                        self.current_filename = os.path.join(
                            station_folder, f"{safe_station}_{timestamp}.{eff_ext}"
                        )
                else:
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    safe_station = "".join(
                        c for c in station_name if c.isalnum() or c in (' ', '-', '_')
                    ).strip().replace(" ", "_")
                    filename = f"{safe_station}_{timestamp}.{eff_ext}"
                    self.current_filename = os.path.join(station_folder, filename)
            else:
                self.current_filename = os.path.join(station_folder, filename)

            self.recording_parts = []
            self.current_part = 0
            self.paused = False
            self.temp_dir = tempfile.mkdtemp(prefix="radio_rec_")

            if self._start_recording_part(settings):
                self.is_recording = True
                self.save_record_settings(settings)
                if settings.get('split_by_tracks', False):
                    self._split_stop_event = threading.Event()
                    self._split_thread = threading.Thread(target=self._track_split_monitor, daemon=True)
                    self._split_thread.start()
                return True

            return False

        except Exception:
            return False

    def _start_recording_part(self, settings):
        try:
            station = self.parent.current_station
            stream_url = station.get('url_resolved') or station.get('url')
            if not stream_url:
                return False

            eff_ext = self._effective_format(settings, station)
            part_file = os.path.join(
                self.temp_dir,
                f"part_{self.current_part:03d}.{eff_ext}"
            )
            self.recording_parts.append(part_file)

            codec_params = self.get_codec_params(
                settings['format'],
                settings.get('quality', '192')
            )

            cmd = [
                self.ffmpeg_path,
                '-reconnect', '1',
                '-reconnect_streamed', '1',
                '-reconnect_delay_max', '5',
                '-user_agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
                '-timeout', '10000000',
                '-rw_timeout', '20000000',
                '-i', stream_url,
                '-f', self._get_format_name(eff_ext),
                '-y',
                '-loglevel', 'error',
            ] + codec_params + [part_file]

            self.ffmpeg_process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            )
            return True

        except Exception:
            return False

    def pause_recording(self):
        if not self.is_recording:
            return False

        with self._split_lock:
            try:
                if not self.paused:
                    if self.ffmpeg_process:
                        self.ffmpeg_process.terminate()
                        self.ffmpeg_process.wait(timeout=3)
                        self.ffmpeg_process = None
                    self.paused = True
                else:
                    self.current_part += 1
                    if self._start_recording_part(self.get_record_settings()):
                        self.paused = False
                    else:
                        return False
                return True

            except Exception:
                return False

    def stop_recording(self):
        if not self.is_recording:
            return False

        if self._split_stop_event:
            self._split_stop_event.set()
        self._split_stop_event = None

        with self._split_lock:
            try:
                if self.ffmpeg_process:
                    self.ffmpeg_process.terminate()
                    self.ffmpeg_process.wait(timeout=3)
                    self.ffmpeg_process = None

                success = self._merge_recording_parts()

                if success and self.current_filename and \
                   self._effective_format(self.get_record_settings()) == 'mp3':
                    self._fix_mp3_header(self.current_filename)

                self._cleanup_temp_files()

                self.is_recording = False
                self.paused = False
                self.recording_parts.clear()
                self.current_part = 0
                self.current_filename = None
                self._current_track_title = None

                return success

            except Exception:
                return False

    # ---------- merge ----------
    def _merge_recording_parts(self):
        valid = [p for p in self.recording_parts if os.path.exists(p) and os.path.getsize(p) > 1024]
        if not valid:
            return False

        if len(valid) == 1:
            shutil.move(valid[0], self.current_filename)
            return True

        return self._merge_with_concat_filter(valid)

    def _merge_with_concat_filter(self, parts):
        try:
            settings = self.get_record_settings()
            eff_ext = self._effective_format(settings)
            codec_params = self.get_codec_params(settings['format'], settings.get('quality', '192'))

            inputs = []
            labels = []
            for i, p in enumerate(parts):
                inputs += ['-i', p]
                labels.append(f"[{i}:0]")

            if (settings.get('format') or '').lower() == 'original':
                list_file = os.path.join(self.temp_dir, 'concat.txt')
                with open(list_file, 'w', encoding='utf-8') as f:
                    for p in parts:
                        escaped = p.replace("'", "'\\''")
                        f.write(f"file '{escaped}'\n")
                cmd = [
                    self.ffmpeg_path, '-f', 'concat', '-safe', '0', '-i', list_file,
                    '-c', 'copy', '-y', '-loglevel', 'error', self.current_filename
                ]
            else:
                cmd = [self.ffmpeg_path] + inputs + [
                    '-filter_complex', ''.join(labels) + f"concat=n={len(parts)}:v=0:a=1[out]",
                    '-map', '[out]',
                    '-f', self._get_format_name(eff_ext),
                    '-y',
                    '-loglevel', 'error',
                ] + codec_params + [self.current_filename]

            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return os.path.exists(self.current_filename)

        except Exception:
            return False

    def _fix_mp3_header(self, path):
        try:
            tmp = path + '.fix.mp3'
            subprocess.run(
                [self.ffmpeg_path, '-y', '-i', path, '-c:a', 'copy', tmp],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            )
            if os.path.exists(tmp):
                os.replace(tmp, path)
        except Exception:
            pass

    def _cleanup_temp_files(self):
        if self.temp_dir and os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.temp_dir = None

    def get_recording_status(self):
        if not self.is_recording:
            return "Kayıt yapılmıyor"
        return "Kayıt duraklatıldı" if self.paused else "Kayıt devam ediyor"