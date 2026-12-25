#!/usr/bin/env python3
"""Salva la chiave TomTom nel config.json locale, dopo averla provata.

Uso sul Raspberry Pi (o nell'anteprima PC), dalla cartella del progetto:
    python3 scripts/set-tomtom-key.py

La chiave viene chiesta senza mostrarla a schermo, provata con una
richiesta vera di percorso col traffico e salvata solo se funziona.
Resta nel config.json locale: mai su GitHub, mai in chat.
"""
from __future__ import annotations

import copy
import getpass
import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.config import load_config  # noqa: E402
from app.leave import LeaveService  # noqa: E402


def main() -> int:
    print("Chiave TomTom per il tempo di percorrenza col traffico.")
    print("La trovi su my.tomtom.com, sezione API & SDK Keys.")
    key = getpass.getpass("Incolla la chiave (non si vede mentre scrivi): ").strip()
    if not key:
        print("Nessuna chiave inserita, non ho cambiato niente.")
        return 1

    config = load_config()
    test_config = copy.deepcopy(config)
    test_config["leave_reminder"]["tomtom_api_key"] = key
    result = LeaveService(test_config).travel()
    if not result.get("available"):
        print("Chiave NON salvata: " + result.get(
            "error_message", "comunicazione con TomTom non riuscita") + ".")
        print("Controlla la chiave e riprova.")
        return 1

    config_path = PROJECT_ROOT / "config.json"
    local = {}
    if config_path.exists():
        local = json.loads(config_path.read_text(encoding="utf-8"))
    local.setdefault("leave_reminder", {})["tomtom_api_key"] = key
    config_path.write_text(
        json.dumps(local, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        os.chmod(config_path, 0o600)
    except OSError:
        pass
    print(f"Chiave valida e salvata in {config_path}.")
    print(f"Prova percorso: {result['minutes']} min col traffico "
          f"({result['distance_km']} km).")
    print("Riavvia la dashboard per usarla: sudo reboot, oppure "
          "systemctl --user restart dashboard-rpi")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
