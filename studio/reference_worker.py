"""Isolated Matchering process: cancellation can terminate CPU work safely."""
import json
import sys
from pathlib import Path


def main():
    import matchering as mg
    job = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    mg.log(warning_handler=lambda message: print(str(message), flush=True))
    mg.process(target=job['source'], reference=job['reference'],
               results=[mg.pcm24(job['result'])],
               config=mg.Config(allow_equality=True, temp_folder=job['temp']))


if __name__ == '__main__':
    main()
