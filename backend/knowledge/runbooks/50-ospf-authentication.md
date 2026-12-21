# OSPF authentication mismatch

## Symptoms
No adjacency. `show logging` shows "Mismatched Authentication type" or "Mismatched Authentication Key". `show ip ospf interface` shows "Simple password authentication enabled" or "Message digest authentication enabled" on one side only.

## Cause
Authentication was enabled on one end, often as part of an incomplete rollout.

## Fix
This network does not use OSPF authentication, so remove it from the side that has it:
```
interface <intf>
 no ip ospf authentication
 no ip ospf authentication-key
```
If a network did use authentication, the right fix would be to add the same type and key on both ends, with the key taken from the secrets store, never typed from memory.
