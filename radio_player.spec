# -*- mode: python ; coding: utf-8 -*-
import sys

_dll_prefix = 'x86/' if sys.maxsize <= 2**32 else ''

a = Analysis(
    ['radio_player.py'],
    pathex=[],
    binaries=[(_dll_prefix + 'bass.dll', '.'), (_dll_prefix + 'basshls.dll', '.'), (_dll_prefix + 'bass_aac.dll', '.')],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='radio_player',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version='version_info.txt',
    contents_directory='lib',
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='radio_player',
)
