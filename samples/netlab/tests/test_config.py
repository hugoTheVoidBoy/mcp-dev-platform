from netlab.config import parse_config, validate_ports

SAMPLE = """
# lab bench 3
[port 1]
speed = 100G
mode = trunk

[port 2]
mode = access  # speed missing
"""


def test_parse_config():
    ports = parse_config(SAMPLE)
    assert ports["port 1"] == {"speed": "100G", "mode": "trunk"}


def test_validate_ports_missing_speed():
    assert validate_ports(parse_config(SAMPLE)) == ["port 2: missing speed"]


def test_config_comments_ignored():
    assert parse_config("# only a comment\n") == {}
