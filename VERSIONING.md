# How versions work

A version looks like **0.1.0-beta.2**. In the Python package the same version is written `0.1.0b2`.

| Change | Example | What to expect |
| --- | --- | --- |
| Next beta | 0.1.0-beta.2 → 0.1.0-beta.3 | Fixes and changes on the way to 0.1.0 |
| Finished version | 0.1.0-beta.x → 0.1.0 | The validation stage in the [roadmap](ROADMAP.md) is complete |
| Fix | 0.1.0 → 0.1.1 | Corrections only |
| New features | 0.1.x → 0.2.0-beta.1 | New functions, tested as a beta first |
| Stable | 1.0.0 | Projects, profiles and controls are settled |

- **Release notes come with every version.** The [changelog](CHANGELOG.md) lists the changes and says when you need to act.
- **Your files matter.** New versions are meant to open projects from earlier ones. An older version may not open newer files, so keep a backup.
- **The newest version gets the fixes.** Please try it before you report a problem.
- **Published versions stay as they are.** A correction gets a new number.
- **You choose when to update.** The update check in Beta 1 and 2 fails after the repository move. [Check releases manually](https://github.com/AxolBeam/AxolBeam/releases). Nothing is installed automatically.

There are no fixed release dates.

[Back to AxolBeam](README.md)
