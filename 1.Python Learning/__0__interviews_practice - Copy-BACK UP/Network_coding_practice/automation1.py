import yaml
from pathlib import Path
from netmiko import ConnectHandler
from netmiko.exceptions import (
    NetmikoTimeoutException,
    NetmikoAuthenticationException,
    ReadTimeout
)
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import csv
from datetime import datetime

def load_inventory():
    path = Path(__file__).with_name("inventory.yaml")

    with open(path) as file:
        return yaml.safe_load(file)


def connect_router(name):
    inventory = load_inventory()

    defaults = inventory["defaults"]
    device = inventory["devices"][name]

    return ConnectHandler(
        device_type=defaults["device_type"],
        host=device["host"],
        username=defaults["username"],
        password=defaults["password"],
        port=defaults["port"],
        ssh_strict=False
    )


def run_command(name, command):
    with connect_router(name) as conn:
        return conn.send_command(command)

def get_up_interfaces(name):
    output = run_command(name, "show ip interface brief")

    up_interfaces = []

    for line in output.splitlines():
        parts = line.split()

        if len(parts) >= 6:
            if parts[-2] == "up" and parts[-1] == "up":
                up_interfaces.append(parts[0])

    return up_interfaces

def get_down_interfaces(name):
    output = run_command(name, "show ip interface brief")

    down_interfaces = []

    for line in output.splitlines():
        parts = line.split()

        if len(parts) >= 6:
            if parts[-1] == "down":
                down_interfaces.append(parts[0])

    return down_interfaces

def classify_interfaces(name):

    output = run_command(name, "show ip interface brief")

    result = {
        "up": [],
        "admin_down": [],
        "operational_down": []
    }

    for line in output.splitlines():
        parts = line.split()

        if len(parts) < 6 or parts[0] == "Interface":
            continue

        interface = parts[0]
        status = " ".join(parts[4:-1])
        protocol = parts[-1]

        if status == "administratively down":
            result["admin_down"].append(interface)

        elif status == "up" and protocol == "up":
            result["up"].append(interface)

        else:
            result["operational_down"].append(interface)

    return result

def validate_all_interfaces():

    inventory = load_inventory()
    results = {}

    for name in inventory["devices"]:

        try:
            output = classify_interfaces(name)

            if not any(output.values()):
                raise ValueError("No interfaces parsed")

            results[name] = {
                "status": "SUCCESS",
                "up": len(output["up"]),
                "admin_down": len(output["admin_down"]),
                "operational_down": len(output["operational_down"])
            }

        except NetmikoTimeoutException:
            results[name] = {
                "status": "FAILED",
                "error": "Device inaccessible or connection timed out"
            }

        except NetmikoAuthenticationException:
            results[name] = {
                "status": "FAILED",
                "error": "Authentication failed"
            }

        except ReadTimeout:
            results[name] = {
                "status": "FAILED",
                "error": "Command response timed out"
            }

        except Exception as e:
            results[name] = {
                "status": "FAILED",
                "error": str(e)
            }

    return results

def validate_bgp(name):

    output = run_command(name, "show ip bgp summary")

    results = {
        "established": [],
        "not_established": []
    }

    for line in output.splitlines():

        parts = line.split()

        if len(parts) >= 10 and parts[1] == "4":

            neighbor = parts[0]
            remote_as = parts[2]
            state = parts[-1]

            if state.isdigit():

                results["established"].append({
                    "neighbor": neighbor,
                    "remote_as": remote_as,
                    "prefixes": int(state)
                })

            else:

                results["not_established"].append({
                    "neighbor": neighbor,
                    "remote_as": remote_as,
                    "state": state
                })

    if not any(results.values()):
        raise ValueError("No BGP neighbors parsed")

    return results

