"""Applies a small, safe subset of IOS configuration to the lab.

Anything outside the subset is rejected rather than guessed at, which mirrors
how a change pipeline should treat commands it does not understand.
"""

from __future__ import annotations

import ipaddress
import re

from .cli import normalize_ifname
from .model import STANDARD_DEAD, STANDARD_HELLO, STANDARD_MTU, Lab


class ConfigError(ValueError):
    pass


def _mask_to_prefix(mask: str) -> int:
    try:
        net = ipaddress.IPv4Network(f"0.0.0.0/{mask}")
    except ValueError as exc:
        raise ConfigError(f"Invalid subnet mask '{mask}'") from exc
    # ipaddress also accepts wildcard masks (0.0.0.3) and prefix lengths (30); IOS does not.
    if str(net.netmask) != mask:
        raise ConfigError(f"Invalid subnet mask '{mask}'")
    return net.prefixlen


def apply_config(lab: Lab, device: str, lines: list[str]) -> list[str]:
    """Apply config lines to one device. Returns a log of what changed.

    Raises ConfigError on the first unsupported or invalid line; callers apply
    to a clone first so a bad change never half-applies.
    """
    if device not in lab.devices:
        raise ConfigError(f"Unknown device '{device}'")
    dev = lab.devices[device]
    ctx: tuple[str, str | None] = ("global", None)
    log: list[str] = []

    for raw in lines:
        line = " ".join(raw.strip().split())
        if not line or line.startswith("!"):
            continue
        low = line.lower()
        if low in ("configure terminal", "conf t", "end", "write memory", "wr"):
            continue
        if low == "exit":
            ctx = ("global", None)
            continue

        m = re.fullmatch(r"interface (.+)", line, re.IGNORECASE)
        if m:
            name = normalize_ifname(m.group(1))
            if name not in dev.interfaces:
                raise ConfigError(f"{device}: interface '{name}' does not exist")
            ctx = ("interface", name)
            continue
        if re.fullmatch(r"router ospf \d+", low):
            ctx = ("ospf", None)
            continue

        if ctx[0] == "interface":
            iface = dev.interfaces[ctx[1]]
            where = f"{device} {iface.name}"
            if low == "shutdown":
                iface.shutdown = True
            elif low == "no shutdown":
                iface.shutdown = False
            elif m := re.fullmatch(r"ip address (\S+) (\S+)", low):
                try:
                    ipaddress.IPv4Address(m.group(1))
                except ValueError as exc:
                    raise ConfigError(f"{where}: invalid IP '{m.group(1)}'") from exc
                prefix = _mask_to_prefix(m.group(2))
                net = ipaddress.ip_interface(f"{m.group(1)}/{prefix}").network
                if prefix < 31 and m.group(1) in (str(net.network_address), str(net.broadcast_address)):
                    raise ConfigError(f"{where}: '{m.group(1)}' is not a usable host address in {net}")
                iface.ip, iface.prefix = m.group(1), prefix
            elif m := re.fullmatch(r"ip ospf hello-interval (\d+)", low):
                iface.hello = int(m.group(1))
            elif low == "no ip ospf hello-interval":
                iface.hello = STANDARD_HELLO
            elif m := re.fullmatch(r"ip ospf dead-interval (\d+)", low):
                iface.dead = int(m.group(1))
            elif low == "no ip ospf dead-interval":
                iface.dead = STANDARD_DEAD
            elif m := re.fullmatch(r"(?:ip )?mtu (\d+)", low):
                iface.mtu = int(m.group(1))
            elif low in ("no ip mtu", "no mtu"):
                iface.mtu = STANDARD_MTU
            elif m := re.fullmatch(r"ip ospf \d+ area (\d+)", low):
                iface.area = int(m.group(1))
            elif low in ("no ip ospf authentication", "no ip ospf authentication-key"):
                iface.auth_key = None
            elif low == "ip ospf authentication" or low.startswith("ip ospf authentication-key"):
                iface.auth_key = iface.auth_key or "configured"
            elif m := re.fullmatch(r"ip access-group (\S+) in", line, re.IGNORECASE):
                if m.group(1) not in dev.acls:
                    raise ConfigError(f"{where}: ACL '{m.group(1)}' does not exist")
                iface.acl_in = m.group(1)
            elif re.fullmatch(r"no ip access-group \S+ in", low) or low == "no ip access-group":
                iface.acl_in = None
            elif low.startswith("description "):
                iface.description = line[len("description "):]
            elif low == "ip ospf network point-to-point":
                pass
            else:
                raise ConfigError(f"{where}: unsupported command '{line}'")
            log.append(f"{where}: {line}")
            continue

        if ctx[0] == "ospf":
            if m := re.fullmatch(r"(no )?passive-interface (.+)", line, re.IGNORECASE):
                name = normalize_ifname(m.group(2))
                if name not in dev.interfaces:
                    raise ConfigError(f"{device}: interface '{name}' does not exist")
                if m.group(1):
                    dev.passive.discard(name)
                else:
                    dev.passive.add(name)
                log.append(f"{device} router ospf 1: {line}")
                continue
            raise ConfigError(f"{device} router ospf: unsupported command '{line}'")

        raise ConfigError(f"{device}: unsupported global command '{line}'")
    return log
