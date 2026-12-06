# Linux and Ubuntu interview notes

**Oracle OCI Senior Network Developer, Network Region Build**

The deck has 116 question-and-answer cards. Q01–Q55 follow the recoverable numbered questions in the earlier Linux guide. The referenced chat stopped exposing the response at the start of the JSON section. P01–P29 are newly written practice questions for the remaining interview topics, and their numbers do not map to Q56–Q84. E01–E05 add operator and incident scenarios. U01–U27 expand the Ubuntu.docx material and command reference, including topics identified in its figures.

## Anki import

Import the APKG from **File → Import**. The deck includes formatted answers, tags and text diagrams. For the TSV fallback, select **Basic**, use Tab as the separator, enable **Allow HTML**, and map the three columns to **Front**, **Back** and **Tags**. Import one format to avoid duplicates.

## Interview rehearsal

When given an incident, state the scope and a healthy control first. Then name the command, the field you expect to inspect, the finding that would change your hypothesis, and how you would verify recovery. Start with route selection, neighbor resolution, socket state and a bounded packet capture. For link errors, compare timed CRC, FEC and drop deltas on both ends. For slow transfers, compare PMTU, TCP and host pressure under the same workload.


## Start here

Use a disposable Ubuntu VM with console access. The notes use ens33 and 192.168.1.10 as illustrative values. Check your device names and substitute lab endpoints before running examples. The namespace exercises use an isolated pair and do not need Internet connectivity. Some WSL instances, containers and managed VMs lack systemd, packet capture privileges, physical optics or namespace capabilities.

Terminal outputs throughout are illustrative excerpts. Run read-only checks first. Take a snapshot before testing persistent networking. Keep packet captures private, bound their duration and snap length, and stop packet monitors with Ctrl+C. Avoid network manager restarts, interface cycling, forwarding, qdisc changes and firewall changes on a remote management interface. High-rate scan examples from the source document are addressed as concepts. The labs use known service endpoints.

## Lab 1 — Parse a BGP log

Create a fresh scratch directory so each output file has a known starting state.

~~~bash
workdir=$(mktemp -d)
cd "$workdir"
cat > bgp.log <<'EOF'
R1 10.0.0.1 Established
R2 10.0.0.2 Active
R3 10.0.0.3 Idle
R4 10.0.0.4 Established
R5 10.0.0.5 Active
R6 10.0.0.6 Established
EOF
awk '$3 != "Established" {print $2}' bgp.log
awk '{print $3}' bgp.log | sort | uniq -c
~~~

~~~text
10.0.0.2
10.0.0.3
10.0.0.5
      2 Active
      3 Established
      1 Idle
~~~

mktemp -d creates a unique directory. The quoted here-document delimiter preserves input literally. awk uses whitespace fields, sort groups equal strings, and uniq -c counts adjacent runs. Try adding an empty line, then improve the predicate with NF == 3. Practice explaining which tests rely on the fixture's schema.

## Lab 2 — Compare a listener, a refusal and a packet capture

In terminal A, launch a loopback-only HTTP server with one synthetic file.

~~~bash
lab=$(mktemp -d)
printf 'NRB practice\n' > "$lab/index.html"
python3 -m http.server 8080 --bind 127.0.0.1 --directory "$lab"
~~~

The module listens at 127.0.0.1:8080 and serves only the scratch directory. In terminal B, run the following. Port 8081 should have no listener for the refusal test.

~~~bash
ss -ltn 'sport = :8080'
nc -vz -w 2 127.0.0.1 8080
nc -vz -w 2 127.0.0.1 8081
curl -I --max-time 3 http://127.0.0.1:8080/
~~~

~~~text
LISTEN 0 5 127.0.0.1:8080 0.0.0.0:*
Connection to 127.0.0.1 8080 port [tcp/http-alt] succeeded!
nc: connect to 127.0.0.1 port 8081 (tcp) failed: Connection refused
HTTP/1.0 200 OK
~~~

For capture, run this in terminal B and repeat the curl request in terminal C. Stop the capture with Ctrl+C if fewer packets arrive.

~~~bash
sudo tcpdump -i lo -nn -s 96 -c 8 'tcp port 8080'
~~~

Expect Flags [S], [S.], and [.] during a fresh handshake. -i selects loopback, -nn keeps hosts and ports numeric, -s limits bytes recorded per packet, and -c limits packet count. The filter matches both directions for port 8080. Stop the HTTP server with Ctrl+C when finished.

To save the test traffic, create a unique private directory and use a path within it. If tcpdump's privilege-drop account cannot open that directory, use a capture interface in Wireshark with the same filter and save locally to the private directory. Read the file with tcpdump -nn -r PATH. With tshark -r PATH -Y 'tcp.flags.syn == 1', expect initial SYN and SYN-ACK rows. -r reads a file and -Y applies a display filter.

## Lab 3 — Isolated veth, MTU, VLAN and impairment

Use a disposable VM. List existing namespaces first. Run the setup only if nrb-a and nrb-b are absent. These commands create no route outside the two new namespaces.

~~~bash
sudo ip netns list
sudo ip netns add nrb-a
sudo ip netns add nrb-b
sudo ip link add v-a netns nrb-a type veth peer name v-b netns nrb-b
sudo ip -n nrb-a addr add 198.18.0.1/30 dev v-a
sudo ip -n nrb-b addr add 198.18.0.2/30 dev v-b
sudo ip -n nrb-a link set lo up
sudo ip -n nrb-b link set lo up
sudo ip -n nrb-a link set v-a up
sudo ip -n nrb-b link set v-b up
sudo ip netns exec nrb-a ping -c 2 198.18.0.2
~~~

Setup commands usually produce no output. An empty initial list is normal. Expect two packets received. netns add creates a named namespace, -n selects it, addr add assigns a CIDR address, and exec runs ping in the selected network stack.

~~~bash
sudo ip -n nrb-a link set v-a mtu 1400
sudo ip netns exec nrb-a ping -4 -M do -s 1472 -c 1 198.18.0.2
sudo ip netns exec nrb-a ping -4 -M do -s 1372 -c 1 198.18.0.2
sudo ip -n nrb-a link set v-a mtu 1500
~~~

Expect message too long for the 1500-byte packet, followed by a reply for the 1400-byte packet. -4 selects IPv4, -M do prevents fragmentation and honors PMTU, -s sets data bytes and -c sets count. This demonstrates a local MTU limit. A routed PMTU test would need a forwarding hop with a smaller egress MTU.

~~~bash
sudo ip -n nrb-a link add link v-a name v-a.10 type vlan id 10
sudo ip -n nrb-b link add link v-b name v-b.10 type vlan id 10
sudo ip -n nrb-a addr add 198.18.1.1/30 dev v-a.10
sudo ip -n nrb-b addr add 198.18.1.2/30 dev v-b.10
sudo ip -n nrb-a link set v-a.10 up
sudo ip -n nrb-b link set v-b.10 up
sudo ip -n nrb-a -d link show v-a.10
sudo ip netns exec nrb-a ping -c 2 198.18.1.2
~~~

Expect vlan protocol 802.1Q id 10 and two replies. The link keyword selects the parent veth, id selects the VLAN tag and -d adds protocol details. The VLAN uses a separate subnet from the untagged veth.

~~~bash
sudo ip netns exec nrb-a tc qdisc add dev v-a root netem delay 40ms
sudo ip netns exec nrb-a ping -c 3 198.18.0.2
sudo ip netns exec nrb-a tc qdisc del dev v-a root
~~~

Expect roughly 40 ms added RTT because only one egress direction is impaired. tc qdisc add attaches the netem scheduler at root, and del removes the test qdisc. Compare before and after.

To measure throughput, run sudo ip netns exec nrb-b iperf3 -s -B 198.18.0.2 in one terminal and sudo ip netns exec nrb-a iperf3 -c 198.18.0.2 -t 5 in another. Expect a sender and receiver summary in Mbits/sec or Gbits/sec. -s starts the server, -B binds its address, -c selects the server and -t limits duration. Stop the server with Ctrl+C. Then remove only the namespaces created in this lab.

~~~bash
sudo ip netns del nrb-a
sudo ip netns del nrb-b
sudo ip netns list
~~~

Deletion is usually silent. Verify the two names are absent. If either namespace still has a running process, stop the lab process so the kernel can release the namespace.

## Lab 4 — Netplan staging from the VM console

Use one of the following as a starting configuration for a fresh lab VM whose topology matches the snippet. Merge with existing YAML deliberately. Existing keys may be supplied by cloud-init or another file. Address and DNS values are illustrative. Validate syntax with netplan generate, test with netplan try and check addresses, route, and service reachability before accepting. Keep a known-good configuration and console access.

~~~yaml
network:
  version: 2
  renderer: networkd
  ethernets:
    ens33:
      dhcp4: false
      addresses: [192.168.1.100/24]
      routes:
        - to: default
          via: 192.168.1.1
      nameservers:
        addresses: [192.168.1.53]
~~~

For DHCP, set dhcp4 to true and remove conflicting static settings. For a tagged link, put the address and routes under the VLAN interface instead of the parent.

~~~yaml
network:
  version: 2
  renderer: networkd
  ethernets:
    ens33: {}
  vlans:
    vlan10:
      id: 10
      link: ens33
      addresses: [192.168.10.100/24]
~~~

A bridge and a bond serve different purposes. Use just one suitable example initially, on secondary interfaces whose paths you control. For 802.3ad, configure compatible LACP on the switch before changing the bond mode.

~~~yaml
# Bridge example
network:
  version: 2
  renderer: networkd
  ethernets:
    ens34: {}
  bridges:
    br0:
      interfaces: [ens34]
      dhcp4: true
      parameters:
        stp: true
~~~

~~~yaml
# Active-backup bond example
network:
  version: 2
  renderer: networkd
  ethernets:
    ens34: {}
    ens35: {}
  bonds:
    bond0:
      interfaces: [ens34, ens35]
      dhcp4: true
      parameters:
        mode: active-backup
~~~

A successful validation is usually silent. After confirming the correct configuration, expect a static address on ens33, that address on vlan10 for the tagged example, or a DHCP lease on br0 or bond0 in the other examples. DHCP requires a reachable server on the relevant segment.

## Lab 5 — Read-only FRR fault isolation

