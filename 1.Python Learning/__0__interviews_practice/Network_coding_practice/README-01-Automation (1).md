# Network automation lab — Part 1: inventory, SSH and validation

**Lab date:** 6 December 2026 | Cisco IOS / EVE-NG | Python, Netmiko, PyYAML

Continue with [Part 2 — concurrency, reporting and Pytest](README-02-Testing.md).

## 1. Architecture and lab topology

Five routers, three autonomous systems, one management network. OSPF provides internal reachability in AS 65001; R1 has iBGP sessions to R2 and R3. R1–R4 has two eBGP links; R1–R5 and R4–R5 have one each. The diagram separates routing links from management access.

```mermaid
flowchart LR
 subgraph A[AS 65001]
 R2[R2 / 2.2.2.2] --- R3[R3 / 3.3.3.3]
 R1[R1 / 1.1.1.1] --- R2
 R1 --- R3
 end
 subgraph B[AS 65002]
 R4[R4 / 4.4.4.4]
 end
 subgraph C[AS 65003]
 R5[R5 / 5.5.5.5]
 end
 R1 ---|10.0.14 link| R4
 R1 ---|10.0.46 link| R4
 R1 ---|10.0.15 link| R5
 R4 ---|10.0.45 link| R5
 PC6 --- R2
 PC7 --- R3
 R4 --- PC8
 R5 --- PC9
```

| Router | AS | Management interface | Expected OSPF IDs | Expected BGP peers |
|---|---|---|---|---|
| R1 | 65001 | Ethernet1/5 | 2.2.2.2, 3.3.3.3 | 2.2.2.2, 3.3.3.3, 10.0.14.2, 10.0.15.2, 10.0.46.2 |
| R2 | 65001 | Ethernet1/3 | 1.1.1.1, 3.3.3.3 | 1.1.1.1 |
| R3 | 65001 | Ethernet1/3 | 1.1.1.1, 2.2.2.2 | 1.1.1.1 |
| R4 | 65002 | Ethernet1/4 | None | 10.0.14.1, 10.0.45.2, 10.0.46.1 |
| R5 | 65003 | Ethernet1/3 | None | 10.0.15.1, 10.0.45.1 |

The management IPs in the lab were consecutive private addresses ending in .184–.188. The example below deliberately uses placeholders for GitHub publication. Keep credentials and employer-specific information out of Git.

## 2. Project layout and setup

```text
Network_coding_practice/
  inventory.yaml
  automation1.py
  automation.py              # earlier practice module
  1.Notes and Setup.ipynb
  2.actual_test.ipynb ... 9.actual_test-(PYTEST).ipynb
  test_network.py            # initial 3 tests
  test_network_1.py          # expanded 17 tests
  network_health.json
  network_health.csv
```

```bash
python -m pip install netmiko pyyaml pytest
```

Example inventory structure (R1 excerpt; add remaining devices using the table):

```yaml
defaults:
  device_type: cisco_ios
  username: automation
  password: YOUR_LAB_PASSWORD
  port: 22
devices:
  R1:
    host: YOUR_R1_MANAGEMENT_IP
    asn: 65001
    management_interface: Ethernet1/5
    loopback: 1.1.1.1
    ospf_neighbors: [2.2.2.2, 3.3.3.3]
    bgp_neighbors: [2.2.2.2, 3.3.3.3, 10.0.14.2, 10.0.15.2, 10.0.46.2]
```

The BGP list format here is a teaching reconstruction; match your actual YAML schema. The original inventory screenshot showed the OSPF lists and defaults. Use environment variables or a secret store for real credentials.

## 3. Load inventory, connect and execute

The following snippets reconstruct the core logic from the screenshots and discussion; they are not a byte-for-byte export of automation1.py. Keep your working implementation if it differs.

```python
from pathlib import Path
import yaml
from netmiko import ConnectHandler


def load_inventory():
    path = Path(__file__).with_name('inventory.yaml')
    with path.open() as file:
        return yaml.safe_load(file)


def connect_router(name):
    inventory = load_inventory()
    defaults = inventory['defaults']
    device = inventory['devices'][name]
    return ConnectHandler(**defaults, host=device['host'])


def run_command(name, command):
    connection = connect_router(name)
    try:
        return connection.send_command(command)
    finally:
        connection.disconnect()
```

```mermaid
flowchart TD
 A[Notebook calls run_command] --> B[Load YAML]
 B --> C[Look up router and SSH defaults]
 C --> D[ConnectHandler]
 D --> E[send_command]
 E --> F[Return CLI text]
 E --> G[finally: disconnect]
```

