"""Set up a Raspberry Pi for Laserwerk from the PC (menu Laser Tools > Raspberry Pi einrichten...).

images     the official image list of Raspberry Pi Ltd (always the current one, nothing pinned)
disks      removable cards the PC sees (system disks never offered)
writer     download, unpack, check (sha256) and write an image; also into a plain file (tests)
customize  hostname, user, SSH key, WLAN, sudo on the boot partition (cloud-init or firstrun.sh)
flash      the elevated helper that writes a real card (Windows asks once for admin rights)
provision  after the first start: Laserwerk service, camera streams, pairing over SSH

No Qt here; the window is laserwerk/gui/pi_setup_ui.py."""