On two disposable peers with FRR configured for your lab, capture a healthy snapshot using the BGP summary, OSPF neighbor listing and kernel route lookup from the cards. Record peer address, local source, remote ASN or OSPF area, uptime and received prefixes. In a lab snapshot, make one configuration mismatch at a time and restore it after observing the symptom. A broken BGP remote AS can fail OPEN negotiation after TCP is reachable. An OSPF interface-area mismatch can prevent adjacency formation even with working IP reachability. Compare protocol state, routing-table installation and a benign application probe after recovery.


## Packet filter quick reference


Use each filter with the bounded capture command in the packet capture cards. Examples are decoded summaries of matching traffic when it exists.

| Filter | What matches | Illustrative output fragment |
|---|---|---|
| arp | IPv4 neighbor resolution | ARP, Request who-has 192.168.1.1 |
| icmp or icmp6 | IPv4/IPv6 diagnostic messages | ICMP echo request |
| tcp port 179 | BGP TCP sessions | 192.168.1.10.179 > 192.168.1.100.49000 |
| ip proto 89 | OSPFv2 | OSPFv2, Hello |
| port 53 | DNS over TCP or UDP | A? peer.lab.example. |
| udp port 67 or 68 | DHCPv4 | BOOTP/DHCP, Request |
| port 443 | Typical HTTPS or QUIC traffic | IP 192.168.1.100.49000 > 192.168.1.10.443 |
| host 192.168.1.10 | Either endpoint matches | 192.168.1.100 > 192.168.1.10 |
| src host 192.168.1.10 | Source matches | 192.168.1.10 > 192.168.1.100 |
| dst host 192.168.1.10 | Destination matches | 192.168.1.100 > 192.168.1.10 |
| vlan 10 | Visible 802.1Q VLAN 10 tag | ethertype 802.1Q, vlan 10 |
| ether broadcast | All-ones destination MAC | ff:ff:ff:ff:ff:ff |
| icmp[0] == 8 | IPv4 echo request type | ICMP echo request |

The interface argument any observes traffic across interfaces in the current namespace with a cooked link-layer header. Add -e for link-layer summary, -vvv for decoding detail, and -XX for link-layer bytes plus payload in hex and ASCII. -s 0 requests the default maximum snapshot length. Prefer a smaller snap length for header-centric exercises and expect -w to save packets instead of printing decrypted content. VLAN and checksum visibility depend on offloads and the capture point.

## Question and answer reference


### Routing and interface state


#### Q01 — Which interface and source address will Linux use for a destination?

Ask the kernel to resolve a route. The lookup uses the routing policy and does not transmit a packet.


~~~bash
ip route get 192.0.2.10
~~~

**Illustrative Ubuntu output**

~~~text
192.0.2.10 via 192.168.1.1 dev ens33 src 192.168.1.100
~~~


get resolves one destination. via is next hop, dev is egress, src is the preferred source.

**Memory** — Get gives gateway, gear and source.


#### Q02 — How do you check IPv4, IPv6 and policy routing?

Check both address families, then policy rules and referenced tables. Rules run in priority order, and each selected table applies longest-prefix match.


~~~bash
ip -4 route show
ip -6 route show
ip route show table all
ip rule show
~~~

**Illustrative Ubuntu output**

~~~text
default via 192.168.1.1 dev ens33
default via fe80::1 dev ens33 proto ra metric 100
local 127.0.0.1 dev lo table local
32766: from all lookup main
~~~


-4 and -6 select families. table all includes non-main tables. A smaller rule priority number runs earlier.

**Memory** — Rules choose tables. Prefixes choose routes.


#### Q03 — How do you monitor routing changes live?

Subscribe to netlink events. The terminal can stay quiet until a change. Stop with Ctrl+C.


~~~bash
ip monitor route
ip monitor link
ip monitor neigh
ip monitor all
~~~

**Illustrative Ubuntu output**

~~~text
Deleted default via 192.168.1.1 dev ens33
~~~


route, link and neigh select event classes. all subscribes to all supported classes.

**Memory** — Show is a snapshot. Monitor is a stream.


#### Q04 — How do you inspect interface RX and TX counters?

Take two snapshots during the symptom. Total counters alone do not show when errors occurred.


~~~bash
ip -s link show dev ens33
~~~

**Illustrative Ubuntu output**

~~~text
RX: bytes packets errors dropped missed mcast
    42000 300     0      3       0      2
~~~


-s adds statistics. RX means receive and TX means transmit. A rising drop count needs driver and queue context.

**Memory** — Compare deltas during the incident.


#### Q05 — What do UP, LOWER_UP and NO-CARRIER mean?

UP is administrative intent. LOWER_UP means the driver reports lower-layer connectivity. NO-CARRIER means the lower layer is unavailable. Operstate can differ from the administrative flag.


~~~bash
ip -br link
~~~

**Illustrative Ubuntu output**

~~~text
ens33 UP 52:54:00:12:34:56 <BROADCAST,MULTICAST,UP,LOWER_UP>
~~~


-br prints a compact interface summary.

**Memory** — UP means enabled. LOWER_UP means link.


### NICs, optics and hardware


#### Q06 — How do you check NIC speed, duplex and carrier?

Read negotiated or configured link settings and compare them with the switch port.


~~~bash
ethtool ens33
~~~

**Illustrative Ubuntu output**

~~~text
Speed: 1000Mb/s
Duplex: Full
Auto-negotiation: on
Link detected: yes
~~~


A positional device name selects the NIC. Virtual devices may report unknown speed.

**Memory** — Speed, duplex, negotiation, carrier.


#### Q07 — How do you identify a NIC driver and firmware?

Record driver, firmware and bus address before correlating a fleet regression.


~~~bash
ethtool -i ens33
~~~

**Illustrative Ubuntu output**

~~~text
driver: mlx5_core
firmware-version: 22.39.1002
bus-info: 0000:03:00.0
~~~


-i shows driver information. bus-info identifies the PCI function.

**Memory** — i for identity.


#### Q08 — How do you look for hardware errors and drops?

Sample driver counters at both ends. Compare CRC, FEC, discards and queue drops over the same interval.


~~~bash
sudo ethtool -S ens33 | grep -Ei 'error|drop|crc|discard|fec'
~~~

**Illustrative Ubuntu output**

~~~text
rx_crc_errors: 12
rx_dropped: 0
~~~


-S shows driver-defined counters. grep -E enables alternation and -i ignores case. Counter names vary.

**Memory** — CRC rises? Check the physical path and peer.


#### Q09 — How do you inspect a transceiver?

Read module diagnostics and compare RX power to the module's thresholds and the peer's TX power. Check alarms, temperature, wavelength and vendor compatibility.


~~~bash
sudo ethtool -m ens33
~~~

**Illustrative Ubuntu output**

~~~text
Laser output power: 0.3981 mW / -4.00 dBm
Receiver signal average optical power: 0.2512 mW / -6.00 dBm
~~~


-m reads the module EEPROM where supported. VMs and WSL generally lack this hardware visibility.

**Memory** — m for module. Compare TX here with RX there.


#### Q10 — How do you check forward error correction?

Compare active FEC at both ends and watch corrected and uncorrectable counter deltas. Rising uncorrectables can explain packet loss.


~~~bash
ethtool --show-fec ens33
~~~

**Illustrative Ubuntu output**

~~~text
Configured FEC encodings: Auto
Active FEC encoding: RS
~~~


--show-fec asks for configured and active encodings. Hardware support varies.

**Memory** — Corrected is recovered. Uncorrectable is lost.


#### Q11 — How do you identify the physical network adapter?

Map interface to PCI function and hardware model.


~~~bash
lspci | grep -i ethernet
sudo lshw -class network
ethtool -i ens33
~~~

**Illustrative Ubuntu output**

~~~text
03:00.0 Ethernet controller: Mellanox Technologies ConnectX
product: MT27800 Family
bus-info: 0000:03:00.0
~~~


grep -i ignores case. -class selects network devices. ethtool -i links a Linux name to its driver and bus.

**Memory** — Device name → driver → PCI slot.


#### Q12 — How do you inspect NIC queues, rings and offloads?

Inspect before changing settings. Queues spread work, rings buffer descriptors, and offloads move work between stack and NIC.


~~~bash
ethtool -l ens33
ethtool -g ens33
ethtool -k ens33
~~~

**Illustrative Ubuntu output**

~~~text
Current hardware settings: Combined: 8
Current hardware settings: RX: 512
tx-checksumming: on
~~~


-l shows channels, -g ring sizes, -k feature states. GRO aggregates receives, and TSO segments transmits.

**Memory** — Channels distribute. Rings queue. Offloads assist.


### TCP and sockets


#### Q13 — How do you list listeners with their owning processes?

Inspect local binds and address scope. A bind to 127.0.0.1 serves local clients only.


~~~bash
sudo ss -tulnp
~~~

**Illustrative Ubuntu output**

~~~text
tcp LISTEN 0 128 127.0.0.1:8080 0.0.0.0:* users:(("python3",pid=2460,fd=3))
~~~


-t TCP, -u UDP, -l listening, -n numeric, -p process. UDP sockets often show UNCONN.

**Memory** — TULNP = TCP UDP Listening Numeric Process.


#### Q14 — How do you list established TCP sessions?

Filter the socket table by state. Compare local and peer endpoints.


~~~bash
ss -tan state established
~~~

**Illustrative Ubuntu output**

~~~text
0 0 192.168.1.100:52412 192.168.1.10:22
~~~


-t TCP, -a all, -n numeric. state selects established sessions.

**Memory** — Established means handshake complete.


#### Q15 — Where do you find TCP RTT, congestion window, MSS and retransmits?

Read per-socket TCP internals and sample over time. Look for persistent RTT increases, a shrinking congestion window and retransmit growth.


~~~bash
ss -tin
~~~

**Illustrative Ubuntu output**

~~~text
rtt:25.4/3.2 mss:1460 cwnd:10 retrans:0/2
~~~


-t TCP, -i internal details, -n numeric. RTT and variation are milliseconds. cwnd is in segments. Retransmit displays vary with kernel and state.

**Memory** — Time, segment size, window, retries.


#### Q16 — Which process owns the listener on port 8080?

Filter the local endpoint and check the PID and bind address.


~~~bash
sudo lsof -iTCP:8080 -sTCP:LISTEN
sudo ss -ltnp 'sport = :8080'
~~~

**Illustrative Ubuntu output**

