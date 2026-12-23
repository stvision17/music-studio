import threading
import webbrowser

import uvicorn

from .server import app

PORT = 9097
threading.Timer(1.5, webbrowser.open, [f'http://127.0.0.1:{PORT}']).start()
uvicorn.run(app, host='127.0.0.1', port=PORT, log_level='warning')
