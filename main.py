"""Macro Studio: record and replay mouse + keyboard input with exact timing."""
import sys
import tempfile
from pathlib import Path

# Hand the GIL over quickly so the hook thread never waits long on the UI/player threads.
sys.setswitchinterval(0.001)

from PySide6.QtWidgets import QApplication

from core.macro import Library, Settings
from core.player import Player
from core.recorder import InputHub
from ui.main_window import MainWindow
from ui.widgets import write_style_assets

FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).parent if FROZEN else Path(__file__).resolve().parent
RES_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Macro Studio")
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)  # the overlay/tray shouldn't keep or kill the app
    assets = write_style_assets(Path(tempfile.gettempdir()) / "MacroStudio")
    qss = (RES_DIR / "ui" / "theme.qss").read_text(encoding="utf-8")
    app.setStyleSheet(qss.replace("{ASSETS}", assets.as_posix()))

    settings = Settings(APP_DIR / "settings.json")
    library = Library(APP_DIR / "macros")
    hub = InputHub()
    hub.hotkeys.load(settings["hotkeys"])
    hub.start()
    player = Player()

    win = MainWindow(hub, player, library, settings)
    win.show()
    code = app.exec()
    player.stop()
    hub.stop()
    sys.exit(code)


if __name__ == "__main__":
    main()