~~~text
python3 2460 user 3u IPv4 27642 0t0 TCP localhost:http-alt (LISTEN)
LISTEN 0 128 127.0.0.1:8080 0.0.0.0:* users:(("python3",pid=2460,fd=3))
~~~


lsof -iTCP selects TCP and the port, -sTCP selects TCP state. ss -ltnp shows TCP listener, numeric port and process. sport matches local port.

**Memory** — Check the bind and the owner.


#### Q17 — What TCP states should you know in an interview?

LISTEN awaits SYN. SYN-SENT and SYN-RECV mark a handshake in progress. ESTABLISHED means connected. FIN-WAIT-1/2 and CLOSING concern local close. CLOSE-WAIT awaits local close after peer FIN. LAST-ACK awaits ACK to local FIN. TIME-WAIT absorbs delayed segments after active close.


~~~bash
ss -tan
~~~

**Illustrative Ubuntu output**

~~~text
LISTEN 0 128 127.0.0.1:8080 0.0.0.0:*
TIME-WAIT 0 0 127.0.0.1:48126 127.0.0.1:8080
~~~


-t TCP, -a all states, -n numeric.

**Memory** — SYN opens. FIN closes. TIME-WAIT protects reuse.


~~~text
Client ── SYN ─────► Server
Client ◄─ SYN,ACK ── Server
Client ── ACK ─────► Server
~~~


#### Q18 — What does a growing CLOSE-WAIT count indicate?

The peer sent FIN and the local process has yet to close its socket. Persistent growth points toward application lifecycle or blocked-worker investigation.


~~~bash
ss -tan state close-wait
~~~

**Illustrative Ubuntu output**

~~~text
1 0 192.168.1.100:48902 192.168.1.10:443
~~~


-t TCP, -a all, -n numeric. The state filter selects sockets awaiting local close.

**Memory** — Peer closed. Local app must close.


#### Q19 — How do you check host-wide TCP counters?

Track deltas for retransmits, resets and failed attempts and compare against traffic volume.


~~~bash
nstat -az
netstat -s
ss -s
~~~

**Illustrative Ubuntu output**

~~~text
TcpRetransSegs 23 0.0
23 segments retransmitted
TCP: 12 (estab 3, closed 4, orphaned 0, timewait 4)
~~~


nstat -a prints absolute counters and -z includes zeroes. netstat and ss -s show protocol and socket summaries respectively.

**Memory** — Socket detail with ss -i. Host totals with nstat.


#### Q20 — How do connection refused and connection timed out differ?

A refusal usually follows a TCP RST from a host or active reject. A timeout means setup did not complete before the deadline. Trace both directions before assigning fault.


~~~bash
nc -vz -w 2 127.0.0.1 8081
~~~

**Illustrative Ubuntu output**

~~~text
nc: connect to 127.0.0.1 port 8081 (tcp) failed: Connection refused
~~~


-v verbose, -z connect probe without application data, -w sets timeout seconds. Example assumes no listener.

**Memory** — Refused = reply. Timeout = incomplete.


~~~text
Refused: Client ─ SYN → Peer ─ RST → Client
Timeout: Client ─ SYN → ?   (no usable answer)
~~~


### Packet capture


#### Q21 — How do you capture TCP SYNs?

Match packets with the SYN bit set. This also includes SYN-ACK. For initial SYN only, require the ACK bit to be clear as well.


~~~bash
sudo tcpdump -i ens33 -nn -c 5 'tcp[tcpflags] & tcp-syn != 0'
~~~

**Illustrative Ubuntu output**

~~~text
IP 192.168.1.100.52412 > 192.168.1.10.22: Flags [S], length 0
~~~


-i interface, -nn numeric addresses and ports, -c limit. The byte-offset filter is primarily for IPv4 TCP.

**Memory** — SYN opens.


#### Q22 — How do you capture TCP RSTs?

Match the RST bit. Compare where the RST first appears at authorized capture points.


~~~bash
sudo tcpdump -i ens33 -nn -c 5 'tcp[tcpflags] & tcp-rst != 0'
~~~

**Illustrative Ubuntu output**

~~~text
IP 192.168.1.10.8081 > 192.168.1.100.52413: Flags [R.], length 0
~~~


-i interface, -nn numeric addresses and ports, -c packet count. [R.] represents RST and ACK.

**Memory** — Reset is an active signal.


#### Q23 — How do you find TCP retransmissions in a capture?

Use Wireshark's analysis heuristic. Capture loss, reordering and incomplete visibility can affect classification.


~~~bash
tshark -r capture.pcap -Y 'tcp.analysis.retransmission'
~~~

**Illustrative Ubuntu output**

~~~text
17 1.021 192.168.1.100 → 192.168.1.10 TCP [TCP Retransmission]
~~~


-r reads saved packets. -Y applies a display filter after dissection.

**Memory** — Read, dissect, filter.


#### Q24 — How do capture and display filters differ?

A BPF capture filter selects packets to record. A Wireshark display filter selects dissected packets to show.


~~~bash
sudo tshark -i ens33 -c 4 -f 'tcp port 179'
tshark -r capture.pcap -Y 'tcp.port == 179'
~~~

**Illustrative Ubuntu output**

~~~text
Capturing on 'ens33'
12 0.423 192.168.1.100 → 192.168.1.10 BGP OPEN Message
~~~


-i interface, -c count, -f BPF capture filter, -r read file, -Y display expression. Lines depend on observed packets.

**Memory** — -f filters capture. -Y filters view.


#### Q25 — Why might a local capture report bad TCP checksums?

Outbound packets can be captured before TX checksum offload fills the checksum. Validate on the receiving endpoint or wire before concluding corruption.


~~~bash
ethtool -k ens33 | grep checksum
~~~

**Illustrative Ubuntu output**

~~~text
tx-checksumming: on
~~~


-k displays offload state. grep selects checksum lines. Leave offloads enabled on production systems unless a coordinated change requires it.

**Memory** — Capture before NIC = checksum may be unfinished.


### MTU and MSS


#### Q26 — How do you check interface MTU?

Read the interface's maximum layer-3 packet size. Path MTU is limited by the smallest supported MTU along the effective path.


~~~bash
ip link show dev ens33
~~~

**Illustrative Ubuntu output**

~~~text
2: ens33: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP
~~~


dev selects one device. mtu is in bytes.

**Memory** — Local MTU is one link. Path MTU is end-to-end.


#### Q27 — How do you test a 1500-byte IPv4 path MTU?

Send an IPv4 echo with 1472 data bytes, plus 8 ICMP and 20 IPv4 header bytes. A reply is evidence for that exchange and path. A blocked echo is inconclusive.


~~~bash
ping -4 -M do -s 1472 -c 4 192.168.1.10
~~~

**Illustrative Ubuntu output**

~~~text
1480 bytes from 192.168.1.10: icmp_seq=1 ttl=64 time=0.54 ms
~~~


-4 IPv4, -M do prohibits local fragmentation and honors PMTU, -s payload bytes, -c count. Reply line includes payload and ICMP header.

**Memory** — IPv4 ping data = MTU − 28.


~~~text
[IPv4 20 B][ICMP 8 B][Data 1472 B] = 1500 B
~~~


#### Q28 — How do you test jumbo frames?

Test a known lab peer across the intended path. For 9000 IP MTU, use 8972 bytes of IPv4 echo data. Compare a smaller control probe.


~~~bash
ping -4 -M do -s 8972 -c 4 192.168.1.10
~~~

**Illustrative Ubuntu output**

~~~text
8980 bytes from 192.168.1.10: icmp_seq=1 ttl=64 time=0.64 ms
~~~


-4 IPv4, -M do prevents fragmentation, -s data bytes, -c probe count. message too long can indicate local or learned PMTU.

**Memory** — 9000 − 28 = 8972.


#### Q29 — How do you discover path MTU?

Use tracepath as an estimate for the probed route. ICMP filtering and ECMP can make results incomplete or path-specific.


~~~bash
tracepath 192.168.1.10
~~~

**Illustrative Ubuntu output**

~~~text
1?: [LOCALHOST] pmtu 1500
1: 192.168.1.10 0.332ms reached
Resume: pmtu 1500 hops 1 back 1
~~~


The destination is positional. pmtu reports the inferred path limit.

**Memory** — Probe locally, then along the path.


### Host and service diagnostics


#### Q30 — Which commands separate CPU, RAM, disk and network bottlenecks?

Start with load, available RAM, filesystem free blocks/inodes and per-interface trends. Sample before blaming the network.


~~~bash
top -b -n 1
free -h
df -h
du -sh /var/log
vmstat 1 2
iostat -xz 1 2
mpstat -P ALL 1 1
sar -n DEV 1 1
sar -n TCP,ETCP 1 1
~~~

**Illustrative Ubuntu output**

~~~text
%Cpu(s): 9.1 us, 2.0 sy, 88.9 id
Mem: 7.7Gi total, 5.4Gi available
/dev/sda2 40G 18G 20G 48% /
324M /var/log
r 1 b 0 wa 0
sda r/s 8.00 await near 1 ms
all %idle 89.00
ens33 rxkB/s 32.50
retrans/s 0.00
~~~


top -b batch, -n count. -h human readable, du -s summary. vmstat interval/count. iostat -x extended and -z skips idle devices. mpstat -P ALL shows individual CPUs. sar -n chooses network report.

**Memory** — CPU busy, RAM available, disk latency, traffic rate.


#### Q31 — What is Linux load average?

It counts runnable tasks and tasks in uninterruptible sleep, averaged over 1, 5 and 15 minutes. Compare to CPU count and inspect I/O wait.


~~~bash
uptime
nproc
~~~

**Illustrative Ubuntu output**

~~~text
load average: 2.10, 1.80, 1.50
4
~~~


uptime gives three rolling windows. nproc reports available processing units for the current process.

**Memory** — 1/5/15. Running plus uninterruptible.


#### Q32 — How do you find CPU-heavy processes?

Sort a process snapshot, then corroborate with live samples. ps %CPU is measured over process lifetime.


~~~bash
ps aux --sort=-%cpu | head -n 10
~~~

**Illustrative Ubuntu output**

~~~text
USER PID %CPU %MEM ... COMMAND
svc 2460 82.4 2.1 ... python3 worker.py
~~~


a includes processes from other users with a terminal, x includes those without a terminal, u selects user format. --sort=-%cpu descends. head -n 10 includes the header.

**Memory** — Minus sort means largest first.


