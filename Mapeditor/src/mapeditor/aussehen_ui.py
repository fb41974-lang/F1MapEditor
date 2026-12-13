"""Eigenschaftskategorie „Look and identity“ (UX A7, 2.12.2026): Name im Spiel, Flagge, Fahrbahnoberfläche,
Reifenspuren, eigene Boden- und Umlandkarten, Landschaft und Farbton.

Bis 2.12.2026 standen diese Felder nur im Baudialog (*Build / package*, *Advanced build options*), obwohl sie das
Aussehen der Strecke bestimmen. Die Werte bleiben, wo sie waren: ``projekt.json`` → ``bauen`` (alte Projekte öffnen
unverändert, der Bau liest sie wie bisher). Jede Änderung ist ein Undo-Schritt; die 3D-Spielgrafik liest dieselben
Werte. Der Baudialog zeigt nur noch eine Zusammenfassung (``look_summary``) mit einem Link hierher.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from .adapter import toolkit_path
from .i18n import N_, tr
from .project import atomic_write

#: Schlüssel in ``manifest["bauen"]`` mit ihren Vorgaben (wie bisher im Baudialog)
LOOK_DEFAULTS = {"streckenname": "", "flagge": "", "weltkarten": True, "biom": "standard", "farbton": "standard",
                 "asphalt_vorlage": "traeger", "asphalt_farbton": "neutral", "skid_vorlage": "traeger", "zuschauer": "aus", "zuschauer_farben": "traeger", "werbung": "aus"}
BIOMES = ((N_("Grass (default)"), "standard"), (N_("Desert"), "wueste"))
TINTS = ((N_("Default"), "standard"), (N_("Dry"), "trocken"), (N_("Lush"), "saftig"), (N_("Autumn"), "herbst"))
LOADING_PHOTOS = (
    ("preview_background", N_("Loading background")),
    ("preview_scene_1", N_("Scene 1")),
    ("preview_scene_2", N_("Scene 2")),
    ("preview_scene_3", N_("Scene 3")),
    ("preview_small", N_("Small preview")),
    ("session_image", N_("Session image")),
)


def look_values(manifest):
    """Aussehen des Projekts mit Vorgaben (``manifest["bauen"]``)."""
    settings = (manifest or {}).get("bauen") or {}
    return {key: settings.get(key, default) if settings.get(key) is not None else default
            for key, default in LOOK_DEFAULTS.items()}


def flag_path(project, value):
    """Flaggenbild als Pfad (Namen ohne Ordner liegen im Projektordner); None ohne Flagge."""
    if not value:
        return None
    path = Path(str(value)).expanduser()
    return path if path.is_absolute() else Path(project.basis) / path


def fahrbahn_katalog(project):
    """``strecke/daten/fahrbahn.json`` aus dem Werkzeugkasten (ohne Spieltexturen)."""
    pfad = toolkit_path(project.manifest.get("werkzeugkasten")) / "strecke" / "daten" / "fahrbahn.json"
    return json.loads(pfad.read_text(encoding="utf-8"))


def template_key(project, art, key):
    """Gespeicherte Vorlage → Schlüssel für den Bau, wie es die Auswahl zeigt: Aliase des Katalogs („monza“ →
    „baku“), Vorlage des Grundpakets und Unbekanntes → ``traeger``. Ohne Katalog bleibt der Wert."""
    key = key or "traeger"
    try:
        vorlagen = (fahrbahn_katalog(project).get(art) or {}).get("vorlagen") or {}
    except (OSError, ValueError):
        return key
    for name, eintrag in vorlagen.items():
        if key in (eintrag.get("aliase") or []):
            key = name
            break
    if key == "traeger" or key not in vorlagen or vorlagen[key].get("traeger"):
        return "traeger"
    return key


def _vorschau_ordner(project, art):
    """Vorschaubilder: Werkzeugkasten, dann %LOCALAPPDATA%\\Mapeditor\\fahrbahn_vorschau\\<art>."""
    try:
        root = toolkit_path(project.manifest.get("werkzeugkasten"))
    except ValueError:
        root = None
    kandidaten = ([root / "strecke" / "daten" / "vorschau" / art] if root else []) + [
        Path(os.environ.get("LOCALAPPDATA") or "") / "Mapeditor" / "fahrbahn_vorschau" / art]
    return [p for p in kandidaten if p.is_dir()]


def getoent(datei, farbe):
    """Vorschau mit dem Farbton der Vorlage: RGB je Kanal mal ``farbe`` (Mittel 1, Helligkeit bleibt)."""
    import numpy as np
    bild = QImage(str(datei)).convertToFormat(QImage.Format_RGBA8888)
    w, h = bild.width(), bild.height()
    roh = np.frombuffer(bild.constBits(), np.uint8).reshape(h, bild.bytesPerLine())[:, :w * 4].reshape(h, w, 4)
    neu = roh.astype(np.float32)
    neu[..., :3] *= np.asarray(farbe, np.float32)
    daten = np.ascontiguousarray(np.clip(neu, 0, 255).astype(np.uint8))
    return QPixmap.fromImage(QImage(daten.data, w, h, w * 4, QImage.Format_RGBA8888).copy())


def look_summary(project):
    """Einzeiler für den Baudialog: Name · Flagge · Oberfläche · Reifenspuren · Landschaft."""
    look = look_values(project.manifest)
    name = look["streckenname"] or project.raw.get("name") or tr("Test track")
    try:
        katalog = fahrbahn_katalog(project)
    except (OSError, ValueError):
        katalog = {}

    def vorlage(art, key):
        if not key or key == "traeger":
            return tr("as the base package")
        eintrag = ((katalog.get(art) or {}).get("vorlagen") or {}).get(key) or {}
        return eintrag.get("name") or key.replace("_", " ").title()

    teile = [tr("name “{name}”", name=name),
             tr("own flag") if look["flagge"] else tr("flag of the base package"),
             tr("surface: {wert}", wert=vorlage("asphalt", look["asphalt_vorlage"])),
             tr("tyre marks: {wert}", wert=vorlage("skid", look["skid_vorlage"]))]
    if look["weltkarten"]:
        biom = tr(dict((v, t) for t, v in BIOMES).get(look["biom"], BIOMES[0][0]))
        ton = tr(dict((v, t) for t, v in TINTS).get(look["farbton"], TINTS[0][0]))
        teile.append(tr("landscape: {biom}, {ton}", biom=biom, ton=ton))
    else:
        teile.append(tr("aerial photos of the base package"))
    return " · ".join(teile)


class LookPanel(QWidget):
    """Felder der Kategorie „Look and identity“ für das Eigenschaftenfenster. ``load()`` liest das Projekt (ohne einen
    Undo-Schritt), Änderungen schreibt ``_store`` als Undo-Schritt in ``manifest["bauen"]``."""

    def __init__(self, document, parent=None):
        super().__init__(parent)
        self.document = document
        self._loading = False
        self._asphalt_katalog = {}
        self._skid_katalog = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        form = self.form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapAllRows)       # schmale Spalte: Beschriftung über dem Feld
        layout.addLayout(form)
        self.track_name = QLineEdit()
        self.track_name.setToolTip(tr('Name of the track in the game menus – empty = name of the definition.'))
        self.track_name.editingFinished.connect(lambda: self._store("streckenname", self.track_name.text().strip()))
        form.addRow(tr("Track name"), self.track_name)
        # Flagge im Menü: beliebiges Bild statt der Flagge des Grundpakets, docs/flagge.md
        self.flag_path = ""
        self.flag_preview = QLabel()
        self.flag_preview.setFixedSize(48, 32)
        self.flag_text = QLabel()
        self.flag_text.setWordWrap(True)
        self.flag_choose = QPushButton(tr("Choose …"))
        self.flag_choose.setToolTip(tr('Choose any image as the flag of the track in the game menus.'))
        self.flag_clear = QPushButton(tr("Remove"))
        self.flag_clear.setToolTip(tr("Use the base package's flag again."))
        self.flag_choose.clicked.connect(self.choose_flag)
        self.flag_clear.clicked.connect(lambda: self.set_flag("", store=True))
        flag_box = QWidget()
        flag_layout = QVBoxLayout(flag_box)
        flag_layout.setContentsMargins(0, 0, 0, 0)
        flag_top = QHBoxLayout()
        flag_top.addWidget(self.flag_preview)
        flag_top.addWidget(self.flag_choose)
        flag_top.addWidget(self.flag_clear)
        flag_top.addStretch(1)
        flag_layout.addLayout(flag_top)
        flag_layout.addWidget(self.flag_text)
        tip = tr("Flag shown with the track in the game menus. Any picture works, ideally about 3:2; it is cropped to "
                 "fill. Without a picture the track shows the base package's flag.")
        for widget in (self.flag_preview, self.flag_text, self.flag_choose):
            widget.setToolTip(tip)
        form.addRow(tr("Flag"), flag_box)
        self.photo_slot = QComboBox()
        for role, label in LOADING_PHOTOS:
            self.photo_slot.addItem(tr(label), role)
        self.photo_slot.currentIndexChanged.connect(self._show_loading_photo)
        form.addRow(tr("Loading images"), self.photo_slot)
        photo_row = QHBoxLayout()
        self.photo_preview = QLabel()
        self.photo_preview.setFixedSize(64, 36)
        self.photo_choose = QPushButton(tr("Choose …"))
        self.photo_clear = QPushButton(tr("Remove"))
        self.photo_choose.clicked.connect(self.choose_loading_photo)
        self.photo_clear.clicked.connect(lambda: self._store_loading_photo(""))
        for widget in (self.photo_preview, self.photo_choose, self.photo_clear):
            photo_row.addWidget(widget)
        photo_row.addStretch(1)
        form.addRow("", photo_row)
        self.photo_text = QLabel()
        self.photo_text.setWordWrap(True)
        form.addRow("", self.photo_text)
        # Fahrbahnoberfläche und Reifenspuren mit Vorschau
        self.asphalt = QComboBox()
        self.asphalt.setToolTip(tr("Replaces the asphalt textures of the track with those of the chosen circuit (copied "
                                   "from the F1 25 game folder at build time). The pit lane keeps the surface of the "
                                   "base package. Needs the F1 25 game folder (Tools → Settings)."))
        self.asphalt_preview = QLabel()
        self.asphalt_preview.setFixedSize(160, 160)
        self.asphalt_preview.setAlignment(Qt.AlignCenter)
        self.asphalt_tone = QCheckBox(tr("Keep the template's colour tone"))
        self.asphalt_tone.setToolTip(tr(
            "Off (recommended): only the brightness of the template's base and dust colour is used, the colour itself "
            "stays neutral. The colour belongs to the ground maps of the template circuit and otherwise tints the "
            "asphalt edges (Silverstone: olive green). On: keep the colour as in the game. The preview shows the "
            "difference."))
        form.addRow(tr("Track surface"), self._with_preview(self.asphalt, self.asphalt_preview))
        form.addRow("", self.asphalt_tone)
        self.skid = QComboBox()
        self.skid.setToolTip(tr("Replaces the dark tyre marks along the track (copied from the game at build time). "
                                "“As the base package” keeps its own. Needs the F1 25 game folder."))
        self.skid_preview = QLabel()
        self.skid_preview.setFixedSize(160, 160)
        self.skid_preview.setAlignment(Qt.AlignCenter)
        form.addRow(tr("Tyre marks"), self._with_preview(self.skid, self.skid_preview))
        # Boden und Umland
        self.world_maps = QCheckBox(tr("Own ground and surroundings maps"))
        self.world_maps.setToolTip(tr("Replaces the aerial photos of the base package: ground from the track surfaces, "
                                      "racing line on the asphalt, surroundings matching hills and mountains."))
        form.addRow("", self.world_maps)
        self.biome = QComboBox()
        self.biome.setToolTip(tr('Landscape of the ground and surroundings maps: grass or desert.'))
        for text, key in BIOMES:
            self.biome.addItem(tr(text), key)
        form.addRow(tr("Landscape"), self.biome)
        self.tint = QComboBox()
        self.tint.setToolTip(tr('Colour tone of grass and surroundings.'))
        for text, key in TINTS:
            self.tint.addItem(tr(text), key)
        form.addRow(tr("Colour tone"), self.tint)
        self.crowd = QComboBox()
        self.crowd.addItem(tr("Off"), "aus")
        self.crowd.addItem(tr("Stock crowd for each grandstand"), "modell")
        self.crowd.setToolTip(tr("Fill compatible stock grandstands using their original seating layouts. Crowds follow moved or rotated stands on the next build."))
        self.crowd.currentIndexChanged.connect(lambda: self._store("zuschauer", self.crowd.currentData()))
        form.addRow(tr("Grandstand crowd"), self.crowd)
        self.crowd_colours = QComboBox()
        for key, label in (("traeger", N_("Inherited")), ("silverstone", N_("Silverstone")),
                           ("brazil", N_("Interlagos")), ("austria", N_("Austria")),
                           ("hungaroring", N_("Hungaroring")), ("abu_dhabi", N_("Abu Dhabi")),
                           ("zandvoort", N_("Zandvoort"))):
            self.crowd_colours.addItem(tr(label), key)
        self.crowd_colours.setToolTip(tr("Choose a stock circuit's clothing colours for all crowds in this track's Swofty build."))
        self.crowd_colours.currentIndexChanged.connect(
            lambda: self._store("zuschauer_farben", self.crowd_colours.currentData()))
        form.addRow(tr("Crowd clothing colours"), self.crowd_colours)
        self.wall_advertising = QComboBox()
        for key, label in (("aus", N_("Off")), ("silverstone", N_("Silverstone")),
                           ("baku", N_("Baku")), ("monaco", N_("Monaco"))):
            self.wall_advertising.addItem(tr(label), key)
        self.wall_advertising.setToolTip(tr(
            "Repeat this circuit's sponsors along concrete walls, guardrails and catch fences on both sides "
            "of the track. TecPro and tyres keep their finish. Rebuild to apply."))
        self.wall_advertising.currentIndexChanged.connect(
            lambda: self._store("werbung", self.wall_advertising.currentData()))
        form.addRow(tr("Wall advertising"), self.wall_advertising)
        self._fill_asphalt("traeger")
        self._fill_skid("traeger")
        self.asphalt.currentIndexChanged.connect(self._asphalt_changed)
        self.asphalt_tone.toggled.connect(self._asphalt_tone_changed)
        self.skid.currentIndexChanged.connect(self._skid_changed)
        self.world_maps.toggled.connect(self._world_maps_changed)
        self.biome.currentIndexChanged.connect(lambda _i: self._store("biom", self.biome.currentData()))
        self.tint.currentIndexChanged.connect(lambda _i: self._store("farbton", self.tint.currentData()))
        self.load()

    @staticmethod
    def _with_preview(combo, preview):
        """Auswahl mit Vorschau darunter (die Spalte ist schmal)."""
        row = QWidget()
        layout = QVBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(combo)
        layout.addWidget(preview, 0, Qt.AlignLeft)
        return row

    @property
    def project(self):
        return self.document.project

    # ------------------------------------------------------------------ Lesen und Speichern
    def load(self):
        """Felder aus dem Projekt setzen, ohne Undo-Schritt."""
        self._loading = True
        try:
            look = look_values(self.project.manifest)
            self.track_name.setText(look["streckenname"])
            self.track_name.setPlaceholderText(tr("from the definition: {name}",
                                                  name=self.project.raw.get('name') or tr("Test track")))
            self.set_flag(look["flagge"])
            self._select(self.crowd, look["zuschauer"])
            self._select(self.crowd_colours, look["zuschauer_farben"])
            self._select(self.wall_advertising, look["werbung"])
            self._show_loading_photo()
            if not self._asphalt_katalog or not self._skid_katalog:
                self._fill_asphalt(look["asphalt_vorlage"])
                self._fill_skid(look["skid_vorlage"])
            self._select(self.asphalt, self._asphalt_alias.get(look["asphalt_vorlage"], look["asphalt_vorlage"]))
            self.asphalt_tone.setChecked(look["asphalt_farbton"] == "vorlage")
            self._select(self.skid, self._skid_alias.get(look["skid_vorlage"], look["skid_vorlage"]))
            self.world_maps.setChecked(bool(look["weltkarten"]))
            self._select(self.biome, look["biom"])
            self._select(self.tint, look["farbton"])
            readonly = self.project.readonly
            for widget in (self.track_name, self.flag_choose, self.asphalt, self.skid, self.world_maps, self.crowd,
                           self.crowd_colours, self.wall_advertising):
                widget.setEnabled(not readonly)
            self.flag_clear.setEnabled(bool(self.flag_path) and not readonly)
            self._enable_maps()
            self._asphalt_preview()                  # schaltet auch „Farbton behalten“ (nur mit Vorlage)
            self._skid_preview()
        finally:
            self._loading = False

    @staticmethod
    def _select(combo, data):
        combo.blockSignals(True)
        index = combo.findData(data)
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.blockSignals(False)

    def _store(self, key, value):
        """Ein Wert als Undo-Schritt in ``manifest["bauen"]``; beim Laden und ohne Änderung nichts."""
        if self._loading or self.project.readonly:
            return
        if look_values(self.project.manifest).get(key) == value:
            return

        def change(raw, meta):
            meta["bauen"] = dict(meta.get("bauen") or {}, **{key: value})
        self.document.edit(tr("Change look"), change)

    def options(self):
        """Aussehen wie im Bauauftrag (Flagge als vollständiger Pfad)."""
        look = look_values(self.project.manifest)
        look["flagge"] = str(self.flag_file() or "")
        return look

    # ------------------------------------------------------------------ Flagge
    def flag_file(self):
        return flag_path(self.project, self.flag_path)

    def set_flag(self, path, store=False):
        """Flagge setzen oder mit leerem Pfad entfernen; Bilder im Projektordner merkt sich das Projekt ohne Ordner."""
        path = str(path or "")
        folder = self.project.folder
        if path and folder and Path(path).is_absolute() and Path(path).parent == Path(folder):
            path = Path(path).name
        self.flag_path = path
        file = self.flag_file()
        image = QPixmap(str(file)) if file and file.is_file() else QPixmap()
        self.flag_preview.setPixmap(image.scaled(self.flag_preview.size(), Qt.KeepAspectRatioByExpanding,
                                                 Qt.SmoothTransformation) if not image.isNull() else QPixmap())
        if not path:
            self.flag_text.setText(tr("base package's flag"))
        elif image.isNull():
            self.flag_text.setText(tr("Picture cannot be read: {pfad}", pfad=file.name))
        else:
            self.flag_text.setText(file.name)                # voller Pfad im Tooltip (schmale Spalte)
        self.flag_text.setToolTip(str(file) if file else "")
        self.flag_clear.setEnabled(bool(path) and not self.project.readonly)
        if store:
            self._store("flagge", path)

    def choose_flag(self):
        start = str(self.flag_file() or self.project.folder or "")
        value, _ = QFileDialog.getOpenFileName(self, tr("Choose flag picture"), start,
                                               tr("Pictures (*.png *.jpg *.jpeg *.bmp *.webp)"))
        if value:
            self.set_flag(value, store=True)

    def _loading_photo(self):
        role, _ = LOADING_PHOTOS[self.photo_slot.currentIndex()]
        value = (self.project.manifest.get("loading_images") or {}).get(role)
        return role, value, flag_path(self.project, value)

    def _show_loading_photo(self):
        _, value, file = self._loading_photo()
        pixmap = QPixmap(str(file)) if file else QPixmap()
        self.photo_preview.setPixmap(pixmap.scaled(self.photo_preview.size(), Qt.KeepAspectRatio,
                                                   Qt.SmoothTransformation) if not pixmap.isNull() else QPixmap())
        self.photo_text.setText(file.name if file else tr("Default preview"))
        self.photo_text.setToolTip(str(file) if file else "")
        self.photo_choose.setEnabled(not self.project.readonly)
        self.photo_clear.setEnabled(bool(value) and not self.project.readonly)

    def _store_loading_photo(self, value):
        role, current, _ = self._loading_photo()
        if self.project.readonly or (current or "") == value:
            return

        def change(_raw, manifest):
            paths = dict(manifest.get("loading_images") or {})
            if value:
                paths[role] = value
            else:
                paths.pop(role, None)
            if paths:
                manifest["loading_images"] = paths
            else:
                manifest.pop("loading_images", None)

        self.document.edit(tr("Change loading image"), change)
        self._show_loading_photo()

    def choose_loading_photo(self):
        _, _, current = self._loading_photo()
        value, _ = QFileDialog.getOpenFileName(self, tr("Choose loading picture"),
                                               str(current or self.project.folder or ""),
                                               tr("Pictures (*.png *.jpg *.jpeg *.bmp *.webp)"))
        if not value:
            return
        source = Path(value)
        try:
            data = source.read_bytes()
            if QImage.fromData(data).isNull():
                raise ValueError(tr("Picture cannot be read: {pfad}", pfad=source.name))
            if self.project.folder:
                folder = Path(self.project.folder)
                if source.is_relative_to(folder):
                    value = source.relative_to(folder).as_posix()
                else:
                    key = hashlib.sha256(data).hexdigest()[:16]
                    target = Path("loading_images") / "custom" / (source.stem + "-" + key + source.suffix.lower())
                    atomic_write(folder / target, data)
                    value = target.as_posix()
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("Choose loading picture"), str(error))
            return
        self._store_loading_photo(value)

    # ------------------------------------------------------------------ Fahrbahn
    def _fill_asphalt(self, gewählt):
        """Fahrbahnoberflächen aus fahrbahn.json, Anzeige als Streckenname."""
        self._asphalt_katalog, self._asphalt_alias = {}, {}
        self.asphalt.blockSignals(True)
        self.asphalt.clear()
        reihenfolge = []
        try:
            daten = fahrbahn_katalog(self.project).get("asphalt") or {}
            self._asphalt_katalog = daten.get("vorlagen") or {}
            reihenfolge = list(daten.get("reihenfolge") or [])
        except (OSError, ValueError):
            self._asphalt_katalog = {}
        if "traeger" in reihenfolge:
            reihenfolge = ["traeger"] + [k for k in reihenfolge if k != "traeger"]
        for key in reihenfolge:
            eintrag = self._asphalt_katalog.get(key) or {}
            data = "traeger" if eintrag.get("traeger") else key
            for alt in eintrag.get("aliase") or []:
                self._asphalt_alias[alt] = data
            label = (tr("As the base package") if eintrag.get("traeger")
                     else eintrag.get("name") or key.replace("_", " ").title())
            self.asphalt.addItem(label, data)
        if self.asphalt.count() == 0:
            self.asphalt.addItem(tr("As the base package"), "traeger")
        gewählt = self._asphalt_alias.get(gewählt, gewählt)
        idx = self.asphalt.findData(gewählt)
        self.asphalt.setCurrentIndex(idx if idx >= 0 else 0)
        self.asphalt.blockSignals(False)
        self._asphalt_preview()

    def _asphalt_eintrag(self):
        data = self.asphalt.currentData()
        if data in self._asphalt_katalog:
            return self._asphalt_katalog[data]
        if data == "traeger":
            return next((e for e in self._asphalt_katalog.values() if e.get("traeger")), {})
        return {}

    def _asphalt_preview(self, *_args):
        """Albedo-Vorschau der gewählten Oberfläche; mit „Farbton behalten“ im Grundton der Vorlage (20.11.2026)."""
        eintrag = self._asphalt_eintrag()
        vorlage = (self.asphalt.currentData() or "traeger") != "traeger"
        self.asphalt_tone.setEnabled(vorlage and not self.project.readonly)
        farbe = None
        ton = eintrag.get("grundton")
        if vorlage and self.asphalt_tone.isChecked() and ton and len(ton) == 3 and sum(ton) > 0:
            mittel = sum(ton) / 3.0
            farbe = [v / mittel for v in ton]
        self._vorschau_setzen(self.asphalt_preview, eintrag, "asphalt", self.asphalt.currentData(), farbe)

    def _asphalt_changed(self, *_args):
        self._asphalt_preview()
        self._store("asphalt_vorlage", self.asphalt.currentData() or "traeger")

    def _asphalt_tone_changed(self, on):
        self._asphalt_preview()
        self._store("asphalt_farbton", "vorlage" if on else "neutral")

    def _fill_skid(self, gewählt):
        """Reifenspuren wie skid_vergleich/목록.txt (gleiche Streifen zusammengefasst)."""
        self._skid_katalog, self._skid_alias = {}, {}
        self.skid.blockSignals(True)
        self.skid.clear()
        reihenfolge = []
        try:
            daten = fahrbahn_katalog(self.project).get("skid") or {}
            self._skid_katalog = daten.get("vorlagen") or {}
            reihenfolge = list(daten.get("reihenfolge") or list(self._skid_katalog))
            for key, eintrag in self._skid_katalog.items():   # Aliase aus dem Katalog (abu_dhabi → Gruppe)
                for alt in eintrag.get("aliase") or []:
                    self._skid_alias[alt] = key
        except (OSError, ValueError):
            self._skid_katalog = {}
        gewählt = self._skid_alias.get(gewählt, gewählt)
        if "traeger" in reihenfolge:
            reihenfolge = ["traeger"] + [k for k in reihenfolge if k != "traeger"]
        for key in reihenfolge:
            eintrag = self._skid_katalog.get(key)
            if not eintrag:
                continue
            self.skid.addItem(tr("As the base package") if eintrag.get("traeger") else eintrag.get("name") or key, key)
        if self.skid.count() == 0:
            self.skid.addItem(tr("As the base package"), "traeger")
        if self.skid.findData(gewählt) < 0:
            gewählt = "traeger"
        self.skid.setCurrentIndex(max(0, self.skid.findData(gewählt)))
        self.skid.blockSignals(False)
        self._skid_preview()

    def _skid_preview(self, *_args):
        """Kanalvorschau (R/Alpha/B) wie in skid_vergleich."""
        key = self.skid.currentData()
        self._vorschau_setzen(self.skid_preview, self._skid_katalog.get(key) or {}, "skid", key)

    def _skid_changed(self, *_args):
        self._skid_preview()
        self._store("skid_vorlage", self.skid.currentData() or "traeger")

    def _vorschau_setzen(self, label, eintrag, art, schluessel=None, farbe=None):
        """160×160-Vorschau aus PNG; fehlt die Datei → Gedankenstrich. ``farbe``: RGB-Faktoren für den Farbton."""
        name = (eintrag or {}).get("vorschau") or ((schluessel or "") + ".png")
        datei = next((ordner / name for ordner in _vorschau_ordner(self.project, art) if (ordner / name).is_file()),
                     None)
        if datei is not None:
            pixmap = QPixmap(str(datei)) if farbe is None else getoent(datei, farbe)
            label.setPixmap(pixmap.scaled(160, 160, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            label.setText("")
        else:
            label.setPixmap(QPixmap())
            label.setText("–")

    # ------------------------------------------------------------------ Boden und Umland
    def _enable_maps(self):
        on = self.world_maps.isChecked() and not self.project.readonly
        self.biome.setEnabled(on)
        self.tint.setEnabled(on)

    def _world_maps_changed(self, on):
        self._enable_maps()
        self._store("weltkarten", bool(on))
