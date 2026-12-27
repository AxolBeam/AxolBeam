# AxolBeam glossary

Use **Ctrl+F** to find a term in English. For the full explanation, examples and illustrations, search for the same term under **Help → Glossary** in the app. You can also hover over a control and press **F1**.

[Illustrated help](HELP.md) · [First drawing](GETTING_STARTED.md) · [AxolBeam](README.md)

## Browse by topic

- [File](#file) (17)
- [Edit](#edit) (11)
- [Drawing toolbar](#drawing-toolbar) (14)
- [Arrange](#arrange) (11)
- [Tools](#tools) (10)
- [Window and view](#window-and-view) (16)
- [Layers](#layers) (17)
- [Laser controls](#laser-controls) (18)
- [Z axis and focus](#z-axis-and-focus) (14)
- [Cameras and overlays](#cameras-and-overlays) (8)
- [Tests and utilities](#tests-and-utilities) (13)
- [Help](#help) (5)
- [Panels and toolbars](#panels-and-toolbars) (15)

## File

| English | What it does |
| --- | --- |
| Bundle | A package of settings, devices and material values. |
| Exit | Closes AxolBeam. |
| Export | Writes the drawing as SVG, DXF or another file. |
| Import | Inserts shapes from a file into the document. |
| New | Creates a new empty document. |
| New Window | Opens a second AxolBeam window. |
| Open | Opens a project or drawing. |
| Print | Prints the drawing on paper (black only or with colors). |
| Recent Projects | List of recently used projects. |
| Run G-code | Sends an existing G-code file to the laser. |
| Save / Save As | Saves the project as an .lwk file. |
| Save as Ruida file | Exports an .rd file for Ruida controllers. Hardware compatibility is unverified. |
| Save Background Capture | Saves the current camera image under the workspace as an image file. |
| Save G-code | Converts the job to G-code and saves it as a file. |
| Save Package | Packs a project with everything it needs into one file (.lwpkg). |
| Show Notes | Shows the notes of the project. |
| Templates | New document from a template, or save the current one as a template. |

[All topics](#browse-by-topic)

## Edit

| English | What it does |
| --- | --- |
| Convert to Bitmap | Converts vector lines into a raster image. |
| Cut, Copy, Paste, Duplicate | The usual clipboard commands for shapes. |
| Delete | Deletes the selection. |
| Delete Duplicates | Removes shapes lying exactly on top of each other. |
| Image options | Replace, crop, mask or save a processed image. |
| Lock / Unlock Shapes | Protects shapes from being moved by accident. |
| Path tools | Convert, close, join, reverse and optimize paths. |
| Select (special) | Select shapes by property. |
| Select All / Invert | Selects all shapes or inverts the selection. |
| Snapping and Grid | Shapes snap to corners, centers, edges or the grid. |
| Undo / Redo | Reverts the last step or restores it. |

[All topics](#browse-by-topic)

## Drawing toolbar

| English | What it does |
| --- | --- |
| Draw Lines | Draw lines and curves. |
| Edit Nodes | Move and edit single points of a shape. |
| Ellipse and circle | Drag to draw an ellipse or circle. |
| Measure | Shows the distance and angle between two points. |
| Modes (move, size, rotate, shear) | Switches for what dragging the selection may do. |
| Move Laser to Selection | Moves the head to a point of the selected shape. |
| Polygon and star | Draw triangle, pentagon, polygon, octagon, star. |
| Position Laser | A click moves the laser head to that spot. |
| Radius / Fillet | Rounds corners. |
| Rectangle | Drag to draw a rectangle. |
| Select | Click shapes, drag them, draw a selection frame. |
| Tabs / Bridges | Leaves small bridges so a cut-out part does not fall out. |
| Text | Click and type to place text. |
| Trim | Removes a segment between two intersections. |

[All topics](#browse-by-topic)

## Arrange

| English | What it does |
| --- | --- |
| Align | Aligns several shapes to each other. |
| Arrange All Objects | Arranges many parts compactly on the sheet. |
| Arrays | Duplicates a shape as grid, circle or along a path. |
| Break Apart | Splits a shape into its parts. |
| Distribute | Distributes shapes evenly. |
| Dock | Slides a shape until it touches the next one. |
| Flip and rotate | Mirrors or rotates the selection. |
| Group / Ungroup | Combines shapes or releases them. |
| Make Same Width / Height | Makes selected shapes the same width/height. |
| Move Selected Objects to … | Places the selection at a position on the page. |
| Order | Sets which shape lies on top or below. |

[All topics](#browse-by-topic)

## Tools

| English | What it does |
| --- | --- |
| Boolean operations | Union, subtract, intersect closed shapes. |
| Create Bar Code | Creates a bar code or QR code as a shape. |
| Offset | Moves an outline outward or inward. |
| Resize Slots in Selection | Changes the width of all slots in the selection. |
| Tangent circle / rubber band outline | Construction tools for circles and hulls. |
| Text on path | Makes text follow a line. |
| Trace Image | Converts an image into lines. |
| User Tools | Manage your own tool shortcuts. |
| Warp / Deform | Bends or distorts the selection. |
| Weld | Merges overlapping shapes into one outline. |

[All topics](#browse-by-topic)

## Window and view

| English | What it does |
| --- | --- |
| Art Library | Your own collection of reusable shapes. |
| Edit Hotkeys | Changes any keyboard shortcut. |
| File List | Files on the controller (SD card). |
| Job Log | List of recently started jobs. |
| Language | Switches between German and English. |
| Mode effects on the work area | Shows on the canvas what the layer does. |
| Pages | Several pages in one project. |
| Preview | Shows the laser path with a time estimate. |
| Reduce effects | Turns off gloss and glass effects. |
| Run mode on start | On job start shows only the work area and a command bar. |
| Settings | Controls the editor, units, display, file exchange and camera preferences. |
| Side panels / default layout | Hides side panels or restores the layout. |
| Toolbars | The bars with tools, numeric fields, colors and text options. |
| Variable Text | Text that changes with each job (serial number, date, CSV). |
| View Style | Draws shapes as outline or filled, coarse or smooth. |
| Zoom | Enlarge, reduce or fit the view. |

[All topics](#browse-by-topic)

## Layers

| English | What it does |
| --- | --- |
| Air Assist | Blown air at the nozzle that blows away smoke and flames. |
| Bi-directional fill | Engraving on both forward and return lines. |
| Cut Settings Editor | All values of a layer in detail. |
| Fill angle / cross-hatch | Direction of the engraving lines. |
| Fit allowance | The clearance between tab and hole in slot joints. |
| Image settings | Brightness, contrast, gamma and sharpening for image engraving. |
| Kerf | The width of material the laser beam burns away. |
| Layers (Cuts / Layers) | Each color is a layer with its own laser values. |
| Line Interval | Spacing of the engraving lines in millimetres. |
| Material values from thickness | Fills layer values from the material library by thickness. |
| Mode (Line, Fill, Offset Fill, Image) | Sets how the shapes on a layer are processed. |
| Output on/off | Excludes a layer from the job without deleting it. |
| Overcut | The cut runs a bit beyond the start point. |
| Passes | How many times a path is processed. |
| Power Min / Power Max | Laser power in percent of maximum. |
| Speed | Head speed in millimeters per minute or second. |
| Tabs in cut settings | Small uncut spots that hold the part. |

[All topics](#browse-by-topic)

## Laser controls

| English | What it does |
| --- | --- |
| Connect | Establishes the connection to the laser (USB COM or Pi). |
| Custom G-code, extra devices and macros | Your own commands before/after a job and your own buttons. |
| Cut selected graphics only | Limits output to selected shapes. |
| Device / profile | Stores machine dimensions, firmware type and limits. |
| Finish position | Where the head goes after the job. |
| Frame | Moves the head around the job boundary. Depending on the framing settings or modifier key, the laser may be on. |
| Go to origin | Moves the head to the job or machine origin. |
| Homing | The head travels to the limit switches and then knows its absolute position. |
| Job options | Bundle of extra options for starting. |
| Job Origin | Defines which corner, edge midpoint or center of the job is at the head position. |
| Laser card | Connect, frame, start, pause, stop. |
| Last position / start point | Shows where the last job ended, or sets the start point. |
| No-go zones | Places on the bed no job may move or burn through. |
| Optimization | Orders the cuts so the head travels little empty and inner parts go first. |
| Origin | The reference point all coordinates are counted from. |
| Power limit (S max) | Highest value the controller treats as 100 %. |
| Start / Pause / Stop | Starts the job, holds it or aborts it. |
| Start From | Defines where the job takes its origin from. |

[All topics](#browse-by-topic)

## Z axis and focus

| English | What it does |
| --- | --- |
| Console | Shows the conversation with the controller and accepts your own G-code lines. |
| During the job (overrides) | Adjusts speed and power of a running job in percent. |
| Fire / pilot laser | Activates the laser briefly for positioning. |
| Focus | The distance at which the laser beam is focused sharpest. |
| G-code | The command language that drives the laser. |
| GRBL | The widely used free controller firmware for lasers and mills. |
| Limit switches | Small switches the head touches while homing. |
| Measure Z height | Measures the surface of the material by probing. |
| Move (Jog) | Moves the head by hand in steps or continuously. |
| Rapid move | Fast travel without laser between two working paths. |
| Soft limits | Configured travel limits that depend on the machine reference and controller settings. |
| Step loss | A missed motor step can shift subsequent paths. |
| Steps per mm | How many motor steps make one millimetre. |
| Z reference and probing | Defines how AxolBeam determines the material height. |

[All topics](#browse-by-topic)

## Cameras and overlays

| English | What it does |
| --- | --- |
| Calibrate lens | Corrects distortion caused by the camera lens. |
| Camera alignment / camera height | Brings camera image and workspace into register. |
| Camera settings | Exposure, focus, white balance, brightness, contrast. |
| Cameras and overlays | Shows camera views and controls for their alignment and display. |
| Detect material | Finds the outlines of the workpiece in the camera image. |
| Fiducials (Print and Cut) | Registration marks help align the design with a workpiece. |
| Head camera | A camera on the laser head taking close-up photos. |
| Overlay | A camera photo lying behind your drawing. |

[All topics](#browse-by-topic)

## Tests and utilities

| English | What it does |
| --- | --- |
| Center finder | Helps find the center of a round or square workpiece. |
| Curve tolerance | How exactly curves are converted into lines on import. |
| DPI | Dots per inch, a measure of resolution. |
| Honeycomb bed | A grid under the material that reduces burn marks and back reflection. |
| Interval test | Burns engravings with different line intervals. |
| Living hinge | A pattern of slits that makes thin wood flexible. |
| Material test | Burns a grid of power × speed as a sample. |
| Raspberry Pi | A separate computer that can run jobs and provide camera streams over the network. |
| Resume interrupted job | Review a saved interruption and check alignment before deciding whether to resume. Some paths may overlap. |
| Rotary | Rotary axis for round items (mugs, bottles). |
| Setup wizard | Guides you through initial setup. |
| Sheet format | The size of the wood sheet all parts must fit on. |
| Simulator | A built-in test laser without hardware. |

[All topics](#browse-by-topic)

## Help

| English | What it does |
| --- | --- |
| About AxolBeam | Shows version, Python and Qt. |
| Glossary (functions and terms) | All functions and technical terms briefly explained, with search. |
| Help and quick help | Press F1 over a control to read its explanation. |
| Report a bug | Review your report before sharing. |
| Support data | Creates a local diagnostic report. |

[All topics](#browse-by-topic)

## Panels and toolbars

| English | What it does |
| --- | --- |
| Bottom switches (modes, snapping, effects) | Controls dragging, snapping and effects. |
| Camera picture under the work area | A photograph behind the drawing helps locate the workpiece. |
| Cards | On the right are the cards laser control, layers, cameras / overlays and console. |
| Colour bar (layers) | A click on a colour puts the selected shapes on that layer. |
| Fit (view) | Zooms so the whole work area fits in the window. |
| Laser control | Contains movement, origin, homing and framing controls. |
| Layers card | Set the mode, power and speed for each color. |
| Material Library | Saved layer values per material and thickness. |
| Scan | Takes an overview photo or scans an area by moving the head camera. |
| Scan offset | Shift of return lines when engraving in both directions. |
| Shape properties | Shows size, corner radius, order and other properties of a selected shape. |
| Start bar at the bottom | Scan, pause, stop and start of the job. |
| Text bar | Font, height, spacing, alignment, weld and distort for texts. |
| Top bar (position and size) | Position, size and rotation of the selected shapes as numbers. |
| Workspace | The area the laser head can reach. |

[All topics](#browse-by-topic)
