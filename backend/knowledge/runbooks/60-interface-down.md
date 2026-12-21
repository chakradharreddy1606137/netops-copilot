# Interface administratively down

## Symptoms
`show ip interface brief` shows the interface as "administratively down" on one router and the peer's protocol as down. Logs show "%LINK-5-CHANGED: Interface ... changed state to administratively down" on the router where it was shut.

## Cause
Someone ran `shutdown` on the interface, during maintenance or by mistake.

## Fix
```
interface <intf>
 no shutdown
```
Before bringing a link back up, check the change calendar: a link shut on purpose during a maintenance window should be raised with the owner, not re-enabled automatically.
