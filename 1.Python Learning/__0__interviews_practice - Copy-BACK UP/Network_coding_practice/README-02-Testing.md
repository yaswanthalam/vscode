# Network automation lab — Part 2: concurrency, reports and Pytest

**Lab date:** 6 December 2026. Start with [Part 1 — inventory and validation](README-01-Automation.md).

## 1. Sequential to concurrent execution

The initial `validate_all_interfaces()` and `validate_all_bgp()` looped through inventory devices and caught exceptions per router. This prevents one unreachable router from stopping the entire audit. Next, `validate_interfaces_parallel()` and `validate_bgp_parallel()` introduced five worker threads. Finally, `run_parallel(function)` removed duplicate orchestration code.

```mermaid
flowchart TD
 A[run_parallel validator] --> B[Load device names]
 B --> C[ThreadPoolExecutor max_workers=5]
 C --> R1[R1 SSH]
 C --> R2[R2 SSH]
 C --> R3[R3 SSH]
 C --> R4[R4 SSH]
 C --> R5[R5 SSH]
 R1 --> D[as_completed]
 R2 --> D
 R3 --> D
 R4 --> D
 R5 --> D
 D --> E{future.result}
 E -->|returns| F[SUCCESS + data]
 E -->|raises| G[FAILED + error]
 F --> H[Results dictionary]
 G --> H
```

Representative implementation (reconstructed, not exact source export):

```python
from concurrent.futures import ThreadPoolExecutor, as_completed
from netmiko.exceptions import (
    NetmikoTimeoutException, NetmikoAuthenticationException, ReadTimeout)


def run_parallel(function):
    inventory = load_inventory()
    results = {}
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(function, name): name
                   for name in inventory['devices']}
        for future in as_completed(futures):
            name = futures[future]
            try:
                results[name] = {'status': 'SUCCESS', 'data': future.result()}
            except NetmikoTimeoutException:
                results[name] = {'status': 'FAILED', 'error': 'Connection timed out'}
            except NetmikoAuthenticationException:
                results[name] = {'status': 'FAILED', 'error': 'Authentication failed'}
            except ReadTimeout:
                results[name] = {'status': 'FAILED', 'error': 'Command response timed out'}
            except Exception as e:
                results[name] = {'status': 'FAILED', 'error': str(e)}
    return results
```

`submit(function, name)` schedules work and returns a Future. `futures` maps each Future to its router name. `as_completed` yields finished futures, not inventory order. `future.result()` returns data or re-raises the worker exception. The `with` block shuts down the executor and waits for pending work. Each worker should own its SSH connection; do not share a mutable Netmiko session between threads.

```python
from automation1 import run_parallel, validate_expected_bgp
from pprint import pprint
import time
start = time.perf_counter()
results = run_parallel(validate_expected_bgp)
pprint(results)
print(f'Execution time: {time.perf_counter() - start:.2f} seconds')
```

Pass the function object, not `validate_expected_bgp()`; the executor supplies each router name. `perf_counter()` measures elapsed time. Threads suit SSH because it is I/O-bound; they overlap network waits rather than accelerating CPU-bound Python code.

Actual parallel interface run: 3.19 seconds measured by perf_counter; notebook cell displayed 4.8 seconds. Completion order was R3, R5, R4, R2, R1. All returned SUCCESS and zero operationally down interfaces. Generic runner cells displayed approximately 2.2 seconds (interfaces), 2.6 seconds (BGP), 2.4 seconds (expected OSPF), 2.4 seconds (expected BGP). These are notebook cell timings, not a controlled benchmark.

## 2. Combined network health check

```mermaid
flowchart TD
 A[network_health_check name] --> B[classify_interfaces]
 B --> C[validate_expected_bgp]
 C --> D[validate_expected_ospf]
 D --> E{All checks passed?}
 E -->|Yes| F[overall_status PASSED]
 E -->|No| G[overall_status FAILED]
```

