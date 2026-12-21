# Network standards (source of truth)

## OSPF design
All transit links between routers run OSPF process 1 in area 0 (the backbone). There are no other areas in this network. Any interface configured with `ip ospf 1 area` other than 0 on a router-to-router link is a misconfiguration, not an intentional design.

## OSPF timers
Standard timers are hello 10 seconds and dead 40 seconds, which are the IOS defaults on point-to-point links. Routers should not carry `ip ospf hello-interval` or `ip ospf dead-interval` lines. When two neighbors disagree on timers, the side with non-default timers is the one to fix, using `no ip ospf hello-interval` and `no ip ospf dead-interval`.

## MTU
All router-to-router links use an IP MTU of 1500 bytes. No interface should carry an `ip mtu` line. The fix for a non-standard MTU is `no ip mtu` on the interface that deviates.

## Addressing plan
Each link between router Rx and Ry (x lower than y) uses the subnet 10.0.xy.0/30 with mask 255.255.255.252. The lower-numbered router takes .1 and the higher-numbered router takes .2. Example: the R1 to R3 link is 10.0.13.0/30, R1 is 10.0.13.1 and R3 is 10.0.13.2. Loopback0 on Rn is n.n.n.n/32 and is also the OSPF router ID.

## Authentication
OSPF authentication is not used in this network. An interface with `ip ospf authentication` or an authentication key is out of standard. Remove both lines with `no ip ospf authentication` and `no ip ospf authentication-key`.

## Passive interfaces
Transit links between routers must never be passive. Only stub or user-facing interfaces may be passive. Remove an incorrect entry under `router ospf 1` with `no passive-interface <interface>`.

## Access lists
EDGE-FILTER denies OSPF and is meant only for internet edge interfaces. MGMT-ONLY permits SSH from the management network and implicitly denies everything else. Neither ACL may be applied inbound on a transit link between routers.
