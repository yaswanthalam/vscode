from automation1 import (
    classify_interfaces,
    validate_expected_bgp,
    validate_expected_ospf
)


def test_interfaces():

    output = classify_interfaces("R1")

    assert any(output.values()), "No interfaces parsed"

    assert not output["operational_down"], (
        f"Interfaces down: {output['operational_down']}"
    )


def test_bgp():

    output = validate_expected_bgp("R1")

    assert output["status"] == "PASSED", output


def test_ospf():

    output = validate_expected_ospf("R1")

    assert output["status"] == "PASSED", output