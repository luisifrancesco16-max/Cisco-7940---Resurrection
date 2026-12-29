@echo off
chcp 65001 >nul
title Crea CiscoVoIP.exe
cd /d "%~dp0"
echo.
echo  Creo CiscoVoIP.exe nella cartella: %~dp0
echo  (serve Internet, ci vogliono alcuni minuti; non chiudere la finestra)
echo.
if not exist cisco_voip_gui.py (
  echo  ERRORE: cisco_voip_gui.py non e' in questa cartella. Metti questo file accanto al programma.
  goto fine
)
set PY=py
where py >nul 2>nul || set PY=python
%PY% --version >nul 2>nul || (
  echo  ERRORE: Python non trovato. Installa Python da python.org e riprova.
  goto fine
)
echo [1/4] Installo gli strumenti...
%PY% -m pip install --upgrade pyinstaller
if errorlevel 1 goto errore
%PY% -m pip install --upgrade piper-tts
%PY% -m pip install --upgrade pillow numpy sounddevice
set EXTRA=
%PY% -c "import sounddevice" >nul 2>nul && set EXTRA=--collect-all sounddevice
%PY% -c "import piper" >nul 2>nul && set EXTRA=%EXTRA% --collect-all piper --collect-all onnxruntime
%PY% -c "import piper" >nul 2>nul && (echo  Voce Piper inclusa.) || (echo  Nota: la voce Piper non e' installata, l'exe usera' la voce di Windows.)
echo [2/4] Creo il programma...
%PY% -m PyInstaller --noconfirm --onedir --noconsole --uac-admin --name CiscoVoIP %EXTRA% --distpath build_exe\dist --workpath build_exe\work --specpath build_exe cisco_voip_gui.py
if errorlevel 1 goto errore
echo [3/4] Copio i file accanto al programma...
xcopy /E /I /Y "build_exe\dist\CiscoVoIP\*" "%~dp0" >nul
if errorlevel 1 goto errore
echo [4/4] Creo il collegamento sul Desktop...
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Cisco VoIP.lnk'); $s.TargetPath='%~dp0CiscoVoIP.exe'; $s.WorkingDirectory='%~dp0'; $s.Save()"
echo.
echo  FATTO. Chiudi il vecchio programma, poi apri "Cisco VoIP" dal Desktop (chiede i permessi di amministratore).
echo  Configurazione, firmware, suonerie, voce e messaggi restano dove sono: l'exe usa la stessa cartella.
goto fine
:errore
echo.
echo  ERRORE durante la creazione. Copia il testo qui sopra e mandamelo.
:fine
echo.
pause
