"""Publish the production camera hostname only on the isolated test LAN."""
import socket
import time

import dbus

AVAHI = "org.freedesktop.Avahi"
IPV4 = 0
NO_REVERSE = 16  # Preserve the existing edge.local PTR.
ESTABLISHED = 2
ADDRESS = "192.168.8.16"
NAME = "kd01-rp4.local"


def main():
    interface = socket.if_nametoindex("eth0")
    bus = dbus.SystemBus()
    server = dbus.Interface(bus.get_object(AVAHI, "/"), AVAHI + ".Server")
    group = dbus.Interface(bus.get_object(AVAHI, server.EntryGroupNew()), AVAHI + ".EntryGroup")
    group.AddAddress(interface, IPV4, NO_REVERSE, NAME, ADDRESS)
    group.Commit()
    # The registration lives only as long as this D-Bus connection.
    time.sleep(3)
    while True:
        if group.GetState() != ESTABLISHED or socket.if_nametoindex("eth0") != interface:
            raise RuntimeError("Avahi alias unavailable on eth0")
        time.sleep(30)


if __name__ == "__main__":
    main()