def validate_all_bgp():

    inventory = load_inventory()
    results = {}

    for name in inventory["devices"]:

        try:
            output = validate_bgp(name)

            results[name] = {
                "status": "SUCCESS",
                "established": len(output["established"]),
                "not_established": len(output["not_established"]),
                "failed_neighbors": output["not_established"]
            }

        except NetmikoTimeoutException:
            results[name] = {
                "status": "FAILED",
                "error": "Device inaccessible or connection timed out"
            }

        except NetmikoAuthenticationException:
            results[name] = {
                "status": "FAILED",
                "error": "Authentication failed"
            }

        except ReadTimeout:
            results[name] = {
                "status": "FAILED",
                "error": "Command response timed out"
            }

        except Exception as e:
            results[name] = {
                "status": "FAILED",
                "error": str(e)
            }

    return results

def validate_ospf(name):

    output = run_command(name, "show ip ospf neighbor")

    results = {
        "full": [],
        "not_full": []
    }

    for line in output.splitlines():

        parts = line.split()

        if len(parts) >= 6 and "/" in parts[2]:

            neighbor = parts[0]
            state = parts[2]
            address = parts[4]
            interface = parts[5]

            data = {
                "neighbor": neighbor,
                "state": state,
                "address": address,
                "interface": interface
            }

            if state.split("/")[0] == "FULL":

                results["full"].append(data)

            else:

                results["not_full"].append(data)

    if "%" in output:
        raise ValueError(output)

    return results

def validate_expected_ospf(name):

    inventory = load_inventory()

    expected = set(
        inventory["devices"][name]["ospf_neighbors"]
    )

    output = validate_ospf(name)

    actual = set()

    for neighbor in output["full"]:
        actual.add(neighbor["neighbor"])

    discovered = actual.union(
        neighbor["neighbor"]
        for neighbor in output["not_full"]
    )

    missing = expected - discovered
    unexpected = discovered - expected

    if missing or unexpected or output["not_full"]:
        status = "FAILED"
    else:
        status = "PASSED"

    return {
        "status": status,
        "expected": sorted(expected),
        "actual_full": sorted(actual),
        "missing": sorted(missing),
        "unexpected": sorted(unexpected),
        "not_full": output["not_full"]
    }

def validate_interfaces_parallel():

    inventory = load_inventory()

    results = {}

    with ThreadPoolExecutor(max_workers=5) as executor:

        futures = {
            executor.submit(classify_interfaces, name): name
            for name in inventory["devices"]
        }

        for future in as_completed(futures):

            name = futures[future]

            try:
                output = future.result()

                if not any(output.values()):
                    raise ValueError("No interfaces parsed")

                results[name] = {
                    "status": "SUCCESS",
                    "up": len(output["up"]),
                    "admin_down": len(output["admin_down"]),
                    "operational_down": len(output["operational_down"])
                }

            except NetmikoTimeoutException:
                results[name] = {
                    "status": "FAILED",
                    "error": "Device inaccessible or connection timed out"
                }

            except NetmikoAuthenticationException:
                results[name] = {
                    "status": "FAILED",
                    "error": "Authentication failed"
                }

            except ReadTimeout:
                results[name] = {
                    "status": "FAILED",
                    "error": "Command response timed out"
                }

            except Exception as e:
                results[name] = {
                    "status": "FAILED",
                    "error": str(e)
                }

    return results

def validate_bgp_parallel():

    inventory = load_inventory()
    results = {}

    with ThreadPoolExecutor(max_workers=5) as executor:

        futures = {
            executor.submit(validate_bgp, name): name
            for name in inventory["devices"]
        }

        for future in as_completed(futures):

            name = futures[future]

            try:
                output = future.result()

                results[name] = {
                    "status": "SUCCESS",
                    "established": len(output["established"]),
                    "not_established": len(output["not_established"]),
                    "failed_neighbors": output["not_established"]
                }

            except NetmikoTimeoutException:
                results[name] = {
                    "status": "FAILED",
                    "error": "Device inaccessible or connection timed out"
                }

            except NetmikoAuthenticationException:
                results[name] = {
                    "status": "FAILED",
                    "error": "Authentication failed"
                }

            except ReadTimeout:
                results[name] = {
                    "status": "FAILED",
                    "error": "Command response timed out"
                }

            except Exception as e:
                results[name] = {
                    "status": "FAILED",
                    "error": str(e)
                }

    return results

