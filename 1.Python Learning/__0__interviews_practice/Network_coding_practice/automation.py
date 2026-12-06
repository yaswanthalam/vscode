import yaml

def load_inventory():
    with open("inventory.yaml") as file:
        return yaml.safe_load(file)