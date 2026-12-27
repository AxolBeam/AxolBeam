# AxolBeam on Windows x64

[Windows downloads](https://github.com/rhiemo/AxolBeam/releases/tag/v0.1.0-beta.1) · Windows 10 (1809 or later) and Windows 11, x64. These are unsigned beta builds. Check the downloaded file against SHA256.txt before running it.

Choose **Setup.exe** for a Start menu entry or extract **Portable.zip** to a writable folder and run **AxolBeam.exe**. At first launch the app asks to download 22 libraries (about 275 MB) directly from PyPI. Allow 2 GB of free space. The launcher checks each file against the SHA-256 digest in [windows-lock.json](tools/windows/windows-lock.json). Both editions share the verified library cache under %LOCALAPPDATA%\AxolBeam\Libraries. Profiles stay separate. If the download fails, check access to files.pythonhosted.org and reopen the app. No separate Python installation is needed.

### From source

 The [illustrated guide](GETTING_STARTED.md) covers setup and the sample drawing. Use 64-bit Python 3.13. Extract the archive before running the commands. For the first session, leave the machine disconnected.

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

[Windows-Download](https://github.com/rhiemo/AxolBeam/releases/tag/v0.1.0-beta.1) · Setup starten oder die portable ZIP entpacken und AxolBeam.exe öffnen. Bei der ersten Nutzung werden rund 275 MB Bibliotheken von PyPI geladen. Beide Pakete sind unsigniert. Die folgenden Python-Schritte gelten nur für den Quellcode. Die [Kurzanleitung](GETTING_STARTED.md) zeigt den Start mit Python 3.13 unter Windows. Entpacke das ZIP vollständig. Öffne PowerShell im Ordner mit **pyproject.toml**. Lass die Maschine für das Beispiel getrennt. Beende vor einem Versionswechsel alle Aufträge und die App. Sichere deine Projekte und prüfe die übernommenen Einstellungen.

[Support](SUPPORT.md) · [Confidential reports](SECURITY.md) · [Back to AxolBeam](README.md)
