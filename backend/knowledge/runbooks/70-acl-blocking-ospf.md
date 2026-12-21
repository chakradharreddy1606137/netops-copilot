# Access list blocking OSPF

## Symptoms
No adjacency, no specific OSPF error in the logs, only "Dead timer expired". Interfaces are up, addresses match, timers match. The running config shows `ip access-group <ACL> in` on the interface.

## Cause
OSPF hellos are IP protocol 89 sent to 224.0.0.5. An inbound ACL that denies OSPF, or that only permits other traffic and ends in the implicit deny, drops the hellos. Read the ACL with `show access-lists`.

## Fix
Remove the ACL from the transit interface:
```
interface <intf>
 no ip access-group <ACL> in
```
If filtering is truly required on that link, add `permit ospf any any` as the first entry instead, but per the network standards these ACLs do not belong on transit links.
