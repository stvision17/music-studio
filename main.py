import sys
from pathlib import Path

# pythonw has no console; give model progress and exceptions a durable log.
if sys.stdout is None or sys.stderr is None:
    log_dir = Path(__file__).resolve().parent/'logs'
    log_dir.mkdir(exist_ok=True)
    stream = (log_dir/'runtime.log').open('a', encoding='utf-8', buffering=1)
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream

from studio.app import main

if __name__ == '__main__':
    main()