#### Q33 — How do you find memory-heavy processes?

Sort by resident usage and inspect RSS and workload context. Shared memory can make totals misleading.


~~~bash
ps aux --sort=-%mem | head -n 10
~~~

**Illustrative Ubuntu output**

~~~text
USER PID %CPU %MEM ... RSS ... COMMAND
svc 2460 4.0 31.1 ... 2500000 ... java
~~~


aux selects inclusive user-format listing. --sort=-%mem descends. RSS is resident memory in KiB in this output.

**Memory** — RSS is resident. VSZ is virtual.


#### Q34 — How do SIGTERM and SIGKILL differ?

TERM requests shutdown and can be handled. KILL cannot be caught and skips application cleanup. Only signal your own test PID in practice.


~~~bash
sleep 120 & pid=$!
kill -TERM "$pid"
wait "$pid"; echo "$?"
~~~

**Illustrative Ubuntu output**

~~~text
[1] 2460
143
~~~


$! is the most recent background PID. -TERM sends signal 15. Bash wait reports 128+15. -KILL sends signal 9.

**Memory** — 15 asks. 9 forces.


#### Q35 — How do you check running services?

Check service state and logs. A service marked active can still be unhealthy at the application layer.


~~~bash
systemctl list-units --type=service --state=running
systemctl status ssh
~~~

**Illustrative Ubuntu output**

~~~text
ssh.service loaded active running OpenBSD Secure Shell server
Active: active (running)
~~~


--type picks services and --state filters running units. status gives runtime detail. SSH may be missing or socket-activated.

**Memory** — Active is a state. Probe the service.


#### Q36 — What is the difference between starting and enabling a service?

Start affects the current session. Enable configures activation through unit targets, commonly at boot. Stop and disable reverse the respective actions.


~~~bash
systemctl is-active ssh
systemctl is-enabled ssh
~~~

**Illustrative Ubuntu output**

~~~text
active
enabled
~~~


is-active checks runtime and is-enabled checks installation state. enable --now both enables and starts. Restarting SSH affects access, so practice from console.

**Memory** — Start now. Enable later.


### Journals and event correlation


#### Q37 — How do you check system logs?

Use the journal and scope by boot, severity and time.


~~~bash
journalctl -xe
journalctl -b
journalctl -p err
~~~

**Illustrative Ubuntu output**

~~~text
Dec 05 09:10:12 vm kernel: ens33: Link is Down
~~~


-x adds catalog explanations if available, -e jumps to end in pager, -b current boot, -p err errors and higher severity.

**Memory** — Boot, priority, time.


#### Q38 — How do you check SSH logs?

Filter the journal to the SSH unit. Authentication failures and network timeouts leave different evidence.


~~~bash
sudo journalctl -u ssh -n 10 --no-pager
~~~

**Illustrative Ubuntu output**

~~~text
Dec 05 09:12:10 vm sshd[2001]: Accepted publickey for labuser from 192.168.1.10 port 52201 ssh2
~~~


-u selects unit, -n limits entries, --no-pager prints directly. Logs may contain identifiers.

**Memory** — u means unit.


#### Q39 — How do you follow logs as they arrive?

Follow the journal. On a host with a syslog file, follow it by pathname across rotation. Stop with Ctrl+C.


~~~bash
journalctl -f
tail -F /var/log/syslog
~~~

**Illustrative Ubuntu output**

~~~text
Dec 05 09:13:10 vm systemd[1]: Started Example Service.
~~~


journalctl -f follows entries. tail -F follows by name and retries. /var/log/syslog may be absent.

**Memory** — f follows. Capital F survives rotation.


#### Q40 — How do you look for kernel NIC or firmware errors?

Read kernel messages and correlate interface and driver events with counters.


~~~bash
sudo dmesg -T | grep -Ei 'eth|link|firmware|nic|error'
~~~

**Illustrative Ubuntu output**

~~~text
[Sat Dec 5 09:14:20 2026] e1000e: ens33 NIC Link is Down
~~~


-T renders human timestamps, which can drift after suspend. grep -E uses alternation and -i ignores case.

**Memory** — Driver evidence comes from kernel logs.


#### Q41 — How do you filter logs to the past 30 minutes?

Use a relative time window and compare with the time of the incident.


~~~bash
journalctl --since '30 minutes ago' --no-pager
~~~

**Illustrative Ubuntu output**

~~~text
Dec 05 09:20:45 vm systemd-networkd[543]: ens33: Gained carrier
~~~


--since sets the lower time bound. No matching entries is possible. --no-pager prints direct.

**Memory** — Bound the window first.


#### Q42 — How do you investigate an interface flap?

Correlate live link events, kernel logs, NIC counter deltas and switch/routing events. Rotate only one physical component at a time in a maintenance window.


~~~bash
ip monitor link
sudo journalctl -k --since '1 hour ago'
~~~

**Illustrative Ubuntu output**

~~~text
2: ens33: <NO-CARRIER,BROADCAST,MULTICAST,UP> state DOWN
Dec 05 09:14:20 vm kernel: ens33 NIC Link is Down
~~~


monitor link subscribes to link changes. -k selects kernel records, --since bounds time.

**Memory** — Timeline first. Then optics, cable, switch, driver.


### Shell and BGP log parsing


#### Q43 — How do you extract established BGP rows from the practice fixture?

Compare field 3 with the full state string, which avoids matching the same word in unrelated columns.


~~~bash
awk '$3 == "Established"' bgp.log
~~~

**Illustrative Ubuntu output**

~~~text
R1 10.0.0.1 Established
R4 10.0.0.4 Established
R6 10.0.0.6 Established
~~~


awk defaults to whitespace fields and prints a whole matching record if no action is given. grep 'Established' also works on this simple fixture.

**Memory** — State is field three.


#### Q44 — How do you extract peers outside Established?

Select peers with a valid row shape whose state differs from Established. Idle or Active can be transient.


~~~bash
awk 'NF == 3 && $3 != "Established"' bgp.log
~~~

**Illustrative Ubuntu output**

~~~text
R2 10.0.0.2 Active
R3 10.0.0.3 Idle
R5 10.0.0.5 Active
~~~


NF is field count. grep -v 'Established' inverts the match but also accepts unrelated lines.

**Memory** — Filter row shape, then state.


#### Q45 — How do you print only the IPs of non-established neighbors?

Filter on column three and print column two.


~~~bash
awk '$3 != "Established" {print $2}' bgp.log
~~~

**Illustrative Ubuntu output**

~~~text
10.0.0.2
10.0.0.3
10.0.0.5
~~~


$3 is state, $2 is IP. The quoted expression protects dollar signs from Bash.

**Memory** — Filter on field three. Print field two.


#### Q46 — How do you count non-established peers?

Count nonmatching lines in the three-column practice fixture.


~~~bash
grep -vc 'Established' bgp.log
~~~

**Illustrative Ubuntu output**

~~~text
3
~~~


-v inverts the match, -c counts matching lines. This shorthand assumes a clean fixture.

**Memory** — v inverts. c counts.


#### Q47 — How do you count BGP peers by state?

Extract the state column, group equal lines, and count each group.


~~~bash
awk '{print $3}' bgp.log | sort | uniq -c
~~~

**Illustrative Ubuntu output**

~~~text
2 Active
3 Established
1 Idle
~~~


awk prints field three, sort makes duplicates adjacent, uniq -c counts runs.

**Memory** — Extract, sort, count.


#### Q48 — How do you replace Active with Down in displayed text?

Use a streaming substitution. Keep the original log intact for evidence.


~~~bash
sed 's/Active/Down/g' bgp.log
~~~

**Illustrative Ubuntu output**

~~~text
R2 10.0.0.2 Down
R5 10.0.0.5 Down
~~~


s substitutes, / separates the expression, g replaces all matches per line. Shown output is an excerpt.

**Memory** — sed edits a stream unless asked to edit a file.


#### Q49 — How do you extract IPv4-shaped strings with grep?

Match dotted groups, then validate octet ranges with an IP parser if correctness matters.


~~~bash
grep -Eo '([0-9]{1,3}\.){3}[0-9]{1,3}' bgp.log
~~~

**Illustrative Ubuntu output**

~~~text
10.0.0.1
10.0.0.2
10.0.0.3
~~~


-E enables extended regex and -o prints only matches. Output excerpt shows first three. The pattern also permits invalid octet values.

**Memory** — Regex finds shapes. A parser validates addresses.


#### Q50 — How do you save output while seeing it?

Use tee to copy its input to stdout and a file.


~~~bash
ip route | tee routes.txt
~~~

**Illustrative Ubuntu output**

~~~text
default via 192.168.1.1 dev ens33
~~~


The pipe feeds stdout to tee. tee overwrites by default, and -a appends.

**Memory** — A T splits a stream.


#### Q51 — What do >, >>, 2>, 2>&1 and | do?

Overwrite stdout, append stdout, redirect stderr, copy stdout's current destination to stderr, and pipe stdout to the next command. Order matters.


~~~bash
printf 'up\n' > lab-status.txt
printf 'down\n' >> lab-status.txt
grep down lab-status.txt | wc -l
~~~

**Illustrative Ubuntu output**

~~~text
(first two commands are silent)
1
~~~


> truncates first. >> appends. wc -l counts lines. For combined logs use >out 2>&1. Use a fresh scratch directory.

**Memory** — 1 is stdout. 2 is stderr. Pipe connects programs.


#### Q52 — How do you script bounded ping tests for several devices?

Loop over approved endpoints and branch on the program exit status. A failure means no successful echo within the test.


~~~bash
for host in 127.0.0.1 192.168.1.10; do
  if ping -c 1 -W 2 "$host" >/dev/null 2>&1; then
    printf '%s replied\n' "$host"
  else
    printf '%s no ICMP reply\n' "$host"
  fi
done
~~~

**Illustrative Ubuntu output**

~~~text
127.0.0.1 replied
192.168.1.10 no ICMP reply
~~~


-c sends one probe, -W sets reply timeout in seconds, redirection suppresses stdout and stderr. Save to a script and run with bash.

**Memory** — Quote targets, bound waits, check status.


#### Q53 — How do you script TCP checks for a short list of service ports?

Use a bounded connect to a known lab host. Success verifies TCP setup. Use a protocol-specific probe for app health.


