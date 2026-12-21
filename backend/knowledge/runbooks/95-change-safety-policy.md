# Change safety policy

## Rules for automated changes
1. Diagnose with read-only `show` commands only. Never run configuration commands while investigating.
2. Every proposed change must name the device, the interface and the exact configuration lines, and must be reviewed and approved by an engineer before it is applied.
3. Change the smallest thing that fixes the problem. Do not touch healthy links or other devices.
4. Prefer returning a setting to the standard over adding new configuration.
5. After a change, verify: the affected adjacency is FULL, no other adjacency dropped, and the device complies with the network standards. If verification fails, roll back.
6. Physical faults get a physical action, not a configuration workaround.
