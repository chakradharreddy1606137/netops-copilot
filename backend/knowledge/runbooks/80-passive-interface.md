# Passive interface on a transit link

## Symptoms
No adjacency and no error in the logs. `show ip ospf interface <intf>` on one side shows "No Hellos (Passive interface)". The running config has `passive-interface <intf>` under `router ospf 1`.

## Cause
A passive interface advertises its subnet but never sends or accepts hellos, so it can never form a neighbor. Someone used `passive-interface default` or listed the wrong interface.

## Fix
```
router ospf 1
 no passive-interface <intf>
```
