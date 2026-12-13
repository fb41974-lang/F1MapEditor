"""Einzige Werkzeuggrenze: Vorschau/Prüfung im Arbeiter, atomarer Bau als JSON-CLI."""

from __future__ import annotations

import json
import codecs
import hashlib
import os
from pathlib import Path
import sys
import re
import shutil
import subprocess
import runpy
import zipfile

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal
from .i18n import N_, STANDARD, setze_sprache, sprache, tr

#: Umgebungsvariable, mit der Arbeiterprozesse die Sprache der Oberfläche bekommen
SPRACHE_ENV = "MAPEDITOR_SPRACHE"
from .paths import werkzeug_arbeitsordner, writable_path
from .process_group import ProcessGroup


def toolkit_path(configured=None):
    candidates = [configured, os.environ.get("MAPEDITOR_WERKZEUGKASTEN")]
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).parent / "werkzeugkasten")
    candidates.append(Path(__file__).resolve().parents[3] / "ego-werkzeuge")
    for value in candidates:
        if value:
            path = Path(value).resolve()
            if (path / "strecke" / "definition.py").is_file():
                return path
            # Ein ausdrücklich konfigurierter Pfad darf nicht unbemerkt ersetzt werden.
            if value == configured or value == os.environ.get("MAPEDITOR_WERKZEUGKASTEN"):
                raise ValueError(tr("Toolkit not found: {path}", path=path))
    raise ValueError(tr("Toolkit missing. Set the path via Tools → Advanced → Choose toolkit."))


def worker_command():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--vorschau-arbeiter"]
    return [sys.executable, "-B", "-m", "mapeditor.adapter", "--arbeiter"]


#: Streckencodes, die die Spieldatenbank kennt und das Spiel selbst nicht lädt (Werkzeugkasten
#: ``strecke/streckencode.py`` ``DB_ALTSTRECKEN``, docs/streckencode.md): (Code, Einstufung, Hinweis), empfohlene zuerst.
TRACK_CODES = (
    ("sochi", N_("recommended"), N_("almost complete track data; confirmed in game")),
    ("hanoi", N_("good"), N_("track data present")),
    ("paul_ricard", N_("good"), N_("track data present; listed in old event lists")),
    ("hockenheim", N_("unclear"), N_("only a few database entries; unclear whether the track becomes selectable")),
    ("sepang", N_("unclear"), N_("only a few database entries; unclear whether the track becomes selectable")),
    ("portimao", N_("occupied"), N_("Code of the Portimão mod (base package); a transfer replaces Portimão")),
    ("bahrain24", N_("occupied"), N_("Code of the Sepang mod; a transfer replaces Sepang")),
    ("styria", N_("risky"), N_("same venue as Austria; probably loads its folder")),
    ("silverstone_int", N_("risky"), N_("Layout variant of Silverstone")),
    ("suzuka_east", N_("risky"), N_("Layout variant of Suzuka")),
    ("texas_nat", N_("risky"), N_("Layout variant of Texas")),
    ("bahrain_pad", N_("risky"), N_("Layout variant of Bahrain")),
)
#: Erweiterte Bauoptionen (überschreiben das Profil „empfohlen“): Streckencode, Streckenname, PVS-Variante
BUILD_CODES = tuple(code for code, _, _ in TRACK_CODES)
BUILD_PVS = ("strecke", "alles")
BUILD_ZIELE = ("ego", "swofty")
#: Bildformate für die Flagge im Menü (Pillow im Werkzeugkasten liest sie alle)
BUILD_FLAGGEN = (".png", ".jpg", ".jpeg", ".bmp", ".webp")
BUILD_BIOME = ("standard", "wueste")
BUILD_FARBTOENE = ("standard", "trocken", "saftig", "herbst")


def swofty_programm(gewaehlt=None):
    """``swofty.exe``: gewählter Pfad, Installationsordner des Launchers oder PATH; None, wenn keiner da ist."""
    kandidaten = [gewaehlt, Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "SwoftyLauncher" / "bin" / "swofty.exe",
                  shutil.which("swofty")]
    return next((Path(k) for k in kandidaten if k and Path(k).is_file()), None)


def swofty_addon_id(paket):
    with zipfile.ZipFile(paket) as z:
        return json.loads(z.read("swofty.json"))["id"]


def swofty_installieren(programm, paket, traeger=None, installiert=()):
    """Befehle zum Installieren und Einschalten; wie alle Schritte des Launchers über ``swofty.exe``. Ein gemeinsames
    Träger-Addon kommt nur dazu, wenn der Launcher es noch nicht hat; eingeschaltet wird es immer."""
    schritte = []
    if traeger:
        kennung = swofty_addon_id(traeger)
        if kennung not in installiert:
            schritte.append([str(programm), "addons", "install", str(traeger)])
        schritte.append([str(programm), "addons", "enable", kennung])
    return schritte + [[str(programm), "addons", "install", str(paket)],
                       [str(programm), "addons", "enable", swofty_addon_id(paket)]]


def swofty_traeger_ids(paket):
    """Ids der Träger-Addons, die ein Strecken-Addon über ``requires`` braucht (``mapeditor.traeger_<hash>``)."""
    with zipfile.ZipFile(paket) as z:
        daten = json.loads(z.read("swofty.json").decode("utf-8"))
    return [r["id"] for r in daten.get("requires") or [] if str(r.get("id", "")).startswith("mapeditor.traeger_")]


def swofty_traeger_plan(paket, traeger=None, installiert=()):
    """Träger für die Installation bestimmen: aus dem Baubericht oder aus ``requires`` des Addons, gesucht neben dem
    Paket (``mapeditor_traeger_<hash>.zip``). Rückgabe (ZIP oder None, Ids nur einzuschalten); ValueError, wenn ein
    benötigter Träger weder als Datei da noch im Launcher installiert ist."""
    zip_pfad, nur_ein = None, []
    for kennung in swofty_traeger_ids(paket):
        datei = Path(paket).with_name(kennung.replace(".", "_", 1) + ".zip")
        if traeger and Path(traeger).is_file() and swofty_addon_id(traeger) == kennung:
            datei = Path(traeger)
        if datei.is_file():
            zip_pfad = datei
        elif kennung in installiert:
            nur_ein.append(kennung)
        else:
            raise ValueError(tr("Base package add-on missing: {pfad}", pfad=datei))
    return zip_pfad, nur_ein


