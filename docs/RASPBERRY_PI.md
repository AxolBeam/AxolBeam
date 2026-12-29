# Raspberry Pi · Beta

New setups use `axolbeam-pi.local` by default. Existing paired devices keep their network address.

Use the setup wizard from the source checkout. Check the target drive carefully. **Writing the image erases the selected drive.** Allow several minutes for the first boot. After pairing, connect only the intended USB devices. Choose Check connection and confirm the configured cameras by comparing their live pictures. A listed serial device does not establish that the controller responds. The setup check does not move the machine.

Use a trusted local network. Do not expose the camera streams to the internet. Use the same USB sockets for identical devices and verify the pictures after reconnecting them.

The Pi streams the overview camera on port 8080 and the supported USB head camera (2ce3:3828) on port 8081. The setup includes the head camera reader. Select the live images in AxolBeam on the PC and confirm their roles before transferring settings. The PC shows only controls supported by each camera. The Pi applies hardware settings, while calibration, rotation and software image corrections stay on the PC.
