# Components and notices · Komponenten und Hinweise

The Windows downloads include the Python runtime with its notices in runtime/LICENSE.txt. At first launch, optional confirmation downloads the required libraries directly from PyPI. Their licenses are in the corresponding .dist-info folders under %LOCALAPPDATA%\AxolBeam\Libraries. The [download manifest](tools/windows/windows-lock.json) lists exact files and hashes.

This inventory covers selected source dependencies. See the [package notices](notices/pypdf.txt) and the other files under notices/. Binary releases require a separate check of the actual libraries, codecs, plugins and fonts.

Die Übersicht nennt ausgewählte Abhängigkeiten. Für ausführbare Pakete sind die tatsächlich enthaltenen Bibliotheken, Codecs, Plugins und Schriften zu prüfen.

| Component | Purpose | License information |
| --- | --- | --- |
| [pypdf](https://github.com/py-pdf/pypdf/blob/main/LICENSE) | PDF and compatible AI | BSD-3-Clause |
| Pillow | Bitmap conversion | MIT-CMU |
| [Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html) | Desktop interface | Module-specific Qt terms |
| PySerial, NumPy, Numba, PyAV | Communication and processing | BSD family and bundled notices |
| OpenCV, websocket-client | Camera and network | Apache-2.0 and bundled notices |
| ezdxf, PyYAML, spyrrow, python-barcode, ppf.datamatrix | File formats and layout | MIT for the Python packages |
| pyclipr, Segno | Paths and QR | Boost-1.0, BSD respectively |
| Orbitron, Rajdhani, Share Tech Mono | Interface fonts | SIL OFL files in axolbeam/gui/fonts |
| [edge-tts 7.4.3](https://pypi.org/project/edge-tts/7.4.3/) | Optional online speech / Optionale Online-Sprachausgabe | LGPL-3.0-only AND MIT |
| [cryptography 51.0.1](https://pypi.org/project/cryptography/51.0.1/) | Optional Pi TLS support / Optionale TLS-Unterstützung | Apache-2.0 OR BSD-3-Clause |
| [pytest](https://docs.pytest.org/en/stable/license.html) | Development tests / Entwicklungstests | MIT |
| Hershey | Single-line fonts | axolbeam/fonts/LIZENZ.txt |

Die Lizenzhinweise zu den geprüften Paketen stehen im Ordner `notices/`. Die Lizenztexte für die Schriften liegen neben den jeweiligen Schriftdateien.

Optional integrations depend on separately supplied software. The EPS converter uses a local Ghostscript installation if present. No third-party endoscope driver is included. Check the dependencies of optional speech, media and Raspberry Pi integrations before distribution.

The versions in the notices describe the reviewed environment. Optional speech and TLS versions are metadata references only. The quick start does not install these two extras. When enabled with edge-tts, speech sends the text to Microsoft's online service. Its service terms are separate from the Python package license.

Die Versionsangaben beziehen sich auf die geprüfte Umgebung. Für die optionalen Pakete edge-tts und cryptography wurden nur die Paketangaben geprüft. Die Kurzanleitung installiert diese beiden Extras nicht. Bei Nutzung von edge-tts wird der vorzulesende Text an den Onlinedienst von Microsoft gesendet. Dafür gelten eigene Nutzungsbedingungen. Für den EPS-Import kann eine lokal vorhandene Ghostscript-Installation verwendet werden. Ein fremder Endoskop-Treiber ist nicht enthalten.
