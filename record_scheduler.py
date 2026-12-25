import os
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timedelta
import xml.sax.saxutils as saxutils
import wx
from nvda_announcer import nvda_announcer


try:
    from russian_locale import _
except ImportError:
    def _(text):
        return text


WEEKDAY_LABELS = [
    (_("Pazartesi"), 0),
    (_("Salı"), 1),
    (_("Çarşamba"), 2),
    (_("Perşembe"), 3),
    (_("Cuma"), 4),
    (_("Cumartesi"), 5),
    (_("Pazar"), 6),
]

AFTER_ACTION_OPTIONS = [
    _("Hiçbir şey yapma"),
    _("Programı kapat"),
    _("Bilgisayarı kapat"),
]

RECURRENCE_OPTIONS = [
    _("Bir kez"),
    _("Her gün"),
    _("Günleri seç"),
]

WEEKDAY_TO_XML = {
    0: "Monday",
    1: "Tuesday",
    2: "Wednesday",
    3: "Thursday",
    4: "Friday",
    5: "Saturday",
    6: "Sunday",
}

WEEKDAY_SHORT = {
    0: _("Pzt"),
    1: _("Sal"),
    2: _("Çar"),
    3: _("Per"),
    4: _("Cum"),
    5: _("Cmt"),
    6: _("Paz"),
}


