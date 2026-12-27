# What if the board moves?

A job stops halfway through a flower. The board shifts and turns. Starting at the old coordinates could put the next line in the wrong place. Here is how AxolBeam helps you check the new position.

**This is an offline simulation.** The pictures use a synthetic workpiece, camera views and job state. They show how to read the screens. To try the drawing yourself, open the [first drawing guide](GETTING_STARTED.md).

## 1. Prepare the workspace

The setup wizard walks through the controller, origin, working area, speed, focus and cameras. When controller values and model references differ, review the values before saving the profile. For focus, choose the method your machine supports. You can defer it if you are unsure.

| Connection and workspace | Focus method |
| --- | --- |
| ![The setup sequence begins with a device connection](images/setup-en.png) | ![Automatic, motorized manual and manual focus options, with an option to decide later](images/focus-en.png) |

## 2. Give each camera a job

The **overview camera** looks down on the whole bed. The **head camera** moves with the head and can inspect a cross up close. Choose the role below each preview. Use **Off** for an unused camera. This example uses both calibrated cameras.

![Two camera views with the role controls underneath](images/cameras-en.png)

The **eight calibration crosses** below help relate camera pixels to machine coordinates. You choose each position and confirm it separately. Five positions have been confirmed here. The small diagram explains the order.

![The alignment wizard waiting for the sixth calibration position](images/marks-en.png)

## 3. Find the existing job marks

Before the interruption, the operator picked **three registration marks** on this workpiece and saved them with the job. They are separate from the eight camera calibration crosses. The drawing in the beginner exercise has neither set.

In the overview picture, the blue numbered crosses show where the marks used to be. Look just to the right of the blue **3**. The small dark cross is on the displaced board. The yellow search frame encloses the three actual crosses.

![A tilted board with three original crosses, a yellow search frame and reference positions in blue](images/frame-en.png)

The operator starts the search. With real hardware this step can move the head. Here the software uses generated close-ups to refine the positions.

## 4. Check the fit before deciding

The green checks identify the three measured marks. The pink overlay shows how the drawing would sit after correcting the position and rotation. Compare the petals with the existing lines. In this example the board rotated by seven degrees.

![The three marks checked in green and the flower in pink at the corrected angle](images/review-en.png)

**The walkthrough ends here.** No machine is connected. Reconnection alone never restarts a job. Real recovery depends on a compatible saved job, usable marks and a valid reference. If a mark is missing or the fit is uncertain, choose **Later** and check the setup. A resumed path can overlap an earlier cut.

## Optional network setup

A Raspberry Pi can connect a compatible controller and cameras over the network. The setup checks configured camera roles. A picture from a camera alone cannot confirm communication with the laser controller.

![Simulated Raspberry Pi connection check with two configured camera roles](images/pi-en.png)

## Reproduce the offline check

After [setting up the source](GETTING_STARTED.md), developers can run the drawing and registration tests in PowerShell.

~~~powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest -q tests/test_rosette.py
~~~

The [test](tests/test_rosette.py) generates a shifted overview and close-ups. It checks the recovered geometry and rejects a single mark or a mismatched set. The test measures the simulated geometry only. It cannot establish physical machine accuracy.

[Try the flower](GETTING_STARTED.md) · [Send feedback](SUPPORT.md) · [Back to AxolBeam](README.md)

[Download source ZIP](https://github.com/AxolBeam/AxolBeam/archive/refs/heads/main.zip) · [Discussions](https://github.com/AxolBeam/AxolBeam/discussions) · [Report an issue](https://github.com/AxolBeam/AxolBeam/issues/new/choose) · [Device reports](https://github.com/AxolBeam/AxolBeam/issues?q=label%3Adevice)
