# MTU mismatch

## Symptoms
The neighbor shows up but is stuck in EXSTART or EXCHANGE instead of FULL. Logs show the neighbor going down from EXCHANGE with "Too many retransmissions". `show interfaces <intf>` shows an MTU other than 1500, and the running config has an `ip mtu` line.

## Cause
During the database exchange each router checks the interface MTU advertised in database description packets. If the neighbor's MTU is larger than its own, it drops the packets and the exchange never completes.

## Fix
```
interface <intf>
 no ip mtu
```
Avoid `ip ospf mtu-ignore` as a fix: it lets the adjacency come up but leaves real packets that are too big to be dropped later.