def run_parallel(function, max_workers=5):

    inventory = load_inventory()
    results = {}

    with ThreadPoolExecutor(max_workers=max_workers) as executor:

        futures = {
            executor.submit(function, name): name
            for name in inventory["devices"]
        }

        for future in as_completed(futures):

            name = futures[future]

            try:
                output = future.result()

                results[name] = {
                    "status": "SUCCESS",
                    "data": output
                }

            except NetmikoTimeoutException:
                results[name] = {
                    "status": "FAILED",
                    "error": "Device inaccessible or connection timed out"
                }

            except NetmikoAuthenticationException:
                results[name] = {
                    "status": "FAILED",
                    "error": "Authentication failed"
                }

            except ReadTimeout:
                results[name] = {
                    "status": "FAILED",
                    "error": "Command response timed out"
                }

            except Exception as e:
                results[name] = {
                    "status": "FAILED",
                    "error": str(e)
                }

    return results

def validate_expected_bgp(name):

    inventory = load_inventory()

    expected = set(
        inventory["devices"][name]["bgp_neighbors"]
    )

    output = validate_bgp(name)

    actual = set()

    for neighbor in output["established"]:
        actual.add(neighbor["neighbor"])

    discovered = actual.union(
        neighbor["neighbor"]
        for neighbor in output["not_established"]
    )

    missing = expected - discovered

    unexpected = discovered - expected

    if missing or unexpected or output["not_established"]:
        status = "FAILED"
    else:
        status = "PASSED"

    return {
        "status": status,
        "expected": sorted(expected),
        "actual_established": sorted(actual),
        "missing": sorted(missing),
        "unexpected": sorted(unexpected),
        "not_established": output["not_established"]
    }

def network_health_check(name):

    results = {}

    checks = {
        "interfaces": classify_interfaces,
        "bgp": validate_expected_bgp,
        "ospf": validate_expected_ospf
    }

    for check, function in checks.items():

        try:
            output = function(name)

            if check == "interfaces":

                if not any(output.values()):
                    raise ValueError("No interfaces parsed")

                if output["operational_down"]:
                    status = "FAILED"
                else:
                    status = "PASSED"

            else:
                status = output["status"]

            results[check] = {
                "status": status,
                "data": output
            }

        except Exception as e:

            results[check] = {
                "status": "ERROR",
                "error": str(e)
            }

    if all(
        data["status"] == "PASSED"
        for data in results.values()
    ):
        overall_status = "PASSED"
    else:
        overall_status = "FAILED"

    return {
        "overall_status": overall_status,
        "checks": results
    }

def export_json(results, filename):

    with open(filename, "w") as file:

        json.dump(results, file, indent=4)

    return filename

def export_csv(results, filename):

    fields = [
        "router",
        "interfaces",
        "bgp",
        "ospf",
        "overall",
        "error"
    ]

    with open(filename, "w", newline="") as file:

        writer = csv.DictWriter(
            file, fieldnames=fields
        )

        writer.writeheader()

        for name, data in sorted(results.items()):

            if data["status"] == "SUCCESS":

                health = data["data"]
                checks = health["checks"]

                writer.writerow({
                    "router": name,
                    "interfaces": checks["interfaces"]["status"],
                    "bgp": checks["bgp"]["status"],
                    "ospf": checks["ospf"]["status"],
                    "overall": health["overall_status"],
                    "error": "; ".join(
                        f"{check}: {result['error']}"
                        for check, result in checks.items()
                        if "error" in result
                    )
                })

            else:

                writer.writerow({
                    "router": name,
                    "interfaces": "UNKNOWN",
                    "bgp": "UNKNOWN",
                    "ospf": "UNKNOWN",
                    "overall": "FAILED",
                    "error": data["error"]
                })

    return filename

