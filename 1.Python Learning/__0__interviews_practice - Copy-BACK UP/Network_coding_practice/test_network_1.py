import pytest

from automation1 import (
    load_inventory,
    classify_interfaces,
    validate_expected_bgp,
    validate_expected_ospf
)

from automation1 import connect_router

inventory = load_inventory()

devices = list(inventory["devices"])


@pytest.mark.parametrize("name", devices)
def test_interfaces(name):

    output = classify_interfaces(name)

    assert any(output.values()), "No interfaces parsed"

    assert not output["operational_down"], (
        f"{name}: Interfaces down: {output['operational_down']}"
    )


@pytest.mark.parametrize("name", devices)
def test_bgp(name):

    output = validate_expected_bgp(name)

    assert output["status"] == "PASSED", output


@pytest.mark.parametrize("name", devices)
def test_ospf(name):

    output = validate_expected_ospf(name)

    assert output["status"] == "PASSED", output

@pytest.fixture(scope="module")
def network_inventory():

    return load_inventory()


def test_inventory(network_inventory):

    assert "devices" in network_inventory

    assert len(network_inventory["devices"]) > 0


@pytest.fixture
def router_connection():

    connection = connect_router("R1")

    yield connection

    connection.disconnect()


def test_router_connection(router_connection):

    output = router_connection.send_command(
        "show ip interface brief"
    )

    assert "Interface" in output