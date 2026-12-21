# OSPF adjacency troubleshooting

## Start here: find the broken adjacency
Run `show ip ospf neighbor` on every router. On a healthy point-to-point link each side lists the other in state FULL. A link where neither side lists the other has a hello-level problem. A neighbor stuck in EXSTART or EXCHANGE has a database-exchange problem, which is almost always an MTU mismatch. Compare the neighbor tables with the topology so you know which link is missing; with redundant paths, routes may still look fine in `show ip route` even though one adjacency is down.

## Check the layers in order
Work bottom-up and stop at the first layer that fails:
1. Physical and line protocol: `show ip interface brief` (administratively down means someone ran `shutdown`) and `show interfaces <intf>` (input errors and CRC counts).
2. Addressing: both ends must be in the same subnet. Compare `show running-config interface` on both sides with the addressing plan.
3. OSPF enabled and not passive: `show ip ospf interface <intf>` shows "No Hellos (Passive interface)" when passive.
4. Hello filtering: an inbound ACL that denies OSPF (protocol 89) or ends in an implicit deny silently drops hellos. Check `ip access-group` on the interface and `show access-lists`.
5. Hello parameters: area ID, hello and dead timers, and authentication type and key must match on both ends.
6. MTU: must match for the database exchange to finish.

## Use the logs
`show logging` often names the exact problem. "mismatched hello parameters" means timers differ. "mismatched area ID" means the areas differ. "Mismatched Authentication type" means one side has authentication and the other does not. "Too many retransmissions" after EXCHANGE points to MTU. "Dead timer expired" with no other error is generic: keep checking ACLs, passive interfaces and the physical layer. Subnet mismatches and passive interfaces usually produce no specific error, so you must compare configuration.

## Decide which side to fix
When two ends disagree, fix the end that violates the network standards, not the end that follows them. Read the network standards runbook. Change only the interface that is wrong, and do not touch healthy links.
