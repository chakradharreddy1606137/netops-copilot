# OSPF hello and dead timer mismatch

## Symptoms
The neighbor never appears in `show ip ospf neighbor` on either side. `show logging` shows "%OSPF-4-ERRRCV: Received invalid packet: mismatched hello parameters". `show ip ospf interface` shows different "Hello" and "Dead" values on the two ends.

## Cause
OSPF neighbors must agree exactly on hello and dead intervals. Someone tuned timers on one interface for faster convergence and did not change the neighbor.

## Fix
Return the non-standard side to the default timers:
```
interface <intf>
 no ip ospf hello-interval
 no ip ospf dead-interval
```
Verify with `show ip ospf neighbor`: the neighbor should reach FULL within one dead interval.
