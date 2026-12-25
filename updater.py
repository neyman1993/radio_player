import os
import sys
import time
import shutil
import zipfile
import subprocess
from pathlib import Path

SKIP_FILES = {
    "settings.pkl",
    "favorites.pkl",
    "history.pkl",
    "playlists.pkl",
    "settings.json",
    "favorites.json",
    "history.json",
    "track_history.json",
    "radio_database.json",
}

SKIP_DIRS = {
    "Recordings",
    "recordings",
}

UPDATER_NAME = "updater.exe"
UPDATER_NEW_NAME = "updater_new.exe"


def log(text):
    print(text, flush=True)


def wait_for_process_to_exit(process_name, timeout=90):
    process_name = process_name.lower()
    start = time.time()
    while time.time() - start < timeout:
        try:
            kwargs = {"capture_output": True, "text": True}
            if hasattr(subprocess, "CREATE_NO_WINDOW"):
                kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            result = subprocess.run(["tasklist"], **kwargs)
            output = (result.stdout or "").lower()
            if process_name not in output:
                return True
        except Exception:
            return True
        time.sleep(1)
    return False


def safe_remove_path(path: Path):
    if not path.exists():
        return
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            path.unlink()
        except Exception:
            pass


def should_skip(relative_path: Path):
    parts = relative_path.parts
    if not parts:
        return True
    if parts[0] in SKIP_DIRS:
        return True
    if len(parts) == 1 and parts[0] in SKIP_FILES:
        return True
    return False


def find_payload_root(unpack_dir: Path):
    if (unpack_dir / "radio_player.exe").exists():
        return unpack_dir
    children = [p for p in unpack_dir.iterdir() if p.is_dir()]
    if len(children) == 1 and (children[0] / "radio_player.exe").exists():
        return children[0]
    return unpack_dir


def copy_update_files(source_root: Path, target_dir: Path):
    for src in source_root.rglob("*"):
        if src.is_dir():
            continue
        relative = src.relative_to(source_root)
        if should_skip(relative):
            log(f"Пропущено: {relative}")
            continue
        dst = target_dir / relative
        if relative.name.lower() == UPDATER_NAME:
            dst = dst.with_name(UPDATER_NEW_NAME)
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            if dst.exists():
                safe_remove_path(dst)
            shutil.copy2(src, dst)
            log(f"Обновлено: {relative}")
        except Exception as e:
            log(f"Ошибка копирования {relative}: {e}")


def main():
    if len(sys.argv) < 4:
        print("Usage: updater.exe <zip_path> <target_dir> <main_exe_name>")
        return 1

    zip_path = Path(sys.argv[1])
    target_dir = Path(sys.argv[2])
    main_exe_name = sys.argv[3]

    if not zip_path.exists():
        log(f"ZIP не найден: {zip_path}")
        return 2
    if not target_dir.exists():
        log(f"Папка программы не найдена: {target_dir}")
        return 3

    log("Ожидание закрытия программы...")
    wait_for_process_to_exit(main_exe_name, timeout=90)

    temp_dir = target_dir / "_update_temp_unpack"
    safe_remove_path(temp_dir)
    temp_dir.mkdir(parents=True, exist_ok=True)

    try:
        log("Распаковка обновления...")
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(temp_dir)

        payload_root = find_payload_root(temp_dir)

        log("Замена файлов...")
        copy_update_files(payload_root, target_dir)

        log("Очистка временных файлов...")
        safe_remove_path(temp_dir)
        try:
            zip_path.unlink()
        except Exception:
            pass

        main_exe = target_dir / main_exe_name
        if main_exe.exists():
            log("Запуск программы...")
            subprocess.Popen([str(main_exe)], cwd=str(target_dir))

        log("Готово.")
        return 0
    except Exception as e:
        log(f"Ошибка обновления: {e}")
        return 10


if __name__ == "__main__":
    raise SystemExit(main())