class ScheduledRecordingManager(wx.EvtHandler):
    def __init__(self, parent):
        super().__init__()
        self.parent = parent
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_tick, self.timer)
        self.active_job = None
        self.pending_start = None
        self._ensure_storage()
        self.timer.Start(1000)

    def _ensure_storage(self):
        self.parent.settings.setdefault('scheduled_recordings', [])

    def get_tasks(self):
        self._ensure_storage()
        return self.parent.settings['scheduled_recordings']

    def save_tasks(self):
        self.parent.save_settings()

    def stop(self):
        if self.timer.IsRunning():
            self.timer.Stop()

    def add_task(self, task):
        tasks = self.get_tasks()
        task = dict(task)
        task.setdefault('id', str(uuid.uuid4()))
        task.setdefault('enabled', True)
        task.setdefault('scheduler_enabled', False)
        task.setdefault('scheduler_name', '')
        task.setdefault('after_action', 'nothing')
        task.setdefault('days', [])
        tasks.append(task)
        self.save_tasks()
        return task['id']

    def update_task(self, task_id, data):
        for task in self.get_tasks():
            if task.get('id') == task_id:
                scheduler_enabled = task.get('scheduler_enabled', False)
                scheduler_name = task.get('scheduler_name', '')
                task.clear()
                task.update(data)
                task['id'] = task_id
                task.setdefault('enabled', True)
                task.setdefault('after_action', 'nothing')
                task.setdefault('days', [])
                task['scheduler_enabled'] = scheduler_enabled
                task['scheduler_name'] = scheduler_name
                self.save_tasks()
                return True
        return False

    def get_task(self, task_id):
        for task in self.get_tasks():
            if task.get('id') == task_id:
                return task
        return None

    def delete_task(self, task_id):
        task = self.get_task(task_id)
        if task and task.get('scheduler_enabled'):
            self.remove_windows_scheduler(task_id, save=False)
        tasks = [t for t in self.get_tasks() if t.get('id') != task_id]
        self.parent.settings['scheduled_recordings'] = tasks
        if self.active_job and self.active_job.get('task_id') == task_id:
            self.active_job = None
        if self.pending_start and self.pending_start.get('task_id') == task_id:
            self.pending_start = None
        self.save_tasks()

    def toggle_task(self, task_id):
        task = self.get_task(task_id)
        if not task:
            return None
        task['enabled'] = not task.get('enabled', True)
        self.save_tasks()
        return task['enabled']

    def on_tick(self, event):
        if getattr(self.parent, 'is_shutting_down', False):
            return
        self._check_active_stop()
        self._check_due_tasks()

    def _check_active_stop(self):
        if not self.active_job:
            return
        stop_at = self.active_job.get('stop_at')
        if stop_at and datetime.now() >= stop_at:
            self._finish_active_job()

    def _finish_active_job(self):
        task_id = self.active_job.get('task_id') if self.active_job else None
        task = self.get_task(task_id) if task_id else None
        success = False

        if hasattr(self.parent, 'radio_recorder'):
            success = self.parent.radio_recorder.stop_recording()

        self.active_job = None

        if hasattr(self.parent, 'menu_manager'):
            wx.CallAfter(self.parent.menu_manager.update_record_menu_state)

        if success:
            nvda_announcer.speak_unicode(_("Zamanlanmış kayıt tamamlandı"))
        else:
            nvda_announcer.announce_error(_("Zamanlanmış kaydı durdurma hatası"))

        if task_id:
            self._mark_task_completed(task_id)

        if task:
            action = task.get('after_action', 'nothing')
            if action == 'exit_program':
                wx.CallLater(500, self.parent.Close)
            elif action == 'shutdown_computer':
                def _shutdown():
                    if sys.platform == 'win32':
                        os.system('shutdown /s /f /t 0')
                    else:
                        os.system('shutdown -h now')
                wx.CallLater(500, _shutdown)

    def _task_matches_today(self, task, now):
        rec = task.get('recurrence', 'once')
        if rec == 'daily':
            return True
        if rec == 'weekly_days':
            days = task.get('days', []) or []
            return now.weekday() in days
        return True


    def _check_due_tasks(self):
        if self.active_job or self.pending_start:
            return

        now = datetime.now()
        due_tasks = []

        for task in self.get_tasks():
            if not task.get('enabled', True):
                continue
            if not self._task_matches_today(task, now):
                continue

            next_run = self._parse_datetime(task.get('next_run'))
            if next_run and next_run <= now:
                due_tasks.append((next_run, task))

        if not due_tasks:
            return

        due_tasks.sort(key=lambda item: item[0])
        _, task = due_tasks[0]
        self._start_task(task)

    def _start_task(self, task):
        station = task.get('station') or {}
        station_name = station.get('name', _("Bilinmeyen istasyon"))
        duration_minutes = int(task.get('duration_minutes', 30))

        nvda_announcer.speak_unicode(
            _("Zamanlanmış kayıt başlatılıyor: {station_name}").format(station_name=station_name)
        )

        self.pending_start = {
            'task_id': task.get('id'),
            'station': station,
            'duration_minutes': duration_minutes,
            'deadline': datetime.now() + timedelta(seconds=30),
            'announced_wait': False,
        }

        try:
            self.parent.play_station(station)
        except Exception as e:
            self.pending_start = None
            nvda_announcer.announce_error(
                _("Zamanlanmış kayıt başlatma hatası: {error}").format(error=str(e))
            )
            self._mark_task_completed(task.get('id'))
            return

        wx.CallLater(1000, self._attempt_start_recording)

    def _attempt_start_recording(self):
        pending = self.pending_start
        if not pending or getattr(self.parent, 'is_shutting_down', False):
            return

        station = pending.get('station') or {}
        expected_url = station.get('url_resolved') or station.get('url') or ''
        current_station = getattr(self.parent, 'current_station', None) or {}
        current_url = current_station.get('url_resolved') or current_station.get('url') or ''

        if getattr(self.parent, 'is_playing', False) and expected_url and current_url == expected_url:
            success = self.parent.radio_recorder.start_recording()
            if success:
                stop_at = datetime.now() + timedelta(
                    minutes=int(pending.get('duration_minutes', 30))
                )
                self.active_job = {
                    'task_id': pending.get('task_id'),
                    'stop_at': stop_at,
                }
                self.pending_start = None
                if hasattr(self.parent, 'menu_manager'):
                    wx.CallAfter(self.parent.menu_manager.update_record_menu_state)
                nvda_announcer.speak_unicode(_("Zamanlanmış kayıt başladı"))
                return

            self.pending_start = None
            nvda_announcer.announce_error(_("Zamanlanmış kayıt başlatılamadı"))
            self._mark_task_completed(pending.get('task_id'))
            return

        if datetime.now() >= pending.get('deadline'):
            self.pending_start = None
            nvda_announcer.announce_error(_("İstasyon zamanında başlatılamadı"))
            self._mark_task_completed(pending.get('task_id'))
            return

        if not pending.get('announced_wait'):
            pending['announced_wait'] = True
            nvda_announcer.speak_unicode(_("İstasyonun başlaması bekleniyor"))

        wx.CallLater(1000, self._attempt_start_recording)

    def _mark_task_completed(self, task_id):
        for task in self.get_tasks():
            if task.get('id') != task_id:
                continue

            recurrence = task.get('recurrence', 'once')
            next_run = self._parse_datetime(task.get('next_run'))

            if recurrence == 'daily' and next_run:
                while next_run <= datetime.now():
                    next_run += timedelta(days=1)
                task['next_run'] = next_run.isoformat(timespec='minutes')
                task['enabled'] = True

            elif recurrence == 'weekly_days' and next_run:
                next_run = next_run + timedelta(days=1)
                while True:
                    if next_run.weekday() in (task.get('days', []) or []):
                        break
                    next_run += timedelta(days=1)
                task['next_run'] = next_run.replace(
                    hour=next_run.hour,
                    minute=next_run.minute
                ).isoformat(timespec='minutes')
                task['enabled'] = True

            else:
                self.delete_task(task_id)
                return

            self.save_tasks()
            return

    def _run_schtasks(self, args):
        return subprocess.run(['schtasks', *args], capture_output=True, text=True, shell=False)

    def _make_human_task_name(self, task):
        station = (task.get('station') or {}).get('name', _("Bilinmeyen istasyon"))
        safe_station = ''.join(ch for ch in station if ch.isalnum() or ch in (' ', '-', '_')).strip()
        safe_station = safe_station.replace(' ', '')
        if not safe_station:
            safe_station = "Station"
        next_run = self._parse_datetime(task.get('next_run')) or datetime.now()
        short_id = (task.get('id') or str(uuid.uuid4())).replace('-', '')[:4]
        return f"RadioPlayer_{safe_station}_{next_run.strftime('%d-%m_%H-%M')}_{short_id}"


    def _build_task_xml(self, task_name, exe_path, task_id, next_run, recurrence, days):
        cmd = saxutils.escape(exe_path)
        args = saxutils.escape(f'--scheduled-record "{task_id}"')
        uri = saxutils.escape(f'\\{task_name}')
        author = saxutils.escape(os.environ.get('USERNAME', 'RadioPlayer'))
        start = next_run.strftime('%Y-%m-%dT%H:%M:%S')
        reg = datetime.now().strftime('%Y-%m-%dT%H:%M:%S')

        if recurrence == 'daily':
            trigger = f'''
    <CalendarTrigger>
      <StartBoundary>{start}</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
    </CalendarTrigger>'''
        elif recurrence == 'weekly_days' and days:
            days_xml = ''.join(
                f'<{WEEKDAY_TO_XML[d]}/>' for d in sorted(set(days)) if d in WEEKDAY_TO_XML
            )
            trigger = f'''
    <CalendarTrigger>
      <StartBoundary>{start}</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByWeek>
        <WeeksInterval>1</WeeksInterval>
        <DaysOfWeek>{days_xml}</DaysOfWeek>
      </ScheduleByWeek>
    </CalendarTrigger>'''
        else:
            trigger = f'''
    <TimeTrigger>
      <StartBoundary>{start}</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>'''

        return f'''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Date>{reg}</Date>
    <Author>{author}</Author>
    <URI>{uri}</URI>
  </RegistrationInfo>
  <Triggers>{trigger}
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>true</WakeToRun>
    <ExecutionTimeLimit>PT72H</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{cmd}</Command>
      <Arguments>{args}</Arguments>
    </Exec>
  </Actions>
</Task>
'''

    def create_windows_scheduler(self, task_id):
        task = self.get_task(task_id)
        if not task:
            return False, _("Görev bulunamadı")

        next_run = self._parse_datetime(task.get('next_run'))
        if not next_run:
            return False, _("Geçersiz tarih veya saat")
        if next_run <= datetime.now():
            return False, _("Zaman gelecekte olmalı")

        if getattr(sys, 'frozen', False):
            exe_path = sys.executable
        else:
            exe_path = os.path.abspath(sys.argv[0])

        task_name = self._make_human_task_name(task)
        recurrence = task.get('recurrence', 'once')
        days = task.get('days', []) or []

        xml_text = self._build_task_xml(task_name, exe_path, task_id, next_run, recurrence, days)
        tmp_path = None

        try:
            with tempfile.NamedTemporaryFile(
                delete=False,
                suffix='.xml',
                mode='w',
                encoding='utf-16'
            ) as tf:
                tf.write(xml_text)
                tmp_path = tf.name

            result = self._run_schtasks(['/Create', '/F', '/TN', task_name, '/XML', tmp_path])

        except Exception as e:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass
            return False, str(e)

        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass

        if result.returncode != 0:
            msg = (result.stderr or result.stdout or _("Planlayıcı görevi oluşturulamadı")).strip()
            return False, msg

        task['scheduler_enabled'] = True
        task['scheduler_name'] = task_name
        task['enabled'] = True
        self.save_tasks()
        return True, _("Windows planlayıcısına eklendi: {name}").format(name=task_name)

    def remove_windows_scheduler(self, task_id, save=True):
        task = self.get_task(task_id)
        if not task:
            return False, _("Görev bulunamadı")

        task_name = task.get('scheduler_name') or self._make_human_task_name(task)

        try:
            result = self._run_schtasks(['/Delete', '/F', '/TN', task_name])
        except Exception as e:
            return False, str(e)

        stderr = (result.stderr or '').lower()
        if (
            result.returncode != 0
            and 'cannot find' not in stderr
            and 'bulunamadı' not in stderr
            and 'cannot find the file' not in stderr
        ):
            return False, (result.stderr or result.stdout or _("Planlayıcı görevi silinemedi")).strip()

        task['scheduler_enabled'] = False
        task['scheduler_name'] = ''
        task['enabled'] = True

        if save:
            self.save_tasks()

        return True, _("Windows planlayıcısından silindi")

    def trigger_task_now(self, task_id):
        task = self.get_task(task_id)
        if not task:
            return False, _("Görev bulunamadı")
        if self.active_job or self.pending_start:
            return False, _("Başka bir zamanlanmış görev zaten çalışıyor")
        self._start_task(task)
        return True, _("Zamanlanmış görev başlatıldı")

    @staticmethod
    def _parse_datetime(value):
        if not value:
            return None
        try:
            return datetime.fromisoformat(value)
        except Exception:
            return None