~~~bash
for port in 8080 8081; do
  if nc -z -w 2 127.0.0.1 "$port"; then
    printf '%s open\n' "$port"
  else
    printf '%s connect failed\n' "$port"
  fi
done
~~~

**Illustrative Ubuntu output**

~~~text
8080 open
8081 connect failed
~~~


-z probes without transferring application data. -w limits timeout. The lab server must listen on 8080.

**Memory** — Socket connects first. Application replies next.


#### Q54 — What does an exit code tell you?

Zero usually means success. Interpret nonzero values using the tool's documentation. Capture $? immediately after the command.


~~~bash
ping -c 1 127.0.0.1
printf '%s\n' "$?"
~~~

**Illustrative Ubuntu output**

~~~text
1 packets transmitted, 1 received, 0% packet loss
0
~~~


-c limits the probe count. $? expands to the preceding pipeline status, normally its last command unless pipefail is enabled.

**Memory** — Read $? before another command overwrites it.


#### Q55 — When do you use Bash versus Python?

Bash fits small command pipelines and glue. Python supports larger workflows with structured data, APIs, testable functions, bounded concurrency and explicit error handling.


For fleet changes, validate input, report per-device results, retry only safe operations and keep a read-only precheck.

**Memory** — Bash composes tools. Python models data.


### JSON, SSH and automation


#### P01 — How do you inspect Linux interfaces as JSON?

Request structured interface data and extract fields with jq.


~~~bash
ip -j -br address show | jq -r '.[].ifname'
~~~

**Illustrative Ubuntu output**

~~~text
lo
ens33
~~~


ip -j requests JSON and -br a brief format. jq -r emits strings without quotes, .[] iterates array elements.

**Memory** — Ask the tool for structure first.


#### P02 — How do you filter JSON for peers outside Established?

Select peer records by state and print only their addresses. Use jq -e or explicit counts when a pipeline must signal a condition.


~~~bash
printf '%s\n' '[{"ip":"10.0.0.1","state":"Established"},{"ip":"10.0.0.2","state":"Active"}]' | jq -r '.[] | select(.state != "Established") | .ip'
~~~

**Illustrative Ubuntu output**

~~~text
10.0.0.2
~~~


-r emits raw strings. select retains items meeting the predicate. .ip extracts the field.

**Memory** — Iterate, select, project.


#### P03 — How do you distinguish stages of an SSH connection failure?

Identify TCP connection, key exchange, host-key verification and user authentication in order. Verify host identity before accepting a new key.


~~~bash
ssh -v -o ConnectTimeout=3 labuser@192.168.1.10
~~~

**Illustrative Ubuntu output**

~~~text
debug1: Connection established.
debug1: Authenticating to 192.168.1.10:22 as 'labuser'
~~~


-v adds diagnostic messages. -o passes a configuration setting, and ConnectTimeout bounds connect and initial handshake time.

**Memory** — Transport, identity, authentication.


#### P04 — How do you upload a file securely?

Use SCP or SFTP over authenticated SSH. Confirm the remote path, access and host fingerprint.


~~~bash
scp -P 22 ./routes.txt labuser@192.168.1.10:/tmp/routes.txt
sftp -P 22 labuser@192.168.1.10
~~~

**Illustrative Ubuntu output**

~~~text
routes.txt 100% 73 18.0KB/s 00:00
Connected to 192.168.1.10.
sftp>
~~~


-P is port for scp and sftp. ssh uses lowercase -p. Use synthetic lab files.

**Memory** — Copy uses capital P.


#### P05 — How do you sync files defensively with rsync?

Preview the file list with a dry run. A trailing slash copies contents. Check the destination path and avoid unintended overwrites.


~~~bash
rsync -avn ./lab/ labuser@192.168.1.10:/tmp/lab/
~~~

**Illustrative Ubuntu output**

~~~text
sending incremental file list
routes.txt
(DRY RUN)
~~~


-a archive mode preserves common metadata, -v verbose, -n dry run.

**Memory** — Preview before publishing.


### Namespaces, Linux kernel and route policy


#### P06 — What is a Linux network namespace?

It provides separate interfaces, routes, neighbor tables, sockets and filtering state. Namespaces are useful for isolated topologies on one Linux machine.


~~~bash
sudo ip netns list
sudo ip netns exec nrb-a ip -br addr
~~~

**Illustrative Ubuntu output**

~~~text
nrb-a
lo UNKNOWN 127.0.0.1/8
v-a UP 198.18.0.1/30
~~~


list enumerates named namespaces. exec runs the command in one namespace. -br prints a short summary. Requires the namespace lab.

**Memory** — Same kernel, separate network stack.


#### P07 — How does a veth pair work?

A frame sent through one end arrives at the peer. Move the ends into different namespaces to create a private virtual cable.


~~~bash
sudo ip -n nrb-a -d link show v-a
~~~

**Illustrative Ubuntu output**

~~~text
3: v-a@if4: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500
    veth
~~~


-n selects namespace, -d shows detail. @if4 refers to the peer's interface index.

**Memory** — Veth comes in pairs.


~~~text
nrb-a [v-a .1] ══ virtual cable ══ [.2 v-b] nrb-b
~~~


#### P08 — How do you prove connectivity across two namespaces?

Print addresses and routes in each namespace, then ping the peer. A successful echo checks both directions.


~~~bash
sudo ip -n nrb-a route show
sudo ip netns exec nrb-a ping -c 2 198.18.0.2
~~~

**Illustrative Ubuntu output**

~~~text
198.18.0.0/30 dev v-a proto kernel scope link src 198.18.0.1
2 packets transmitted, 2 received, 0% packet loss
~~~


-n selects namespace. exec starts ping there. -c sends two probes.

**Memory** — Same subnet still needs link and neighbor resolution.


#### P09 — What happens to a packet inside the Linux network stack?

Local output goes from socket through routing and relevant Netfilter hooks to qdisc and NIC. Input goes through NIC/driver, receive processing and route decision to local input or forwarding. Hooks apply at several points.


For a local listener, identify the bind, route, firewall, link, then compare packet evidence on each end.

**Memory** — Socket, route, policy, queue, NIC.


~~~text
TX  App → Socket → Route → OUTPUT/POSTROUTING → qdisc → NIC
RX  NIC → PREROUTING → decision → INPUT → Socket
                               └→ FORWARD → POSTROUTING
~~~


#### P10 — How do you inspect Linux forwarding without changing it?

Read the IPv4 and IPv6 forwarding settings. A router also needs routes, forwarding policy and a return path.


~~~bash
sysctl net.ipv4.ip_forward net.ipv6.conf.all.forwarding
~~~

**Illustrative Ubuntu output**

~~~text
net.ipv4.ip_forward = 0
net.ipv6.conf.all.forwarding = 0
~~~


Named keys are read with no -w option. 1 enables forwarding in the relevant scope.

**Memory** — Routing table chooses. Forwarding permits.


#### P11 — What is reverse-path filtering?

Linux can validate IPv4 source reachability. Strict mode requires the preferred reverse path to use the incoming interface. Loose mode accepts reachability through any interface. Check asymmetry before changing settings.


~~~bash
sysctl net.ipv4.conf.all.rp_filter net.ipv4.conf.ens33.rp_filter
~~~

**Illustrative Ubuntu output**

~~~text
net.ipv4.conf.all.rp_filter = 0
net.ipv4.conf.ens33.rp_filter = 1
~~~


0 off, 1 strict, 2 loose. The effective setting uses the maximum of all and interface values. Read-only command.

**Memory** — Reverse path checks the source.


#### P12 — How do you diagnose policy-based routing?

Inspect the routing policy database and the table referenced by the matching rule. Reproduce the lookup with the actual source, mark, or input context as appropriate.


~~~bash
ip rule show
ip route show table 100
ip route get 192.0.2.10 from 192.168.1.100
~~~

**Illustrative Ubuntu output**

~~~text
100: from 192.168.1.100 lookup 100
default via 192.168.1.254 dev ens33
192.0.2.10 from 192.168.1.100 via 192.168.1.254 dev ens33 table 100
~~~


table picks a table. from supplies a source for lookup. A matching rule can fall through when its table cannot resolve a route.

**Memory** — Policy first. Route second.


#### P13 — How do you inspect nftables and iptables rules and counters?

Read the active rules and identify the packet hook, priority, matching rule, verdict and counter. iptables may use the nftables backend.


~~~bash
sudo nft list ruleset
sudo iptables -L -n -v
~~~

**Illustrative Ubuntu output**

~~~text
type filter hook input priority filter; policy drop;
Chain INPUT (policy DROP 0 packets, 0 bytes)
~~~


nft list ruleset reads tables and chains. iptables -L lists chains, -n numeric, -v adds counters and details. Compare with cloud and switch policy separately.

**Memory** — Hook → chain → rule → verdict.


#### P14 — How do you tell whether a packet is local input, forwarded or local output?

A packet addressed to the host goes to INPUT. Transit uses FORWARD. Locally created traffic uses OUTPUT. Return packets can follow a different path.


~~~bash
sudo nft -a list ruleset
~~~

**Illustrative Ubuntu output**

~~~text
chain forward { type filter hook forward priority filter; policy accept; } # handle 3
~~~


-a displays rule/object handles where supported. Listing alone does not prove a packet matched.

**Memory** — To me, through me, from me.


### Performance and traffic control


#### P15 — How do you measure TCP throughput with iperf3?

Run an authorized lab server and connect from the peer. Compare sender and receiver rates and retransmits.


~~~bash
iperf3 -s -B 198.18.0.2
iperf3 -c 198.18.0.2 -t 5
~~~

**Illustrative Ubuntu output**

~~~text
Server listening on 5201
[  5] 0.00-5.00 sec 556 MBytes 933 Mbits/sec 0 sender
~~~


-s server, -B binds a local address, -c client, -t seconds. Run in different terminals/namespaces. Results on veth are CPU-dependent.

**Memory** — Server listens. Client drives.


#### P16 — How do you test reverse, parallel and UDP throughput?

Reverse measures server-to-client traffic, parallel TCP helps identify single-flow limits, and bounded UDP measures loss and jitter at a set offered rate.


~~~bash
iperf3 -c 198.18.0.2 -R -P 2 -t 5
iperf3 -c 198.18.0.2 -u -b 10M -t 5
~~~

**Illustrative Ubuntu output**

~~~text
[SUM] 0.00-5.00 sec 580 MBytes 973 Mbits/sec receiver
0.045 ms 0/4251 (0%) receiver
~~~