def swofty_installierte(programm):
    """Ids der installierten Addons (``swofty addons list``); leer, wenn der Launcher nicht antwortet."""
    try:
        lauf = subprocess.run(swofty_liste_befehl(programm), capture_output=True, text=True, timeout=60,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return set()
    return swofty_ids_aus_liste(lauf.stdout)


def swofty_liste_befehl(programm):
    return [str(programm), "addons", "list"]


def swofty_ids_aus_liste(text):
    """Addon-Ids aus der Ausgabe von ``swofty addons list`` (erste Spalte je Zeile)."""
    return {zeile.split()[0] for zeile in (text or "").splitlines() if zeile.strip()}


def swofty_addons(programm, datenordner=None):
    """Installierte Addons (20.11.2026): [{id, version, zustand, name, gb, braucht}] aus ``swofty addons list`` und den
    ``swofty.json`` im Datenordner (``%LOCALAPPDATA%\\Swofty\\addons``); leer, wenn der Launcher nicht antwortet."""
    try:
        lauf = subprocess.run([str(programm), "addons", "list"], capture_output=True, text=True, timeout=60,
                              encoding="utf-8", errors="replace",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return []
    daten = Path(datenordner) if datenordner else Path(os.environ.get("LOCALAPPDATA", "")) / "Swofty" / "addons"
    erg = []
    for zeile in lauf.stdout.splitlines():
        teile = zeile.split(None, 3)
        if len(teile) < 3:
            continue
        kennung, version, zustand = teile[0], teile[1], teile[2]
        name = teile[3] if len(teile) > 3 else ""
        if zustand == "built" and name.startswith("in "):           # „built in“ (Kern des Launchers)
            zustand, name = "built in", name[3:].strip()
        ordner = daten / kennung
        groesse, braucht = 0, []
        if ordner.is_dir():
            for datei in ordner.rglob("*"):
                if datei.is_file():
                    groesse += datei.stat().st_size
                    if datei.name == "swofty.json" and not braucht:
                        try:
                            braucht = [r.get("id") for r in json.loads(datei.read_text(encoding="utf-8")).get("requires") or []
                                       if r.get("id") and r.get("id") != kennung]
                        except (OSError, ValueError):
                            pass
        erg.append({"id": kennung, "version": version, "zustand": zustand, "name": name.strip(),
                    "gb": round(groesse / 1024 ** 3, 2), "braucht": braucht})
    return erg


def swofty_addon_befehl(programm, aktion, kennung):
    """Ein Befehl ``swofty addons enable|disable|remove <id>``."""
    if aktion not in ("enable", "disable", "remove"):
        raise ValueError(aktion)
    return [str(programm), "addons", aktion, str(kennung)]


def swofty_starten(programm):
    """Spiel über den Launcher starten; endet nach dem Spiel mit Sitzungszusammenfassung."""
    return [[str(programm), "run", "--apply"]]


def swofty_auswerten(programm):
    """Zusammenfassung der letzten Sitzung samt Absturzdaten."""
    return [str(programm), "logs"]


def build_command(toolkit, project_folder, output, packages, name="entwurf", python=None,
                  profile="empfohlen", carrier=None, ki_profil=False, options=None, umgebung=None):
    """AP24-Vertrag; alle Schreibziele liegen außerhalb Spiel und Installation.

    ``umgebung``: Pfad der ``umgebung.json`` (Umgebungsobjekte, Vertrag ``umgebung_vertrag.md``); ohne Angabe
    gibt es keinen ``--umgebung``-Schalter und der Bau wie bisher (Bodenbewuchs geleert)."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", name):
        raise ValueError(tr("Build name: 1–80 letters/digits, hyphen or underscore."))
    if profile != "empfohlen":
        raise ValueError(tr("Unknown build profile."))
    root, target = writable_path(output), writable_path(packages)
    work = writable_path(root / name)
    if (target / (name + ".zip")).exists() or work.exists():
        raise ValueError(tr("Build name already exists. Suggestion: {name}_neu", name=name))
    if getattr(sys, "frozen", False) and python is None:
        prefix = [sys.executable, "--werkzeug-cli", "neue_strecke_tool.py"]
    else:
        prefix = [str(python or sys.executable), "-B", "-m", "mapeditor", "--werkzeug-cli",
                  str(Path(toolkit).resolve() / "neue_strecke_tool.py")]
    return prefix + ["bauen", "--ereignisse-json", "--profil", profile,
                     "--projekt", str(Path(project_folder).resolve()), "--atomar", "--name", name,
                     "--ausgabe", str(work), "--paket-ordner", str(target),
                     "--abbruch-datei", str(writable_path(root / (name + ".abbruch"))),
                     "--traeger", str(Path(carrier or default_carrier(toolkit)).resolve()),
                     "--traeger-cache", str(writable_path(work / "traeger-cache")),
                     "--pruefsummen", "--arbeit-aufraeumen"] + ["--ki-daten", "profil" if ki_profil else "vorlage"] \
        + _option_args(options) + (["--umgebung", str(Path(umgebung).resolve())] if umgebung else [])


def _option_args(options):
    """Erweiterte Bauoptionen als CLI-Argumente (nur gesetzte, geprüfte Werte)."""
    options = options or {}
    args = []
    ziel = options.get("ziel") or "ego"
    if ziel not in BUILD_ZIELE:
        raise ValueError(tr("Unknown build target {wert!r}.", wert=ziel))
    if ziel != "ego":
        args += ["--ziel", ziel]
    code = options.get("streckencode")
    if code and ziel == "ego":
        if code not in BUILD_CODES:
            raise ValueError(tr("Track code {code!r} not allowed (only {wert}).", code=code, wert=', '.join(BUILD_CODES)))
        args += ["--streckencode", code]
    name = (options.get("streckenname") or "").strip()
    if name:
        if len(name) > 60 or any(c in name for c in '"\\<>|'):
            raise ValueError(tr("Track name: at most 60 characters, no quotation marks or special characters."))
        args += ["--streckenname", name]
    pvs = options.get("pvs_variante")
    if pvs:
        if pvs not in BUILD_PVS:
            raise ValueError(tr("PVS variant {pvs!r} unknown.", pvs=pvs))
        args += ["--pvs-variante", pvs]
    korridor = options.get("pvs_korridor") or 0
    if korridor:
        if not isinstance(korridor, (int, float)) or not 20 <= korridor <= 200:
            raise ValueError(tr("Visibility corridor {wert!r} outside 20–200 m.", wert=korridor))
        args += ["--pvs-korridor", str(int(korridor))]
    flagge = options.get("flagge")
    if flagge:
        if Path(flagge).suffix.lower() not in BUILD_FLAGGEN or not Path(flagge).is_file():
            raise ValueError(tr("Flag image missing or not an image file: {pfad}", pfad=flagge))
        args += ["--flagge", str(Path(flagge).resolve())]
    if options.get("traeger_teilen") and ziel == "swofty":
        args.append("--traeger-teilen")
    if "renndaten" in options:
        args.append("--renndaten" if options["renndaten"] else "--no-renndaten")
    raster = options.get("raster")
    if raster:
        if raster != 26:
            raise ValueError(tr("Unknown grid size {wert!r}.", wert=raster))
        args += ["--raster", str(raster)]
    if "weltkarten" in options:
        args.append("--weltkarten" if options["weltkarten"] else "--no-weltkarten")
    if options.get("weltkarten"):
        biom, farbton = options.get("biom") or "standard", options.get("farbton") or "standard"
        if biom not in BUILD_BIOME:
            raise ValueError(tr("Unknown landscape {wert!r}.", wert=biom))
        if farbton not in BUILD_FARBTOENE:
            raise ValueError(tr("Unknown colour tone {wert!r}.", wert=farbton))
        args += ["--biom", biom, "--farbton", farbton]
    asphalt = (options.get("asphalt_vorlage") or "").strip()
    if asphalt and asphalt != "traeger":
        if not re.fullmatch(r"[A-Za-z0-9_]+", asphalt):
            raise ValueError(tr("Unknown track surface {wert!r}.", wert=asphalt))
        args += ["--asphalt-vorlage", asphalt]
        ton = options.get("asphalt_farbton") or "neutral"
        if ton not in ("neutral", "vorlage"):
            raise ValueError(tr("Unknown colour tone {wert!r}.", wert=ton))
        if ton == "vorlage":
            args += ["--asphalt-farbton", "vorlage"]
    skid = (options.get("skid_vorlage") or "").strip()
    if skid and skid != "traeger":
        if not re.fullmatch(r"[A-Za-z0-9_]+", skid):
            raise ValueError(tr("Unknown tyre marks {wert!r}.", wert=skid))
        args += ["--skid-vorlage", skid]
    if options.get("zuschauer") == "modell":
        args += ["--zuschauer", "modell"]
    if options.get("zuschauer_farben"):
        args += ["--zuschauer-farben", options["zuschauer_farben"]]
    if options.get("werbung"):
        args += ["--werbung", options["werbung"]]
    return args


def tool_command(toolkit, script, arguments, python=None):
    """Aufruf einer mitgelieferten Werkzeug-CLI über den CLI-Shim (Quellstart und EXE)."""
    if getattr(sys, "frozen", False) and python is None:
        return [sys.executable, "--werkzeug-cli", script] + list(arguments)
    return [str(python or sys.executable), "-B", "-m", "mapeditor", "--werkzeug-cli",
            str(Path(toolkit).resolve() / script)] + list(arguments)


def injector_command(toolkit, action, package, backups, python=None):
    """Schnellaustausch (``injektor_tool.py``): ``plan`` zeigt nur, ``injizieren`` schreibt ins Spiel.

    Sicherungen gehen in ``backups`` (beschreibbar, außerhalb von Spiel und Installation)."""
    if action not in ("plan", "injizieren"):
        raise ValueError(tr("Unknown quick swap action."))
    arguments = ["--sicherungsordner", str(writable_path(backups)), action, str(Path(package).resolve())]
    if action == "injizieren":
        arguments.append("--ausfuehren")
    return tool_command(toolkit, "injektor_tool.py", arguments, python)


def game_status_command(toolkit, python=None):
    """Zustand im Spiel (nur lesen): installierte Codes mit Slot, Datenbank aktiv/gemerkt, Spiel läuft.

    Ausgabe: eine JSON-Zeile (``injektor_tool.py datenbank --json``). Merkt eine aktivierte Datenbank in der
    Ablage des Werkzeugkastens (außerhalb des Spiels)."""
    return tool_command(toolkit, "injektor_tool.py", ["datenbank", "--json"], python)


def parse_game_status(text):
    """Letzte JSON-Zeile der Zustandsabfrage; None, wenn keine lesbar ist."""
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                return None
    return None


def default_carrier(toolkit):
    """Träger ohne Projektangabe: der eingerichtete des Nutzers (Menü „Trägerpaket einrichten“), sonst die Ablage des
    Werkzeugkastens (Entwicklung), sonst der Soll-Ort in der Nutzerablage (dort fehlt er dann noch)."""
    from . import traeger
    from .ansicht import settings
    saved = traeger.saved_carrier(settings())
    if saved:
        return saved
    dev = Path(toolkit) / "testausgabe" / "pakete" / "portimao_original_wiederhergestellt.zip"
    return dev if dev.is_file() else traeger.carrier_target()


def run_tool_cli(root, script, arguments):
    """CLI-Shim für Quell- und EXE-Start, einschließlich verschachtelter Prüfung.

    paket_tool hat noch einen festen Prüf-Arbeitsordner relativ zu HIER. Nur diese
    Laufzeitvariable wird umgebogen; die mitgelieferten Werkzeugquellen bleiben gleich.
    """
    root = Path(root).resolve()
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    os.environ["MAPEDITOR_WERKZEUGKASTEN"] = str(root)
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    if script == "neue_strecke_tool.py" and arguments[:1] == ["bauen"] and "--ausgabe" in arguments:
        work = writable_path(arguments[arguments.index("--ausgabe") + 1])
        os.environ["MAPEDITOR_WERKZEUG_ARBEIT"] = str(work)
    sys.argv = [str(root / script)] + list(arguments)
    if script == "paket_tool.py":
        namespace = runpy.run_path(str(root / script), run_name="__mapeditor_werkzeug__")
        # Ohne Bauordner (z. B. Grundpaket aus dem Spiel extrahieren) nie das aktuelle Verzeichnis: beim Doppelklick auf
        # die EXE ist das der schreibgeschützte Programmordner (Forum 7.12.2026, „Write-protected folder“ in 1.0.0)
        arbeit = os.environ.get("MAPEDITOR_WERKZEUG_ARBEIT")
        work = writable_path(arbeit) if arbeit else werkzeug_arbeitsordner()
        namespace["main"].__globals__["HIER"] = str(work / "werkzeug-pruefung")
        return namespace["main"](arguments)
    original_popen = subprocess.Popen

    def routed_popen(command, *args, **kwargs):
        if (not getattr(sys, "frozen", False) and isinstance(command, (list, tuple)) and len(command) > 1
                and Path(command[0]).resolve() == Path(sys.executable).resolve()
                and Path(command[1]).resolve() == root / "paket_tool.py"):
            command = [sys.executable, "-B", "-m", "mapeditor", "--werkzeug-cli", str(root / "paket_tool.py")] + list(command[2:])
        return original_popen(command, *args, **kwargs)

    subprocess.Popen = routed_popen
    try:
        runpy.run_path(str(root / script), run_name="__main__")
        return 0
    finally:
        subprocess.Popen = original_popen


def issue_from_message(message):
    issue = dict(message)
    issue["level"] = {"fehler": "Fehler", "warnung": "Warnung", "hinweis": "Hinweis"}.get(message.get("schwere"), "Hinweis")
    location = message.get("ort") or {}
    if location.get("spline") == "mittellinie" and location.get("station_m") is not None:
        issue["s"] = location["station_m"]
    return issue


class ProcessJob(QObject):
    """Abbrechbarer Einzelprozess mit unverfälschter Textausgabe, ohne Prozentfiktion."""
    output = Signal(str)
    done = Signal(int, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PYTHONDONTWRITEBYTECODE", "1")
        env.insert(SPRACHE_ENV, sprache())            # Texte des Arbeiters in der Sprache der Oberfläche
        # Quellstart und installierter Start benutzen denselben Arbeitervertrag.
        if not getattr(sys, "frozen", False):
            env.insert("PYTHONPATH", str(Path(__file__).resolve().parents[1]) + os.pathsep + env.value("PYTHONPATH"))
        self.process.setProcessEnvironment(env)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.buffer = bytearray()
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.cancelled = False
        self.completed = False

    def start(self, command, payload=None):
        self.buffer.clear()
        self.decoder.reset()
        self.cancelled = self.completed = False
        self.process.start(str(command[0]), list(map(str, command[1:])))
        if payload is not None:
            self.process.write(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8"))
        self.process.closeWriteChannel()

    def _read(self):
        data = bytes(self.process.readAllStandardOutput())
        self.buffer.extend(data)
        decoded = self.decoder.decode(data)
        if decoded:
            self.output.emit(decoded)

    def _finished(self, code, status):
        self._read()
        if not self.completed:
            self.completed = True
            tail = self.decoder.decode(b"", final=True)
            if tail:
                self.output.emit(tail)
            self.done.emit(-2 if self.cancelled else code, self.buffer.decode("utf-8", errors="replace"))

    def _error(self, error):
        if error == QProcess.FailedToStart and not self.completed:
            self.completed = True
            self.done.emit(-1, self.process.errorString())

    def cancel(self):
        self.cancelled = True
        self.process.terminate()
        QTimer.singleShot(800, self._kill_if_running)

    def _kill_if_running(self):
        if self.process.state() != QProcess.NotRunning:
            self.process.kill()


class BuildJob(ProcessJob):
    """JSON-Lines auf stdout, Diagnose auf stderr; kooperativer Abbruch mit Frist."""
    event = Signal(dict)

    def __init__(self, abort_file, work, parent=None, cancel_timeout_ms=120000):
        super().__init__(parent)
        self.abort_file, self.work = writable_path(abort_file), writable_path(work)
        self.process.setProcessChannelMode(QProcess.SeparateChannels)
        self.process.readyReadStandardError.connect(self._stderr)
        self.kill_timer = QTimer(self)
        self.kill_timer.setSingleShot(True)
        self.kill_timer.setInterval(cancel_timeout_ms)
        self.kill_timer.timeout.connect(self._kill_if_running)
        self.lines = ""
        self.terminal = None
        self.protocol_error = None
        self.killed = False
        self.stderr_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.group = None
        self.process.started.connect(self._attach_group)

    def _attach_group(self):
        try:
            self.group = ProcessGroup()
            self.group.attach(self.process.processId())
        except OSError as error:
            self.output.emit(f"Windows-Prozessgruppe nicht verfügbar: {error}\n")

    def start(self, command, payload=None):
        self.abort_file.unlink(missing_ok=True)
        super().start(command, payload)

    def _line(self, line):
        if not line.strip():
            return
        try:
            event = json.loads(line)
            if event.get("schema") != "ego-bau-ereignis/1" or not isinstance(event.get("typ"), str):
                raise ValueError(tr("Unknown build event"))
            if self.terminal is not None:
                raise ValueError(tr("Event after the end of the build"))
            if event["typ"] in ("ergebnis", "fehler", "abbruch"):
                self.terminal = event
            self.event.emit(event)
        except (ValueError, TypeError, AttributeError) as error:
            self.protocol_error = tr("Invalid event stream: {error}", error=error)
            self.output.emit(self.protocol_error + "\n" + line + "\n")

    def _read(self):
        data = bytes(self.process.readAllStandardOutput())
        self.buffer.extend(data)
        self.lines += self.decoder.decode(data)
        while "\n" in self.lines:
            line, self.lines = self.lines.split("\n", 1)
            self._line(line)

    def _stderr(self):
        text = self.stderr_decoder.decode(bytes(self.process.readAllStandardError()))
        if text:
            self.output.emit(text)

    def _finished(self, code, status):
        self.kill_timer.stop()
        if self.group:
            self.group.close()
        self._read()
        self._stderr()
        self.lines += self.decoder.decode(b"", final=True)
        self._line(self.lines)
        self.lines = ""
        tail = self.stderr_decoder.decode(b"", final=True)
        if tail:
            self.output.emit(tail)
        if self.killed:
            temp = self.work / "_paket_tmp"
            # Nur den bekannten temporären Paketordner dieses Baus entfernen.
            try:
                if not temp.is_symlink() and writable_path(temp).parent == self.work:
                    shutil.rmtree(temp, ignore_errors=True)
            except ValueError:
                pass
            if self.work.is_dir():
                try:
                    from .project import atomic_write, encoded
                    atomic_write(self.work / "bau_status.json", encoded({"status": "abgebrochen",
                                 "text": tr("Cancel timeout: process tree killed"), "hart_beendet": True}))
                except (ValueError, OSError) as error:
                    self.output.emit(f"Abbruchstatus nicht gespeichert: {error}\n")
        if not self.completed:
            self.completed = True
            self.done.emit(-2 if self.killed else code, self.buffer.decode("utf-8", errors="replace"))

    def cancel(self):
        if self.completed or self.cancelled:
            return
        # Kein terminate(): WM_CLOSE erreicht Konsolenprozesse unter Windows nicht.
        self.abort_file.parent.mkdir(parents=True, exist_ok=True)
        self.abort_file.write_text("Abbruch durch Mapeditor\n", encoding="utf-8")
        self.cancelled = True
        self.kill_timer.start()

    def _kill_if_running(self):
        if self.process.state() == QProcess.NotRunning:
            return
        self.killed = True
        try:
            if self.group and self.group.kill():
                self.process.kill()
                return
        except OSError as error:
            self.output.emit(f"Windows-Prozessgruppe: {error}\n")
        if os.name == "nt":
            # Tiefe Paketprüfung ist ein Kindprozess; beim harten Abbruch mit beenden.
            try:
                subprocess.run(["taskkill", "/PID", str(self.process.processId()), "/T", "/F"],
                               capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=15)
            except (OSError, subprocess.TimeoutExpired) as error:
                self.output.emit(f"Prozessbaum-Abbruch: {error}\n")
        self.process.kill()


def calculate_preview(request):
    """Delegiert sämtliche Streckenberechnungen an die vorhandenen Module."""
    import numpy as np

    root = toolkit_path(request.get("toolkit"))
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    from strecke import definition, mittellinie, querprofil, pruefregeln, zonen

    if not request.get("closed", True):
        return {"draft": True, "defaults": definition.STANDARD}
    raw = request["raw"]
    report = pruefregeln.vorab_pruefen(raw, basisordner=request.get("basis", "."),
                                     versatz=request.get("shift", [0, 0, 0]),
                                     mit_generator=request.get("check_generator", False),
                                     bauoptionen={"streckencode": "sochi", "pvs_variante": "strecke"})
    issues = [issue_from_message(m) for m in report["meldungen"]]
    if request.get("check_only"):
        return {"issues": issues, "report": report}
    if any(m["id"] == "DEF_UNGUELTIG" for m in issues):
        return {"validation_only": True, "issues": issues, "report": report}
    defn = definition.aus_dict(raw, basisordner=request.get("basis", "."))
    ml = mittellinie.Mittellinie(defn)
    pk = defn.param["kurven"]
    curves = mittellinie.kurven_finden(ml, pk["kruemmung_schwelle"], pk["mindestwinkel_grad"], pk["zusammenfassen_m"])
    qp = querprofil.querprofil_berechnen(ml, defn.param, curves)
    check = mittellinie.raender_pruefen(ml)
    # Zeichenauflösung begrenzen; die Prüfung oben bleibt auf dem Originalgitter.
    indices = np.arange(0, ml.anzahl, max(1, int(np.ceil(ml.anzahl / 1800))))
    st = ml.ref
    pos, normal = st.pos[:, [0, 2]], st.nl
    def offset(distance):
        return (pos + normal * np.asarray(distance)[:, None])[indices].tolist()
    sides = {}
    for side, sign, width in (("links", 1, st.wl), ("rechts", -1, st.wr)):
        profile = qp.seiten[side]
        sides[side] = {"edges": [offset(sign * (width + profile["e"][:, k])) for k in range(6)],
                       "bands": profile["band"][indices].tolist(),
                       "distances": profile["e"][indices].tolist()}
        if "barriere_hoehe" in profile:
            sides[side]["wall_height"] = profile["barriere_hoehe"][indices].tolist()
        if getattr(ml, "rand", None) is not None:      # Randwinkel: Höhe je Meter nach außen
            sides[side]["edge_slope"] = ml.rand[0 if side == "links" else 1][indices].tolist()
    # Randsteinarten: Anteile (Randstein, abgesenkt) je Station und Umrisse der abgesenkten Randsteine
    negative_kerbs = []
    from strecke.mittellinie import laeufe as _laeufe
    for side, sign, width in (("links", 1, st.wl), ("rechts", -1, st.wr)):
        profile = qp.seiten[side]
        teile = profile.get("teile")
        if teile is None:
            continue
        sides[side]["kerb_parts"] = teile[indices][:, :2].tolist()
        for a, e in _laeufe(teile[:, 1] > 0.05):
            ids = np.arange(a, e + 1) % len(teile)
            inner = pos[ids] + normal[ids] * (sign * (width[ids] + profile["e"][ids, 2] + teile[ids, 0]))[:, None]
            outer = pos[ids] + normal[ids] * (sign * (width[ids] + profile["e"][ids, 3]))[:, None]
            negative_kerbs.append(inner[::max(1, len(ids) // 400)].tolist() + outer[::-1][::max(1, len(ids) // 400)].tolist())
    # Wulstrandsteine (Sausage Kerbs): Umriss je Stück (innen hin, außen zurück) in der Draufsicht
    sausages = []
    for w in getattr(qp, "wulst", None) or []:
        ss = np.linspace(w["s0"], w["s1"], max(2, int(np.ceil((w["s1"] - w["s0"]) / 1.0)) + 1))
        sub = ml.stationen(ss)
        sign = 1.0 if w["seite"] == "links" else -1.0
        edge = sub.wl if sign > 0 else sub.wr
        inner = sub.pos[:, [0, 2]] + sub.nl * (sign * (edge + w["innen_m"]))[:, None]
        outer = sub.pos[:, [0, 2]] + sub.nl * (sign * (edge + w["innen_m"] + w["breite_m"]))[:, None]
        sausages.append({"side": w["seite"], "s0": float(w["s0"]), "s1": float(w["s1"]), "height": w["hoehe_m"],
                         "inner": w["innen_m"], "width": w["breite_m"],
                         "outline": inner.tolist() + outer[::-1].tolist()})
    source_positions = defn.punkte.tolist()
    # Stationen der Eingabeobjekte aus dem Werkzeug-Spline, keine zweite Geometrie.
    # Stationen der Eingabeobjekte aus dem Werkzeug (bei Approximation liegen die Spline-Knoten nicht mehr auf den Punkten)
    s_eingabe = getattr(ml, "s_eingabe", None)
    if s_eingabe is None:
        s_eingabe = ml.spline.bogenlaenge(ml.spline.t[:-1])
    source_stations = np.mod(np.asarray(s_eingabe) - ml.s_start, ml.laenge)
    if defn.param["mittellinie"].get("umkehren"):
        source_stations = source_stations[::-1]
        source_positions = source_positions[::-1]
    object_positions, object_stations = source_positions, source_stations.tolist()
    if raw["mittellinie"]["art"] == "segmente":
        # Segmentanfänge vom Werkzeug (bei Klothoiden-Übergängen die Übergangsmitte); ältere
        # Werkzeugstände ohne dieses Feld: aus den Segmentlängen wie bisher.
        endpoints = getattr(defn, "segment_anfaenge", None)
        if endpoints is None:
            endpoints = [0]
            for segment in raw["mittellinie"]["segmente"]:
                length, _, _ = definition._segment_kruemmung(segment)
                endpoints.append(endpoints[-1] + max(1, int(np.ceil(length))))
            endpoints = endpoints[:-1]
        endpoints = np.minimum(endpoints, len(source_positions) - 1)
        object_positions = [source_positions[i] for i in endpoints]
        object_stations = [float(source_stations[i]) for i in endpoints]
    # DRS-/Straight-Mode-Zonen (Meter ab Ziel) wie der Generator sie setzt: eigene oder Automatik.
    try:
        zones = {"drs": zonen.drs_zonen(ml, defn.param),
                 "xmode": zonen.xmode_zonen(ml, defn.param) or zonen.xmode_automatik(ml.laenge)}
    except (ValueError, KeyError, TypeError):
        zones = {"drs": [], "xmode": []}
    if getattr(ml, "y_roh", None) is not None and len(ml.y_roh) == len(st.s):
        raw_heights = np.asarray(ml.y_roh)        # Höhe vor der Glättung, auch formtreu (I8-7)
    else:
        tau = ml.spline.param_aus_s(np.mod(st.s + ml.s_start, ml.laenge))
        raw_heights = ml.spline.auswerten(tau)[:, 1]
    pit_entry = None
    if qp.box and "pit_entry_boundary_end_u" in qp.box:
        origin = qp.box["s_einfahrt"]
        pit_entry = {"origin_s": origin,
                     "runup_s": (origin + qp.box["pit_entry_boundary_end_u"]) % ml.laenge,
                     "boundary_s": (origin + qp.box["pit_entry_boundary_start_u"]) % ml.laenge,
                     "inset_m": querprofil.PIT_ENTRY_INSET_M,
                     "gap_m": defn.param["boxengasse"]["abstand_fahrbahn"]}
    pit_gap = None
    if qp.box:
        # I8-4: berechneter Grünstreifen zwischen Fahrbahn und Gasse über u (Meter ab Beginn der Einfahrt), samt Ein- und
        # Ausfahrtslinien, für das Diagramm „Abstand der Boxengasse“
        U = float(qp.box["laenge_entlang_strecke"])
        uu = np.asarray(qp.box["u"], float)
        uu = np.where(uu > ml.laenge - 300.0, uu - ml.laenge, uu)
        keil = np.asarray(qp.seiten[qp.box["seite"]]["e"][:, 1], float)
        nah = (uu > -300.0) & (uu < U + 300.0)
        ordnung = np.argsort(uu[nah])
        u_n, g_n = uu[nah][ordnung], keil[nah][ordnung]
        an = (g_n > 1e-6)
        if an.any():
            a0, a1 = int(np.argmax(an)), len(an) - 1 - int(np.argmax(an[::-1]))
            u_n, g_n = u_n[max(0, a0 - 1):a1 + 2], g_n[max(0, a0 - 1):a1 + 2]
        schritt = max(1, len(u_n) // 400)
        pit_gap = {"u": np.round(u_n[::schritt], 1).tolist(), "gap": np.round(g_n[::schritt], 2).tolist(),
                   "laenge": U, "faltung": qp.box.get("faltung"), "origin_s": float(qp.box["s_einfahrt"]),
                   # Spielraum der Tempolimit-Linien (u), wie der Bau ihn begrenzt
                   "limit_start_bereich": qp.box.get("limit_start_bereich"),
                   "limit_ende_bereich": qp.box.get("limit_ende_bereich")}
    return {"length": ml.laenge, "s": st.s[indices].tolist(), "pos": st.pos[indices].tolist(),
            "raw_y": raw_heights[indices].tolist(), "bank": np.degrees(st.bank[indices]).tolist(),
            "wl": st.wl[indices].tolist(), "wr": st.wr[indices].tolist(), "normal": normal[indices].tolist(),
            "gradient": (st.steigung[indices] * 100).tolist(), "curvature": st.kappa[indices].tolist(),
            "left": offset(st.wl), "right": offset(-st.wr), "sides": sides,
            "objects": object_positions, "object_s": object_stations, "defaults": definition.STANDARD,
            "curves": curves, "issues": issues, "report": report, "min_radius": check["min_radius_m"],
            "direction": ml.laufrichtung(), "source_count": len(defn.punkte),
            "edge_reach": float((defn.param.get("seitenraum") or {}).get("rand_breite_m", 12.0)),
            "line_width": defn.param["fahrbahn"]["randlinie_breite"], "barrier": defn.param["barriere"],
            "zones": zones, "pit_entry": pit_entry, "pit_gap": pit_gap, "s_start": float(getattr(ml, "s_start", 0.0)),
            "sausages": sausages, "negative_kerbs": negative_kerbs, "bridges": _bridges(ml, qp, defn.param)}


def _bridges(ml, qp, param):
    """Brücken für die Karte (docs/bruecken.md): je Kreuzung der Plattenumriss über der Brückenzone und das obere
    Fahrbahnstück samt Mittellinie (20 m über die Zone hinaus), damit die Karte den oberen Teil oben zeichnet."""
    import numpy as np
    from strecke import kreuzung
    erg = []
    for kr in kreuzung.kreuzungen(ml, param, qp):
        eintrag = {"s_upper": kr["s_oben"], "s_lower": kr["s_unten"], "gap": kr["hoehenabstand_m"],
                   "needed": kr["noetig_m"], "ok": kr["ok"], "angle": kr["winkel_grad"],
                   "position": [kr["position"][0], kr["position"][2]], "values": kr.get("param") or {},
                   "entry": kr.get("einzeln")}
        if not kr["ok"] or not kr["zone_oben"]:
            erg.append(eintrag)                           # Liste „Brücken (einzeln)“; die Karte zeichnet sie nicht
            continue
        a, b = kr["zone_oben"]
        L = ml.laenge

        def streifen(von, bis, schritt=1.0):
            ss = np.mod(np.linspace(von, bis, max(2, int((bis - von) / schritt) + 1)), L)
            sub = ml.stationen(ss)
            return sub, ss
        sub, ss = streifen(a, b)
        prof, _ = qp.an(ss, L)
        wand = float(param["barriere"]["dicke"])
        al = sub.wl + prof["links"]["e"][:, 5] + wand
        ar = sub.wr + prof["rechts"]["e"][:, 5] + wand
        p = sub.pos[:, [0, 2]]
        deck = (p + sub.nl * al[:, None]).tolist() + (p - sub.nl * ar[:, None])[::-1].tolist()
        sub, ss = streifen(a - 20.0, b + 20.0)
        p = sub.pos[:, [0, 2]]
        erg.append(dict(eintrag, deck=deck, left=(p + sub.nl * sub.wl[:, None]).tolist(),
                        right=(p - sub.nl * sub.wr[:, None]).tolist(), center=p.tolist()))
    return erg


#: Autos im Standardraster des Baus (Träger und Spielstrecken haben 24 Startplätze, UX A11 2.12.2026)
RASTER_STANDARD = 24


def build_grid(manifest):
    """Autos im Raster des Baus (``manifest["bauen"]["raster"]``): 24 (Standard) oder 26."""
    raster = ((manifest or {}).get("bauen") or {}).get("raster") or 0
    return 26 if raster == 26 else RASTER_STANDARD


def generator_raw(raw, manifest):
    """Kopie der Definition, wie der Bau sie dem Generator gibt (UX A11, 2.12.2026): Beim 26er-Raster setzt
    ``neue_strecke_tool.py --raster 26`` 26 Startplätze und 13 Boxen in die Eingabekopie. Vorschau, Prüfung und
    Vorprüfung rechnen mit denselben Werten, damit Karte, SA-01 und Bau übereinstimmen."""
    raw = json.loads(json.dumps(raw))
    if build_grid(manifest) == 26:
        raw["startaufstellung"] = dict(raw.get("startaufstellung") or {}, anzahl=26)
        raw["boxengasse"] = dict(raw.get("boxengasse") or {}, boxen=13)
    return raw


def check_key(raw, basis, shift):
    """Schlüssel eines Prüf-/Fahrlinienstands: gleiche Definition, Basis und Versatz → gleiches Ergebnis."""
    text = json.dumps({"raw": raw, "basis": str(basis), "shift": list(shift or [0, 0, 0])},
                      ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


#: Haupt-Bremslinien des Portimão-Trägers: mehr Kurven legt der Bau zusammen (spiel_welt.kurven_begrenzen)
TRAEGER_KURVEN = 15


def game_numbers(kurven, n, grenze=TRAEGER_KURVEN):
    """Kurvennummer im Spiel je Generator-Kurve. Wie beim Bau werden, solange es mehr Kurven als Bremslinien des
    Trägers gibt, die beiden Kurven mit der kürzesten Geraden dazwischen zusammengelegt (n = Stationen der Runde)."""
    groups = [[i] for i in range(len(kurven))]
    while len(groups) > grenze and len(groups) > 1:
        gaps = [((kurven[groups[(j + 1) % len(groups)][0]]["i_anfang"] - kurven[g[-1]]["i_ende"]) % n, j)
                for j, g in enumerate(groups)]
        _, j = min(gaps)
        k = (j + 1) % len(groups)
        if k == 0:                   # Zusammenlegen über die Ziellinie: letzte Kurve gehört zur ersten
            groups[0] = groups[j] + groups[0]
        else:
            groups[j] = groups[j] + groups[k]
        del groups[k if k else j]
    numbers = [0] * len(kurven)
    for nummer, g in enumerate(groups, 1):
        for i in g:
            numbers[i] = nummer
    return numbers


def analysis_summary(erg, schritt_m=2.0):
    """Kompakte, JSON-fähige Auswertung eines Generatorlaufs (Generatorkoordinaten X/Z wie die Vorschau)."""
    import numpy as np

    ml, rl, lg = erg["mittellinie"], erg["ideallinie"], erg["logik"]
    L = float(ml.laenge)
    v = np.asarray(rl.v, float) * 3.6
    a = np.asarray(rl.a_laengs, float)
    s_ml = np.mod(np.asarray(rl.s_ml, float), L)
    vollgas = np.asarray(getattr(rl, "vollgas", a > 0.3), bool)
    zustand = np.where(a < -1.0, "b", np.where(vollgas, "g", "r"))
    step = max(1, int(round(schritt_m / max(float(rl.ds), 0.1))))
    idx = np.arange(0, len(v), step)
    pos = np.asarray(rl.pos, float)
    linie = {"x": np.round(pos[idx, 0], 2).tolist(), "z": np.round(pos[idx, 2], 2).tolist(),
             "s": np.round(s_ml[idx], 1).tolist(), "v": np.round(v[idx], 1).tolist(), "zustand": "".join(zustand[idx])}
    # Bremszonen: zusammenhängend a < -2 m/s², mindestens 10 km/h Abbau
    brems = a < -2.0
    zonen = []
    if brems.any() and not brems.all():
        start = int(np.argmin(brems))             # an einer Stelle ohne Bremsen beginnen
        order = np.roll(np.arange(len(a)), -start)
        run = []
        for i in list(order) + [order[0]]:
            if brems[i]:
                run.append(int(i))
            elif run:
                i0, i1 = run[0], run[-1]
                if v[i0] - v[i1] >= 10.0:
                    zonen.append({"s_start": round(float(s_ml[i0]), 1), "s_ende": round(float(s_ml[i1]), 1),
                                  "v_start": round(float(v[i0]), 0), "v_ende": round(float(v[i1]), 0),
                                  "laenge_m": round(float(len(run) * rl.ds), 0),
                                  "x": round(float(pos[i0, 0]), 2), "z": round(float(pos[i0, 2]), 2)})
                run = []
    kurven = lg.get("kurven") or []
    ds = float(ml.ds)
    nummern = game_numbers(kurven, len(ml.s))
    tafeln = lg.get("bremsmarker") or []
    table = []
    for i, kv in enumerate(kurven):
        s0, s1, sc = kv["i_anfang"] * ds, kv["i_ende"] * ds, kv["i_scheitel"] * ds
        inside = ((s_ml - s0) % L) <= max(10.0, (s1 - s0) % L)
        zone = next((z for z in zonen if ((s0 - z["s_ende"]) % L) <= 80.0 or ((z["s_ende"] - s0) % L) <= (s1 - s0) % L), None)
        table.append({"nr": i + 1, "spiel": nummern[i], "richtung": kv["richtung"],
                      "winkel": round(abs(float(kv["winkel_grad"])), 0), "r_min": round(float(kv["min_radius_m"]), 1),
                      "s_anfang": round(s0, 1), "s_scheitel": round(sc, 1), "s_ende": round(s1, 1),
                      "v_min": round(float(v[inside].min()), 0) if inside.any() else None,
                      "v_vor": zone["v_start"] if zone else None,
                      "bremsweg_m": zone["laenge_m"] if zone else None,
                      "tafeln": sorted(int(t["meter"]) for t in tafeln if int(t["kurve"]) == i)})
    out = {"rundenzeit_s": float(rl.rundenzeit), "laenge_m": L, "ideallinie_m": float(rl.laenge),
           "v_min_kmh": round(float(v.min()), 0), "v_max_kmh": round(float(v.max()), 0),
           "vollgas_anteil": round(float(np.mean(vollgas)), 3),
           "berechnung_s": round(float((erg.get("bericht") or {}).get("berechnung_s", 0.0)), 1),
           "linie": linie, "bremszonen": zonen, "kurven": table,
           "poller": [{"x": round(p["position"][0], 2), "z": round(p["position"][2], 2), "kurve": int(p["kurve"])}
                      for p in lg.get("poller") or []],
           "tafeln": [{"x": round(t["position"][0], 2), "z": round(t["position"][2], 2), "meter": int(t["meter"]),
                       "seite": t["seite"], "kurve": int(t["kurve"])} for t in tafeln],
           "startplaetze": [[round(p["position"][0], 2), round(p["position"][2], 2)] for p in lg.get("startplaetze") or []],
           "boxenplaetze": [[round(p["position"][0], 2), round(p["position"][2], 2)] for p in lg.get("boxenplaetze") or []],
           "sektoren": [{"nummer": s["nummer"], "s_start": round(float(s["s_start_m"]), 1),
                         "s_ende": round(float(s["s_ende_m"]), 1)} for s in lg.get("sektoren") or []],
           "boxengasse": None, "pit_marker": None, "pit_markings": None, "pit_exit_marker": None,
           "pit_boundary_markers": None}
    box = lg.get("boxengasse")
    if box:
        ai = lg["spielformate"]["AISplineData"]
        gates = ai["gates"]
        pit_gates = sorted((g for g in gates if g["name"].startswith("ai_gate_track_pit_")),
                           key=lambda g: int(g["id"]))
        if len(pit_gates) < 2:
            raise ValueError("Pit route must contain at least two AI gates")
        pit_route = next((r for r in ai["routes"] if r["type"] == "pit"), None)
        if pit_route is None:
            raise ValueError("Pit route is missing from AI spline data")
        by_id = {int(g["id"]): g for g in gates}
        links = {int(link["id"]): link for link in ai["links"]}
        entry_gate = by_id[int(links[int(pit_route["from_link"])]["from_gate"])]
        exit_gate = by_id[int(links[int(pit_route["to_link"])]["to_gate"])]
        bp = np.asarray([entry_gate["position"]] + [g["position"] for g in pit_gates]
                        + [exit_gate["position"]], float)
        k = np.arange(0, len(bp), max(1, len(bp) // 400))
        if k[-1] != len(bp) - 1:
            k = np.append(k, len(bp) - 1)
        out["boxengasse"] = {"x": np.round(bp[k, 0], 2).tolist(), "z": np.round(bp[k, 2], 2).tolist(),
                             "laenge_m": round(float(np.linalg.norm(np.diff(bp, axis=0), axis=1).sum()), 0),
                             "tempolimit_kmh": box.get("tempolimit_kmh")}
        # Keep the editor's original pit spline visible separately from the
        # AI route, whose approach and merge extend beyond the pit spline.
        marker = np.asarray(box.get("position") or [], float)
        if len(marker):
            mk = np.arange(0, len(marker), max(1, len(marker) // 400))
            if mk[-1] != len(marker) - 1:
                mk = np.append(mk, len(marker) - 1)
            out["pit_marker"] = {"x": np.round(marker[mk, 0], 2).tolist(),
                                 "z": np.round(marker[mk, 2], 2).tolist()}
        # Preview the track-side pit boundary and the separate limiter release line.
        pit_marks = box.get("markierungen") or {}
        s_ein = float(erg["querprofil"].box["s_einfahrt"])
        out["pit_markings"] = {}
        out["pit_boundary_markers"] = {}
        for name, mark in pit_marks.items():
            st = ml.stationen(s_ein + np.asarray(mark["u"], float))
            pos = st.punkt(np.asarray(mark["d"], float))
            line = np.round(pos[:, [0, 2]], 2).tolist()
            out["pit_markings"][name] = [line]
            out["pit_boundary_markers"][name] = [line[0], line[-1]]
        merge_marks = box.get("ai_merge_markers") or {}
        out["pit_ai_merge_markers"] = {
            name: [round(float(point[0]), 2), round(float(point[2]), 2)]
            for name, point in merge_marks.items()
        }
        if box.get("pit_exit_position"):
            p = box["pit_exit_position"]
            out["pit_exit_marker"] = [round(float(p[0]), 2), round(float(p[2]), 2)]
    return out


def calculate_analysis(request):
    """Voller Generatorlauf (Ideallinie mit Mindestzeit, Logik) + Prüfung mit Generator; dazu die Auswertung.

    Gleiche Prüfung wie „Prüfen“ und die Vorabprüfung des Baus; das Ergebnis gilt für ``check_key``."""
    root = toolkit_path(request.get("toolkit"))
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    from strecke import definition, erzeugung, pruefregeln

    raw, basis = request["raw"], request.get("basis", ".")
    options = {"streckencode": "sochi", "pvs_variante": "strecke"}
    erg = None
    try:
        erg = erzeugung.berechnen(definition.aus_dict(raw, basisordner=basis))
    except (ValueError, KeyError, TypeError):
        erg = None              # Meldung liefert die Prüfung unten (DEF_UNGUELTIG / Generator)
    report = pruefregeln.vorab_pruefen(raw, basisordner=basis, versatz=request.get("shift", [0, 0, 0]),
                                       generator=erg, mit_generator=erg is None, bauoptionen=options)
    netz_3d = None
    if erg is not None and request.get("netz_3d"):      # 3D-Ansicht (21.11.2026): Netz und Logik ablegen
        from .ansicht3d import szene_speichern
        try:
            netz_3d = szene_speichern(request["netz_3d"], erg)
        except (OSError, ValueError, KeyError, TypeError):
            netz_3d = None
    return {"issues": [issue_from_message(m) for m in report["meldungen"]], "report": report,
            "analysis": analysis_summary(erg) if erg is not None else None, "netz_3d": netz_3d}


NEW_MANIFEST = {"schema": 1, "definition": "definition.json", "runde_geschlossen": True,
                "thema": "dunkel", "versatz": [0, 0, 0]}


def calculate_template(request):
    """Vorlagen-Import und Zufallsvorschlag (Schritt F): ausschließlich Werkzeugkasten-Module.

    ``task``: ``import`` (``kind`` tum|gpx|spiel, ``path``, ``code`` für spiel, ``fit``, ``spacing``; für spiel
    außerdem ``rennlogik``, ``seitenraum``, ``kulisse``) oder ``vorschlag`` (``seed``, ``length_m``, ``curves``,
    ``min_radius_m``). Antwort: ``raw`` (Rohdefinition), ``manifest`` (Spielweltversatz aus dem Import, sonst 0),
    ``info`` (= ``raw["editor_import"]``) und bei ``kulisse`` ``umgebung`` (``umgebung.json``-Daten)."""
    root = toolkit_path(request.get("toolkit"))
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    umgebung_daten = None
    if request["task"] == "vorschlag":
        from strecke import vorschlag
        raw = vorschlag.vorschlag(seed=int(request["seed"]), laenge_m=float(request["length_m"]),
                                  kurven=int(request["curves"]), min_radius_m=float(request["min_radius_m"]))
    else:
        from strecke import importe
        kind, path = request["kind"], request["path"]
        fit, spacing = bool(request.get("fit")), request.get("spacing") or None
        if kind == "tum":
            raw = importe.tum_csv(path, punktabstand_m=spacing, einpassen=fit)
        elif kind == "gpx":
            raw = importe.gpx(path, einpassen=fit)
        elif kind == "spiel":
            code = request.get("code") or ""
            raw = importe.spielstrecke(path, code, punktabstand_m=spacing, einpassen=fit,
                                       rennlogik=bool(request.get("rennlogik", True)),
                                       seitenraum=bool(request.get("seitenraum", True)))
            if request.get("kulisse"):
                umgebung_daten = _game_scenery(importe, path, code, raw)
            if request.get("gelaende"):
                umgebung_daten = _game_terrain(importe, path, code, raw, umgebung_daten)
        else:
            raise ValueError(tr("Unknown template type: {kind}", kind=kind))
    info = raw.get("editor_import", {})
    manifest = dict(NEW_MANIFEST)
    if any(info.get("versatz_m") or []):         # Strecke passt nur verschoben ins Loch des Außengeländes
        manifest["versatz"] = [int(v) if float(v).is_integer() else round(float(v), 3) for v in info["versatz_m"]]
    answer = {"raw": raw, "manifest": manifest, "info": info}
    if umgebung_daten is not None:
        answer["umgebung"] = umgebung_daten
    return answer


def _game_scenery(importe, path, code, raw):
    """Kulisse der Spielstrecke (Ausbaustufe 6) oder None; Ergebnis und Gründe stehen in ``raw["editor_import"]``."""
    info = raw["editor_import"]
    if not str(path).lower().endswith(".erp"):
        info["warnungen"].append(tr("Scenery is only imported from an ERP, not from a mod package."))
        return None
    try:
        daten, kulisse = importe.spielstrecke_kulisse(path, code, raw)
    except (ValueError, OSError, KeyError) as error:
        info["warnungen"].append(tr("Scenery not imported: {fehler}", fehler=error))
        return None
    info["kulisse"] = kulisse
    return daten if daten.get("objekte") else None


def _game_terrain(importe, path, code, raw, umgebung_daten):
    """G2: Höhenkarte des Originalgeländes in die Umgebungsdaten (neu, wenn es noch keine gibt); Fehler als Hinweis."""
    info = raw["editor_import"]
    if not str(path).lower().endswith(".erp"):
        info["warnungen"].append(tr("Terrain is only imported from an ERP, not from a mod package."))
        return umgebung_daten
    try:
        eintrag, gelaende = importe.spielstrecke_gelaende(path, code, raw)
    except (ValueError, OSError, KeyError) as error:
        info["warnungen"].append(tr("Terrain not imported: {fehler}", fehler=error))
        return umgebung_daten
    info["gelaende"] = gelaende
    daten = umgebung_daten or {"schema": 1, "bodenbewuchs": True, "objekte": []}
    daten.setdefault("gelaende", {})["hoehenkarte"] = eintrag
    return daten


def calculate_game_tracks(request):
    """Spielstrecken im Spielordner für die Auswahlliste (nur lesend)."""
    root = toolkit_path(request.get("toolkit"))
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    from strecke import spielimport
    return {"strecken": spielimport.strecken(request.get("spielordner"), request.get("sprache") or "de")}


def run_task(request, timeout=300):
    """Startet den Arbeiterprozess (wie die Vorschau) für eine Anfrage und wartet auf die Antwort.

    Wirft ``ValueError`` mit der Meldung des Werkzeugkastens; blockiert (Sekunden)."""
    root = toolkit_path(request.get("toolkit"))
    request = dict(request, toolkit=str(root))
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", **{SPRACHE_ENV: sprache()})
    if not getattr(sys, "frozen", False):
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1]) + os.pathsep + env.get("PYTHONPATH", "")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        done = subprocess.run(worker_command(), input=json.dumps(request, ensure_ascii=False).encode("utf-8"),
                              capture_output=True, timeout=timeout, env=env, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(tr("Worker process not available: {error}", error=error)) from error
    try:
        answer = json.loads(done.stdout.decode("utf-8"))
    except ValueError:
        raise ValueError(tr("Worker process returned no valid answer: ") + done.stderr.decode("utf-8", "replace")[-400:]) from None
    if "error" in answer:
        raise ValueError(answer["error"])
    return answer


def import_template(kind, path, code=None, fit=False, spacing=None, toolkit=None, rennlogik=True, seitenraum=True,
                    kulisse=False, gelaende=False):
    """Neue Rohdefinition aus TUM-CSV (``tum``), GPX-Spur (``gpx``) oder Spielstrecke (``spiel`` + ``code``).

    Nur für Spielstrecken: ``rennlogik`` (Boxengasse, Zonen, Startaufstellung), ``seitenraum`` (aus der Fahrphysik),
    ``kulisse`` (Objekte als Umgebung, Antwortfeld ``umgebung``), ``gelaende`` (G2: Höhenkarte des Originalgeländes in
    ``umgebung`` → ``gelaende.hoehenkarte``)."""
    return run_task({"task": "import", "kind": kind, "path": str(path), "code": code, "fit": fit,
                     "spacing": spacing, "toolkit": toolkit, "rennlogik": rennlogik, "seitenraum": seitenraum,
                     "kulisse": kulisse, "gelaende": gelaende}, timeout=900 if kulisse or gelaende else 300)


def spielstrecken(toolkit=None, spielordner=None):
    """Spielstrecken für die Auswahl in „Neu aus Vorlage“: ``[{code, name, datei, rueckwaerts, bruecke}]``."""
    from .i18n import sprache
    return run_task({"task": "spielstrecken", "toolkit": toolkit, "spielordner": spielordner,
                     "sprache": sprache()})["strecken"]


def suggest_track(seed, length_m=5000.0, curves=14, min_radius_m=30.0, toolkit=None):
    """Zufälliger, gültiger Streckenvorschlag (gleicher Seed und Parameter → gleiche Strecke)."""
    return run_task({"task": "vorschlag", "seed": seed, "length_m": length_m, "curves": curves,
                     "min_radius_m": min_radius_m, "toolkit": toolkit})


# ------------------------------------------------------------------ Umgebung (Vertrag umgebung_vertrag.md)
#: Zustand der Werkzeugkasten-Fassung von ``strecke.umgebung`` im Editorprozess: None = noch nicht versucht,
#: False = nicht vorhanden/nicht ladbar (dann gilt die lokale Fassung ``mapeditor.umgebung``).
_umgebung_werkzeug = None


def _umgebung_modul(toolkit=None, im_prozess=False):
    """Modul ``strecke.umgebung`` des Werkzeugkastens oder None, wenn es (noch) fehlt.

    ``im_prozess``: im Editorprozess nur einmal versuchen (Lesen/Schreiben der Datei); die Arbeitsprozesse
    (Katalog, Vorschau, Prüfung) importieren es selbst."""
    global _umgebung_werkzeug
    if im_prozess and _umgebung_werkzeug is False:
        return None
    try:
        root = toolkit_path(toolkit)
        sys.dont_write_bytecode = True
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from strecke import umgebung
    except (ValueError, ImportError, OSError):
        if im_prozess:
            _umgebung_werkzeug = False
        return None
    except Exception:                                  # defektes Modul darf den Editor nicht stören
        if im_prozess:
            _umgebung_werkzeug = False
        return None
    return umgebung


# ------------------------------------------------------------------ Kameras (Wiederholungen, 4.11.2026)
def calculate_camera_layout(request):
    """Kameras des Trägers relativ zu seiner Strecke (``strecke.spiel_kameras.lage_aus_traeger``, zwischengespeichert)."""
    root = toolkit_path(request.get("toolkit"))
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    from strecke import spiel_kameras
    return {"lage": spiel_kameras.lage_aus_traeger(request["traeger"])}


def carrier_path(manifest, toolkit=None):
    """Trägerpaket des Projekts (Baueinstellung) oder der Standardträger des Werkzeugkastens."""
    bauen = manifest.get("bauen") or {}
    gespeichert = bauen.get("traeger")
    if gespeichert:
        return Path(gespeichert)
    from . import traeger
    spiel = traeger.game_track(bauen.get("grundpaket"))     # beim Anlegen gewähltes Grundpaket aus dem Spiel
    if spiel and traeger.game_carrier_target(spiel).is_file():
        return traeger.game_carrier_target(spiel)
    return default_carrier(toolkit_path(toolkit or manifest.get("werkzeugkasten")))


def kameras_modul(toolkit=None):
    """``strecke.spiel_kameras`` im Editorprozess (nur NumPy beim Import) oder None."""
    try:
        root = toolkit_path(toolkit)
        sys.dont_write_bytecode = True
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from strecke import spiel_kameras
    except Exception:                                  # fehlendes oder defektes Modul darf den Editor nicht stören
        return None
    return spiel_kameras


def camera_plan(lage, preview, einstellungen=None, toolkit=None):
    """Zonen und Kameras der Hauptstrecke auf der Vorschau-Mittellinie: (Einträge, Gruppen) oder (None, None).

    Gleiche Rechnung wie der Bau (``spiel_kameras.plan``); Kameras der Boxengasse folgen im Bau der Boxenlinie und
    erscheinen hier nicht."""
    modul = kameras_modul(toolkit)
    if modul is None or not lage or not preview or not preview.get("pos"):
        return None, None
    haupt = modul.Linie(preview["pos"], True)
    items = [e for e in modul.plan(lage, haupt, None, einstellungen) if e["bezug"] == "haupt"]
    gruppen_ein = (einstellungen or {}).get("gruppen") or {}
    groups = []
    for g in modul.gruppen_uebersicht(lage):
        zone = next((e for e in items if e["gruppe"] == g["gruppe"] and e["template"] in modul.ZONEN), None)
        groups.append({"gruppe": g["gruppe"], "s": zone["s"] if zone else None, "zonen": g["zonen"],
                       "kameras": g["kameras"], "aus": bool((gruppen_ein.get(g["gruppe"]) or {}).get("aus"))})
    groups.sort(key=lambda g: g["s"] if g["s"] is not None else 1e9)
    return items, groups


def camera_auto(lage, preview, toolkit=None):
    """„Kameras automatisch berechnen“: neue Lage aller Zonen mit Kameras für die aktuelle Strecke
    (``spiel_kameras.automatisch``) als ``kameras.objekte``; None ohne Werkzeugkasten."""
    modul = kameras_modul(toolkit)
    if modul is None or not lage or not preview or not preview.get("pos"):
        return None
    return modul.automatisch(lage, modul.Linie(preview["pos"], True))


def camera_station(preview, x, z, toolkit=None):
    """(Station ab Ziel, Querabstand rechts positiv) eines Kartenpunkts zur Vorschau-Mittellinie."""
    modul = kameras_modul(toolkit)
    if modul is None or not preview or not preview.get("pos"):
        return None
    linie = modul.Linie(preview["pos"], True)
    f, _d = linie.naechster([x, 0.0, z])
    _f, lokal = modul._relativ(linie, [x, linie.punkt(f)[0][1], z], f)
    return f * linie.laenge, lokal[0]


def umgebung_laden(pfad, toolkit=None):
    """``umgebung.json`` lesen und normalisieren (Werkzeugkasten, sonst lokale Fassung). ``ValueError`` bei Fehlern."""
    from . import umgebung as lokal
    modul = _umgebung_modul(toolkit, im_prozess=True)
    if modul is not None:
        try:
            return lokal.normalisieren(modul.laden(str(pfad)))
        except Exception as fehler:
            raise ValueError(str(fehler)) from fehler
    try:
        return lokal.lade_text(Path(pfad).read_text(encoding="utf-8"))
    except OSError as fehler:
        raise ValueError(f"umgebung.json: {fehler}") from fehler


def umgebung_speichern(daten, pfad, toolkit=None):
    """``umgebung.json`` atomar schreiben (UTF-8, Einrückung 2, feste Schlüsselreihenfolge)."""
    from . import umgebung as lokal
    from .project import atomic_write
    pfad = writable_path(pfad)
    modul = _umgebung_modul(toolkit, im_prozess=True)
    if modul is not None:
        import tempfile
        pfad.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".mapeditor-", suffix=".json", dir=pfad.parent)
        os.close(fd)
        try:
            modul.speichern(lokal.geordnet(daten), name)
            atomic_write(pfad, Path(name).read_bytes())
            return
        except Exception:                              # Werkzeug-Schreiber unbrauchbar: lokale Fassung
            pass
        finally:
            Path(name).unlink(missing_ok=True)
    atomic_write(pfad, lokal.als_text(daten).encode("utf-8"))


def calculate_env_catalog(request):
    """Arbeitsprozess: Katalog der Umgebungsmodelle (Zwischenspeicher des Werkzeugkastens, ``neu`` liest neu ein)."""
    modul = _umgebung_modul(request.get("toolkit"))
    if modul is None:
        raise ValueError(tr("The toolkit does not contain environment models yet (strecke/umgebung.py is missing)."))
    katalog = modul.katalog(spielordner=request.get("spielordner"), neu=bool(request.get("neu")))
    if hasattr(modul, "vorderseite"):   # 15.11.2026: Vorderseite je Modell (Originalstrecken oder Annahme)
        if hasattr(modul, "vorderseiten_sicherstellen"):   # einmalig aus dem Spielordner des Nutzers (≈ 20 s)
            modul.vorderseiten_sicherstellen(katalog_daten=katalog, neu=bool(request.get("neu")))
        for eintrag in katalog.get("modelle", []):
            eintrag["vorne_grad"], eintrag["vorne_quelle"] = modul.vorderseite(eintrag["modell"], eintrag)
    eigene = _eigene_modelle_katalog(request)
    if eigene is not None:
        katalog["modelle"] = list(eigene["modelle"]) + list(katalog.get("modelle", []))
        katalog["eigene_modelle"] = eigene["tabelle"]
    return katalog


def _eigene_modelle_modul(toolkit=None):
    """Modul ``strecke.eigene_modelle`` (M1, 16.11.2026) oder None, wenn der Werkzeugkasten es noch nicht hat."""
    try:
        root = toolkit_path(toolkit)
        sys.dont_write_bytecode = True
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from strecke import eigene_modelle
    except (ValueError, ImportError, OSError):
        return None
    return eigene_modelle


def _eigene_modelle_katalog(request):
    """Eigene Modelle des Projekts als Katalogeinträge (Quelle ``projekt``) und die Tabelle mit Statistik;
    None ohne Projektordner oder ohne Modul."""
    projekt = request.get("projekt")
    em = _eigene_modelle_modul(request.get("toolkit"))
    if not projekt or em is None or not Path(projekt).is_dir():
        return None
    try:
        daten = em.aktualisieren(projekt)
        eintraege = em.katalogeintraege(projekt, auffrischen=False)
    except (ValueError, OSError) as error:
        return {"modelle": [], "tabelle": {"fehler": str(error), "modelle": []}}
    return {"modelle": eintraege, "tabelle": daten}


def calculate_model_import(request):
    """Arbeitsprozess: eigenes 3D-Modell in ``<projekt>/modelle`` übernehmen (``eigene_modelle.hinzufuegen``)."""
    em = _eigene_modelle_modul(request.get("toolkit"))
    if em is None:
        raise ValueError(tr("The toolkit cannot import own models yet (strecke/eigene_modelle.py is missing)."))
    erlaubt = set(getattr(em, "STANDARD", {}))
    optionen = {k: v for k, v in (request.get("optionen") or {}).items() if v is not None and (not erlaubt or k in erlaubt)}
    eintrag = em.hinzufuegen(request["projekt"], request["datei"], name=request.get("name"),
                             lods=request.get("lods") or (), ersetzen=bool(request.get("ersetzen")), **optionen)
    eintrag["modell"] = em.kennung(eintrag["name"])
    return eintrag


def calculate_bridge_raise(request):
    """Arbeitsprozess: obere Äste zu niedriger Kreuzungen anheben (``kreuzung.anheben``, Brücken B5)."""
    root = toolkit_path(request.get("toolkit"))
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    from strecke import kreuzung
    raw, bericht = kreuzung.anheben(request["raw"], basisordner=request.get("basis", "."))
    return {"raw": raw, "bericht": bericht}


def calculate_model_remove(request):
    """Arbeitsprozess: eigenes Modell aus ``<projekt>/modelle`` entfernen (Eintrag und Dateien)."""
    em = _eigene_modelle_modul(request.get("toolkit"))
    if em is None:
        raise ValueError(tr("The toolkit cannot import own models yet (strecke/eigene_modelle.py is missing)."))
    return em.entfernen(request["projekt"], request["name"])


def calculate_model_change(request):
    """Arbeitsprozess: Einstellungen eines eigenen Modells ändern (``eigene_modelle.aendern``, z. B. ``kollision``)."""
    em = _eigene_modelle_modul(request.get("toolkit"))
    if em is None:
        raise ValueError(tr("The toolkit cannot import own models yet (strecke/eigene_modelle.py is missing)."))
    optionen = {k: v for k, v in (request.get("optionen") or {}).items()}
    if "kollision" in optionen and "kollision" not in getattr(em, "STANDARD", {}):
        raise ValueError(tr("The toolkit cannot give own models a collision yet (update the toolkit)."))
    if "animation" in optionen and "animation" not in getattr(em, "STANDARD", {}):
        raise ValueError(tr("The toolkit cannot play animations of own models yet (update the toolkit)."))
    return em.aendern(request["projekt"], request["name"], **optionen)


#: Fassung der Modelle im Zwischenspeicher der 3D-Ansicht (Teile je Material, 27.11.2026; = ansicht3d.MODELL_3D_FASSUNG)
MODELL_3D_FASSUNG = 3
#: Teilnetze ohne sichtbare Fläche in der Ansicht (Schattenkarten, Billboard der Fernstufe)
MODELL_3D_OHNE = ("shadow", "billboard")


def _modell_stufe(lm_stufen, pflanze: bool) -> int:
    """LOD für die Ansicht: Pflanzen Stufe 1 (Stufe 2 ist dort das Billboard), sonst die mittlere Stufe."""
    if lm_stufen <= 1:
        return 0
    return min(1 if pflanze else 2, lm_stufen - 1)


def _alpha_ausbluten(bild):
    """Durchsichtige Pixel bekommen die mittlere Farbe der sichtbaren (Alpha-Bleeding): Die Spieltexturen sind dort
    weiß, die Mip-Stufen der Ansicht mischten das Weiß in ferne Blätter (weiße Bäume)."""
    import numpy as np
    from PIL import Image
    a = np.asarray(bild.convert("RGBA")).copy()
    sichtbar = a[..., 3] >= 128
    if sichtbar.any() and (~sichtbar).any():
        a[~sichtbar, :3] = a[sichtbar, :3].reshape(-1, 3).mean(0).astype(np.uint8)
    return Image.fromarray(a, "RGBA")


def _modell_3d(idx, modell, ziel, pflanze=False):
    """Ein Katalogmodell für die 3D-Ansicht (27.11.2026, Mapeditor/docs/3d_baeume.md): **Teile je Material** im
    Modellraum, je Teil ``.npz`` (pos, nor, uv, idx) und Farbtextur ``.png`` (höchstens 512 px); Teile mit
    ``me_alphaThreshold`` (Blätter, Wedel, Gitter) als RGBA mit ``maske`` = Schwelle. Schatten- und Billboard-Teile
    entfallen. Beschreibung in ``<ziel>.json`` (der Editor liest sie ohne Arbeitsprozess)."""
    import numpy as np
    from ego import grafik, grafik_textur
    from strecke import ansicht_assets
    from strecke import umgebung as umg
    ziel = Path(ziel)
    ziel.parent.mkdir(parents=True, exist_ok=True)
    lm = grafik.modell_laden(idx, modell + ".idf?model", lod=0)
    stufe = _modell_stufe(len(lm.meshes), pflanze)
    netze = []
    for lod in range(stufe, -1, -1):              # Stufe ohne sichtbare Teile (nur Billboard): nächst feinere
        lm = grafik.modell_laden(idx, modell + ".idf?model", lod=lod)
        netze = [n for n in lm.netze if len(n.dreiecke) and not any(w in str(n.material).lower() for w in MODELL_3D_OHNE)]
        if netze:
            stufe = lod
            break
    if not netze:
        raise ValueError("Model without triangles: %s" % modell)
    basis_k = grafik.basis_kennung(lm.kennung)
    emb = idx.get(basis_k[:-4] + ".emb?context=default")
    bindung = grafik.MaterialBindung.aus_bytes(emb.data()) if emb is not None else None
    spiel = umg.spielordner_finden()
    ordner = ([os.path.join(spiel, g) for g in ("2025_asset_groups", "2021_asset_groups")] + [spiel]) if spiel else []

    def mip(t):
        return grafik_textur.extern_datei_finden(t, ordner) if ordner else None

    je_material = {}
    for n in netze:
        je_material.setdefault(str(n.material), []).append(n)
    teile = []
    for k, (slot, liste) in enumerate(sorted(je_material.items())):
        pos, nor, uv, tri, basis = [], [], [], [], 0
        for n in liste:
            pos.append(n.positionen)
            nor.append(n.normalen if n.normalen is not None else grafik.normalen_berechnen(n.positionen, n.dreiecke))
            uv.append(n.uvs if n.uvs is not None else np.zeros((len(n.positionen), 2), np.float32))
            tri.append(n.dreiecke + basis)
            basis += len(n.positionen)
        npz = ziel.with_name("%s_%d.npz" % (ziel.stem, k))
        np.savez(npz, pos=np.concatenate(pos).astype(np.float32), nor=np.concatenate(nor).astype(np.float32),
                 uv=np.concatenate(uv).astype(np.float32), idx=np.concatenate(tri).ravel().astype(np.uint32))
        teil = {"npz": str(npz), "png": None, "maske": None, "material": slot}
        try:                                       # Textur ist Beiwerk
            mk = bindung.material_fuer(slot) if bindung is not None else None
            mr = idx.get(mk) if mk else None
            if mr is not None:
                mat = grafik.Material.aus_bytes(mr.data())
                schwelle = (mat.konstanten().get("me_alphaThreshold") or (None,))[0]
                if schwelle is not None:
                    teil["maske"] = round(float(schwelle), 3)
                kennung = ansicht_assets._albedo(mat)
                bild = ansicht_assets.textur_bild(idx, kennung, mip, 512, alpha=teil["maske"] is not None)
                if bild is not None and teil["maske"] is not None:
                    bild = _alpha_ausbluten(bild)
                if bild is not None:
                    png = npz.with_suffix(".png")
                    bild.save(png, compress_level=1)
                    teil["png"] = str(png)
        except Exception:  # noqa: BLE001
            pass
        teile.append(teil)
    erg = {"fassung": MODELL_3D_FASSUNG, "teile": teile, "lod": stufe,
           "npz": teile[0]["npz"], "png": next((t["png"] for t in teile if t["png"]), None)}
    tmp = ziel.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(erg), encoding="utf-8")
    os.replace(tmp, ziel.with_suffix(".json"))
    return erg


def _modelle_gruppe(auftrag):
    """Arbeitsprozess (``ego.parallel``): alle Modelle einer Quell-ERP mit einem Index. Rückgabe {Modell: Ergebnis}."""
    toolkit, quelle, liste = auftrag
    sys.dont_write_bytecode = True
    if str(toolkit) not in sys.path:
        sys.path.insert(0, str(toolkit))
    from strecke import umgebung as umg
    erg = {}
    try:
        idx = umg._ressourcen_index(quelle)
    except Exception as fehler:  # noqa: BLE001
        return {m: {"error": str(fehler)} for m, _ziel, _p in liste}
    try:
        for modell, ziel, pflanze in liste:
            try:
                erg[modell] = _modell_3d(idx, modell, ziel, pflanze)
            except Exception as fehler:  # noqa: BLE001  ein Modell darf die übrigen nicht verhindern
                erg[modell] = {"error": str(fehler)}
    finally:
        idx.schliessen()
    return erg


def antwort_lesen(text):
    """JSON-Antwort eines Arbeitsprozesses; steht davor Text (stderr ist mit stdout zusammengelegt, z. B. Meldungen
    paralleler Arbeitsprozesse), gilt das JSON-Objekt, das bis zum Ende reicht."""
    text = (text or "").strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    dekoder = json.JSONDecoder()
    i = text.find("{")
    while i >= 0:
        try:
            wert, ende = dekoder.raw_decode(text, i)
            if not text[ende:].strip() and isinstance(wert, dict):
                return wert
        except ValueError:
            pass
        i = text.find("{", i + 1)
    raise ValueError(text[-300:])


def calculate_model_3d(request):
    """Arbeitsprozess (3D-Ansicht, Stufe 3): ein Katalogmodell aus dem Spielordner als Netz (``.npz``: pos, nor, uv, idx)
    samt Farbtextur (``.png``) in den Zwischenspeicher legen. Nur lesend aus dem Spiel; die Dateien bleiben lokal."""
    erg = calculate_models_3d({"toolkit": request.get("toolkit"),
                               "auftraege": [{"modell": request["modell"], "ziel": request["ziel"]}]})
    e = erg["modelle"].get(request["modell"]) or {"error": "?"}
    if "error" in e:
        raise ValueError(e["error"])
    return e


def calculate_models_3d(request):
    """Arbeitsprozess: mehrere Katalogmodelle in einem Lauf (3d_ladeperformance.md): Katalog einmal, ein Index je
    Quell-ERP, die Quellen parallel (``ego.parallel``). Antwort ``{"modelle": {Modell: {"npz", "png"} | {"error"}}}``."""
    root = toolkit_path(request.get("toolkit"))
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    from ego import parallel
    from strecke import umgebung as umg
    katalog = umg.katalog()
    index = umg.katalog_index(katalog)
    gruppen, erg = {}, {}
    for a in request.get("auftraege") or []:
        eintrag = index.get(a["modell"])
        if eintrag is None:
            erg[a["modell"]] = {"error": "Model not in the catalogue: %s" % a["modell"]}
            continue
        pflanze = eintrag.get("kategorie") in ("baum", "busch", "palme")
        gruppen.setdefault(umg.quelle_pfad(eintrag, katalog), []).append((a["modell"], a["ziel"], pflanze))
    auftraege = [(str(root), q, liste) for q, liste in sorted(gruppen.items())]
    if auftraege:
        # über den Modulnamen, nicht __main__ (Quelltextstart ``-m mapeditor.adapter``): sonst finden die
        # Arbeitsprozesse die Funktion nicht
        import importlib
        gruppe = importlib.import_module("mapeditor.adapter")._modelle_gruppe
        for teil in parallel.abbilden(gruppe, auftraege, prozesse=min(len(auftraege), 8)):
            erg.update(teil)
    return {"modelle": erg}


def calculate_game_assets_3d(request):
    """Arbeitsprozess (3D-Ansicht, Spielgrafik, docs/3d_spielassets.md): echte Oberflächen, Außengelände und die Welt
    des Trägers nach den Bauschritten (``strecke.ansicht_assets.vorbereiten``). Nur lesend aus Trägerpaket und
    Spielordner; Ergebnis als PNG/NPZ im Zwischenspeicher des Nutzers."""
    root = toolkit_path(request.get("toolkit"))
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    try:
        from strecke import ansicht_assets
    except ImportError as fehler:
        raise ValueError(tr("The toolkit cannot prepare game assets yet (strecke/ansicht_assets.py is missing)."))             from fehler
    traeger = Path(request["traeger"])
    if not traeger.is_file():
        raise ValueError(tr("Base package not found: {pfad}", pfad=str(traeger)))
    erg = ansicht_assets.vorbereiten(str(traeger), request["szene"], request["cache"],
                                     welt_json=request.get("welt"), umgebung_daten=request.get("umgebung"),
                                     versatz=request.get("versatz") or (0.0, 0.0, 0.0), bauen=request.get("bauen"),
                                     teile=tuple(request.get("teile") or ("oberflaechen", "aussen", "welt")))
    from .ansicht3d import assets_index_schreiben
    assets_index_schreiben(request, erg)          # nächstes Mal liest der Editor es ohne Arbeitsprozess
    return erg


def calculate_env_preview(request):
    """Arbeitsprozess: Silhouette eines Modells als PNG (vom Werkzeugkasten zwischengespeichert)."""
    modul = _umgebung_modul(request.get("toolkit"))
    if modul is None:
        raise ValueError(tr("The toolkit does not contain environment models yet (strecke/umgebung.py is missing)."))
    ziel = writable_path(request["pfad"])
    ziel.parent.mkdir(parents=True, exist_ok=True)
    name = str(request["modell"]).rsplit("/", 1)[-1]
    em = _eigene_modelle_modul(request.get("toolkit")) if request.get("projekt") else None
    if em is not None and name.startswith(em.PRAEFIX):     # eigenes Modell: Schrägbild aus der Datei im Projekt
        eintrag = em.eintrag(em.laden(request["projekt"]), name[len(em.PRAEFIX):])
        em.vorschau(em.dateien(request["projekt"], eintrag), str(ziel), int(request.get("groesse", 160)))
        return {"pfad": str(ziel)}
    # I8-14 (Issue #8): texturiertes Schrägbild aus dem 3D-Zwischenspeicher statt einfarbiger Silhouette; die
    # Silhouette bleibt der Rückfall (Billboards, Modelle ohne lesbare Geometrie)
    try:
        from . import ansicht3d, schraegbild
        ziel3d = ansicht3d.modell_3d_ziel(request["modell"])
        daten = ansicht3d.modell_3d_lesen(ziel3d)
        if daten is None:
            root = toolkit_path(request.get("toolkit"))
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            katalog = modul.katalog()
            eintrag = modul.katalog_index(katalog).get(request["modell"])
            if eintrag is not None:
                idx = modul._ressourcen_index(modul.quelle_pfad(eintrag, katalog))
                try:
                    daten = _modell_3d(idx, request["modell"], ziel3d,
                                       eintrag.get("kategorie") in ("baum", "busch", "palme"))
                finally:
                    idx.schliessen()
        eintrag = modul.katalog_index(modul.katalog()).get(request["modell"]) or {}
        pflanze = eintrag.get("kategorie") in ("baum", "busch", "palme")
        if daten and schraegbild.rendern(daten["teile"], str(ziel), int(request.get("groesse", 160)), masken=pflanze):
            return {"pfad": str(ziel), "art": "schraegbild"}
    except Exception:  # noqa: BLE001  Vorschau ist Beiwerk
        pass
    return {"pfad": str(modul.vorschau(request["modell"], str(ziel), int(request.get("groesse", 160))))}


def calculate_env_check(request):
    """Arbeitsprozess: Prüfregeln UMG_* (UM-01 … UM-05) für die Umgebung dieser Definition.

    Zuerst mit der Definition allein (schnell); verlangt die Prüfung eine Generatorausgabe, wird sie berechnet."""
    root = toolkit_path(request.get("toolkit"))
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    modul = _umgebung_modul(request.get("toolkit"))
    if modul is None:
        raise ValueError(tr("The toolkit does not contain environment models yet (strecke/umgebung.py is missing)."))
    from strecke import definition, erzeugung
    shift = request.get("shift", [0, 0, 0])
    defn = definition.aus_dict(request["raw"], basisordner=request.get("basis", "."))
    projekt = {"projekt": request["projekt"]} if request.get("projekt") else {}   # eigene Modelle (M2/M4)
    try:
        meldungen = modul.pruefen(request["umgebung"], defn, shift, **projekt)
    except (AttributeError, TypeError, KeyError):
        meldungen = modul.pruefen(request["umgebung"], erzeugung.berechnen(defn), shift, **projekt)
    return {"issues": [issue_from_message(m) for m in meldungen]}


def umgebung_katalog(neu=False, spielordner=None, toolkit=None):
    """Katalog der Umgebungsmodelle (blockierend; die Oberfläche startet dieselbe Anfrage als ``ProcessJob``)."""
    return run_task({"task": "umgebung_katalog", "neu": neu, "spielordner": spielordner, "toolkit": toolkit})


def umgebung_vorschau(modell, pfad_png, groesse=160, toolkit=None):
    """Silhouette eines Modells als PNG (blockierend); Pfad der Datei."""
    return run_task({"task": "umgebung_vorschau", "modell": modell, "pfad": str(pfad_png), "groesse": groesse,
                     "toolkit": toolkit})["pfad"]


def umgebung_pruefen(daten, raw, basis=".", shift=(0, 0, 0), toolkit=None):
    """Prüfregeln UMG_* (blockierend): Meldungen wie die Prüfung der Strecke (``level``, ``ort.objekt`` …)."""
    return run_task({"task": "umgebung_pruefen", "umgebung": daten, "raw": raw, "basis": str(basis),
                     "shift": list(shift), "toolkit": toolkit}, timeout=900)["issues"]


def env_cache_folder():
    """Ordner für Silhouetten (außerhalb von Spiel und Installation)."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "ego-werkzeuge" / "mapeditor_umgebung"


def worker_main():
    try:
        setze_sprache(os.environ.get(SPRACHE_ENV) or STANDARD)
        request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        task = request.get("task")
        result = (calculate_analysis(request) if task == "analyse" else
                  calculate_env_catalog(request) if task == "umgebung_katalog" else
                  calculate_env_preview(request) if task == "umgebung_vorschau" else
                  calculate_env_check(request) if task == "umgebung_pruefen" else
                  calculate_model_import(request) if task == "modell_importieren" else
                  calculate_model_3d(request) if task == "modell_3d" else
                  calculate_models_3d(request) if task == "modelle_3d" else
                  calculate_game_assets_3d(request) if task == "spielassets_3d" else
                  calculate_model_remove(request) if task == "modell_entfernen" else
                  calculate_bridge_raise(request) if task == "bruecke_anheben" else
                  calculate_model_change(request) if task == "modell_aendern" else
                  calculate_game_tracks(request) if task == "spielstrecken" else
                  calculate_camera_layout(request) if task == "kameras_lage" else
                  calculate_template(request) if task else calculate_preview(request))
        sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8"))
        return 0
    except Exception as error:
        sys.stdout.buffer.write(json.dumps({"error": str(error)}, ensure_ascii=False).encode("utf-8"))
        return 1


if __name__ == "__main__":
    raise SystemExit(worker_main())
