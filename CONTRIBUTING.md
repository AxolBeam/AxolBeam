# Contributing to AxolBeam

English and German reports are welcome.

## Help without writing code

| What | How |
| --- | --- |
| Test the first five minutes | Follow the [offline exercise](GETTING_STARTED.md) and tell us in [Discussions](https://github.com/AxolBeam/AxolBeam/discussions) which step made you pause. |
| Share your laser | Fill in a [device report](DEVICES.md) about a setup you already use. No extra test run is needed. |
| Improve the wording | Suggest a clearer label, tooltip or translation in an [issue](https://github.com/AxolBeam/AxolBeam/issues/new/choose). |
| Show what you made | Post a picture in Discussions. Crop out private details first. |

## Contribute code or files

### License and sign-off

Code contributions use the [MPL 2.0](LICENSE). Read the [Developer Certificate of Origin 1.1](DCO.txt) before contributing. Sign off each contribution commit with `git commit -s` only if you can make that certification. The sign-off records your name and email publicly and may remain available indefinitely. It does not transfer copyright. Maintainers check each contribution before merging. Document separate permissions for third-party content.

Please follow the [community guidelines](CODE_OF_CONDUCT.md) in every discussion and review.

### Start small

1. Pick a reproducible issue. For changes to device behaviour, describe the proposed behaviour and failure cases first.
2. Fork the public repository and create a branch for one change. Keep unrelated formatting out of the diff.
3. Reproduce the issue with a simulated device and synthetic files. Add a regression test that fails before your fix.
4. Keep German and English strings together. Check the visible label, tooltip and help text in both languages. Include screenshots for visual changes.
5. Open a pull request. Describe what you saw, what changed, the exact tests run and what you could not verify.

### Review

A maintainer reviews every change before merging. Changes to movement, beam control, storage or firmware need explicit review of cancellation, failure and recovery. A successful simulation does not establish hardware compatibility. Never require real hardware or credentials for a pull request check.

Only submit work you can share under the project license. Document the origin of new assets and dependencies. Keep local settings, customer drawings, logs, camera feeds and generated machine files out of commits.

[Architecture](ARCHITECTURE.md)
