"""The evaluation set: 27 single-fault scenarios (each of the 9 fault
categories on 3 different links) plus 3 scenarios with two faults at once.

Problem statements describe symptoms the way an on-call engineer would and
never name the fault category.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..lab import CATEGORIES, Fault, build_default_lab, inject
from ..lab.model import Lab

# (device, interface) on which to place a fault, and the link it breaks.
LOCATIONS = [
    ("R2", "GigabitEthernet1", ("R1", "R2")),
    ("R3", "GigabitEthernet2", ("R3", "R4")),
    ("R1", "GigabitEthernet3", ("R1", "R3")),
]

TEMPLATES = [
    "Monitoring alert: the OSPF adjacency between {a} and {b} is not FULL. Find out why and propose a fix.",
    "Users say traffic between the {a} and {b} sites got slower about an hour ago. Something changed in the network. Please investigate.",
    "After last night's change window, OSPF looks unhealthy somewhere. Can you check the whole network and fix what's wrong?",
]


@dataclass
class Scenario:
    id: str
    faults: list[Fault]
    problem: str

    def build_lab(self) -> Lab:
        lab = build_default_lab()
        for f in self.faults:
            inject(lab, f)
        return lab


def build_scenarios() -> list[Scenario]:
    scenarios: list[Scenario] = []
    for ci, category in enumerate(CATEGORIES):
        for li, (dev, ifname, (a, b)) in enumerate(LOCATIONS):
            template = TEMPLATES[(ci + li) % len(TEMPLATES)]
            scenarios.append(Scenario(
                id=f"{category}-{dev}-{ifname.replace('GigabitEthernet', 'Gi')}",
                faults=[Fault(category, dev, ifname)],
                problem=template.format(a=a, b=b),
            ))
    multi = [
        [Fault("timer_mismatch", "R2", "GigabitEthernet1"), Fault("acl_blocks_ospf", "R4", "GigabitEthernet1")],
        [Fault("mtu_mismatch", "R1", "GigabitEthernet3"), Fault("passive_interface", "R4", "GigabitEthernet2")],
        [Fault("area_mismatch", "R3", "GigabitEthernet1"), Fault("physical_errors", "R1", "GigabitEthernet1")],
    ]
    for n, faults in enumerate(multi, start=1):
        scenarios.append(Scenario(
            id=f"multi-{n}",
            faults=faults,
            problem="Several alerts fired overnight about OSPF neighbors going down. Find every problem and propose fixes.",
        ))
    return scenarios