`Path(__file__)` locates inventory beside the module, independent of working directory. `safe_load` parses YAML into Python dictionaries. `**defaults` unpacks SSH keyword arguments. `finally` closes a successfully opened session even if the command fails.

Early troubleshooting: the screenshots showed an SSH key-exchange negotiation failure, followed by checks of Paramiko and Netmiko versions and supported KEX algorithms. A later screenshot showed Paramiko 3.5.1 and Netmiko 4.6.0 and successful command execution. The exact compatibility change is not fully visible; do not assume a specific fix. Prefer updating lab SSH algorithms rather than weakening production security.

Notebook reload pattern:

```python
import importlib
import automation1
importlib.reload(automation1)
from automation1 import run_command
print(run_command('R1', 'show ip interface brief'))
```

Reload after editing the module, then re-import the function so the notebook uses the latest definition.

## 4. Interface parsing and classification

Command: `show ip interface brief`. Example rows from R1, shortened:

```text
Interface        IP-Address       OK? Method Status                 Protocol
FastEthernet0/0  unassigned       YES NVRAM  administratively down  down
Ethernet1/0      10.0.13.1        YES NVRAM  up                     up
Loopback0        1.1.1.1          YES NVRAM  up                     up
```

```python
def classify_interfaces(name):
    output = run_command(name, 'show ip interface brief')
    results = {'up': [], 'admin_down': [], 'operational_down': []}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) < 6 or parts[0] == 'Interface':
            continue
        interface = parts[0]
        status = ' '.join(parts[4:-1])
        protocol = parts[-1]
        if status == 'administratively down':
            results['admin_down'].append(interface)
        elif status == 'up' and protocol == 'up':
            results['up'].append(interface)
        else:
            results['operational_down'].append(interface)
    if not any(results.values()):
        raise ValueError('No interfaces parsed')
    return results
```

Earlier exercises used `get_up_interfaces()` and `get_down_interfaces()` to return lists. The latter counted down interfaces including administrative shutdowns; classification improved this by separating intentional shutdown from operational failure. `splitlines()` separates rows; `split()` separates fields; `join()` reconstructs the multiword status. `append()` stores each interface in its bucket.

Actual healthy run:

| Router | Up | Admin down | Operational down |
|---|---:|---:|---:|
| R1 | 7 | 3 | 0 |
| R2 | 5 | 5 | 0 |
| R3 | 5 | 5 | 0 |
| R4 | 6 | 4 | 0 |
| R5 | 5 | 5 | 0 |
| Total | 28 | 22 | 0 |

R1 up: Ethernet1/0–1/5 and Loopback0. Admin down: FastEthernet0/0, Ethernet1/6, Ethernet1/7. A sequential all-device exercise also demonstrated an inaccessible device while other devices continued. `SUCCESS` means collection completed, not necessarily that all interfaces are healthy.

## 5. BGP parsing

Command: `show ip bgp summary`. Cisco IOS State/PfxRcd is numeric when established (including zero); a text state such as Idle or Active means not established.

```python
def validate_bgp(name):
    output = run_command(name, 'show ip bgp summary')
    results = {'established': [], 'not_established': []}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 10 and parts[1] == '4':
            neighbor, remote_as, state = parts[0], parts[2], parts[-1]
            if state.isdigit():
                results['established'].append({
                    'neighbor': neighbor, 'remote_as': remote_as,
                    'prefixes': int(state)})
            else:
                results['not_established'].append({
                    'neighbor': neighbor, 'remote_as': remote_as,
                    'state': state})
    if not any(results.values()):
        raise ValueError('No BGP neighbors parsed')
    return results
```

Observed R1: 5 established, 0 not established. R2 and R3: 1 each; R4: 3; R5: 2. These are 12 directed neighbor entries (6 bidirectional sessions). Prefix counts vary by policy and time; the R1 single-device screenshot showed one prefix per peer, while the later R2/R3 generic runner showed three prefixes each from R1. Zero prefixes does not automatically mean a broken session.

## 6. OSPF parsing

Command: `show ip ospf neighbor`. A row includes neighbor ID, priority, state, dead timer, address and interface.

