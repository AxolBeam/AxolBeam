<img src="images/header.png" width="320" alt="AxolBeam">

# See where your design lands

Draw a design, line it up with a camera view of your workpiece and send it to your GRBL laser over USB or Wi-Fi. AxolBeam is a free, open source Windows app for laser cutters and engravers.

**[Download AxolBeam 0.1.0.3 for Windows 10/11](https://github.com/AxolBeam/AxolBeam/releases/tag/v0.1.0-beta.3)** &nbsp; · &nbsp; [Try it without a laser](GETTING_STARTED.md) &nbsp; · &nbsp; [Picture tour](DEMO.md) &nbsp; · &nbsp; [Deutsch](README.de.md)

**AxolBeam-Setup-x64.exe** adds a Start menu entry. For **AxolBeam-Portable-x64.zip**, extract the whole folder. Both x64 editions are unsigned and download about 275 MB on first launch. [Windows help](WINDOWS.md)

[![The AxolBeam editor showing the example flower and its two layers, Petals and Filigree](images/studio-en.png)](GETTING_STARTED.md)

> [!WARNING]
> **This is a beta and it can control real hardware.** Validation on real machines is still open, especially for connection loss and job recovery. The pictures on this page use simulated devices. Wear laser safety glasses that match your laser, extract the fumes and never leave a running laser alone. Read the [safety notes](SAFETY.md) before you connect a machine.

## What you can do with it

| | |
| --- | --- |
| **Design** | Shapes, text, nodes, boolean operations, arrays, image tracing, QR codes and bar codes. Arrange many parts on one sheet. |
| **Bring your files** | Open SVG, DXF, vector PDF, compatible AI files and LightBurn projects (.lbrn, .lbrn2). Check dimensions after import. |
| **Place by camera** | An overview camera shows the whole bed. A head camera shows details and can scan an area you frame. Both are optional. |
| **Connect your way** | USB, a network-capable GRBL controller, or a Raspberry Pi next to the laser. |
| **Recover a job** | Find the registration marks again after an interruption and review the alignment before you decide to continue. |
| **Set up step by step** | A wizard covers connection, origin, working area, speed, focus and cameras. |
| **Learn as you go** | Press **F1** over any control, or search 169 terms in the glossary, in English and German. |

## Put the laser on Wi-Fi with a Raspberry Pi

Your PC does not have to sit next to the machine. A Raspberry Pi connects to the laser and the cameras by USB, and AxolBeam talks to it over your home network.

| Prepare the card in the app | Check both cameras |
| --- | --- |
| ![Raspberry Pi setup with host name and Wi-Fi fields](images/wifi-en.png) | ![Raspberry Pi connection check with an overview and a head camera](images/pi-en.png) |

- **Setup inside AxolBeam.** It downloads the current Raspberry Pi OS Lite image, writes the SD card and pairs the Pi with your PC. Writing the image erases the selected drive.
- **The job runs on the Pi.** The whole job is sent before it starts. It is designed to keep running if the Wi-Fi link to your PC drops.
- **Clear connection status.** AxolBeam tells you whether the Pi is unreachable or the laser controller is missing. Reconnecting never restarts a job.

The Wi-Fi connection through a Raspberry Pi works on a real laser. How it behaves when the link drops has been checked in the simulator only. [Raspberry Pi guide](docs/RASPBERRY_PI.md)

## What if the board moves halfway through a job?

You choose and confirm registration marks before a job. If it is interrupted, AxolBeam can compare the saved marks with their new positions. In this simulation the board has shifted and rotated.

| Locate the three existing marks | Review the proposed alignment |
| --- | --- |
| [![A yellow search frame around the crosses on the shifted board](images/frame-en.png)](images/frame-en.png) | [![Three checked crosses and a pink overlay of the drawing](images/review-en.png)](images/review-en.png) |

**You decide whether to resume.** Recovery can retrace part of the path, and a seamless result is not guaranteed. [See the check step by step](DEMO.md)

## Will it work with my laser?

AxolBeam is made for GRBL controllers. The setup wizard compares the values from your controller with model references and shows you the differences. A model in that list is a reference, not a tested device. [Look at existing device reports](https://github.com/AxolBeam/AxolBeam/issues?q=label%3Adevice) or [add yours](DEVICES.md).

## Join in

AxolBeam is young, and your first five minutes with it are the most useful feedback we can get. You do not need to write code.

| You want to… | Go here |
| --- | --- |
| Ask a question or show your work | [Discussions](https://github.com/AxolBeam/AxolBeam/discussions) |
| Tell us how your laser behaves | [Device report](DEVICES.md) |
| Report a problem or suggest an idea | [New issue](https://github.com/AxolBeam/AxolBeam/issues/new/choose) |
| Improve a translation, the docs or the code | [Contributing](CONTRIBUTING.md) |
| Report unexpected machine behavior | [Private report](SECURITY.md) |

[Welcome · Tell us about your first drawing](https://github.com/AxolBeam/AxolBeam/discussions/5)

The update check in Beta 1 and 2 fails after the repository move. [Check releases manually](https://github.com/AxolBeam/AxolBeam/releases).

Press **Watch → Custom → Releases** at the top of this page to hear about new versions.

## More

[Help](HELP.md) · [Glossary](GLOSSARY.md) · [Windows notes](WINDOWS.md) · [Release notes](CHANGELOG.md) · [How versions work](VERSIONING.md) · [Roadmap](ROADMAP.md) · [Architecture](ARCHITECTURE.md) · [Source ZIP](https://github.com/AxolBeam/AxolBeam/archive/refs/heads/main.zip)

### License

Community code is licensed under the [Mozilla Public License 2.0](LICENSE). When distributing the software, make the source of covered files, including changes, available to recipients. See the separate [branding terms](BRANDING.md), [third-party notices](THIRD_PARTY.md) and [contribution rules](CONTRIBUTING.md).

> This Source Code Form is subject to the terms of the Mozilla Public
> License, v. 2.0. If a copy of the MPL was not distributed with this
> file, You can obtain one at https://mozilla.org/MPL/2.0/.

AxolBeam is an independent project. It is not affiliated with or endorsed by LightBurn Software or any laser manufacturer. Product names belong to their owners.
