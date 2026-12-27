# Architecture

[Contributing](CONTRIBUTING.md) · [Offline checks](DEMO.md)

Start with a small drawing in the simulator. The desktop can also operate real hardware. Disconnect devices for development.

| Change | Entry point | Boundary |
| --- | --- | --- |
| Drawing or converter | [Document](axolbeam/core/document.py), [formats](axolbeam/core/formats.py) | Work in millimetres. Readers return a document. |
| Desktop or wizard | [Main window](axolbeam/gui/main_window.py), [wizard](axolbeam/gui/wizard_base.py) | Keep one primary action. Add both language entries and keep STOP reachable. |
| Camera processing | [Camera](axolbeam/camera/__init__.py) | Use synthetic frames for tests. A detected point cannot authorize motion. |
| Device communication | [Transport](axolbeam/transport.py), [driver](axolbeam/grbl/driver.py), [remote driver](axolbeam/remote/driver.py) | Use existing checks for motion, job start, cancellation and firmware. |

### Example change

Add a reader to the built-in tuple in the formats module. Here is a minimal example for an alternate HPGL suffix. It uses the existing reader and has no writer.

~~~python
FileFormat("Example plotter", (".plotexample",), load_hpgl),
~~~

The file picker and clipboard use the registered extensions. A writer receives a document and a path. Give each writer a single, unique extension. Native projects, packages, image files and compatibility imports keep their own routes. Use synthetic files to test both valid and malformed input. Run the two checks below separately.

Converters are reviewed application code. There is no runtime plugin loader or sandbox. Never execute imported commands, call a transport or access a connected device from a converter.

### Hardware review

Preserve the user action, connection identity and stop counter across asynchronous work. Reject stale actions. Keep the existing shutdown route available. Never infer permission to move, emit light or modify firmware from a file, model or camera result. Verify cancellation, disconnect and recovery in simulation. Report unexpected activation [privately](SECURITY.md).

### Offline tests

~~~powershell
python -m pytest -q tests/test_format_registry.py
python -m pytest -q tests/test_extension_boundaries.py
~~~

Simulation alone cannot establish hardware safety.