```python
def validate_ospf(name):
    output = run_command(name, 'show ip ospf neighbor')
    if '%' in output:
        raise ValueError(output)
    results = {'full': [], 'not_full': []}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 6 and '/' in parts[2]:
            data = {'neighbor': parts[0], 'state': parts[2],
                    'address': parts[4], 'interface': parts[5]}
            key = 'full' if parts[2].split('/')[0] == 'FULL' else 'not_full'
            results[key].append(data)
    return results
```

Important lab correction: R4 initially raised `No OSPF neighbors parsed`. R4 and R5 intentionally have no OSPF peers, so an empty list can be valid. The updated parser permits empty results and checks CLI errors. In production distinguish valid empty output from malformed output explicitly. On broadcast networks, 2-WAY between DROTHER routers can be normal; FULL is the expectation for this point-to-point lab.

## 7. Expected vs actual validation

```python
def validate_expected_ospf(name):
    expected = set(load_inventory()['devices'][name]['ospf_neighbors'])
    output = validate_ospf(name)
    actual = {n['neighbor'] for n in output['full']}
    discovered = actual.union(n['neighbor'] for n in output['not_full'])
    missing = expected - discovered
    unexpected = discovered - expected
    status = 'FAILED' if missing or unexpected or output['not_full'] else 'PASSED'
    return {'status': status, 'expected': sorted(expected),
            'actual_full': sorted(actual), 'missing': sorted(missing),
            'unexpected': sorted(unexpected), 'not_full': output['not_full']}
```

For `validate_expected_bgp`, apply the same algorithm using `bgp_neighbors`, `established`, `not_established`, and `actual_established`. A discovered but unhealthy peer is not missing; it is listed separately. Sets remove duplicates and make difference checks easy.

Observed R3 OSPF:

```text
status: PASSED
expected: ['1.1.1.1', '2.2.2.2']
actual_full: ['1.1.1.1', '2.2.2.2']
missing: []
unexpected: []
not_full: []
```

R4 OSPF: PASSED, expected and actual empty. R1 BGP: PASSED, all five expected peers established, missing/unexpected/not_established empty. Final Pytest confirms these validations passed for all five routers.

## 8. Memory shortcuts

| Topic | Recall phrase |
|---|---|
| Inventory | YAML = desired state and device metadata |
| Netmiko | Connect → command → close |
| Parsing | Split → check → classify → return |
| BGP | Number = established; text = state |
| OSPF | FULL = synchronized adjacency in this lab |
| Sets | Expected minus discovered = missing; reverse = unexpected |
| Exceptions | Catch per device, record error, continue |

Limitations: these parsers are Cisco IOS text-format specific. A robust deployment would validate headers, use structured parsing (TextFSM/Genie or APIs), verify expected interfaces and remote AS/prefix counts, and avoid storing credentials in Git. No production change was performed in this automation exercise.

## 9. Follow the data: from YAML to notebook

The inventory is a dictionary containing another dictionary named `devices`. A router name is a key, not an IP address. The connection helper translates that key into SSH parameters. The protocol parser returns a dictionary; the caller can assign it to any variable name. `results` inside a function is local and does not need to exist in the notebook.

```python
# Teaching example: no router connection required.
def collect():
    results = {'full': [], 'not_full': []}
    results['full'].append({'neighbor': '2.2.2.2'})
    return results

output = collect()
for status, neighbors in output.items():
    print(status, len(neighbors))
```

Expected output: `full 1` followed by `not_full 0`. `return` transfers the dictionary object to the caller; `output` is the caller's name for that object. `.items()` yields key/value pairs; the second loop in your notebook walks the list stored under each key. `print()` displays data but does not return it to the caller. Without an explicit return, Python returns None.

```mermaid
flowchart LR
 A[Local results dictionary] --> B[return results]
 B --> C[Notebook output variable]
 C --> D[items: key and list]
 D --> E[Loop over neighbors]
```

Memory: **return hands over; assignment names; print displays.**

## 10. SSH and command execution: troubleshooting ladder

| Layer | Check | Interpretation |
|---|---|---|
| Management interface | `show ip interface brief` | Confirm assigned IP and up/up |
| IP reachability | `ping MANAGEMENT_IP` | ICMP reachability, not proof of SSH |
| TCP | PowerShell `Test-NetConnection MANAGEMENT_IP -Port 22` | Verify TCP connection |
| SSH | `ssh automation@MANAGEMENT_IP` | Inspect authentication or negotiation failure |
| Python | `python -m pip show netmiko paramiko` | Confirm installed versions in chosen environment |
| Application | `run_command('R1', 'show ip interface brief')` | Verify CLI collection |

