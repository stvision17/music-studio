"""Prepare a reviewable ServerTray extension without touching the live manager."""
from pathlib import Path
import json
import os
import shutil

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT/'tools'/'web-deploy'
MANAGER = Path(os.environ['TRAY_HOME'])      # ServerTray 폴더
HOME = Path(os.environ['STUDIO_HOME'])       # 배포된 작업실 폴더
STAGE.mkdir(exist_ok=True)
for name in ['Server.cs', 'SettingsWindow.cs', 'ServerTray.cs', 'HiddenServer.cs', 'ServerTray.ico', 'Build.ps1']:
    shutil.copy2(MANAGER/name, STAGE/name)

path = STAGE/'Server.cs'
text = path.read_text(encoding='utf-8-sig')
if 'Kind == "suno"' not in text:
    text = text.replace('FileName = Kind == "hanja" ? Executable : Python,',
                        'FileName = (Kind == "hanja" || Kind == "suno") ? Executable : Python,')
    anchor = '            else\n            {\n                var script = Path.Combine(ManagerRoot,'
    assert anchor in text
    text = text.replace(anchor, '''            else if (Kind == "suno")
            {
                start.Arguments = "-X utf8 -u -m webstudio.server";
                start.EnvironmentVariables["TRAY_HOST"] = host;
                start.EnvironmentVariables["TRAY_PORT"] = Port.ToString();
                start.EnvironmentVariables["TRAY_INSTANCE"] = Instance;
                start.EnvironmentVariables["SUNO_DATA_DIR"] = DataRoot;
                start.EnvironmentVariables["SUNO_MODEL_DIR"] = Path.Combine(ServerRoot, "models");
                start.EnvironmentVariables["SUNO_LEGACY_LIBRARY"] = Environment.GetEnvironmentVariable("SUNO_LEGACY_LIBRARY") ?? Path.Combine(ServerRoot, "Library");
            }
            else
            {
                var script = Path.Combine(ManagerRoot,''')
    text = text.replace('server.Kind != "seupjak")\n                throw',
                        'server.Kind != "seupjak" && server.Kind != "suno")\n                throw')
    anchor = '            if (server.Kind == "hanja" && (!File.Exists(server.Executable) ||'
    assert anchor in text
    text = text.replace(anchor, '''            if (server.Kind == "suno" && (!File.Exists(server.Executable) ||
                !File.Exists(Path.Combine(server.ServerRoot, "webstudio", "server.py"))))
                throw new InvalidOperationException("hoon's music studio 서버와 Python 실행 파일을 확인해 주세요.");
'''+anchor)
text = text.replace("Suno Studio 서버와 Python 실행 파일", "hoon's music studio 서버와 Python 실행 파일")
path.write_text(text,encoding='utf-8-sig')
path = STAGE/'SettingsWindow.cs'
text = path.read_text(encoding='utf-8-sig')
text = text.replace('"웹 폴더", "한자", "습작" }', '"웹 폴더", "한자", "습작", "Suno Studio" }')
text = text.replace('"Suno Studio"', '"hoon\'s music studio"')
text = text.replace('server.Kind == "hanja" ? 1 : 2;', 'server.Kind == "hanja" ? 1 : server.Kind == "suno" ? 3 : 2;')
text = text.replace('(index == 1 ? "hanja" : "seupjak")', '(index == 1 ? "hanja" : index == 3 ? "suno" : "seupjak")')
text = text.replace("hoon's music lab", "hoon's music studio")
path.write_text(text,encoding='utf-8-sig')
entry = dict(Id='suno',Name="hoon's music studio",Executable=str(HOME/'.venv'/'Scripts'/'python.exe'),
             Port=9092,BasePath='',Instance='suno-studio',ServerRoot=str(HOME),
             WebRoot=str(HOME/'webstudio'/'static'),Kind='suno',AutoStart=True,
             NetworkAccess=True,DataRoot=str(HOME/'data'))
(STAGE/'suno-entry.json').write_text(json.dumps(entry,ensure_ascii=False,indent=2),encoding='utf-8')
print('Staged manager:', STAGE)
