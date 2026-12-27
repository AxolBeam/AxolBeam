"""Linux-Ersatz fuer libusb_package: nutzt die System-libusb."""
import usb.backend.libusb1


def get_libusb1_backend():
    return usb.backend.libusb1.get_backend()