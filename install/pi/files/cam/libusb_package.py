"""Linux adapter using the system libusb library."""
import usb.backend.libusb1


def get_libusb1_backend():
    return usb.backend.libusb1.get_backend()