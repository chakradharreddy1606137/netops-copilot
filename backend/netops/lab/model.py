"""In-memory model of a small OSPF network.

The lab stands in for real Cisco IOS routers so the agent, the API and the
evaluation can all run on a laptop. Everything the agent can learn about the
network comes from rendered `show` output (see cli.py), never from these
objects directly.
"""

from __future__ import annotations

import copy
import ipaddress
from dataclasses import dataclass, field

# Network standards. These are also written down in the "network-standards"
# runbook, which is how the agent learns which side of a mismatch is wrong.
STANDARD_AREA = 0
STANDARD_HELLO = 10
STANDARD_DEAD = 40
STANDARD_MTU = 1500
CRC_FLAP_THRESHOLD = 1000


@dataclass
class Interface:
    name: str
    ip: str
    prefix: int
    area: int = STANDARD_AREA
    hello: int = STANDARD_HELLO
    dead: int = STANDARD_DEAD
    mtu: int = STANDARD_MTU
    shutdown: bool = False
    auth_key: str | None = None
    acl_in: str | None = None
    crc_errors: int = 0
    description: str = ""

    @property
    def network(self) -> ipaddress.IPv4Network:
        return ipaddress.ip_interface(f"{self.ip}/{self.prefix}").network

    @property
    def mask(self) -> str:
        return str(ipaddress.ip_interface(f"{self.ip}/{self.prefix}").netmask)


@dataclass
class Device:
    name: str
    router_id: str
    loopback: str
    model: str = "CSR1000V"
    interfaces: dict[str, Interface] = field(default_factory=dict)
    passive: set[str] = field(default_factory=set)
    acls: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class Link:
    a_dev: str
    a_if: str
    b_dev: str
    b_if: str

    def endpoints(self) -> tuple[tuple[str, str], tuple[str, str]]:
        return (self.a_dev, self.a_if), (self.b_dev, self.b_if)

    def label(self) -> str:
        return f"{self.a_dev} {self.a_if} <-> {self.b_dev} {self.b_if}"


@dataclass
class Adjacency:
    link: Link
    state: str  # "FULL", "EXSTART" or "DOWN"
    reason: str  # "" when FULL; a short machine-readable reason otherwise