-R reverse, -P stream count, -t duration, -u UDP, -b target bitrate. Use a lab or agreed test window.

**Memory** — R reverses. P parallels. UDP reports loss and jitter.


#### P17 — How do you simulate latency and loss without affecting the host network?

Add netem to a test namespace's veth. It affects egress on that device. Remove it after comparing baseline and impaired results.


~~~bash
sudo ip netns exec nrb-a tc qdisc add dev v-a root netem delay 40ms loss 5%
sudo ip netns exec nrb-a tc qdisc show dev v-a
sudo ip netns exec nrb-a tc qdisc del dev v-a root
~~~

**Illustrative Ubuntu output**

~~~text
(add is normally silent)
qdisc netem 8001: root limit 1000 delay 40ms loss 5%
(delete is normally silent)
~~~


qdisc is queuing discipline. root attaches at egress. delay and loss set impairment. Run only on disposable veth.

**Memory** — Netem changes egress. Impair forward and reverse separately.


#### P18 — How do you interpret traceroute or MTR loss?

Compare end-to-end behavior. A hop can rate-limit diagnostic replies while forwarding normally. Loss persisting to the destination merits correlation with other evidence.


~~~bash
mtr -n -r -c 5 192.168.1.10
traceroute -n 192.168.1.10
~~~

**Illustrative Ubuntu output**

~~~text
1. 192.168.1.1 20.0% 5
2. 192.168.1.10 0.0% 5
1 192.168.1.1 0.552 ms
~~~


mtr -n numeric, -r report, -c cycles. traceroute -n avoids DNS. Shown MTR is an excerpt.

**Memory** — Intermediate silence can coexist with healthy forwarding.


### FRRouting and interview diagnostics


#### P19 — How do you check BGP peers in FRRouting?

Check state, uptime and prefix counts. Established sessions can still exchange zero usable prefixes because of policy or address-family configuration.


~~~bash
sudo vtysh -c 'show bgp ipv4 unicast summary'
~~~

**Illustrative Ubuntu output**

~~~text
Neighbor V AS Up/Down State/PfxRcd PfxSnt
198.18.0.2 4 65002 00:02:03 1 1
~~~


-c executes a single CLI command. Numeric State/PfxRcd indicates an established session and accepted prefixes. FRR must be installed and running.

**Memory** — Session first. Prefixes second.


#### P20 — What do BGP Idle, Connect, Active and Established tell you?

Idle waits for initiation. Connect and Active indicate transport setup or retry. OpenSent/OpenConfirm negotiate BGP. Established can exchange updates. Check TCP 179, source, peer AS and policy with authorized diagnostics.


~~~bash
sudo vtysh -c 'show bgp neighbors 198.18.0.2'
~~~

**Illustrative Ubuntu output**

~~~text
BGP state = Active
~~~


-c runs the quoted show command. Check peer/source and logs before assuming a particular reason for Active.

**Memory** — TCP first, OPEN next, updates last.


#### P21 — How do you check an OSPF adjacency in FRRouting?

Check neighbor state, interface, area and network type. Check hello/dead timers, authentication, MTU and passive-interface configuration for a stuck adjacency.


~~~bash
sudo vtysh -c 'show ip ospf neighbor'
~~~

**Illustrative Ubuntu output**

~~~text
Neighbor ID Pri State Dead Time Address Interface
2.2.2.2 1 Full/DROther 36.2s 198.18.0.2 v-a:198.18.0.1
~~~


-c selects a read-only FRR CLI command. On broadcast segments, 2-Way between two DROthers can be expected.

**Memory** — Hello, two-way, database exchange, full.


#### P22 — How do you tell whether an FRR route reached Linux?

Compare the protocol database, FRR RIB and Linux FIB. A route can lose selection or fail installation because its next hop cannot be resolved.


~~~bash
sudo vtysh -c 'show ip route 203.0.113.0/24'
ip route get 203.0.113.2
~~~

**Illustrative Ubuntu output**

~~~text
B>* 203.0.113.0/24 [20/0] via 198.18.0.2, v-a
203.0.113.2 via 198.18.0.2 dev v-a src 198.18.0.1
~~~


-c runs an FRR query. B is BGP, > selected, * FIB. ip route get checks the kernel result.

**Memory** — Protocol database → RIB → FIB.


#### P23 — What is your first-pass troubleshooting order for an unreachable server?

Confirm scope, direction, time and last change. Verify address, route, neighbor, link and socket. Compare captures before and after boundaries. Check return routing and change one variable at a time.


~~~bash
ip -br addr
ip route get 192.168.1.10
ip neigh show
ss -ltn
~~~

**Illustrative Ubuntu output**

~~~text
ens33 UP 192.168.1.100/24
192.168.1.10 dev ens33 src 192.168.1.100
192.168.1.10 dev ens33 lladdr 52:54:00:12:34:57 REACHABLE
LISTEN 0 128 127.0.0.1:8080 0.0.0.0:*
~~~


-br compact, get performs route lookup, neigh shows ARP/NDP, ss -ltn shows numeric TCP listeners. Inspect the listener on the serving endpoint.

**Memory** — Scope, link, path, port, app.


#### P24 — What if a host can ping an IP but names fail?

Check NSS resolution and resolver configuration. Compare with a direct DNS query, then inspect search domains, split DNS, response codes and DNS path.


~~~bash
getent ahostsv4 peer.lab.example
resolvectl status
dig @192.168.1.53 peer.lab.example A +short
~~~

**Illustrative Ubuntu output**

~~~text
192.168.1.10 STREAM peer.lab.example
DNS Servers: 192.168.1.53
192.168.1.10
~~~


getent follows NSS. @ selects a resolver, A asks for IPv4, +short prints concise answers. resolvectl shows configured DNS per link.

**Memory** — IP works? Follow the name.


#### P25 — What if small requests work but large transfers stall?

Suspect a PMTU black hole or an application/resource bottleneck. Compare small and large DF probes and look for retransmits or ICMP fragmentation-needed/IPv6 Packet Too Big.


~~~bash
ping -4 -M do -c 2 -s 1472 192.168.1.10
ss -tin
~~~

**Illustrative Ubuntu output**

~~~text
ping: local error: message too long, mtu=1400
rtt:8.4/1.2 mss:1360 retrans:0/4
~~~


-4 IPv4, -M do honors PMTU and avoids fragmentation, -c count, -s payload. ss -tin shows numeric TCP internals. Compare an allowed smaller control probe.

**Memory** — Small passes, big stalls: check PMTU.


#### P26 — What if a NIC is up but the default gateway is unreachable?

Verify prefix and next hop, then compare neighbor resolution, VLAN membership and port state. Look for an ARP request and reply at authorized points.


~~~bash
ip route get 192.168.1.1
ip neigh show to 192.168.1.1
sudo tcpdump -i ens33 -nn -c 4 arp
~~~

**Illustrative Ubuntu output**

~~~text
192.168.1.1 dev ens33 src 192.168.1.100
192.168.1.1 dev ens33 FAILED
ARP, Request who-has 192.168.1.1 tell 192.168.1.100, length 28
~~~


to filters neighbor entries. tcpdump -i interface, -nn numeric, -c count, arp protocol filter.

**Memory** — Route chosen but no MAC? Chase Layer 2.


#### P27 — What if SSH connects but an HTTPS request fails?

Test the exact service and destination. A TCP handshake is separate from TLS identity, TLS negotiation and HTTP status. Inspect errors by phase.


~~~bash
curl -v --connect-timeout 3 --max-time 8 https://example.com/
~~~

**Illustrative Ubuntu output**

~~~text
* Connected to example.com (...) port 443
* SSL certificate verify ok.
< HTTP/2 200
~~~


-v displays phase detail. --connect-timeout bounds connection establishment, --max-time caps the whole request. Use your service URL in practice and preserve TLS verification.

**Memory** — TCP, TLS, HTTP.


#### P28 — What if traffic loss affects only some flows?

Compare flow tuples, ECMP/LAG members, link counters and packet captures with consistent timestamps. A single flow can hash onto one failing member.


~~~bash
ip route get 192.0.2.10 ipproto tcp sport 41000 dport 443
ip -s link show dev ens33
~~~

**Illustrative Ubuntu output**

~~~text
192.0.2.10 via 192.168.1.1 dev ens33 src 192.168.1.100
RX: bytes packets errors dropped missed mcast
~~~


ipproto/sport/dport add flow context for lookup where supported. -s adds stats. Host lookup cannot reveal every downstream ECMP decision.

**Memory** — Hash by flow. Compare members.


#### P29 — What if a server looks slow but link counters are clean?

Check CPU saturation, runnable/blocked tasks, memory availability, disk wait and application queues. Then compare TCP RTT and retransmissions.


~~~bash
vmstat 1 2
ss -tin
~~~

**Illustrative Ubuntu output**

~~~text
r b ... us sy id wa
8 0 ... 86 10 4 0
rtt:0.8/0.2 retrans:0/0
~~~


vmstat interval/count reports load signals. r is runnable tasks, b blocked, wa I/O wait. ss -tin shows internal TCP state.

**Memory** — A healthy wire can carry a slow application.


#### E01 — How do you inspect available and actual network rates?

Compare negotiated line rate, observed per-interface traffic and controlled throughput. Imports, disk and CPU can bottleneck a test.


~~~bash
ethtool ens33
sar -n DEV 1 2
~~~

**Illustrative Ubuntu output**

~~~text
Speed: 1000Mb/s
ens33 rxkB/s 10500.00 txkB/s 400.00
~~~


ethtool reads link capabilities. sar -n DEV selects interface counters with a one-second interval and two reports. Bytes/sec and bits/sec are different units.

**Memory** — Link speed is capacity. Traffic is use.


#### E02 — How do you inspect per-CPU network receive pressure?

Compare softirq activity, CPU saturation and NIC receive queues before changing distribution. Sample changes over an interval.


~~~bash
grep NET_RX /proc/softirqs
mpstat -P ALL 1 1
~~~

**Illustrative Ubuntu output**

~~~text
NET_RX: 90125 2600 2717 2525
0 %soft 22.00
~~~


grep selects receive softirq counters. mpstat -P ALL shows individual CPUs, followed by interval and count. Cumulative counts reflect all prior workload.

**Memory** — A hot receive CPU can bottleneck a fast NIC.


