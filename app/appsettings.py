"""Gespeicherte Programmeinstellungen (CAD-Programm) und „Im CAD-Programm öffnen“."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

KEY_CAD = "cad/exe"
KEY_CAD_ASKED = "cad/asked"


def store() -> QSettings:
    return QSettings("ScanForge", "ScanForge3D")


def cad_exe() -> str:
    return str(store().value(KEY_CAD, "") or "")


def set_cad_exe(path: str):
    s = store()
    s.setValue(KEY_CAD, path or "")
    s.setValue(KEY_CAD_ASKED, True)


def open_default(p: Path):
    """Mit der Standard-App des Betriebssystems öffnen."""
    if sys.platform.startswith("win"):
        os.startfile(str(p))  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p)])


def choose_cad(parent: QWidget | None) -> str | None:
    """Dateiauswahl für das CAD-Programm. Rückgabe: Pfad oder None (abgebrochen)."""
    start = os.environ.get("ProgramFiles", str(Path.home()))
    f, _ = QFileDialog.getOpenFileName(parent, "CAD-Programm wählen (.exe)", start,
                                       "Programme (*.exe);;Alle Dateien (*)")
    return f or None


def open_in_cad(path: Path, parent: QWidget | None = None):
    """Datei im hinterlegten CAD-Programm öffnen.

    Beim ersten Mal wird gefragt, welches Programm benutzt werden soll; die Wahl lässt
    sich unter „Einstellungen…“ ändern. Ohne hinterlegtes Programm öffnet Windows die Datei
    mit der Standard-App für diesen Dateityp."""
    s = store()
    exe = cad_exe()
    if not exe and not s.value(KEY_CAD_ASKED, False, type=bool):
        box = QMessageBox(parent)
        box.setWindowTitle("CAD-Programm")
        box.setText("Mit welchem Programm soll das Modell geöffnet werden?")
        box.setInformativeText("Du kannst dein CAD-Programm (z. B. FreeCAD, Fusion, SolidWorks, Inventor) "
                               "auswählen. Die Wahl lässt sich jederzeit unter „Einstellungen…“ ändern.")
        b_pick = box.addButton("CAD-Programm wählen…", QMessageBox.AcceptRole)
        b_def = box.addButton("Windows-Standard-App", QMessageBox.ActionRole)
        box.addButton("Abbrechen", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is b_pick:
            exe = choose_cad(parent) or ""
            if not exe:
                return
            set_cad_exe(exe)
        elif box.clickedButton() is b_def:
            set_cad_exe("")
        else:
            return
    if exe and Path(exe).exists():
        try:
            subprocess.Popen([exe, str(path)])
            return
        except Exception as e:
            QMessageBox.warning(parent, "CAD-Programm", f"Konnte {Path(exe).name} nicht starten:\n{e}\n\n"
                                "Die Datei wird mit der Standard-App geöffnet.")
    elif exe:
        QMessageBox.warning(parent, "CAD-Programm", f"Das hinterlegte Programm wurde nicht gefunden:\n{exe}\n\n"
                            "Bitte unter „Einstellungen…“ neu wählen. Die Datei wird mit der Standard-App geöffnet.")
    try:
        open_default(path)
    except Exception as e:
        QMessageBox.warning(parent, "Öffnen", f"Für diesen Dateityp ist keine Standard-App eingerichtet:\n{e}")


class SettingsDialog(QDialog):
    """Einstellungen: CAD-Programm wählen, ändern oder entfernen."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Einstellungen")
        self.setMinimumWidth(560)
        L = QVBoxLayout(self)
        L.addWidget(QLabel("<b>CAD-Programm</b> für „Im CAD-Programm öffnen“"))
        row = QHBoxLayout()
        self.edit = QLineEdit(cad_exe())
        self.edit.setPlaceholderText("leer = Windows-Standard-App für den Dateityp")
        b = QPushButton("Durchsuchen…")
        b.clicked.connect(self._browse)
        b_clr = QPushButton("Entfernen")
        b_clr.clicked.connect(lambda: self.edit.setText(""))
        row.addWidget(self.edit, 1)
        row.addWidget(b)
        row.addWidget(b_clr)
        L.addLayout(row)
        hint = QLabel("Tipp: STEP öffnen fast alle CAD-Programme als Volumenkörper. Fusion lässt sich "
                      "nicht per Doppelklick-Datei starten – dort „Datei → Öffnen“ bzw. Hochladen nutzen "
                      "und hier „Ordner öffnen“ verwenden.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#8a8f98")
        L.addWidget(hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        L.addWidget(bb)

    def _browse(self):
        f = choose_cad(self)
        if f:
            self.edit.setText(f)

    def _ok(self):
        set_cad_exe(self.edit.text().strip())
        self.accept()
