from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path

VARIANTS = {
    "Modified Roundels": "https://raw.githubusercontent.com/jaek898/wt-localization/main/Modified%20Roundels/units.csv",
    "Default Roundels": "https://raw.githubusercontent.com/jaek898/wt-localization/main/Default%20Roundels/units.csv",
    "Standard": "https://raw.githubusercontent.com/jaek898/wt-localization/main/Standard/units.csv",
}

MESSAGES: dict[str, dict[str, str]] = {
    "uk": {
        "header": "=== Оновлення units.csv для War Thunder ({variant}) ===",
        "wt_not_found_auto": "Не вдалося автоматично знайти папку War Thunder.",
        "wt_prompt": "Введіть шлях до папки War Thunder (або Enter для виходу): ",
        "wt_invalid": "У папці '{path}' не знайдено config.blk або aces.exe. Спробуйте ще раз.",
        "wt_missing": "ПОМИЛКА: папку War Thunder не знайдено.",
        "wt_dir": "Папка гри: {path}",
        "cfg_missing": "config.blk не знайдено (пропущено)",
        "cfg_already_on": "вже увімкнено (testLocalization:b=yes)",
        "cfg_dry_run": "потрібно увімкнути testLocalization:b=yes (dry-run, не змінено)",
        "cfg_enabled": "увімкнено testLocalization:b=yes (бекап: config.blk.bak)",
        "cfg_line": "config.blk: {status}",
        "downloading": "Завантаження з GitHub: {url}",
        "err_too_small": "Файл занадто малий ({size} байт) — скасовано для безпеки.",
        "err_bad_csv": "Завантажений файл не схожий на валідний units.csv.",
        "err_download": "ПОМИЛКА завантаження: {err}",
        "downloaded": "Завантажено: {size} байт",
        "dry_run_ok": "[DRY-RUN] Валідація пройшла успішно. Цільовий файл: {target}",
        "backup_created": "Створено бекап: {bak}",
        "done": "ГОТОВО! Оновлено: {target}",
        "hint_switch_lang": "\nЯкщо гра зараз запущена — змініть мову гри туди й назад (напр. Укр -> Англ -> Укр).",
        "err_generic": "ПОМИЛКА: {err}",
        "press_enter": "\nНатисніть Enter для виходу...",
    },
    "en": {
        "header": "=== War Thunder units.csv Updater ({variant}) ===",
        "wt_not_found_auto": "Could not automatically locate the War Thunder folder.",
        "wt_prompt": "Enter the path to your War Thunder folder (or press Enter to exit): ",
        "wt_invalid": "config.blk or aces.exe was not found in '{path}'. Please try again.",
        "wt_missing": "ERROR: War Thunder folder not found.",
        "wt_dir": "Game folder: {path}",
        "cfg_missing": "config.blk not found (skipped)",
        "cfg_already_on": "already enabled (testLocalization:b=yes)",
        "cfg_dry_run": "needs testLocalization:b=yes (dry-run, not modified)",
        "cfg_enabled": "enabled testLocalization:b=yes (backup: config.blk.bak)",
        "cfg_line": "config.blk: {status}",
        "downloading": "Downloading from GitHub: {url}",
        "err_too_small": "Downloaded file is too small ({size} bytes) — aborted for safety.",
        "err_bad_csv": "Downloaded file does not look like a valid units.csv.",
        "err_download": "Download ERROR: {err}",
        "downloaded": "Downloaded: {size} bytes",
        "dry_run_ok": "[DRY-RUN] Validation succeeded. Target file: {target}",
        "backup_created": "Backup created: {bak}",
        "done": "DONE! Updated: {target}",
        "hint_switch_lang": "\nIf the game is currently running, switch the game language back and forth (e.g., English -> another -> English).",
        "err_generic": "ERROR: {err}",
        "press_enter": "\nPress Enter to exit...",
    },
}

CONFIG_FILENAME = "wt_units_updater.json"
_MIN_UNITS_BYTES = 100_000
_COMMON_WT_PATHS = (
    r"D:\steam\steamapps\common\War Thunder",
    r"C:\Program Files (x86)\Steam\steamapps\common\War Thunder",
    r"D:\SteamLibrary\steamapps\common\War Thunder",
    r"E:\SteamLibrary\steamapps\common\War Thunder",
    r"C:\Games\War Thunder",
    r"D:\Games\War Thunder",
)


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _is_wt_dir(path: Path) -> bool:
    return path.is_dir() and ((path / "config.blk").is_file() or (path / "aces.exe").is_file())


def _load_saved_wt_dir(cfg_path: Path) -> Path | None:
    if not cfg_path.is_file():
        return None
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        raw = data.get("wt_dir") if isinstance(data, dict) else None
        if isinstance(raw, str) and raw.strip():
            p = Path(raw.strip())
            if _is_wt_dir(p):
                return p
    except Exception:
        pass
    return None


