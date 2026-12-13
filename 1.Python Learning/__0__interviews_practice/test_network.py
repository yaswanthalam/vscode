
import pytest
from netmiko import ConnectHandler

@pytest.fixture(scope="session")
def conn():
    device = {
        "device_type": "cisco_ios",
        "host": "192.168.32.203",
        "username": "automation",
        "password": "YOUR_LAB_PASSWORD"
    }

    with ConnectHandler(**device) as c:
        print("\nSSH Connection Established")
        yield c

    print("\nSSH Connection Closed")


def test_interface_up(conn):
    output = conn.send_command("show ip interface brief")
    print(output)

    assert any(
        line.split()[-2:] == ["up", "up"]
        for line in output.splitlines()
    )


def test_bgp_summary(conn):
    output = conn.send_command("show ip bgp summary")
    print(output)

    assert any(
        line.split()[-1].isdigit()
        for line in output.splitlines()
        if line.strip() and line.split()[0].count(".") == 3
    ), "No established BGP peers found"


def test_version(conn):
    output = conn.send_command("show version")
    print(output)

    assert "Cisco" in output

