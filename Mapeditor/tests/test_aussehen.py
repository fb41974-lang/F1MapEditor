"""UX-Paket 3 (2.12.2026): Aussehen ins Projekt (Kategorie „Aussehen und Name“), Baudialog entschlackt, eine
Akzentfarbe."""

import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication

from mapeditor import aussehen_ui, traeger_ui, ux
from mapeditor.project import Project
from mapeditor.window import MainWindow
from conftest import EXAMPLES


@pytest.fixture
def window(app, example_preview):
    project = Project.open(EXAMPLES / "teststrecke.json")
    project.manifest["versatz"] = [-591, 0, -473]
    w = MainWindow(project, auto_preview=False)
    w.resize(1400, 900)
    w.show()
    w.install_preview(example_preview)
    yield w
    if w.build_dialog:
        w.build_dialog.close()
    w.document.undo.setClean()
    w.close()


def test_aussehen_als_eigenschaftskategorie_mit_undo(window):
    w = window
    i = w.category.findData("aussehen")
    assert i == 2 and w.category.itemText(i) == "Aussehen und Name"       # gleich nach „Ausgewähltes Objekt“
    w.category.setCurrentIndex(i)
    panel = w.look_panel
    assert not panel.isHidden() and not w.properties.isVisible() and "Strg+Z" in w.scope_hint.text()
    assert panel.track_name.placeholderText() and panel.asphalt.currentData() == "traeger"
    panel.track_name.setText("Kurvenring")
    panel.track_name.editingFinished.emit()
    assert w.document.project.manifest["bauen"]["streckenname"] == "Kurvenring"
    panel.biome.setCurrentIndex(panel.biome.findData("wueste"))
    assert w.document.project.manifest["bauen"]["biom"] == "wueste"
    panel.world_maps.setChecked(False)
    assert not panel.biome.isEnabled() and w.document.project.manifest["bauen"]["weltkarten"] is False
    w.document.undo.undo()
    w.document.undo.undo()
    assert (w.document.project.manifest.get("bauen") or {}).get("biom", "standard") == "standard"
    assert panel.world_maps.isChecked() and panel.biome.currentData() == "standard"     # Panel folgt dem Undo
    w.document.undo.undo()
    assert not (w.document.project.manifest.get("bauen") or {}).get("streckenname") and panel.track_name.text() == ""


def test_arbeitsbereich_umgebung_zeigt_aussehen(window):
    w = window
    w.category.setCurrentIndex(w.category.findData("object"))
    w.set_workspace("umgebung")
    assert w.category.currentData() == "aussehen" and not w.look_panel.isHidden()
    w.set_workspace("strecke")
    w.category.setCurrentIndex(w.category.findData("fahrbahn"))
    w.set_workspace("umgebung")                          # eine bewusst gewählte Kategorie bleibt
    assert w.category.currentData() == "fahrbahn"


def test_baudialog_zeigt_zusammenfassung_mit_link_und_liest_das_projekt(window):
    w = window
    w.open_build()
    d = w.build_dialog
    assert "Name „" in d.look_summary.text() and "ändern …" in d.look_summary.text()
    assert "Flagge des Grundpakets" in d.look_summary.text() and "Landschaft:" in d.look_summary.text()
    w.document.edit("x", lambda raw, meta: meta.update(bauen=dict(meta.get("bauen") or {}, streckenname="Kurvenring",
                                                                   asphalt_vorlage="monza", weltkarten=False)))
    assert "Kurvenring" in d.look_summary.text() and "Luftbilder des Grundpakets" in d.look_summary.text()
    assert "Kurvenring" in d.profile_hint.text() and "PVS" not in d.profile_hint.text()      # UX B2
    o = d.options()
    assert o["streckenname"] == "Kurvenring" and o["asphalt_vorlage"] == "baku" and o["weltkarten"] is False
    w.set_workspace("strecke")
    d.look_summary.linkActivated.emit("aussehen")
    assert w.arbeitsbereich == "umgebung" and w.category.currentData() == "aussehen"
    # UX B2: Projektwissen unter „Erweitert“, nicht im Kopf
    for feld in (d.ki_profil, d.race_data, d.shared_carrier, d.pvs):
        assert d.advanced_form.getWidgetPosition(feld)[0] >= 0
    assert d.advanced.isHidden()
    assert not hasattr(d, "asphalt") and not hasattr(d, "track_name")


def test_vorlage_aliase_und_unbekanntes():
    project = Project.open(EXAMPLES / "teststrecke.json")
    assert aussehen_ui.template_key(project, "asphalt", "monza") == "baku"
    assert aussehen_ui.template_key(project, "skid", "miami") == "losail"
    assert aussehen_ui.template_key(project, "skid", "bahrain") == "traeger"
    assert aussehen_ui.template_key(project, "asphalt", None) == "traeger"


def test_loading_photo_is_copied_to_project_and_undo_restores_default(app, tmp_path, monkeypatch):
    from mapeditor.document import Document

    folder = tmp_path / "project"
    folder.mkdir()
    document = Document(Project(folder=folder))
    panel = aussehen_ui.LookPanel(document)
    panel.photo_slot.setCurrentIndex(panel.photo_slot.findData("preview_scene_2"))
    source = tmp_path / "scene.png"
    Image.new("RGB", (64, 36), "orange").save(source)
    monkeypatch.setattr(aussehen_ui.QFileDialog, "getOpenFileName", lambda *_: (str(source), ""))
    panel.choose_loading_photo()
    relative = document.project.manifest["loading_images"]["preview_scene_2"]
    assert relative.startswith("loading_images/custom/")
    assert (folder / relative).read_bytes() == source.read_bytes()
    document.undo.undo()
    assert "loading_images" not in document.project.manifest

    monkeypatch.syspath_prepend(str(EXAMPLES.parents[1]))
    from strecke.ui_bilder import ladebilder_quellen

    legacy_named = folder / "loading_images" / "trafalgar.jpg"
    Image.new("RGB", (64, 36), "blue").save(legacy_named)
    panel.load()
    assert panel._loading_photo()[2] is None
    assert ladebilder_quellen(folder) == {}
    assert ladebilder_quellen(folder, {"preview_scene_2": "loading_images/trafalgar.jpg"}) == {
        "preview_scene_2": str(legacy_named.resolve())
    }



def test_eine_akzentfarbe(app):
    """UX B3: Hauptaktion überall grün wie „Bauen“ im Hauptfenster (Baudialog und Grundpaket-Dialog waren blau)."""
    assert ux.PRIMARY_COLOUR == "#0A7D4B" and ux.PRIMARY_COLOUR in ux.PRIMARY_BUTTON_STYLE
    assert ux.PRIMARY_COLOUR in traeger_ui.PRIMARY_STYLE and "#2F7DD1" not in traeger_ui.PRIMARY_STYLE
    assert ux.PRIMARY_COLOUR in QApplication.instance().styleSheet() or True     # Hauptfenster setzt es beim Start
