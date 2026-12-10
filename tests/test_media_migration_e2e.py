"""CLI acceptance on isolated, migrated SQLite and temporary image directories."""

import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

from sqlalchemy.orm import Session

from app.models import MediaAsset, ProductImage
from app.services.media import upload
from tests.test_media_overhaul import png


def _run(engine, tmp_path, *flags):
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.migrate_media",
            "--database",
            engine.url.database,
            "--legacy-root",
            str(tmp_path / "legacy"),
            "--media-root",
            str(tmp_path / "media"),
            "--backup-root",
            str(tmp_path / "backups"),
            "--report",
            str(tmp_path / "report.json"),
            *flags,
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def _report(result, tmp_path):
    report = json.loads(result.stdout)
    assert report == json.loads((tmp_path / "report.json").read_text())
    return report


def _photo(db, name, order):
    photo = ProductImage(product_id=1, path=f"/static/images/products/{name}", sort_order=order)
    db.add(photo)
    return photo


def test_cli_preflight_blocks_missing_and_corrupt_without_backup(isolated_db, tmp_path):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "unrelated.png").write_bytes(png())
    (legacy / "broken.png").write_bytes(b"broken")
    with Session(isolated_db) as db:
        _photo(db, "absent.png", 0)
        _photo(db, "broken.png", 1)
        db.commit()
    for flags in ((), ("--apply",), ("--apply",)):
        result = _run(isolated_db, tmp_path, *flags)
        assert result.returncode == 1
        report = _report(result, tmp_path)
        assert len(report["errors"]) == 2
        assert not report["migrated"]
        assert not report["applied"]
        assert "backup" not in report
        assert not (tmp_path / "backups").exists()
        assert not (tmp_path / "media").exists()
    assert (legacy / "unrelated.png").read_bytes() == png()
    assert (legacy / "broken.png").read_bytes() == b"broken"


def test_cli_apply_backup_and_reapply(isolated_db, tmp_path):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    source = legacy / "photo.png"
    raw = png()
    source.write_bytes(raw)
    with Session(isolated_db) as db:
        photo = _photo(db, source.name, 0)
        db.commit()
        photo_id = photo.id
    result = _run(isolated_db, tmp_path)
    assert result.returncode == 0
    dry_run = _report(result, tmp_path)
    assert dry_run["migrated"][0]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert not dry_run["applied"]
    assert not (tmp_path / "backups").exists()
    result = _run(isolated_db, tmp_path, "--apply")
    assert result.returncode == 0, result.stderr
    applied = _report(result, tmp_path)
    assert applied["applied"]
    with sqlite3.connect(applied["backup"]) as backup:
        assert backup.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert backup.execute("SELECT COUNT(*) FROM media_assets").fetchone() == (0,)
        assert backup.execute(
            "SELECT media_asset_id FROM product_images WHERE id=?", (photo_id,)
        ).fetchone() == (None,)
    root = tmp_path / "media"
    files_before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*.webp")}
    assert len(files_before) == 2
    with Session(isolated_db) as db:
        photo = db.get(ProductImage, photo_id)
        assert photo.path.endswith(source.name)
        asset = db.get(MediaAsset, photo.media_asset_id)
        assert asset.checksum == hashlib.sha256(raw).hexdigest()
        assert asset.url == applied["migrated"][0]["media_url"]
    result = _run(isolated_db, tmp_path, "--apply")
    assert result.returncode == 0
    repeated = _report(result, tmp_path)
    assert repeated["applied"] and repeated["skipped"] == [photo_id]
    assert not repeated["migrated"]
    assert files_before == {p.relative_to(root): p.read_bytes() for p in root.rglob("*.webp")}
    assert source.read_bytes() == raw


def test_cli_apply_reports_storage_failure_and_rolls_back(isolated_db, tmp_path):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    source = legacy / "photo.png"
    source.write_bytes(png())
    root = tmp_path / "media"
    with Session(isolated_db) as db:
        asset = upload(db, png(), source.name, root=root)
        _photo(db, source.name, 0)
        db.commit()
        (root / asset.storage_key).unlink()
    result = _run(isolated_db, tmp_path, "--apply")
    assert result.returncode == 1
    report = _report(result, tmp_path)
    assert report["errors"] and not report["applied"]
    assert Path(report["backup"]).is_file()
    with Session(isolated_db) as db:
        photo = db.query(ProductImage).one()
        assert photo.media_asset_id is None
    assert source.read_bytes() == png()


def test_cli_audit_includes_unknown_without_removing_files(isolated_db, tmp_path):
    root = tmp_path / "media"
    (root / "products").mkdir(parents=True)
    orphan = root / "products" / ("a" * 32 + ".webp")
    unknown = root / "products" / "random.txt"
    orphan.write_bytes(png())
    unknown.write_bytes(b"keep me")
    result = _run(isolated_db, tmp_path, "--audit")
    assert result.returncode == 0
    report = _report(result, tmp_path)
    assert report["orphan"] == [orphan.relative_to(root).as_posix()]
    assert report["unknown"] == [unknown.relative_to(root).as_posix()]
    assert orphan.read_bytes() == png()
    assert unknown.read_bytes() == b"keep me"