class TaskEditDialog(wx.Dialog):
    def _format_date_text(self, dt_value):
        return dt_value.strftime("%d.%m.%Y")

    def _parse_date_text(self, value):
        value = (value or "").strip()
        if not value:
            raise ValueError("empty date")

        normalized = value.replace("/", ".").replace("-", ".").replace(",", ".")
        parts = [p.strip() for p in normalized.split(".") if p.strip()]
        if len(parts) != 3:
            raise ValueError("invalid date format")

        day_text, month_text, year_text = parts
        if not day_text.isdigit() or not month_text.isdigit() or not year_text.isdigit():
            raise ValueError("invalid date numbers")

        day = int(day_text)
        month = int(month_text)
        year = int(year_text)
        return datetime(year, month, day)

    def _format_time_text(self, dt_value):
        return dt_value.strftime("%H:%M")

    def _parse_time_text(self, value):
        value = (value or "").strip()
        if not value:
            raise ValueError("empty time")

        normalized = value.replace(".", ":").replace(",", ":").replace(";", ":")
        parts = [p.strip() for p in normalized.split(":")]
        if len(parts) != 2:
            raise ValueError("invalid time format")

        hour_text, minute_text = parts
        if not hour_text.isdigit() or not minute_text.isdigit():
            raise ValueError("invalid time numbers")

        hour = int(hour_text)
        minute = int(minute_text)
        if hour < 0 or hour > 23 or minute < 0 or minute > 59:
            raise ValueError("time out of range")
        return hour, minute

    def _format_duration_text(self, total_minutes):
        total_minutes = max(0, int(total_minutes))
        hours = total_minutes // 60
        minutes = total_minutes % 60
        return f"{hours}:{minutes:02d}"

    def _parse_duration_text(self, value):
        value = (value or "").strip()
        if not value:
            raise ValueError("empty duration")

        value = value.replace(",", ":").replace(".", ":").replace(";", ":")
        parts = value.split(":")
        if len(parts) != 2:
            raise ValueError("invalid duration format")

        hours_text = parts[0].strip()
        minutes_text = parts[1].strip()

        if not hours_text.isdigit() or not minutes_text.isdigit():
            raise ValueError("invalid duration numbers")

        hours = int(hours_text)
        minutes = int(minutes_text)

        if hours < 0 or minutes < 0 or minutes > 59:
            raise ValueError("duration out of range")

        total = (hours * 60) + minutes
        if total <= 0:
            raise ValueError("duration must be positive")
        return total

    def __init__(self, parent, manager, task=None):
        title = _("Görev düzenle") if task else _("Görev ekle")
        super().__init__(parent, title=title, size=(620, 720))

        self.parent_dialog = parent
        self.manager = manager
        self.task = task
        self.station_map = self._get_open_list_stations()
        self.day_checkboxes = {}

        self.main_sizer = wx.BoxSizer(wx.VERTICAL)
        self.input_panel = wx.Panel(self)
        input_sizer = wx.BoxSizer(wx.VERTICAL)

        # İstasyon listesi
        input_sizer.Add(wx.StaticText(self.input_panel, label=_("İstasyon listesi")), 0, wx.ALL, 6)

        self.station_list = wx.ListBox(self.input_panel, name=_("İstasyon listesi"))
        self.station_list.AppendItems(
            [s.get("name", _("Bilinmeyen istasyon")) for s in self.station_map]
        )
        input_sizer.Add(self.station_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        # Tarih
        date_row = wx.BoxSizer(wx.HORIZONTAL)
        date_row.Add(wx.StaticText(self.input_panel, label=_("Tarih:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
        self.date_text = wx.TextCtrl(self.input_panel, value="16.04.2026", name=_("Tarih"))
        date_row.Add(self.date_text, 1)
        input_sizer.Add(date_row, 0, wx.EXPAND | wx.ALL, 6)

        # Saat
        time_row = wx.BoxSizer(wx.HORIZONTAL)
        time_row.Add(wx.StaticText(self.input_panel, label=_("Saat ve dakika:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
        self.time_text = wx.TextCtrl(self.input_panel, value="04:24", name=_("Saat"))
        time_row.Add(self.time_text, 1)
        input_sizer.Add(time_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        # Süre
        duration_row = wx.BoxSizer(wx.HORIZONTAL)
        duration_row.Add(wx.StaticText(self.input_panel, label=_("Süre:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
        self.duration_text = wx.TextCtrl(self.input_panel, value="0:30", name=_("Süre"))
        duration_row.Add(self.duration_text, 1)
        input_sizer.Add(duration_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)


        # Tekrar
        recurrence_row = wx.BoxSizer(wx.HORIZONTAL)
        recurrence_row.Add(wx.StaticText(self.input_panel, label=_("Tekrar:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
        self.recurrence_choice = wx.Choice(
            self.input_panel,
            choices=RECURRENCE_OPTIONS,
            name=_("Tekrar"),
        )
        self.recurrence_choice.SetSelection(0)
        recurrence_row.Add(self.recurrence_choice, 1)
        input_sizer.Add(recurrence_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        # Seçili günler
        days_box = wx.StaticBoxSizer(wx.VERTICAL, self.input_panel, label=_("Seçili günler"))
        days_grid = wx.GridSizer(0, 2, 4, 8)

        for label, day_num in WEEKDAY_LABELS:
            cb = wx.CheckBox(self.input_panel, label=label, name=label)
            self.day_checkboxes[day_num] = cb
            days_grid.Add(cb, 0, wx.EXPAND | wx.ALL, 2)

        days_box.Add(days_grid, 0, wx.EXPAND | wx.ALL, 4)
        input_sizer.Add(days_box, 0, wx.EXPAND | wx.ALL, 10)

        # Kayıt bitince
        action_box = wx.StaticBoxSizer(wx.VERTICAL, self.input_panel, label=_("Kayıt bitince"))

        self.after_nothing = wx.RadioButton(
            self.input_panel,
            label=_("Hiçbir şey yapma"),
            style=wx.RB_GROUP,
            name=_("Hiçbir şey yapma"),
        )
        self.after_exit = wx.RadioButton(
            self.input_panel,
            label=_("Programı kapat"),
            name=_("Programı kapat"),
        )
        self.after_shutdown = wx.RadioButton(
            self.input_panel,
            label=_("Bilgisayarı kapat"),
            name=_("Bilgisayarı kapat"),
        )

        self.after_nothing.SetValue(True)
        action_box.Add(self.after_nothing, 0, wx.ALL, 4)
        action_box.Add(self.after_exit, 0, wx.ALL, 4)
        action_box.Add(self.after_shutdown, 0, wx.ALL, 4)
        input_sizer.Add(action_box, 0, wx.EXPAND | wx.ALL, 10)

        # Butonlar
        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.save_btn = wx.Button(self.input_panel, label=_("Kaydet"), name=_("Kaydet"))
        self.cancel_btn = wx.Button(self.input_panel, label=_("İptal"), name=_("İptal"))
        self.save_btn.SetDefault()

        btns.AddStretchSpacer()
        btns.Add(self.save_btn, 0, wx.ALL, 6)
        btns.Add(self.cancel_btn, 0, wx.ALL, 6)
        input_sizer.Add(btns, 0, wx.EXPAND)

        self.input_panel.SetSizer(input_sizer)
        self.main_sizer.Add(self.input_panel, 1, wx.EXPAND)
        self.SetSizer(self.main_sizer)

        self.recurrence_choice.Bind(wx.EVT_CHOICE, self.on_recurrence_changed)
        self.save_btn.Bind(wx.EVT_BUTTON, self.on_save)
        self.cancel_btn.Bind(wx.EVT_BUTTON, self.on_cancel)
        self.Bind(wx.EVT_CLOSE, self._on_close)

        self._load_task()
        self.on_recurrence_changed(None)
        self.CentreOnParent()

        if self.station_map and self.station_list.GetSelection() == wx.NOT_FOUND:
            self.station_list.SetSelection(0)

        self.station_list.SetFocus()

    def _get_open_list_stations(self):
        stations = []
        for s in getattr(self.parent_dialog.parent, "stations", []) or []:
            url = s.get("url_resolved") or s.get("url")
            if url:
                stations.append(dict(s))
        return stations

    def _load_task(self):
        dt = datetime.now() + timedelta(minutes=5)
        if self.task:
            dt = self.manager._parse_datetime(self.task.get("next_run")) or dt

        self.date_text.SetValue(self._format_date_text(dt))
        self.time_text.SetValue(self._format_time_text(dt))
        self.duration_text.SetValue(self._format_duration_text(int((self.task or {}).get("duration_minutes", 30))))

        rec = (self.task or {}).get("recurrence", "once")
        sel = 0 if rec == "once" else 1 if rec == "daily" else 2
        self.recurrence_choice.SetSelection(sel)

        days = set((self.task or {}).get("days", []) or [])
        for day_num, cb in self.day_checkboxes.items():
            cb.SetValue(day_num in days)

        action = (self.task or {}).get("after_action", "nothing")
        self.after_nothing.SetValue(action == "nothing")
        self.after_exit.SetValue(action == "exit_program")
        self.after_shutdown.SetValue(action == "shutdown_computer")

        station = (self.task or {}).get("station") or {}
        url = station.get("url_resolved") or station.get("url")
        if url:
            for i, s in enumerate(self.station_map):
                if (s.get("url_resolved") or s.get("url")) == url:
                    self.station_list.SetSelection(i)
                    break

    def on_recurrence_changed(self, event):
        use_days = self.recurrence_choice.GetSelection() == 2
        for cb in self.day_checkboxes.values():
            cb.Enable(use_days)
            if not use_days:
                cb.SetValue(False)

        if event:
            event.Skip()

    def _get_after_action(self):
        if self.after_exit.GetValue():
            return "exit_program"
        if self.after_shutdown.GetValue():
            return "shutdown_computer"
        return "nothing"

    def _build_datetime(self):
        date_value = self._parse_date_text(self.date_text.GetValue())
        hours, minutes = self._parse_time_text(self.time_text.GetValue())
        return date_value.replace(hour=hours, minute=minutes)

    def on_save(self, event):
        idx = self.station_list.GetSelection()
        if idx == wx.NOT_FOUND or not self.station_map:
            nvda_announcer.announce_error(_("İstasyon seçin"))
            self.station_list.SetFocus()
            return

        try:
            next_run = self._build_datetime()
        except Exception:
            nvda_announcer.announce_error(_("Geçersiz tarih veya saat"))
            self.date_text.SetFocus()
            return

        if next_run <= datetime.now():
            nvda_announcer.announce_error(_("Zaman gelecekte olmalı"))
            self.time_text.SetFocus()
            return

        try:
            duration_minutes = self._parse_duration_text(self.duration_text.GetValue())
        except Exception:
            nvda_announcer.announce_error(_("Geçersiz süre. Saat:dakika biçimini kullanın"))
            self.duration_text.SetFocus()
            return

        rec_sel = self.recurrence_choice.GetSelection()
        recurrence = "once" if rec_sel == 0 else "daily" if rec_sel == 1 else "weekly_days"

        days = []
        if recurrence == "weekly_days":
            for day_num, cb in self.day_checkboxes.items():
                if cb.GetValue():
                    days.append(day_num)

            if not days:
                nvda_announcer.announce_error(_("Gün seçin"))
                first_day_cb = self.day_checkboxes.get(0)
                if first_day_cb:
                    first_day_cb.SetFocus()
                return

        task_data = {
            "station": dict(self.station_map[idx]),
            "next_run": next_run.isoformat(timespec="minutes"),
            "duration_minutes": duration_minutes,
            "recurrence": recurrence,
            "days": days,
            "after_action": self._get_after_action(),
            "enabled": True,
        }

        if self.task:
            self.manager.update_task(self.task["id"], task_data)
            nvda_announcer.speak_unicode(_("Görev güncellendi"))
        else:
            self.manager.add_task(task_data)
            nvda_announcer.speak_unicode(_("Görev eklendi"))

        self.SetReturnCode(wx.ID_OK)
        wx.CallAfter(self.EndModal, wx.ID_OK)

    def on_cancel(self, event):
        self.SetReturnCode(wx.ID_CANCEL)
        wx.CallAfter(self.EndModal, wx.ID_CANCEL)

    def _on_close(self, event):
        if self.IsModal():
            self.SetReturnCode(wx.ID_CANCEL)
            self.EndModal(wx.ID_CANCEL)
            return
        event.Skip()

class RecordSchedulerDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(parent, title=_("Kayıt Zamanlayıcısı"), size=(760, 420))
        self.parent = parent
        self.manager = parent.record_schedule_manager
        self.selected_task_id = None

        panel = wx.Panel(self)
        main = wx.BoxSizer(wx.VERTICAL)

        main.Add(wx.StaticText(panel, label=_("Görevler")), 0, wx.ALL, 6)

        self.task_list = wx.ListCtrl(
            panel,
            style=wx.LC_REPORT | wx.BORDER_SUNKEN | wx.LC_SINGLE_SEL
        )
        self.task_list.InsertColumn(0, _("İstasyon"), width=220)
        self.task_list.InsertColumn(1, _("Başlangıç"), width=150)
        self.task_list.InsertColumn(2, _("Süre"), width=70)
        self.task_list.InsertColumn(3, _("Tekrar"), width=120)
        self.task_list.InsertColumn(4, _("Kayıt bitince"), width=160)
        self.task_list.InsertColumn(5, _("Windows"), width=150)

        main.Add(self.task_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.add_btn = wx.Button(panel, label=_("Görev ekle"))
        self.close_btn = wx.Button(panel, wx.ID_OK, label=_("Kapat"))
        btns.Add(self.add_btn, 0, wx.ALL, 6)
        btns.AddStretchSpacer()
        btns.Add(self.close_btn, 0, wx.ALL, 6)
        main.Add(btns, 0, wx.EXPAND)

        panel.SetSizer(main)

        self.add_btn.Bind(wx.EVT_BUTTON, self.on_add_task)
        self.task_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self.on_task_selected)
        self.task_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.on_edit_task)
        self.task_list.Bind(wx.EVT_CONTEXT_MENU, self.on_context_menu)

        if self.parent.settings.get('dark_mode', False):
            self.apply_dark_theme(panel)

        self.refresh_task_list()
        self.CentreOnParent()
        self.task_list.SetFocus()

    def apply_dark_theme(self, panel):
        dark_bg = wx.Colour(40, 40, 40)
        light_fg = wx.Colour(255, 255, 255)
        control_bg = wx.Colour(60, 60, 60)

        self.SetBackgroundColour(dark_bg)
        panel.SetBackgroundColour(dark_bg)
        self.task_list.SetBackgroundColour(control_bg)
        self.task_list.SetForegroundColour(light_fg)

        for child in panel.GetChildren():
            if isinstance(child, wx.Button):
                continue
            if hasattr(child, 'SetBackgroundColour'):
                child.SetBackgroundColour(dark_bg)
            if hasattr(child, 'SetForegroundColour'):
                child.SetForegroundColour(light_fg)

    def _format_recurrence(self, task):
        rec = task.get('recurrence', 'once')
        if rec == 'daily':
            return _("Her gün")
        if rec == 'weekly_days':
            days = task.get('days', []) or []
            if not days:
                return _("Günleri seç")
            return _("Günler: {days}").format(
                days=', '.join(WEEKDAY_SHORT[d] for d in days if d in WEEKDAY_SHORT)
            )
        return _("Bir kez")

    def _format_after_action(self, task):
        action = task.get('after_action', 'nothing')
        if action == 'exit_program':
            return _("Programı kapat")
        if action == 'shutdown_computer':
            return _("Bilgisayarı kapat")
        return _("Hiçbir şey yapma")

    def _format_scheduler(self, task):
        if task.get('scheduler_enabled'):
            return _("Windows planlayıcısında: {name}").format(
                name=task.get('scheduler_name', '')
            )
        return _("yalnızca program")

    def refresh_task_list(self):
        self.task_list.DeleteAllItems()
        tasks = self.manager.get_tasks()
        self.selected_task_id = None

        for idx, task in enumerate(tasks):
            station = (task.get('station') or {}).get('name', _("Bilinmeyen istasyon"))
            next_run = task.get('next_run', '').replace('T', ' ')
            duration = str(task.get('duration_minutes', 30))

            self.task_list.InsertItem(idx, station)
            self.task_list.SetItem(idx, 1, next_run)
            self.task_list.SetItem(idx, 2, duration)
            self.task_list.SetItem(idx, 3, self._format_recurrence(task))
            self.task_list.SetItem(idx, 4, self._format_after_action(task))
            self.task_list.SetItem(idx, 5, self._format_scheduler(task))
            self.task_list.SetItemData(idx, idx)

    def _selected_task(self):
        if not self.selected_task_id:
            return None
        return self.manager.get_task(self.selected_task_id)

    def _get_selected_task_id(self):
        return self.selected_task_id

    def on_task_selected(self, event):
        idx = event.GetIndex()
        tasks = self.manager.get_tasks()

        if 0 <= idx < len(tasks):
            self.selected_task_id = tasks[idx].get('id')
            task = tasks[idx]
            msg = _(
                "{station}. Zaman: {next_run}. Süre: {duration} dakika. "
                "Tekrar: {recurrence}. Kayıt bitince: {after_action}. {scheduler}"
            ).format(
                station=(task.get('station') or {}).get('name', _("Bilinmeyen istasyon")),
                next_run=task.get('next_run', '').replace('T', ' '),
                duration=task.get('duration_minutes', 30),
                recurrence=self._format_recurrence(task),
                after_action=self._format_after_action(task),
                scheduler=self._format_scheduler(task),
            )
            wx.CallLater(100, lambda: nvda_announcer.speak_unicode(msg))

        event.Skip()

    def on_add_task(self, event):
        dlg = TaskEditDialog(self, self.manager, None)
        if dlg.ShowModal() == wx.ID_OK:
            self.refresh_task_list()
            if self.task_list.GetItemCount() > 0:
                last_index = self.task_list.GetItemCount() - 1
                self.task_list.Select(last_index)
                self.task_list.Focus(last_index)
            self.task_list.SetFocus()
        dlg.Destroy()

    def on_edit_task(self, event):
        task = self._selected_task()
        if not task:
            nvda_announcer.announce_error(_("Görev seçin"))
            return

        old_task_id = task.get('id')
        dlg = TaskEditDialog(self, self.manager, task)

        if dlg.ShowModal() == wx.ID_OK:
            self.refresh_task_list()
            tasks = self.manager.get_tasks()
            for i, t in enumerate(tasks):
                if t.get('id') == old_task_id:
                    self.task_list.Select(i)
                    self.task_list.Focus(i)
                    break
            self.task_list.SetFocus()

        dlg.Destroy()

    def on_context_menu(self, event):
        task = self._selected_task()

        menu = wx.Menu()
        edit_item = menu.Append(-1, _("Düzenle"))
        del_item = menu.Append(-1, _("Sil"))
        menu.AppendSeparator()
        add_win = menu.Append(-1, _("Windows planlayıcıya ekle"))
        rem_win = menu.Append(-1, _("Windows planlayıcıdan sil"))

        if not task:
            edit_item.Enable(False)
            del_item.Enable(False)
            add_win.Enable(False)
            rem_win.Enable(False)
        else:
            if task.get('scheduler_enabled'):
                add_win.Enable(False)
            else:
                rem_win.Enable(False)

        self.Bind(wx.EVT_MENU, self.on_edit_task, edit_item)
        self.Bind(wx.EVT_MENU, self.on_delete_task, del_item)
        self.Bind(wx.EVT_MENU, self.on_add_windows_scheduler, add_win)
        self.Bind(wx.EVT_MENU, self.on_remove_windows_scheduler, rem_win)

        self.PopupMenu(menu)
        menu.Destroy()

    def on_delete_task(self, event):
        task_id = self._get_selected_task_id()
        if not task_id:
            nvda_announcer.announce_error(_("Görev seçin"))
            return

        self.manager.delete_task(task_id)
        self.refresh_task_list()
        nvda_announcer.speak_unicode(_("Görev silindi"))

    def on_add_windows_scheduler(self, event):
        task_id = self._get_selected_task_id()
        if not task_id:
            nvda_announcer.announce_error(_("Görev seçin"))
            return

        ok, message = self.manager.create_windows_scheduler(task_id)
        self.refresh_task_list()

        if ok:
            wx.CallLater(300, lambda: nvda_announcer.speak_unicode(message))
        else:
            wx.MessageBox(message, _("Hata"), wx.OK | wx.ICON_ERROR)

    def on_remove_windows_scheduler(self, event):
        task_id = self._get_selected_task_id()
        if not task_id:
            nvda_announcer.announce_error(_("Görev seçin"))
            return

        ok, message = self.manager.remove_windows_scheduler(task_id)
        self.refresh_task_list()

        if ok:
            wx.CallLater(300, lambda: nvda_announcer.speak_unicode(message))
        else:
            wx.MessageBox(message, _("Hata"), wx.OK | wx.ICON_ERROR)