# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：生成 Windows 单文件可执行程序 ZhiGui.exe。

打包为窗口程序（console=False），运行时不出现黑色命令行窗口，
界面为基于系统 WebView2 的独立原生窗口（pywebview）。
"""
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

datas = [
    ('web', 'web'),
    ('data/seed', 'data/seed'),
    ('config.yaml', '.'),
    ('assets/zhigui.ico', 'assets'),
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
        'webview',
        'webview.platforms.edgechromium',
        'webview.platforms.winforms',
        'webview.http',
        'clr',
        'clr_loader',
        'pythonnet',
        'proxy_tools',
        'bottle',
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
    excludes=['pytest', 'matplotlib', 'IPython'],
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
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='assets/zhigui.ico',
)
