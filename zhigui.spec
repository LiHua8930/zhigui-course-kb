# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：生成 Windows 单文件可执行程序 ZhiGui.exe。"""
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

datas = [
    ('web', 'web'),
    ('data/seed', 'data/seed'),
    ('config.yaml', '.'),
]
datas += collect_data_files('pptx')

hiddenimports = (
    collect_submodules('uvicorn')
    + collect_submodules('anyio')
    + [
        'multipart',
        'multipart.multipart',
        'yaml',
        'pypdf',
        'pptx',
        'httptools',
        'websockets',
        'watchfiles',
        'h11',
    ]
)

a = Analysis(
    ['desktop.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['pytest', 'tkinter', 'matplotlib', 'IPython'],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='ZhiGui',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
