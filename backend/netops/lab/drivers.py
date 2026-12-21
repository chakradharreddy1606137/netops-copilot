"""Device drivers. The agent only ever talks to a driver, so the same agent can
run against the simulator (default) or real Cisco IOS devices over SSH."""

from __future__ import annotations

from typing import Protocol

from .cli import run_show
from .config import apply_config
from .model import Lab


class Driver(Protocol):
    def list_devices(self) -> list[dict]: ...
    def show(self, device: str, command: str) -> str: ...
    def apply(self, device: str, lines: list[str]) -> list[str]: ...


class SimDriver:
    def __init__(self, lab: Lab):
        self.lab = lab

    def list_devices(self) -> list[dict]:
        out = []
        for dev in self.lab.devices.values():
            out.append({
                "name": dev.name,
                "model": dev.model,
                "router_id": dev.router_id,
                "interfaces": [
                    {"name": i.name, "description": i.description}
                    for i in dev.interfaces.values()
                ],
            })
        return out

    def show(self, device: str, command: str) -> str:
        return run_show(self.lab, device, command)

    def apply(self, device: str, lines: list[str]) -> list[str]:
        return apply_config(self.lab, device, lines)


class NetmikoDriver:
    """Talks to real routers. Inventory format:
    {"R1": {"host": "10.1.1.1", "username": "...", "password": "..."}}.
    Credentials come from the environment or a secrets store, never the agent."""

    def __init__(self, inventory: dict[str, dict]):
        self.inventory = inventory

    def _connect(self, device: str):
        from netmiko import ConnectHandler  # imported lazily: optional at runtime

        params = {"device_type": "cisco_ios", **self.inventory[device]}
        return ConnectHandler(**params)

    def list_devices(self) -> list[dict]:
        return [{"name": name, "model": "cisco_ios", "interfaces": []} for name in self.inventory]

    def show(self, device: str, command: str) -> str:
        if not command.strip().lower().startswith("show "):
            raise ValueError("Only show commands are allowed")
        with self._connect(device) as conn:
            return conn.send_command(command)

    def apply(self, device: str, lines: list[str]) -> list[str]:
        with self._connect(device) as conn:
            output = conn.send_config_set(lines)
            conn.save_config()
        return output.splitlines()
