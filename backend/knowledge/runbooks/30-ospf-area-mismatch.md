# OSPF area mismatch

## Symptoms
No adjacency on the link. `show logging` reports "mismatched area ID". `show ip ospf interface` shows different "Area" values on the two ends.

## Cause
The interface was placed in the wrong area, usually with a wrong `ip ospf 1 area N` line or a wrong `network ... area N` statement.

## Fix
Put the interface back in the backbone:
```
interface <intf>
 ip ospf 1 area 0
```
Do not move the healthy side into the wrong area to make them match; that hides the problem and breaks the single-area design.