```python
def network_health_check(name):
    interfaces = classify_interfaces(name)
    bgp = validate_expected_bgp(name)
    ospf = validate_expected_ospf(name)
    checks = {
        'interfaces': {'status': 'PASSED' if any(interfaces.values())
                       and not interfaces['operational_down'] else 'FAILED',
                       'data': interfaces},
        'bgp': {'status': bgp['status'], 'data': bgp},
        'ospf': {'status': ospf['status'], 'data': ospf}}
    overall = 'PASSED' if all(c['status'] == 'PASSED'
                             for c in checks.values()) else 'FAILED'
    return {'checks': checks, 'overall_status': overall}
```

`any()` checks whether at least one interface bucket is nonempty; `all()` requires every check to pass. This reconstruction lets exceptions propagate to the outer runner. An alternative is to catch errors per check and continue collecting remaining checks.

Actual combined result (all five routers):

| Router | Interfaces | BGP | OSPF | Overall |
|---|---|---|---|---|
| R1 | PASSED | PASSED | PASSED | PASSED |
| R2 | PASSED | PASSED | PASSED | PASSED |
| R3 | PASSED | PASSED | PASSED | PASSED |
| R4 | PASSED | PASSED | PASSED | PASSED |
| R5 | PASSED | PASSED | PASSED | PASSED |

Notebook cell: 7.9 seconds for combined parallel run; R1-only health check cell: 4.9 seconds. `SUCCESS` at outer level means execution succeeded; `PASSED` at inner level means validation succeeded. A successful SSH command can return an unhealthy network state.

## 3. JSON and CSV reporting

JSON retains nested diagnostic detail. CSV flattens the result for dashboards, spreadsheets and operational review.

```python
import json
import csv
from datetime import datetime


def export_json(results, filename):
    with open(filename, 'w', encoding='utf-8') as file:
        json.dump(results, file, indent=4)
    return filename


def export_csv(results, filename):
    fields = ['device', 'interfaces', 'bgp', 'ospf', 'overall', 'error']
    with open(filename, 'w', newline='', encoding='utf-8') as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for name, result in sorted(results.items()):
            row = {'device': name}
            if result['status'] == 'SUCCESS':
                health = result['data']
                for check in ('interfaces', 'bgp', 'ospf'):
                    row[check] = health['checks'][check]['status']
                row['overall'] = health['overall_status']
            else:
                row.update(overall='FAILED', error=result['error'])
            writer.writerow(row)
    return filename
```

```python
results = run_parallel(network_health_check)
export_json(results, 'network_health.json')
export_csv(results, 'network_health.csv')
stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
export_json(results, f'health_{stamp}.json')
export_csv(results, f'health_{stamp}.csv')
```

Observed messages: `Report saved: network_health.json` and `CSV report saved: network_health.csv`. Explorer also showed timestamped pairs `health_20261206_105033` and `health_20261206_105107`. The report contents were not independently opened; the healthy matrix above comes from the health-check output.

## 4. Pytest: first three tests

```bash
python -m pip install pytest
python -m pytest --version
python -m pytest test_network.py -v
```

In Jupyter prefix shell commands with `!`. Installation succeeded (Pytest 9.2.0, Python 3.14.3). The typo `--versionv` produced an unrecognized argument error; use `--version`.

Initial `test_network.py` called `classify_interfaces('R1')`, `validate_expected_bgp('R1')`, and `validate_expected_ospf('R1')` with assertions. Actual result: `3 passed in 8.14s`.

## 5. Parameterization and fixtures — final test_network_1.py

This is the final test structure visible in the screenshots, with formatting normalized.

```python
import pytest
from automation1 import (
    load_inventory, classify_interfaces, validate_expected_bgp,
    validate_expected_ospf, connect_router)

inventory = load_inventory()
devices = list(inventory['devices'])


@pytest.mark.parametrize('name', devices)
def test_interfaces(name):
    output = classify_interfaces(name)
    assert any(output.values()), 'No interfaces parsed'
    assert not output['operational_down'], (
        f"{name}: Interfaces down: {output['operational_down']}")


@pytest.mark.parametrize('name', devices)
def test_bgp(name):
    output = validate_expected_bgp(name)
    assert output['status'] == 'PASSED', output


@pytest.mark.parametrize('name', devices)
def test_ospf(name):
    output = validate_expected_ospf(name)
    assert output['status'] == 'PASSED', output


@pytest.fixture(scope='module')
def network_inventory():
    return load_inventory()


def test_inventory(network_inventory):
    assert 'devices' in network_inventory
    assert len(network_inventory['devices']) > 0


@pytest.fixture
def router_connection():
    connection = connect_router('R1')
    yield connection
    connection.disconnect()


def test_router_connection(router_connection):
    output = router_connection.send_command('show ip interface brief')
    assert 'Interface' in output
```

