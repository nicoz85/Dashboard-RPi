"""Standby serale del pannello: retroilluminazione al minimo o spenta.

Sul pannello touch originale la retroilluminazione si comanda da
/sys/class/backlight/*/brightness e bl_power (1 = spenta, 0 = accesa).
Serve il permesso di scrittura: lo prepara install.sh con una regola
udev per il gruppo video. Se l'hardware o i permessi mancano (per
esempio nell'anteprima su PC), si dichiara hardware=False e il
frontend usa comunque la schermata nera software, che si risveglia
al tocco.
"""
from __future__ import annotations

import json
from pathlib import Path


class DisplayControl:
    def __init__(self, data_dir: Path, backlight_root: str | Path = "/sys/class/backlight"):
        self.data_dir = Path(data_dir)
        self.root = Path(backlight_root)
        self._saved_brightness: int | None = None

    def _device(self) -> Path | None:
        try:
            devices = sorted(p for p in self.root.iterdir() if p.is_dir())
        except OSError:
            return None
        return devices[0] if devices else None

    def _read_int(self, path: Path) -> int | None:
        try:
            return int(path.read_text().strip())
        except (OSError, ValueError):
            return None

    def _write(self, path: Path, value: int) -> bool:
        try:
            path.write_text(str(value))
            return True
        except OSError:
            return False

    def _state_path(self) -> Path:
        return self.data_dir / "display.json"

    def set_brightness(self, brightness_percent: int) -> dict:
        """Luminosita generale da sveglio, scelta dall'utente in Config."""
        device = self._device()
        if device is None:
            return {"hardware": False, "reason": "nessun controllo retroilluminazione"}
        maximum = self._read_int(device / "max_brightness") or 255
        percent = max(10, min(100, int(brightness_percent)))
        target = max(1, min(maximum, round(maximum * percent / 100)))
        self._saved_brightness = target
        wrote_power = self._write(device / "bl_power", 0)
        wrote_brightness = self._write(device / "brightness", target)
        if wrote_power or wrote_brightness:
            return {"hardware": True, "brightness": target,
                    "max_brightness": maximum}
        return {"hardware": False,
                "reason": "permesso negato sulla retroilluminazione"}

    def sleep(self, brightness_percent: int = 5) -> dict:
        device = self._device()
        if device is None:
            return {"hardware": False, "reason": "nessun controllo retroilluminazione"}
        current = self._read_int(device / "brightness")
        maximum = self._read_int(device / "max_brightness") or 255
        # Salva solo una luminosita' "da sveglio": se lo standby rientra
        # quando il pannello e' gia' attenuato, salvare quel valore basso
        # farebbe risvegliare lo schermo ancora buio.
        if current is not None and current > maximum * 0.2:
            self._saved_brightness = current
            try:
                self.data_dir.mkdir(parents=True, exist_ok=True)
                self._state_path().write_text(
                    json.dumps({"brightness": current}), encoding="utf-8")
            except OSError:
                pass
        target = max(0, min(maximum, round(maximum * brightness_percent / 100)))
        wrote_brightness = self._write(device / "brightness", target)
        wrote_power = False
        if target == 0:
            wrote_power = self._write(device / "bl_power", 1)
        if wrote_brightness or wrote_power:
            return {"hardware": True, "brightness": target, "max_brightness": maximum}
        return {"hardware": False,
                "reason": "permesso negato sulla retroilluminazione"}

    def wake(self, brightness_percent: int | None = None) -> dict:
        device = self._device()
        if device is None:
            return {"hardware": False, "reason": "nessun controllo retroilluminazione"}
        maximum = self._read_int(device / "max_brightness") or 255
        restore = self._saved_brightness
        if restore is None:
            try:
                restore = int(json.loads(
                    self._state_path().read_text(encoding="utf-8"))["brightness"])
            except (OSError, ValueError, KeyError, TypeError):
                restore = maximum
        if brightness_percent is not None:
            # La luminosita generale scelta dall'utente vince sempre:
            # se ha scelto il 30%, al risveglio torna il 30%.
            percent = max(10, min(100, int(brightness_percent)))
            restore = max(1, round(maximum * percent / 100))
        else:
            # Mai risvegliare a un livello da standby: minimo 70%.
            restore = max(round(maximum * 0.7), min(maximum, restore))
        wrote_power = self._write(device / "bl_power", 0)
        wrote_brightness = self._write(device / "brightness", restore)
        if wrote_power or wrote_brightness:
            return {"hardware": True, "brightness": restore}
        return {"hardware": False,
                "reason": "permesso negato sulla retroilluminazione"}
