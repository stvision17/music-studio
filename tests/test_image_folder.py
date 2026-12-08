import json
import time

from PIL import Image
from PySide6.QtWidgets import QFileDialog

from studio import app as ui
from test_project_workflow import editor

SAVE_CONFIG = ui.MainWindow.save_config


def test_image_folder_is_shared_persisted_and_falls_back_if_missing(editor, tmp_path, monkeypatch):
    window, settle, app = editor
    monkeypatch.setattr(ui.MainWindow, 'save_config', SAVE_CONFIG)
    folder = tmp_path/'Images'
    folder.mkdir()
    image = folder/'cover.png'
    Image.new('RGB', (64, 96), '#223344').save(image)
    opened = []
    selection = [str(image)]
    def picker(parent, title, start, filters):
        opened.append(start)
        return selection.pop(0) if selection else '', ''
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', picker)
    window.import_image()
    assert opened[-1] == str(ui.ROOT)
    assert window.config['last_image_folder'] == str(folder)
    assert json.loads(window.config_path.read_text(encoding='utf-8'))['last_image_folder'] == str(folder)
    window.video_mode.setCurrentIndex(1)
    window.select_track(1)
    settle()
    window.import_image()  # Cancel must leave the previous folder intact.
    assert opened[-1] == str(folder)
    assert window.config['last_image_folder'] == str(folder)
    root, config = window.project.root, window.config_path
    window.close()
    reopened = ui.MainWindow(root, config_path=config)
    try:
        deadline = time.monotonic()+30
        while reopened.worker.isRunning() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        app.processEvents()
        assert not reopened.worker.isRunning()
        reopened.import_image()
        assert opened[-1] == str(folder)
        folder.rename(tmp_path/'Moved images')
        reopened.import_image()
        assert opened[-1] == str(ui.ROOT)
    finally:
        reopened.close()