```mermaid
flowchart TD
 A[Pytest collection] --> B[3 test functions x 5 router names]
 A --> C[Inventory test]
 A --> D[SSH fixture test]
 B --> E[15 individual cases]
 C --> F[1 case]
 D --> G[Connect then yield then disconnect]
 E --> H[17 total tests]
 F --> H
 G --> H
```

Parameterization creates separately reported cases, not parallel execution. The fixture name in a test signature requests that resource automatically (dependency injection). `yield` supplies the connection and allows teardown after the test, including assertion failure. Scope defaults to function; other scopes are class, module, package and session. The module inventory fixture is only used by `test_inventory`; the global inventory load still occurs during collection. The R1 SSH fixture does not reuse connections for the other 15 checks.

## 6. Commands and actual results

| Command (prefix `!` in notebook) | Observed result |
|---|---|
| `python -m pytest test_network.py -v` | 3 passed in 8.14s |
| `python -m pytest test_network_1.py --collect-only -q` | 15 tests collected in 1.81s |
| `python -m pytest test_network_1.py -v` (before fixtures) | 15 passed in 28.26s |
| `python -m pytest test_network.py -k test_router_connection -v` | 3 deselected in 1.15s (wrong file) |
| `python -m pytest test_network_1.py -k test_router_connection -v` | 1 passed, 16 deselected in 2.86s |
| `python -m pytest test_network_1.py -v` (final) | **17 passed in 28.79s** |

Final output condensed from screenshot:

```text
collecting ... collected 17 items
test_network_1.py::test_interfaces[R1] PASSED
... R2, R3, R4, R5 PASSED
test_network_1.py::test_bgp[R1] PASSED
... R2, R3, R4, R5 PASSED
test_network_1.py::test_ospf[R1] PASSED
... R2, R3, R4, R5 PASSED
test_network_1.py::test_inventory PASSED
test_network_1.py::test_router_connection PASSED
================ 17 passed in 28.79s ================
```

`--collect-only` discovers tests without running their bodies; imports still execute. `-q` quiet, `-v` verbose, `-k` name-expression filter. Wrong file caused deselection, not a network failure. The final run validates the current checks, not every possible network failure mode.

## 7. Interview memory shortcuts

| Concept | Recall phrase |
|---|---|
| Thread pool | Submit → map → complete → result |
| Future | Promise of a result or exception |
| Parameterization | One function, many inputs |
| Fixture | Reusable resource injection |
| Yield | Setup → test → teardown |
| Assertion | Expected condition or fail |
| JSON / CSV | Detailed tree / flat table |
| Health check | Collect → compare → classify → report |

**Interview answer:** I built an inventory-driven Python network validation framework for five Cisco IOS routers. Netmiko collects CLI state, parsers classify interfaces and routing adjacencies, and set comparisons detect missing and unexpected peers. ThreadPoolExecutor overlaps SSH I/O across devices, with per-device exception handling. JSON and CSV preserve results. Pytest parameterization and fixtures generated 17 passing tests in my lab.

## 8. Stopping point and future improvements

Completed: inventory, SSH, parsers, expected-state validation, sequential and threaded runners, health aggregation, reports, basic and parameterized Pytest, inventory and SSH fixtures. Not executed in this thread: pre/post-change validation, automated configuration deployment, config backups/diffs, SSH reuse across checks, pytest-xdist, CI integration, or negative Pytest fault injection. These are future exercises, not claimed accomplishments.

Before pushing: review Git diff, remove secrets and internal addresses, exclude generated reports if sensitive, and add `.venv/`, `__pycache__/`, `.pytest_cache/`, and local secret files to `.gitignore`. GitHub renders Mermaid diagrams natively; VS Code Markdown preview may require a Mermaid extension. The snippets are teaching reconstructions where original source was not fully visible; compare with your local working files.
