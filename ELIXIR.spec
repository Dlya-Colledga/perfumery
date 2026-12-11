"""Windows PyInstaller one-file executable. Run: pyinstaller --noconfirm ELIXIR.spec."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules


project = Path(SPECPATH)
resources = [
    (str(project / "app" / "templates"), "app/templates"),
    (str(project / "app" / "static"), "app/static"),
    (str(project / "migrations"), "migrations"),
    (str(project / "alembic.ini"), "."),
    (str(project / "data" / "catalog"), "data/catalog"),
]
brand_assets = project / "data" / "tmp" / "brand-assets"
if brand_assets.is_dir():
    resources.append((str(brand_assets), "data/tmp/brand-assets"))

analysis = Analysis(
    [str(project / "launcher.py")],
    pathex=[str(project)],
    binaries=[],
    datas=resources + collect_data_files("tzdata"),
    hiddenimports=(
        collect_submodules("alembic")
        + collect_submodules("sqlalchemy.dialects.sqlite")
        + ["uvicorn.protocols.http.h11_impl", "uvicorn.lifespan.on", "tzdata.zoneinfo"]
    ),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "playwright", "ruff", "tkinter"],
    noarchive=False,
)
packed = PYZ(analysis.pure)
exe = EXE(
    packed,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="ELIXIR",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)
