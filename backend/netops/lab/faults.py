"""Fault injection: each fault breaks one side of one link in a realistic way."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .model import CRC_FLAP_THRESHOLD, Lab

# Categories the agent must choose from when it submits a diagnosis.
CATEGORIES = [
    "interface_shutdown",
    "ip_subnet_mismatch",
    "area_mismatch",
    "timer_mismatch",
    "mtu_mismatch",
    "acl_blocks_ospf",
    "auth_mismatch",
    "passive_interface",
    "physical_errors",
]

# Faults that cannot be fixed with configuration.
PHYSICAL = {"physical_errors"}


@dataclass(frozen=True)
class Fault:
    category: str
    device: str
    interface: str

    def to_dict(self) -> dict:
        return asdict(self)


def inject(lab: Lab, fault: Fault) -> None:
    dev = lab.devices[fault.device]
    iface = dev.interfaces[fault.interface]
    c = fault.category
    if c == "interface_shutdown":
        iface.shutdown = True
    elif c == "ip_subnet_mismatch":
        # Fat-fingered address that lands in the wrong /30.
        octets = iface.ip.split(".")
        octets[2] = str(int(octets[2]) + 100)
        iface.ip = ".".join(octets)
    elif c == "area_mismatch":
        iface.area = 1
    elif c == "timer_mismatch":
        iface.hello, iface.dead = 5, 20
    elif c == "mtu_mismatch":
        iface.mtu = 1400
    elif c == "acl_blocks_ospf":
        iface.acl_in = "EDGE-FILTER"
    elif c == "auth_mismatch":
        iface.auth_key = "configured"
    elif c == "passive_interface":
        dev.passive.add(fault.interface)
    elif c == "physical_errors":
        iface.crc_errors = CRC_FLAP_THRESHOLD * 4 + 317
    else:
        raise ValueError(f"Unknown fault category '{c}'")
