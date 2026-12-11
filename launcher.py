"""Standalone entry point for the portable ÉLIXIR Windows executable.

PyInstaller unpacks read-only application resources to sys._MEIPASS. User data
always lives next to the executable (or in ELIXIR_HOME for managed installs).
"""

from __future__ import annotations

import argparse
import getpass
import io
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen


def configure_windows_console() -> None:
    """Allow Cyrillic console output even when Windows defaults to cp1252."""
    if os.name != "nt":
        return
    import ctypes

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ctypes.windll.kernel32.SetConsoleOutputCP(65001)
    ctypes.windll.kernel32.SetConsoleCP(65001)


def resource_root() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def working_root() -> Path:
    override = os.environ.get("ELIXIR_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def configure_working_directory() -> Path:
    home = working_root()
    home.mkdir(parents=True, exist_ok=True)
    os.chdir(home)
    return home


def _create_first_run_placeholder() -> None:
    """Register an original neutral illustration for the catalog importer."""
    from PIL import Image, ImageDraw

    from app.core.database import SessionLocal
    from app.services.media import upload
    from scripts.import_catalog import MOCK_ORIGINAL

    illustration = Image.new("RGB", (620, 760), "#f8f5ef")
    painter = ImageDraw.Draw(illustration)
    painter.rounded_rectangle((140, 150, 480, 635), radius=25, fill="#e8dfd2")
    painter.rounded_rectangle((240, 85, 380, 210), radius=17, fill="#544438")
    painter.rounded_rectangle((175, 230, 445, 585), radius=22, fill="#aa8961")
    painter.rounded_rectangle((195, 365, 425, 460), radius=9, fill="#f8f5ef")
    painter.text((268, 402), "ELIXIR", fill="#191715")
    buffer = io.BytesIO()
    illustration.save(buffer, format="PNG")
    with SessionLocal.begin() as db:
        upload(
            db,
            buffer.getvalue(),
            MOCK_ORIGINAL,
            asset_type="products",
            alt_text="Общая иллюстрация парфюмерии, не фотография конкретного товара",
        )


def _admin_credentials() -> None:
    """Ask for the owner's credentials only on an empty database."""
    if os.environ.get("ELIXIR_ADMIN_PASSWORD"):
        return
    if not sys.stdin.isatty():
        print("Нет интерактивной консоли: администратор не будет создан.")
        print("Для создания задайте ELIXIR_ADMIN_EMAIL и ELIXIR_ADMIN_PASSWORD.")
        return

    print("\nПервый запуск ÉLIXIR: создание администратора.")
    email = input("Email администратора [admin@elixir.example.test]: ").strip()
    if email:
        os.environ["ELIXIR_ADMIN_EMAIL"] = email
    while True:
        password = getpass.getpass("Пароль (не менее 12 символов): ")
        if len(password) < 12:
            print("Пароль должен содержать минимум 12 символов.")
            continue
        if password != getpass.getpass("Повторите пароль: "):
            print("Пароли не совпадают.")
            continue
        os.environ["ELIXIR_ADMIN_PASSWORD"] = password
        break


def initialize_if_missing() -> bool:
    """Initialize a new installation, never migrate or replace an existing DB."""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy.engine import make_url

    from app.core.settings import get_settings

    url = make_url(get_settings().database_url)
    if url.get_backend_name() != "sqlite" or url.database in (None, ":memory:"):
        return False
    database_path = Path(url.database)
    if database_path.exists():
        return False

    print(f"Создание новой базы: {database_path.resolve()}")
    database_path.parent.mkdir(parents=True, exist_ok=True)
    config = Config(str(resource_root() / "alembic.ini"))
    config.set_main_option("script_location", str(resource_root() / "migrations"))
    config.set_main_option("prepend_sys_path", str(resource_root()))
    command.upgrade(config, "head")

    # The image is generated here and belongs to this new installation.
    _create_first_run_placeholder()
    _admin_credentials()
    try:
        from scripts.seed import seed

        result = seed()
    finally:
        # Credentials are only needed during initial database seeding.
        os.environ.pop("ELIXIR_ADMIN_PASSWORD", None)
    print(f"Каталог создан: {result.get('products_created', 0)} товаров.")
    return True


def _open_browser_when_ready(url: str) -> None:
    for _ in range(80):
        try:
            with urlopen(f"{url}/health", timeout=0.4) as response:
                if response.status == 200:
                    webbrowser.open(url)
                    return
        except (OSError, URLError):
            time.sleep(0.25)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Запуск интернет-магазина ÉLIXIR")
    parser.add_argument("--port", type=int, default=8000, help="Локальный порт (8000)")
    parser.add_argument("--no-browser", action="store_true", help="Не открывать браузер")
    parser.add_argument("--init-only", action="store_true", help="Создать БД и завершить работу")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("Порт должен быть в диапазоне 1–65535")

    home = configure_working_directory()
    print(f"ÉLIXIR: данные магазина: {home}", flush=True)
    initialize_if_missing()
    if args.init_only:
        return 0

    # Application modules are imported after choosing the data directory.
    import uvicorn

    from app.main import app

    url = f"http://127.0.0.1:{args.port}"
    print(f"Откройте {url} (остановка: Ctrl+C)", flush=True)
    if not args.no_browser:
        threading.Thread(target=_open_browser_when_ready, args=(url,), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=args.port, loop="asyncio", http="h11")
    return 0


if __name__ == "__main__":
    try:
        configure_windows_console()
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception as exc:
        print(f"\nНе удалось запустить ÉLIXIR: {exc}", file=sys.stderr)
        if sys.stdin.isatty():
            input("Нажмите Enter, чтобы закрыть окно...")
        sys.exit(1)
