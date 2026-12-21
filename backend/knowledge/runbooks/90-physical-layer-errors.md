# Physical layer errors (CRC, flapping)

## Symptoms
The adjacency flaps: logs show it reaching FULL and then dropping with "Dead timer expired", over and over. `show interfaces <intf>` shows a large and growing number of input errors and CRC errors. Configuration on both sides matches the standards.

## Cause
CRC errors mean frames arrive corrupted: a bad cable, a dirty or failing optic, a damaged patch panel port, or a duplex problem. Hellos are lost and the neighbor times out.

## Fix
This is not a configuration problem and must not be "fixed" with config changes such as longer dead timers, which only hide the fault. Raise a physical action: replace or reseat the cable or optic on the link, then clear the counters with `clear counters <intf>` and confirm the CRC count stays at zero. Mark the diagnosis as requiring physical action and propose no config change.
