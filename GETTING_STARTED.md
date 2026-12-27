# Your first drawing in AxolBeam

Open a two-layer flower, change what you see and save your own copy. Leave the machine disconnected. The exercise works without a controller, camera or GitHub account. Both layers have zero power. Leave those settings unchanged. There is no need to start a job.

[Download source ZIP](https://github.com/rhiemo/AxolBeam/archive/refs/heads/main.zip) · [Discussions](https://github.com/rhiemo/AxolBeam/discussions) · [Report an issue](https://github.com/rhiemo/AxolBeam/issues/new/choose) · [Device reports](https://github.com/rhiemo/AxolBeam/issues?q=label%3Adevice)

[Using F1 and the illustrated help](HELP.md) · [English and German glossary](GLOSSARY.md) · [Bedienhilfe](docs/HILFE.md)

## 1. Start the editor

[Download Beta 1 for Windows x64](https://github.com/rhiemo/AxolBeam/releases/tag/v0.1.0-beta.1). Run **Setup.exe** and open **AxolBeam Beta 1** from the Start menu, or extract the entire **Portable.zip** and open **AxolBeam.exe**. Both editions include Python. On first launch, approve the 275 MB library download from PyPI. Each file is verified before extraction. No additional downloads are needed for this exercise. Skip the commands below.

**Building from source** requires 64-bit Python 3.13. Download the source ZIP above and extract it. Open PowerShell in the folder containing **pyproject.toml**. The first two commands create an isolated environment and download the dependencies. The last two select English for a fresh profile and open AxolBeam.

~~~powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[gui,serial,tools]"
$env:LASERWERK_LANG = "en"
.\.venv\Scripts\axolbeam.exe
~~~

If the setup wizard offers to help, select **Later**. If the menus are in German, choose **Sprache → English**. For startup issues, see the [Windows notes](WINDOWS.md).

![The welcome dialog with Later and Start setup](images/welcome-en.png)

## 2. Open the flower

Choose **File → Open** and select **examples/Rosette.lwk** in the extracted folder or under %LOCALAPPDATA%\Programs\AxolBeam-Beta1 for installed copies. You should see a flower on the grid and two rows in **Layers**.

![The flower on the grid, with the Layers panel on the right](images/studio-en.png)

## 3. Find the eye

In the second row, **C08 Filigree**, click the eye near the right edge. The white lines in the center and the thin outer rings disappear. Click the same eye to restore them. The green dots belong to **Petals** and stay visible.

![Layers panel with the eye control at the right of each row](images/layers-en.png)

| Both layers visible | Filigree hidden |
| --- | --- |
| ![White rings and fine lines over green petals](images/both-en.png) | ![Only green petals and dots](images/petals-en.png) |

## 4. Move both layers together

With both layers visible, choose the arrow tool and press **Ctrl+A**. Grab a line inside the selection and drag it a short distance. The whole flower should move together. The blue squares on the edge are resize handles.

![One selection box around the moved flower](images/move-en.png)

## 5. Save a copy and reopen it

Choose **File → Save As** and save **MyFlower.lwk** in your own folder. Open it again with **File → Open**. Is the flower in the new position? Are both layers still there? The original example stays in the examples folder.

**Which step took a second try?** Post the step number and what you expected in Discussions. If something broke, [send a short report](SUPPORT.md). Please remove names, paths and other private details from screenshots.

### What to explore next

The toolpath preview may show travel only because the sample has zero power. The [picture tour](DEMO.md) shows a separate simulated job with registration marks. The example drawing contains no job history or marks.

### Kurz auf Deutsch

[Windows-Download](https://github.com/rhiemo/AxolBeam/releases/tag/v0.1.0-beta.1) · Installiere das Setup oder entpacke die portable ZIP und öffne AxolBeam.exe. Bestätige den einmaligen Download der Bibliotheken. **Nur für den Start aus dem Quellcode** · Entpacke den Quellcode und öffne PowerShell im Ordner mit **pyproject.toml**. Nutze die Befehle oben und lasse für Deutsch die Zeile mit **LASERWERK_LANG** weg. Wähle im ersten Dialog **Später**. Öffne über **Datei → Öffnen** die Datei **examples/Rosette.lwk**. Blende **Filigree** über das Auge aus und wieder ein. Markiere mit **Strg+A** die ganze Blume und verschiebe sie. Speichere eine Kopie und öffne sie erneut. Lass die Maschine getrennt und beide Ebenen bei null Prozent.

[Back to AxolBeam](README.md)
