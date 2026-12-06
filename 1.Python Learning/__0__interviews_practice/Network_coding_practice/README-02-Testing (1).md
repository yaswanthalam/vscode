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

## 9. Concurrency: trace each object

`executor.submit(function, name)` schedules a call and returns a Future immediately. It does not return the router's output. The dictionary maps each Future to its router name, so a completed task can be identified even when completion order differs from submission order.

```python
from concurrent.futures import ThreadPoolExecutor, as_completed

def worker(name):
    return {'router': name}

with ThreadPoolExecutor(max_workers=5) as executor:
    futures = {executor.submit(worker, n): n for n in ['R1', 'R2']}
    for future in as_completed(futures):
        name = futures[future]
        print(name, future.result())
```

Expected: one line for R1 and one for R2, in unspecified order. `future.result()` returns the worker's value or re-raises its exception. The main thread writes the results dictionary, so this design does not require workers to mutate shared result state. Each SSH worker should own its own connection. The context manager waits for submitted work on exit.

```mermaid
sequenceDiagram
 participant N as Notebook
 participant P as Thread pool
 participant R as Router worker
 N->>P: submit(function, name)
 P-->>N: Future
 P->>R: function(name)
 R-->>P: dictionary or exception
 P-->>N: completed Future
 N->>N: future.result() and store by name
```

Memory: **submit schedules; as_completed selects; result retrieves.** Passing `validate_bgp` without parentheses passes a callable. Passing `validate_bgp('R1')` would execute immediately and pass its returned dictionary instead.

## 10. Performance and scaling

The measured parallel interface run was 3.19 s; the final sequential Pytest suite was 28.79 s. They perform different workloads, so dividing these values would not establish a speedup. Benchmark identical commands, devices, and validation rules sequentially and concurrently, repeating runs and recording failures as well as duration.

Illustrative calculation only: five independent two-second SSH tasks would take about 10 seconds sequentially and about 2 seconds with five workers under ideal conditions. Actual times include connection setup, scheduling, router load and network delays. For 1,000 devices, use bounded concurrency, timeouts, per-device error handling, rate limits and batching. Avoid 1,000 simultaneous SSH sessions. Threads overlap I/O waits; CPU-heavy parsing may need a different strategy.

```python
from time import perf_counter
start = perf_counter()
results = run_parallel(network_health_check)
print(f'{perf_counter() - start:.2f} seconds')
```

## 11. Result contracts and nested dictionaries

Illustrative healthy result shape:

```python
results = {'R1': {'status': 'SUCCESS', 'data': {
    'checks': {'bgp': {'status': 'PASSED', 'data': {}}},
    'overall_status': 'PASSED'}}}
print(results['R1']['status'])
print(results['R1']['data']['checks']['bgp']['status'])
```

The first print describes execution; the second describes validation. A router may return SUCCESS while its BGP check is FAILED. A connection exception instead produces an outer FAILED result with an error field. Check the outer status before accessing data. `pprint` makes nested dictionaries readable; it does not change their contents.

| Execution | Validation | Meaning |
|---|---|---|
| SUCCESS | PASSED | Check ran and met its criteria |
| SUCCESS | FAILED | Check ran and detected a mismatch |
| FAILED | unavailable | Could not complete collection/validation |

JSON retains peer lists and error details; CSV presents one row per device. Use timestamped filenames to preserve history. If a report contains sets, convert them to sorted lists before json.dump. Keep report exports separate from test assertions: a file being written does not mean the network passed.

## 12. Pytest: collection, fixtures and assertions in depth

`@pytest.mark.parametrize('name', devices)` creates five distinct test cases from each function. The three functions generate 15 cases. Adding one inventory test and one SSH fixture test yields 17. Parameterization is not concurrency. Your final run was sequential unless a parallel plugin was explicitly used (none shown).

```mermaid
flowchart TD
 A[Collect test functions] --> B[Expand parameter values]
 B --> C[Resolve requested fixtures]
 C --> D[Setup resource]
 D --> E[Execute assertion]
 E --> F[Teardown resource]
 F --> G[Report PASS or FAIL]
```