#### E03 — What evidence belongs in a network incident handoff?

Record affected endpoints and direction, start time and timezone, healthy controls, last known change, exact observation points, counter deltas and your next discriminating test. Use synthetic or sanitized excerpts outside the authorized team.


State an observation, what it supports and the remaining hypothesis. Keep original timestamps and note capture placement.

**Memory** — Scope, evidence, hypothesis, next test.


#### E04 — How do you qualify a NIC firmware change before fleet rollout?

Record a baseline and test on a canary with representative optics, speeds and workloads. Check flap, FEC and CRC deltas, throughput, latency, interoperability and reboot recovery. Set rollback thresholds before rollout.


~~~bash
ethtool -i ens33
ethtool -S ens33
~~~

**Illustrative Ubuntu output**

~~~text
firmware-version: 22.39.1002
rx_crc_errors: 0
~~~


-i inventories firmware and driver. -S retrieves driver counters. Compare before/after under the same workload.

**Memory** — Baseline, canary, thresholds, rollback.


#### E05 — How would you validate a newly built host-to-switch link?

Check cable/optic and port mapping, negotiated link and FEC, VLAN/LAG, ARP or NDP, MTU, expected route parity and an application probe. Validate both endpoints and record acceptance evidence.


~~~bash
ip -br link
sudo lldpcli show neighbors
~~~

**Illustrative Ubuntu output**

~~~text
ens33 UP ... <UP,LOWER_UP>
Interface: ens33, via: LLDP
SysName: leaf01
PortID: ifname Ethernet1/12
~~~


-br compact. lldpcli reads local LLDP daemon data, which must be available. Peer discovery shows advertised identity.

**Memory** — Physical → adjacent → routed → service.


### Ubuntu.docx essentials


#### U01 — How do you identify an Ubuntu release, kernel and device names?

Read OS release for distro version and uname for the running kernel. Device names vary by VM and hardware.


~~~bash
cat /etc/os-release | grep PRETTY_NAME
uname -r
ip -br addr
~~~

**Illustrative Ubuntu output**

~~~text
PRETTY_NAME="Ubuntu 24.04.2 LTS"
6.8.0-57-generic
ens33 UP 192.168.1.100/24 fe80::5054:ff:fe12:3456/64
~~~


grep selects the OS description. uname -r prints kernel release. ip -br addr summarizes interface addresses.

**Memory** — Distro and kernel are separate.


#### U02 — How do you check addresses, prefixes and MAC addresses?

ip address shows IPv4/IPv6 addresses and the layer-2 address. A /24 has 24 network bits. The same subnet usually resolves via ARP or NDP depending on family.


~~~bash
ip addr show dev ens33
ip link show dev ens33
~~~

**Illustrative Ubuntu output**

~~~text
inet 192.168.1.100/24 scope global ens33
link/ether 52:54:00:12:34:56 brd ff:ff:ff:ff:ff:ff
~~~


dev restricts the output to one interface. inet IPv4, inet6 IPv6, link/ether MAC. ip a abbreviates ip addr.

**Memory** — IP says where. MAC says which local neighbor.


#### U03 — How do you configure a persistent static IP and gateway on Ubuntu?

Use Netplan with the correct renderer and interface name. Define a CIDR address, a default route and DNS. Validate from VM console and use a rollback timer.


~~~bash
sudo netplan generate
sudo netplan try --timeout 60
ip -4 route show default
~~~

**Illustrative Ubuntu output**

~~~text
(generate is normally silent)
Do you want to keep these settings?
default via 192.168.1.1 dev ens33 proto static
~~~


generate validates/builds backend config. try temporarily applies it and requests confirmation, --timeout sets seconds. Back up YAML and keep console access as rollback can have limitations.

**Memory** — Address, default route, nameserver. Try before apply.


#### U04 — How do you distinguish a DHCP failure from a static configuration issue?

Check the renderer, address lifetime, gateway and link. DHCPv4 follows Discover, Offer, Request, Acknowledge. A missing phase points to client, VLAN/relay or server investigation.


~~~bash
ip -4 addr show dev ens33
sudo tcpdump -i ens33 -nn -c 8 'udp port 67 or 68'
~~~

**Illustrative Ubuntu output**

~~~text
inet 192.168.1.100/24 scope global dynamic ens33
IP 0.0.0.0.68 > 255.255.255.255.67: BOOTP/DHCP, Request
~~~


-4 IPv4. dynamic suggests leased or dynamically supplied configuration. Capture flags select device, numeric output and packet count. UDP ports 67/68 are DHCPv4 server/client.

**Memory** — DORA = Discover Offer Request Acknowledge.


#### U05 — Which service manages Ubuntu networking?

Netplan renders configuration to systemd-networkd or NetworkManager. Inspect the active renderer before using its tools. Legacy ifupdown applies only when installed and configured.


~~~bash
networkctl status ens33
nmcli device status
~~~

**Illustrative Ubuntu output**

~~~text
State: routable (configured)
ens33 ethernet connected Wired connection 1
~~~


status reports renderer-visible state. These are representative results on different renderer setups. Restarting a backend or cycling an interface can disconnect the machine.

**Memory** — Netplan describes. Renderer applies.


#### U06 — How do you restart or cycle an interface in a safe lab?

Use the backend's reconnect action for managed interfaces. For an unmanaged test veth, toggling admin state demonstrates a link transition. Console access is essential for real interfaces.


~~~bash
sudo ip -n nrb-a link set dev v-a down
sudo ip -n nrb-a link set dev v-a up
sudo ip -n nrb-a -br link show v-a
~~~

**Illustrative Ubuntu output**

~~~text
(state changes are normally silent)
v-a@if4 UP ... <BROADCAST,MULTICAST,UP,LOWER_UP>
~~~


-n selects the lab namespace, dev selects its veth, down/up changes admin state. -br shows compact output.

**Memory** — Use the device owner and verify afterwards.


#### U07 — How do you identify the default gateway?

Inspect the default route, then verify the actual route for the target. IPv6 routers often use link-local next hops.


~~~bash
ip route show default
ip route get 192.0.2.10
~~~

**Illustrative Ubuntu output**

~~~text
default via 192.168.1.1 dev ens33 proto dhcp metric 100
192.0.2.10 via 192.168.1.1 dev ens33 src 192.168.1.100
~~~


show default filters routes. get evaluates the effective lookup. For persistent defaults use Netplan routes.

**Memory** — 0/0 is fallback. get shows the actual choice.


#### U08 — How do you read the neighbor cache?

IPv4 ARP and IPv6 NDP resolve next-hop addresses to link-layer neighbors. STALE often indicates an idle cached mapping. FAILED follows unsuccessful resolution.


~~~bash
ip -4 neigh show
ip -6 neigh show
~~~

**Illustrative Ubuntu output**

~~~text
192.168.1.1 dev ens33 lladdr 52:54:00:12:34:57 STALE
fe80::1 dev ens33 lladdr 52:54:00:12:34:57 REACHABLE
~~~


-4 IPv4, -6 IPv6. lladdr is the link-layer address. Compare probe behavior before altering neighbor entries.

**Memory** — On-link or gateway? Resolve the next hop.


#### U09 — How do you measure reachability and latency?

Probe loopback, local gateway and authorized target. Look at loss and RTT. Check a known TCP service separately.


~~~bash
ping -D -c 3 192.168.1.1
traceroute -n 192.168.1.10
~~~

**Illustrative Ubuntu output**

~~~text
[1796486400.100000] 64 bytes from 192.168.1.1: icmp_seq=1 ttl=64 time=0.62 ms
1 192.168.1.10 0.451 ms
~~~


ping -D adds Unix timestamps, -c bounds count. traceroute -n suppresses reverse DNS. Ping success checks ICMP round trip.

**Memory** — Loopback, gateway, peer, service.


#### U10 — How do you distinguish application resolution from a direct DNS answer?

NSS can consult local hosts, DNS and other sources. dig directly queries DNS. On systemd-resolved systems, inspect per-link DNS and split routing domains.


~~~bash
getent hosts peer.lab.example
dig peer.lab.example A +short
resolvectl query peer.lab.example
~~~

**Illustrative Ubuntu output**

~~~text
192.168.1.10 peer.lab.example
192.168.1.10
peer.lab.example: 192.168.1.10 -- link: ens33
~~~


A requests IPv4 records and +short trims response detail. Query scope depends on the configured resolver. /etc/resolv.conf can point to a local stub. flush-caches clears resolver state when needed.

**Memory** — Application view first. Resolver view second.


#### U11 — How do you list Wi-Fi networks in Ubuntu?

Use NetworkManager on a machine with a Wi-Fi adapter. SSID names the network and BSSID identifies an access point radio.


~~~bash
nmcli -f SSID,BSSID,SIGNAL,SECURITY device wifi list
~~~

**Illustrative Ubuntu output**

~~~text
SSID BSSID SIGNAL SECURITY
LabWiFi 02:00:00:00:00:01 78 WPA2
~~~


-f selects output fields. SIGNAL is a relative strength value. Wired VMs may have no Wi-Fi device.

**Memory** — SSID is network. BSSID is radio.


#### U12 — How do you inspect or change an Ubuntu hostname?

Read static hostname first. Change only on a disposable VM and review local name mapping and software that depends on it. A reboot is generally unnecessary.


~~~bash
hostnamectl --static
sudo hostnamectl set-hostname nrb-lab
hostnamectl --static
~~~

**Illustrative Ubuntu output**

~~~text
ubuntu
(successful change is normally silent)
nrb-lab
~~~


--static selects the configured name. set-hostname updates the hostname. Check /etc/hosts when local name resolution needs an update.

**Memory** — Hostname is local identity. DNS is published identity.


#### U13 — How do you review or stage a UFW rule?

Read the current policy, preview edits, and check the management path before applying. SSH access must remain allowed before enabling any restrictive policy remotely.


~~~bash
sudo ufw status verbose
sudo ufw --dry-run allow 22/tcp
~~~

**Illustrative Ubuntu output**

~~~text
Status: active
Default: deny (incoming), allow (outgoing), disabled (routed)
(proposed firewall rule output)
~~~


status verbose adds defaults. --dry-run previews. 22/tcp limits protocol and port, and source restrictions may also be needed.

**Memory** — Read, preview, verify access.


#### U14 — How do you confirm that an HTTP service answers on a known port?

