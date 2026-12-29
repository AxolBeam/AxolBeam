# v0.1.0-beta.3 · AxolBeam for Windows x64 (0.1.0.3)

Back up projects and profiles before changing versions. Close the previous version and choose a new installation folder. The final Wi-Fi check and the revised engraving workflow still need verification on physical hardware.

## Setup and focus

- Choose an installation folder in the Windows installer and complete setup in English or German.
- Save your focus method when moving to the next step. The summary shows the saved method. Check the focus on each workpiece separately.
- Go directly from camera calibration to the wireless connection options and the summary. If you left the wizard on engraving fine-tuning, it resumes at the wireless step. Existing scan offset tables stay in the device profile.

## Material Test

- Open Engraving fine-tuning from Material Test. Place a pattern over USB, then select a speed to inspect the head camera image and the detected line ends. Watch the live view during measurement. Retry one speed on a fresh spot with a different power setting or enter the shift by hand. Only confirmed entries replace the device's scan offset table.
- Existing scan corrections are disabled for the calibration pattern alone. Incomplete or low-contrast fields are left blank for review.

## Raspberry Pi and cameras

- Adjust supported camera settings directly below the image when calibrating, finding marks or reviewing a field. Controls stay hidden for unsupported sources.
- Refresh the list of nearby Wi-Fi networks and check the connection details before writing the SD card. The wizard verifies the card after writing.
- Pair the Pi before moving the laser and the cameras you have already calibrated. AxolBeam checks for a response from the laser controller automatically.
- Confirm the overview and head camera images on the Pi. AxolBeam keeps camera roles and calibrations when switching between USB and the Pi. Check the assignments after replacing a camera, especially if identical cameras have no distinct serial numbers.
- Adjust supported camera controls in the live view. The Pi checks the camera identity before restoring hardware settings. Calibration and software image corrections stay on the PC.

## Projects and alignment

- New projects use the `.axb` extension. You can still open and save `.lwk` files.
- When aligning a job to saved registration marks, AxolBeam uses the current layer output and selection.

# v0.1.0-beta.2 · AxolBeam

- New profiles start in English. Existing language preferences are retained.
- English help and glossary entries now show the English title and description. German documentation is grouped under docs/de.
- Updated the Windows icon path, support reports, export labels and Raspberry Pi setup messages. Earlier profiles and project files remain readable.
- Use one version at a time. Beta 1 and Beta 2 share settings within the same Windows edition. Back up your projects before switching.

# v0.1.0-beta.1 · AxolBeam

### Try the beta

Open **examples/Rosette.lwk** with the machine disconnected. Toggle the Filigree layer, move the flower and reopen a saved copy. Tell us which step felt unclear in Discussions.

### Interrupted jobs

For supported saved jobs, review existing registration marks and the proposed alignment before deciding whether to continue. The guided search requires calibrated cameras. Reconnecting alone never restarts the job. The included demonstration uses simulated images and stops at review.

### Desktop

The axolotl and wordmark sit above the menu. The connection indicator distinguishes an interrupted Pi link, a disconnected laser and read-only access. After a lost connection, check the reference again. The full mascot appears at first launch, on the first and last setup pages and in About. Open Help → Updates and License for offline license texts.

### Camera setup

Choose a role below each preview. The selected role briefly illustrates how the camera is mounted. A numbered example now follows the current mark without moving the machine. Position each mark yourself.

### Raspberry Pi

Windows can report the connected network even when discovery is blocked. Manual entries are preserved. The card writer retries a locked progress file and can deliver its final result separately. A physical card retry remains outstanding.

![Windows network detection in a simulated setup](images/wifi-en.png)

### Camera stills and file exchange

- Pi camera matching includes a live check for each configured role. Full-resolution stills feed calibration and mark recognition. The positioning dot is set to five seconds. The focus test burns a separate one-second test mark.
- PDF and PDF-compatible AI import and export use pypdf. Review clipping and text before using imported geometry.

### Community

Review a short bug report before opening GitHub. Check releases on demand. No automatic uploads or installations. The Pi setup uses an explicit list of files.