The first lab connection failure involved SSH key exchange. KEX establishes shared session keys; it is different from user authentication. A TCP connection can succeed while SSH negotiation fails. Do not enable weak algorithms globally to make a legacy lab work. Prefer supported device software and compatible secure algorithms. The exact earlier fix was not captured completely.

Notebook interpreter check:

```python
import sys
print(sys.executable)
# In a notebook, use the active kernel interpreter:
# %pip install netmiko pyyaml pytest
```

A yellow editor underline alone does not establish a runtime failure. If an import fails, compare the VS Code selected interpreter with sys.executable. Save automation1.py, reload the module, then import the updated function again. A notebook can retain an old function reference even after a module reload.

## 11. Parser walkthrough: field indexes and a subtle OSPF issue

Illustrative IOS interface row:

```text
Ethernet1/6 unassigned YES NVRAM administratively down down
```

`split()` gives seven tokens. Index 0 is the interface; indexes 4 and 5 together form the status; index -1 is the protocol. Joining `parts[4:-1]` handles both one-word and multiword statuses. Checking only `parts[4] == 'down'` misses administrative shutdown.

Illustrative BGP row:

```text
2.2.2.2 4 65001 10 11 7 0 0 00:05:00 3
```

Index 0 is the neighbor, index 2 is remote AS, last token is received prefix count or session state. `isdigit()` recognizes 3 and 0 as established; it does not recognize Active. The parser should also recognize valid neighbor rows, rather than treating every long line as a peer. Wrapped lines and vendor-specific output require a structured parser or dedicated tests.

OSPF example (standard six-column IOS row):

```text
2.2.2.2 0 FULL/- 00:00:36 10.0.23.1 Ethernet1/1
```

Index 0 = router ID, 2 = state, 3 = dead time, 4 = address, 5 = interface. Your earlier R3 screenshot instead printed `address: 00:00:36` and `interface: 10.0.23.1`. This is evidence of a field-alignment issue in that earlier parser/output combination, even though FULL classification worked. Inspect the actual raw line with `print(list(enumerate(line.split())))` before choosing indexes. A space inside a state such as `FULL/ -` can shift later tokens. The final PASS verifies neighbor IDs and states, not the correctness of every metadata field.

Memory: **inspect raw tokens before hardcoding indexes.**

## 12. Set operations: four worked examples

Expected = {A, B}. Discovered includes both healthy and unhealthy neighbors; actual healthy includes only established/FULL neighbors.

| Scenario | Healthy | Unhealthy | Missing | Unexpected | Result |
|---|---|---|---|---|---|
| Normal | A, B | none | none | none | PASS |
| Peer absent | A | none | B | none | FAIL |
| Peer stuck | A | B | none | none | FAIL |
| Extra peer | A, B, C | none | none | C | FAIL |

```python
expected = {'A', 'B'}
actual = {'A'}
not_full = [{'neighbor': 'B', 'state': 'EXSTART/-'}]
discovered = actual.union(n['neighbor'] for n in not_full)
print(expected - discovered)  # set()
print(discovered - expected)  # set()
print(bool(not_full))         # True
```

A stuck neighbor is discovered, not missing. The unhealthy list is the reason for failure. For R4 and R5, expected OSPF is empty, so a valid empty response passes. An invalid command or unrecognized output must not be silently accepted as a valid empty response. The screenshot's percent-sign check is a lab heuristic, not a general parser guarantee.

## 13. Read-only verification and negative practice

These are suggested follow-up exercises, not additional executed tests. Keep a baseline before changing any lab configuration. Prefer simulated CLI strings to test parser edge cases without disrupting a router. Never use production devices for fault injection without authorization.

| Exercise | Input | Expected result |
|---|---|---|
| Interface failure | up/down row | operational_down contains interface |
| Intentional shutdown | administratively down/down | admin_down contains interface |
| BGP zero prefixes | State/PfxRcd = 0 | established, prefix count 0 |
| BGP Active | State/PfxRcd = Active | not_established |
| OSPF empty | R4 expected empty | PASS if response valid |
| OSPF ExStart | expected peer present but not FULL | FAIL, not_full populated |
| SSH failure | unreachable management address | execution error, not healthy |

For an intended interface that is administratively shut, the current health check may still pass. Extend the inventory with expected-up interfaces and compare those explicitly. Similarly, BGP established does not guarantee correct route policy or traffic forwarding; add prefix and reachability tests when needed.