class Lab:
    """A set of devices plus the cabling between them."""

    def __init__(self, devices: dict[str, Device], links: list[Link]):
        self.devices = devices
        self.links = links

    # ---- lookups -------------------------------------------------------
    def iface(self, dev: str, ifname: str) -> Interface:
        return self.devices[dev].interfaces[ifname]

    def peer_of(self, dev: str, ifname: str) -> tuple[str, str] | None:
        for link in self.links:
            if (link.a_dev, link.a_if) == (dev, ifname):
                return link.b_dev, link.b_if
            if (link.b_dev, link.b_if) == (dev, ifname):
                return link.a_dev, link.a_if
        return None

    def link_for(self, dev: str, ifname: str) -> Link | None:
        for link in self.links:
            if (dev, ifname) in link.endpoints():
                return link
        return None

    def clone(self) -> "Lab":
        return copy.deepcopy(self)

    # ---- OSPF state ------------------------------------------------------
    def _acl_blocks_ospf(self, dev: str, ifname: str) -> bool:
        iface = self.iface(dev, ifname)
        if not iface.acl_in:
            return False
        for line in self.devices[dev].acls.get(iface.acl_in, []):
            words = line.split()
            if not words:
                continue
            if words[0] == "permit" and words[1] in ("ip", "ospf"):
                return False
            if words[0] == "deny" and words[1] in ("ip", "ospf"):
                return True
        return True  # implicit deny at the end of every ACL

    def adjacency(self, link: Link) -> Adjacency:
        (ad, ai), (bd, bi) = link.endpoints()
        a, b = self.iface(ad, ai), self.iface(bd, bi)

        if a.shutdown or b.shutdown:
            return Adjacency(link, "DOWN", "interface_shutdown")
        if max(a.crc_errors, b.crc_errors) >= CRC_FLAP_THRESHOLD:
            return Adjacency(link, "DOWN", "physical_errors")
        if a.network != b.network:
            return Adjacency(link, "DOWN", "ip_subnet_mismatch")
        if a.ip == b.ip:
            return Adjacency(link, "DOWN", "duplicate_ip")
        if ai in self.devices[ad].passive or bi in self.devices[bd].passive:
            return Adjacency(link, "DOWN", "passive_interface")
        if self._acl_blocks_ospf(ad, ai) or self._acl_blocks_ospf(bd, bi):
            return Adjacency(link, "DOWN", "acl_blocks_ospf")
        if a.area != b.area:
            return Adjacency(link, "DOWN", "area_mismatch")
        if a.hello != b.hello or a.dead != b.dead:
            return Adjacency(link, "DOWN", "timer_mismatch")
        if a.auth_key != b.auth_key:
            return Adjacency(link, "DOWN", "auth_mismatch")
        if a.mtu != b.mtu:
            return Adjacency(link, "EXSTART", "mtu_mismatch")
        return Adjacency(link, "FULL", "")

    def adjacencies(self) -> list[Adjacency]:
        return [self.adjacency(link) for link in self.links]

    def reachable_from(self, dev: str) -> set[str]:
        graph: dict[str, set[str]] = {d: set() for d in self.devices}
        for adj in self.adjacencies():
            if adj.state == "FULL":
                graph[adj.link.a_dev].add(adj.link.b_dev)
                graph[adj.link.b_dev].add(adj.link.a_dev)
        seen, stack = {dev}, [dev]
        while stack:
            for nxt in graph[stack.pop()]:
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return seen

    def standards_violations(self) -> list[str]:
        """Config that breaks the written standards, even if OSPF is up."""
        out = []
        for dev in self.devices.values():
            for iface in dev.interfaces.values():
                if self.peer_of(dev.name, iface.name) is None:
                    continue
                where = f"{dev.name} {iface.name}"
                if iface.area != STANDARD_AREA:
                    out.append(f"{where}: area {iface.area} (standard {STANDARD_AREA})")
                if (iface.hello, iface.dead) != (STANDARD_HELLO, STANDARD_DEAD):
                    out.append(f"{where}: timers {iface.hello}/{iface.dead}")
                if iface.mtu != STANDARD_MTU:
                    out.append(f"{where}: mtu {iface.mtu}")
                if iface.auth_key:
                    out.append(f"{where}: OSPF authentication configured")
                if iface.name in dev.passive:
                    out.append(f"{where}: passive-interface on a transit link")
        return out

    def health(self) -> dict:
        adjs = self.adjacencies()
        down = [
            {"link": a.link.label(), "state": a.state}
            for a in adjs
            if a.state != "FULL"
        ]
        violations = self.standards_violations()
        return {
            "healthy": not down and not violations,
            "adjacencies_full": sum(a.state == "FULL" for a in adjs),
            "adjacencies_total": len(adjs),
            "down": down,
            "standards_violations": violations,
        }


def build_default_lab() -> Lab:
    """Four routers in a ring with one diagonal, all in OSPF area 0.

        R1 ---- R2
        |  \\    |
        |   \\   |
        R4 ---- R3
    """
    devices: dict[str, Device] = {}
    for n in range(1, 5):
        devices[f"R{n}"] = Device(
            name=f"R{n}", router_id=f"{n}.{n}.{n}.{n}", loopback=f"{n}.{n}.{n}.{n}"
        )

    links: list[Link] = []
    next_if = {name: 1 for name in devices}

    def cable(x: int, y: int) -> None:
        a, b = f"R{x}", f"R{y}"
        ai, bi = f"GigabitEthernet{next_if[a]}", f"GigabitEthernet{next_if[b]}"
        next_if[a] += 1
        next_if[b] += 1
        lo, hi = sorted((x, y))
        devices[a].interfaces[ai] = Interface(
            ai, f"10.0.{lo}{hi}.{1 if x == lo else 2}", 30, description=f"to {b}"
        )
        devices[b].interfaces[bi] = Interface(
            bi, f"10.0.{lo}{hi}.{1 if y == lo else 2}", 30, description=f"to {a}"
        )
        links.append(Link(a, ai, b, bi))

    for x, y in [(1, 2), (2, 3), (3, 4), (4, 1), (1, 3)]:
        cable(x, y)

    # An ACL that exists on every router but is not applied anywhere by default.
    for dev in devices.values():
        dev.acls["EDGE-FILTER"] = [
            "deny ospf any any",
            "deny tcp any any eq 23",
            "permit ip any any",
        ]
        dev.acls["MGMT-ONLY"] = ["permit tcp 192.168.100.0 0.0.0.255 any eq 22"]
    return Lab(devices, links)
