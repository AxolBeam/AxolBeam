# AxolBeam on Windows x64

The public beta is a **source download**. The [illustrated guide](GETTING_STARTED.md) covers setup and the sample drawing. Use 64-bit Python 3.13. Extract the archive before running the commands. For the first session, leave the machine disconnected.

### If the editor does not open

- **Python launcher missing.** Check that Python 3.13 and its Windows launcher are available with `py -3.13 --version`.
- **Project not found.** Run the commands from the extracted folder containing **pyproject.toml**. The ZIP usually contains a folder named **AxolBeam-main**.
- **Missing launch file.** Look for an error in the dependency installation output. The launcher appears in **.venv\Scripts** once the install succeeds.
- **A different language appears.** An existing profile keeps its language. Use the Language menu to change it.

### Restart or update

Open PowerShell in the same folder and run the launcher again.

~~~powershell
.\.venv\Scripts\axolbeam.exe
~~~

Before changing versions, finish any job and close the app. Keep a backup of your work. Extract new source into a separate folder and repeat setup there. Source builds keep their own profile. The Windows launcher uses %LOCALAPPDATA%\AxolBeam\Installed for installed copies and %LOCALAPPDATA%\AxolBeam\Portable for portable copies. Each starts fresh and keeps its profile across updates and reinstalls. Review settings before use. The optional Raspberry Pi tools require the **pi** extra.

### Deutsch

Die öffentliche Beta enthält den Quellcode. Die [Kurzanleitung](GETTING_STARTED.md) zeigt den Start mit Python 3.13 unter Windows. Entpacke das ZIP vollständig. Öffne PowerShell im Ordner mit **pyproject.toml**. Lass die Maschine für das Beispiel getrennt. Beende vor einem Versionswechsel alle Aufträge und die App. Sichere deine Projekte und prüfe die übernommenen Einstellungen.

[Support](SUPPORT.md) · [Confidential reports](SECURITY.md) · [Back to AxolBeam](README.md)
