# AxolBeam on Windows x64

[Windows downloads](https://github.com/AxolBeam/AxolBeam/releases/tag/v0.1.0-beta.3) · Windows 10 (1809 or later) and Windows 11, x64. These are unsigned beta builds. Check the downloaded file against SHA256.txt before running it.

Choose **AxolBeam-Setup-x64.exe** for a Start menu entry or extract **AxolBeam-Portable-x64.zip** to a writable folder and run **AxolBeam.exe**. At first launch the app asks to download 22 libraries (about 275 MB) directly from PyPI. Allow 2 GB of free space. The launcher checks each file against the SHA-256 digest in [windows-lock.json](tools/windows/windows-lock.json). Both editions share the verified library cache under %LOCALAPPDATA%\AxolBeam\Libraries. Profiles stay separate. If the download fails, check access to files.pythonhosted.org and reopen the app. No separate Python installation is needed.

### If Windows shows a warning

The beta files are not signed. Windows may therefore show **Windows protected your PC** with an unknown publisher.

1. Make sure the file comes from the [AxolBeam release page](https://github.com/AxolBeam/AxolBeam/releases/tag/v0.1.0-beta.3).
2. Open PowerShell in your download folder and compute the checksum. Use the name of your file.

~~~powershell
Get-FileHash .\AxolBeam-Setup-x64.exe
~~~

3. Compare the result with the line for that file in **SHA256.txt** on the release page. Upper and lower case do not matter.
4. If they match and you want to continue, choose **More info → Run anyway**. If they differ, delete the file and [tell us](SUPPORT.md).

Leave your antivirus software switched on. On a managed PC, ask your administrator.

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

[Support](SUPPORT.md) · [Confidential reports](SECURITY.md) · [Back to AxolBeam](README.md)