def _save_wt_dir(cfg_path: Path, wt_dir: Path) -> None:
    try:
        cfg_path.write_text(
            json.dumps({"wt_dir": str(wt_dir)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def _find_steam_wt_dirs() -> list[Path]:
    found: list[Path] = []
    steam_roots: list[Path] = []
    try:
        import winreg  # type: ignore[import-not-found]

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            val, _ = winreg.QueryValueEx(key, "SteamPath")
            if isinstance(val, str) and val.strip():
                steam_roots.append(Path(val.strip()))
    except Exception:
        pass

    libraries: list[Path] = list(steam_roots)
    for root in steam_roots:
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            try:
                text = vdf.read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                    lib = Path(m.group(1).replace("\\\\", "\\"))
                    if lib not in libraries:
                        libraries.append(lib)
            except Exception:
                pass

    for lib in libraries:
        candidate = lib / "steamapps" / "common" / "War Thunder"
        if candidate not in found:
            found.append(candidate)
    return found


def detect_wt_dir(
    explicit: str | None,
    cfg_path: Path,
    non_interactive: bool,
    msg: dict[str, str],
) -> Path | None:
    if explicit:
        p = Path(explicit.strip().strip('"'))
        return p if _is_wt_dir(p) else None

    saved = _load_saved_wt_dir(cfg_path)
    if saved is not None:
        return saved

    app_dir = _app_dir()
    if _is_wt_dir(app_dir):
        return app_dir

    for cand in _find_steam_wt_dirs():
        if _is_wt_dir(cand):
            return cand

    for raw in _COMMON_WT_PATHS:
        cand = Path(raw)
        if _is_wt_dir(cand):
            return cand

    if non_interactive:
        return None

    print(msg["wt_not_found_auto"])
    while True:
        try:
            raw = input(msg["wt_prompt"]).strip().strip('"')
        except EOFError:
            return None
        if not raw:
            return None
        cand = Path(raw)
        if _is_wt_dir(cand):
            _save_wt_dir(cfg_path, cand)
            return cand
        print(msg["wt_invalid"].format(path=cand))


def ensure_test_localization(wt_dir: Path, dry_run: bool, msg: dict[str, str]) -> str:
    cfg = wt_dir / "config.blk"
    if not cfg.is_file():
        return msg["cfg_missing"]

    text = cfg.read_text(encoding="utf-8", errors="ignore")
    if re.search(r"^\s*testLocalization\s*:\s*b\s*=\s*yes\b", text, flags=re.MULTILINE):
        return msg["cfg_already_on"]

    if dry_run:
        return msg["cfg_dry_run"]

    bak = wt_dir / "config.blk.bak"
    if not bak.exists():
        shutil.copy2(cfg, bak)

    if re.search(r"^\s*testLocalization\s*:\s*b\s*=\s*no\b", text, flags=re.MULTILINE):
        new_text = re.sub(
            r"(^\s*testLocalization\s*:\s*b\s*=\s*)no\b",
            r"\1yes",
            text,
            count=1,
            flags=re.MULTILINE,
        )
    elif re.search(r"\bdebug\s*\{", text):
        new_text = re.sub(
            r"(\bdebug\s*\{)",
            r"\1\n  testLocalization:b=yes",
            text,
            count=1,
        )
    else:
        new_text = text.rstrip() + "\n\ndebug{\n  testLocalization:b=yes\n}\n"

    cfg.write_text(new_text, encoding="utf-8", newline="\n")
    return msg["cfg_enabled"]


def download_units_csv(url: str, msg: dict[str, str], timeout: float = 25.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "wt-units-updater/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    if len(data) < _MIN_UNITS_BYTES:
        raise ValueError(msg["err_too_small"].format(size=len(data)))
    head = data[:256].decode("utf-8", errors="ignore")
    if "<ID|" not in head and ";" not in head:
        raise ValueError(msg["err_bad_csv"])
    return data


def _run(args: argparse.Namespace, msg: dict[str, str]) -> int:
    url = VARIANTS[args.variant]
    cfg_path = _app_dir() / CONFIG_FILENAME

    print(msg["header"].format(variant=args.variant))
    wt_dir = detect_wt_dir(args.wt_dir, cfg_path, args.non_interactive, msg)
    if wt_dir is None:
        print(msg["wt_missing"])
        return 1
    print(msg["wt_dir"].format(path=wt_dir))

    loc_status = ensure_test_localization(wt_dir, args.dry_run, msg)
    print(msg["cfg_line"].format(status=loc_status))

    print(msg["downloading"].format(url=url))
    try:
        payload = download_units_csv(url, msg)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ValueError) as exc:
        print(msg["err_download"].format(err=exc))
        return 1
    print(msg["downloaded"].format(size=f"{len(payload):,}".replace(",", " ")))

    target = wt_dir / "lang" / "units.csv"
    if args.dry_run:
        print(msg["dry_run_ok"].format(target=target))
        return 0

    target.parent.mkdir(parents=True, exist_ok=True)
    bak = wt_dir / "lang" / "units.csv.bak"
    if target.is_file() and not bak.exists():
        shutil.copy2(target, bak)
        print(msg["backup_created"].format(bak=bak))

    tmp = target.with_suffix(".csv.tmp")
    tmp.write_bytes(payload)
    os.replace(tmp, target)
    print(msg["done"].format(target=target))
    print(msg["hint_switch_lang"])
    return 0


def main(default_variant: str = "Modified Roundels", default_lang: str = "uk") -> int:
    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="Portable War Thunder units.csv updater (jaek898/wt-localization)")
    parser.add_argument("--wt-dir", default=None, help="Path to War Thunder folder")
    parser.add_argument("--variant", choices=tuple(VARIANTS.keys()), default=default_variant)
    parser.add_argument("--lang", choices=("uk", "en"), default=default_lang)
    parser.add_argument("--dry-run", action="store_true", help="Check detection and download without modifying files")
    parser.add_argument("--non-interactive", action="store_true", help="Do not prompt for War Thunder path")
    parser.add_argument("--no-pause", action="store_true", help="Do not wait for Enter before exiting")
    args = parser.parse_args()

    msg = MESSAGES[args.lang]
    rc = 0
    try:
        rc = _run(args, msg)
    except Exception as exc:
        print(msg["err_generic"].format(err=exc))
        rc = 1
    finally:
        if getattr(sys, "frozen", False) and not args.no_pause:
            try:
                input(msg["press_enter"])
            except EOFError:
                pass
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
