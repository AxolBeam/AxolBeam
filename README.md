<img src="images/header.png" width="320" alt="AxolBeam">

# See where your design lands

Draw a design, line it up with a camera view of your workpiece and review the position before you start. AxolBeam is a Windows desktop app for GRBL laser cutters and engravers.

**[Beta 2 · Windows 10/11 x64 · Setup, portable ZIP and source](https://github.com/rhiemo/AxolBeam/releases/tag/v0.1.0-beta.2)** &nbsp; [German edition](README.de.md)

**[Try the flower without a laser](GETTING_STARTED.md)** &nbsp; · &nbsp; **[Take the picture tour](DEMO.md)** &nbsp; · &nbsp; [Help](HELP.md) · [Glossary](GLOSSARY.md)

[Download source ZIP](https://github.com/rhiemo/AxolBeam/archive/refs/heads/main.zip) · [Discussions](https://github.com/rhiemo/AxolBeam/discussions) · [Report an issue](https://github.com/rhiemo/AxolBeam/issues/new/choose) · [Device reports](https://github.com/rhiemo/AxolBeam/issues?q=label%3Adevice)

[![The AxolBeam editor showing the example flower and its two layers, Petals and Filigree](images/studio-en.png)](GETTING_STARTED.md)

## What if the board moves halfway through a job?

For a supported interrupted job, AxolBeam can compare the saved registration marks with their new positions. You choose and confirm each mark before the job. In this simulation, the board has shifted and rotated. Look at the top right cross in both pictures.

| Locate the three existing marks | Review the proposed alignment |
| --- | --- |
| [![A yellow search frame around the crosses on the shifted board](images/frame-en.png)](images/frame-en.png) | [![Three checked crosses and a pink overlay of the drawing](images/review-en.png)](images/review-en.png) |

[See the alignment check step by step](DEMO.md). The example uses calibrated camera views and ends before any restart. **You decide whether to resume.** Reconnecting never restarts a job. Recovery can retrace part of the path. A seamless result is not guaranteed.

## From setup to the workpiece

| Guided setup | Two camera roles |
| --- | --- |
| ![Setup wizard and six stages from connection to finish](images/setup-en.png) | ![Overview and head camera previews with role selectors](images/cameras-en.png) |
| Compare controller values with model references and review differences. Choose how you set focus, or come back to it later. | Use the overview camera for the whole bed and the head camera for detail. Assign only the devices you have. |

- **Design and import.** Edit shapes and layers, open native projects or import SVG, vector PDF and compatible LBRN and LBRN2 designs. Convert PDF text to outlines first and check dimensions after import.
- **Scan a detail.** Draw a frame on the overview image, check the time estimate and review the scan in color or black and white. Trace the edges to create paths.
- **Connect through a Raspberry Pi.** Check configured camera feeds and distinguish a lost network link from a disconnected controller. Compatible cameras can supply higher resolution stills for calibration and mark detection.

## Get help while you draw

Hover over a control and press **F1** for an explanation. In **Help → Glossary**, search in English or German. For example, [look up the controls in a layer row](HELP.md) or [browse all 169 terms](GLOSSARY.md).

## Help us improve the first five minutes

Try [Rosette.lwk](examples/Rosette.lwk) with the machine disconnected. Hide the fine detail, bring it back, move the flower and reopen a saved copy. **Which step made you pause?** A sentence in Discussions helps. If it worked, show us your version of the flower. Crop out private details first.

- [Report a reproducible problem](SUPPORT.md) or [share a device observation](DEVICES.md).
- [Contribute a fix, translation or example](CONTRIBUTING.md) and read the [community guidelines](CODE_OF_CONDUCT.md).
- [Report unexpected machine behavior or security concerns privately](SECURITY.md). Never repeat a hazardous action to gather evidence.

## Beta scope

Start offline with the [illustrated Windows guide](GETTING_STARTED.md). This beta can control real hardware. Compatibility depends on your controller, firmware and camera setup. Hardware validation is still open, especially for connection loss and recovery. The pictures use simulated devices. The values shown are examples. Keep real machines supervised. Writing a Raspberry Pi image erases the selected drive.

[Windows notes](WINDOWS.md) · [Release notes](CHANGELOG.md) · [Roadmap](ROADMAP.md) · [Architecture](ARCHITECTURE.md)

### License

Community code is licensed under the [Mozilla Public License 2.0](LICENSE). When distributing the software, make the source of covered files, including changes, available to recipients. See the separate [branding terms](BRANDING.md), [third-party notices](THIRD_PARTY.md) and [contribution rules](CONTRIBUTING.md).

> This Source Code Form is subject to the terms of the Mozilla Public
> License, v. 2.0. If a copy of the MPL was not distributed with this
> file, You can obtain one at https://mozilla.org/MPL/2.0/.
