"""Parse and validate port configuration files.

Format:
    # comment
    [port 1]
    speed = 100G
    mode = trunk
"""

REQUIRED_KEYS = ("speed", "mode")
VALID_SPEEDS = {"10G", "25G", "100G", "400G"}


def parse_config(text: str) -> dict[str, dict[str, str]]:
    """Parse config text into {port name: {key: value}}."""
    ports: dict[str, dict[str, str]] = {}
    current: str | None = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip()
            ports[current] = {}
        elif "=" in line and current is not None:
            key, value = (part.strip() for part in line.split("=", 1))
            ports[current][key] = value
        else:
            raise ValueError(f"cannot parse line: {raw!r}")
    return ports


def validate_ports(ports: dict[str, dict[str, str]]) -> list[str]:
    """Return a list of problems; empty means the config is valid."""
    errors: list[str] = []
    for name, settings in ports.items():
        for key in REQUIRED_KEYS:
            if key not in settings:
                errors.append(f"{name}: missing {key}")
        speed = settings.get("speed")
        if speed is not None and speed not in VALID_SPEEDS:
            errors.append(f"{name}: invalid speed {speed}")
    return errors