Fixture scope controls resource lifetime, not the number of test cases. Function scope creates a fresh resource per requesting test; module scope shares it within a module; session scope shares it across the session. Class and package scopes are also supported. A fixture is only invoked when requested (unless autouse is enabled). The inventory fixture in your file does not replace the global inventory load used during parameterization.

Safer illustrative fixture with explicit cleanup:

```python
@pytest.fixture
def router_connection():
    connection = connect_router('R1')
    try:
        yield connection
    finally:
        connection.disconnect()
```

Before yield = setup. Yield = supply the object to the test. After yield = teardown, including when an assertion fails. If connection setup itself fails, the test is reported as a setup error. Do not catch an assertion and silently continue, as that can hide a failed test.

| Command option | Purpose |
|---|---|
| `--collect-only -q` | List cases without executing test bodies |
| `-v` | Verbose test names |
| `-k bgp` | Select names matching bgp |
| `-x` | Stop after first failure |
| `--tb=short` | Short traceback |
| `--junitxml=results.xml` | Machine-readable test report |

The last three options are additional reference commands, not recorded executions. Your wrong-file `-k` run selected zero cases because the fixture test was in test_network_1.py. A deselected case is not a failed test.

## 13. Additional unit-test practice (not executed in the lab)

Live integration tests need routers and SSH. Unit tests can replace the command collector with known text to exercise parser logic quickly. This example assumes the reconstructed parser contract in Part 1.

```python
import automation1

def test_bgp_zero_prefixes(monkeypatch):
    sample = '2.2.2.2 4 65001 10 11 7 0 0 00:05:00 0'
    monkeypatch.setattr(automation1, 'run_command',
                        lambda name, command: sample)
    result = automation1.validate_bgp('R1')
    assert result['established'][0]['prefixes'] == 0
    assert not result['not_established']
```

`monkeypatch` temporarily replaces a function and restores it after the test. This avoids SSH and checks deterministic parsing. Add cases for malformed output, empty valid OSPF, unexpected peers, and authentication exceptions. These are proposed extensions; they are not part of the 17 observed passes.

## 14. Interview revision: questions and concise answers

| Question | Answer |
|---|---|
| Why YAML? | Separate desired state and device metadata from reusable logic. |
| Why Netmiko? | Network-device SSH abstraction, CLI prompt handling and command execution. |
| Why sets? | Efficient membership and difference checks for missing/unexpected peers. |
| Why try/finally? | Release the connection even when command execution raises. |
| Why threads? | Overlap independent SSH I/O waits with bounded concurrency. |
| Why Future mapping? | Identify each router regardless of completion order. |
| Why parameterize? | Reuse assertions while reporting each router independently. |
| Why fixtures? | Inject resources and manage setup/teardown consistently. |
| Why JSON and CSV? | Nested diagnostics versus flat operational summaries. |
| What does 17 passed prove? | The 17 implemented checks passed in that lab run, not total network correctness. |
| How would you scale? | Bounded workers, structured parsers, timeouts, secrets management, monitoring and CI. |
| How would you test a parser? | Mock command output and cover normal, empty, malformed and unhealthy states. |

**60-second project explanation:** I separated the inventory from reusable Python functions, used Netmiko to collect interface and routing state, parsed it into dictionaries, and compared actual peers with expected peers using sets. I introduced a generic thread-pool runner to execute independent checks across five routers, handled failures per device, and exported JSON and CSV reports. Finally, I parameterized interface, BGP and OSPF tests and added inventory and SSH fixtures. The final lab run passed 17 tests in 28.79 seconds. Next I would add parser unit tests, expected-interface validation and controlled pre/post-change checks.

## 15. Publication checklist and future roadmap

Before GitHub publication, replace real management addresses and credentials, inspect notebook outputs and generated reports, and review Git history for secrets. A placeholder in YAML does not sanitize previous commits. Use a local secret store or environment variable and a sample inventory. Keep the two README files linked to one another.

Suggested progression after this completed lab: parser unit tests; expected interface inventory; pre/post snapshots; configuration diff; controlled lab failure tests; CI with JUnit reports; then connection reuse and performance benchmarking. None of these later steps is claimed as completed.