Use nc for a TCP connect and curl for a protocol-specific request. Telnet can confirm a plaintext connect, and a SYN response alone does not confirm application health.


~~~bash
nc -zv -w 2 127.0.0.1 8080
curl -I --max-time 3 http://127.0.0.1:8080/
~~~

**Illustrative Ubuntu output**

~~~text
Connection to 127.0.0.1 8080 port [tcp/http-alt] succeeded!
HTTP/1.0 200 OK
~~~


nc -z no app data, -v verbose, -w timeout. curl -I sends HEAD, --max-time caps runtime. Port inspection of your own listener starts with ss.

**Memory** — Connect then speak the protocol.


#### U15 — What do connection, SYN-probe and port-scan results prove?

A TCP connect proves setup for that tuple. SYN/ACK suggests a responsive listener and RST suggests closure or an active reject. Filtered is inconclusive. Nmap, hping3 and Masscan implement different kinds of probing. Use socket inspection and a bounded single-service probe for this lab.


~~~bash
ss -ltn 'sport = :8080'
nc -vz -w 2 127.0.0.1 8080
~~~

**Illustrative Ubuntu output**

~~~text
LISTEN 0 5 127.0.0.1:8080 0.0.0.0:*
Connection to 127.0.0.1 8080 port [tcp/http-alt] succeeded!
~~~


ss -l listening, -t TCP, -n numeric. nc -v verbose, -z connect only, -w timeout. Keep tests on your own lab endpoints.

**Memory** — Open port versus working service.


#### U16 — How do you configure and verify an 802.1Q VLAN?

Define VLAN ID, parent link and L3 addressing in Netplan. The switch must allow the tagged VLAN. Test in the namespace lab to avoid the management path.


~~~bash
sudo ip -n nrb-a link add link v-a name v-a.10 type vlan id 10
sudo ip -n nrb-a -d link show v-a.10
~~~

**Illustrative Ubuntu output**

~~~text
(create is normally silent)
v-a.10@v-a: ...
vlan protocol 802.1Q id 10
~~~


-n lab namespace, link parent, type vlan, id tag, -d detail. Bring up and configure both VLAN peers before testing.

**Memory** — Tag 10 must match across the path.


~~~text
Namespace A → v-a.10 → [802.1Q tag 10] → v-b.10 → Namespace B
~~~


#### U17 — How do you configure and inspect a Linux bridge?

A bridge switches frames between member ports. Put host L3 addressing on the bridge and coordinate STP to prevent loops. Use Netplan bridges for persistence.


~~~bash
ip -br link show type bridge
bridge link show
bridge fdb show br br0
~~~

**Illustrative Ubuntu output**

~~~text
br0 UP ... <BROADCAST,MULTICAST,UP,LOWER_UP>
3: ens34: ... master br0 state forwarding
52:54:00:00:00:11 dev ens34 master br0
~~~


type bridge filters devices. bridge link shows port state, fdb shows learned/known MAC entries.

**Memory** — Bridge learns MACs. Router reads IPs.


#### U18 — How do you configure and inspect a Linux bond?

A bond aggregates member links. Active-backup provides redundancy, while 802.3ad needs compatible switch LACP and uses flow hashing. Put L3 addressing on the bond.


~~~bash
cat /proc/net/bonding/bond0
~~~

**Illustrative Ubuntu output**

~~~text
Bonding Mode: fault-tolerance (active-backup)
Currently Active Slave: ens34
MII Status: up
~~~


The proc file identifies mode, selected member and per-member link state. Netplan bonds define members and mode.

**Memory** — Bond unites interfaces. LACP requires a peer agreement.


#### U19 — Which tools show live, historical and controlled bandwidth?

iftop attributes live flows, nload and bmon show interface rates, vnstat reads historical interface counters, and iperf3 measures controlled performance. Speed tests use external infrastructure and need a suitable test window.


~~~bash
sudo iftop -i ens33 -n
nload -m
bmon
vnstat -i ens33
~~~

**Illustrative Ubuntu output**

~~~text
192.168.1.100 => 192.168.1.10 5.12Mb
Incoming: Curr 5.12 MBit/s
ens33 RX 640KiB/s
today 1.81 GiB rx 641.98 MiB tx
~~~


iftop -i interface and -n numeric hosts. nload -m shows multiple interfaces. bmon is interactive. vnstat -i selects interface and needs collected history. speedometer is another live rate viewer.

**Memory** — Live rates, historical totals, controlled capacity.


#### U20 — How do you check interactive sessions and command timing?

w shows logins and activity. who shows session records. timing separates wall, user and system CPU time. finger is a legacy user-information viewer.


~~~bash
w -h
who
time sleep 1
~~~

**Illustrative Ubuntu output**

~~~text
labuser pts/0 192.168.1.10 09:12 0.00s ... bash
labuser pts/0 2026-12-05 09:12 (192.168.1.10)
real 0m1.002s
user 0m0.000s
sys 0m0.002s
~~~


w -h hides headings. who lists logged-in users. sleep waits one second. cal displays a calendar where installed.

**Memory** — Real is wall time. User and sys are CPU time.


### Capture and command reference


#### U21 — How do you safely list capture interfaces, save a PCAP and read it?

Choose an authorized interface and synthetic traffic, keep the packet count and snapshot length bounded, then read the file offline. Capture can still contain identifiers and application data.


~~~bash
tcpdump -D
sudo tcpdump -i lo -nn -s 96 -c 6 -w /tmp/nrb-lab.pcap 'tcp port 8080'
tcpdump -nn -r /tmp/nrb-lab.pcap
~~~

**Illustrative Ubuntu output**

~~~text
1.ens33
6 packets captured
IP 127.0.0.1.49000 > 127.0.0.1.8080: Flags [S], length 0
~~~


-D lists interfaces, -i selects, -nn numeric, -s snapshot length, -c count, -w write, -r read. Use a private path from the capture lab instead of a shared /tmp name on multiuser hosts.

**Memory** — Choose, bound, save, read.


#### U22 — Which capture filters identify common infrastructure protocols?

Use ARP for IPv4 neighbor traffic, ICMP/ICMPv6 for diagnostics, TCP 179 for BGP, IP protocol 89 for OSPFv2 and ports for DNS, DHCP and HTTPS.


~~~bash
sudo tcpdump -i ens33 -nn -c 5 'arp or icmp or icmp6 or tcp port 179 or ip proto 89 or port 53 or (udp port 67 or 68) or port 443'
~~~

**Illustrative Ubuntu output**

~~~text
ARP, Request who-has 192.168.1.1 tell 192.168.1.100
IP 192.168.1.100.52021 > 192.168.1.53.53: 18424+ A? peer.lab.example.
~~~


-i selects interface, -nn numeric, -c limit. or widens the filter. port 443 can include UDP QUIC as well as TCP TLS. OSPF is an IP protocol, with no TCP/UDP port.

**Memory** — BGP 179. OSPF 89. DNS 53. DHCP 67/68.


#### U23 — How do you filter packet direction, inspect VLANs and show headers?

src/dst scope an address, vlan selects tagged frames, and a physical interface often gives better link-layer visibility than any. Offload and capture placement affect visible tags.


~~~bash
sudo tcpdump -i ens33 -e -nn -c 2 'vlan 10 and ip and src host 192.168.10.20'
~~~

**Illustrative Ubuntu output**

~~~text
52:54:00:12:34:56 > 52:54:00:12:34:57, ethertype 802.1Q, vlan 10, IP 192.168.10.20 > 192.168.10.1
~~~


-e link-layer header, -nn numeric, -i interface, -c count. src/dst select direction, host matches either side without a qualifier. -XX dumps link-layer bytes and payload in hex/ASCII.

**Memory** — Tag, direction, protocol, endpoint.


#### U24 — How do you select packet lengths, directions or port ranges?

Use BPF with parentheses for boolean groups. An outbound qualifier is relative to the capture interface and depends on capture support.


~~~bash
sudo tcpdump -i ens33 -nn -c 4 'tcp and dst portrange 8000-8099 and greater 100'
~~~

**Illustrative Ubuntu output**

~~~text
IP 192.168.1.100.54022 > 192.168.1.10.8080: Flags [P.], length 160
~~~


greater 100 matches capture-filter packet lengths at least 100 bytes. dst portrange selects destination ports. Use not to exclude traffic and -vvv for verbose decode.

**Memory** — Combine with and. Broaden with or. Exclude with not.


#### U25 — How do you use cut, find and xargs in a file inventory?

Use NUL-separated filenames end to end for spaces and other unusual characters. Count or preview files before bulk actions.


~~~bash
cut -d ' ' -f 2 bgp.log | head -n 2
find . -type f -name '*.log' -print0 | xargs -0 -r wc -l
~~~

**Illustrative Ubuntu output**

~~~text
10.0.0.1
10.0.0.2
6 ./bgp.log
~~~


cut -d delimiter, -f field. head -n limits lines. find -type f selects files, -name matches a glob, -print0 emits NUL separators. xargs -0 consumes NUL, -r skips empty input, wc -l counts lines.

**Memory** — Spaces in names? Pass NULs.


#### U26 — How do you estimate IPv4 and IPv6 TCP MSS and echo payload?

Subtract base IP and TCP headers for MSS, or IP and ICMP headers for echo data. Extra headers, encapsulation and TCP options can reduce usable data.


MTU 1500 gives IPv4 MSS 1460 and echo data 1472. IPv6 gives MSS 1440 and echo data 1452. For MTU 9000 the pairs are 8960/8972 and 8940/8952. For 9216 they are 9176/9188 and 9156/9168.

**Memory** — IPv4 20, IPv6 40, TCP 20, ICMP 8.


#### U27 — Which tools should you install for an Ubuntu network interview lab?

Use the VM's approved Ubuntu repositories. Install the tools needed for a chosen lab and read package prompts, especially capture permissions and optional listeners.


~~~bash
sudo apt update
sudo apt install iproute2 ethtool tcpdump tshark traceroute mtr-tiny dnsutils netcat-openbsd iperf3 curl jq lsof sysstat htop iputils-arping iputils-tracepath
~~~

**Illustrative Ubuntu output**

~~~text
Reading package lists... Done
Setting up iperf3 ...
~~~


update refreshes repository indexes. install takes package names. Optional aids include net-tools, lldpd, nftables, FRR, iftop and vnstat. ip and bridge come from iproute2.

**Memory** — Install for the lab. Verify before troubleshooting.
