import yaml
from netmiko import ConnectHandler


def load_inventory(filename):
    with open(filename, "r") as file:
        return yaml.safe_load(file)


def get_device_ip(inventory, device_name):
    return inventory["devices"][device_name]["host"]


def get_asn(inventory, device_name):
    return inventory["devices"][device_name]["asn"]


def filter_by_asn(inventory, target_asn):
    routers = []

    for router in inventory["devices"]:
        asn = get_asn(inventory, router)

        if asn == target_asn:
            routers.append(router)

    return routers


def build_connection_params(inventory, device_name):
    defaults = inventory["defaults"]

    host = get_device_ip(inventory, device_name)

    params = {
        **defaults,
        "host": host
    }

    return params

def connect_device(inventory, device_name):
    params = build_connection_params(inventory, device_name)

    connection = ConnectHandler(**params)

    return connection

def execute_command(inventory, device_name, command):
    connection = connect_device(inventory, device_name)

    try:
        outputs = connection.send_command(command)

    finally:
        connection.disconnect()
    
    return outputs


def execute_multiple_commands(inventory, device_name, commands):
    connection = connect_device(inventory, device_name)

    results = {}

    try:
        for command in commands:
            output = connection.send_command(command)

            results[command] = output

    finally:
        connection.disconnect()
    
    return results


