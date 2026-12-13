# TR-1700 oracle STEP exports — release assets and how to download them again

The nine TR-1700 STEP oracle exports live as assets on the GitHub release
[`tr1700-oracle-snapshot20`](https://github.com/MadManJohnSmith/catpart-parser/releases/tag/tr1700-oracle-snapshot20)
of this repository — not in git history (three files exceed GitHub's 100 MB
per-file git limit; the set totals 884,466,318 bytes). They are the
snapshot.20 exports (files dated 2018-12-01) that
`scripts/triage/p32_w9_step_oracle_join.py` joins against with
`--join DIR STEPS_DIR` (it looks for `<stem>.stp` for each `JOIN_ROOTS` key),
and the files behind the dyn-144 oracle join (442,668 oracle faces).
Issue N-501 (#882) needs them on the machine that builds the
product→exporter-failure join.

## Download

With the GitHub CLI, from anywhere:

```bash
gh release download tr1700-oracle-snapshot20 \
  --repo MadManJohnSmith/catpart-parser \
  --pattern '*.stp' --dir <STEPS_DIR>
```

Or from the release page in a browser:
<https://github.com/MadManJohnSmith/catpart-parser/releases/tag/tr1700-oracle-snapshot20>

## Verify

After downloading, verify byte integrity against the sha256 recorded when
the assets were uploaded from the owner's snapshot copy (two byte-identical
copies of snapshot.20 exist on the owner machine; both hash to the values
below):

```bash
cd <STEPS_DIR>
sha256sum -c <<'EOF'
e39a7f8add9dd6dca1816395c1ae459e3510dfb9663b58fa292fbb51808f8516  BW-Flooding-compartment-sup.stp
d5d0ee0dcb9fcda830f1f698b8d789876c11d52bacbfd1278637defe03e4417e  BW-section-bow.stp
4699547a70ef341d54e9dbac92a0ac1c109bca983b0e3908b2b8f44317ccb15a  MD-Compart-02A-mtu.stp
5c5fc800fc52b74dd5736e6daa071cacad2588150e03d2ea40535ae5da21ec43  MD-Control-power-room.stp
915d81331004ae4ac67dcc7f2144fe5dab0d3c86f215eb38b123fe8b85f811e7  MD-Medio-Stern.stp
88b115cc48598882e0d3b6c815042f51f21e3de3dd62002e7253d76d1a23437f  MD-MTU-16V-652-MB81.stp
887c45ce93d92390a7fa7ce8a5474c5900334ee1262cdd1bca3e6af4a9914932  MD-swbd-panel-0A1w.stp
da0df6fa2bd13088232ecde516738cc15985b8c6737806925976df516da988f5  submarine-Tr-1700-S42-vela-Mast.stp
34709a07f4a8144df0a9672793dc550831af81d4d37801269b019ce00ee4a081  VM-vela-Mast.stp
EOF
```

## Files

| File | Bytes | sha256 |
| --- | ---: | --- |
| BW-Flooding-compartment-sup.stp | 23,188,124 | `e39a7f8add9dd6dca1816395c1ae459e3510dfb9663b58fa292fbb51808f8516` |
| BW-section-bow.stp | 26,174,620 | `d5d0ee0dcb9fcda830f1f698b8d789876c11d52bacbfd1278637defe03e4417e` |
| MD-Compart-02A-mtu.stp | 135,364,739 | `4699547a70ef341d54e9dbac92a0ac1c109bca983b0e3908b2b8f44317ccb15a` |
| MD-Control-power-room.stp | 136,083,401 | `5c5fc800fc52b74dd5736e6daa071cacad2588150e03d2ea40535ae5da21ec43` |
| MD-Medio-Stern.stp | 314,274,736 | `915d81331004ae4ac67dcc7f2144fe5dab0d3c86f215eb38b123fe8b85f811e7` |
| MD-MTU-16V-652-MB81.stp | 168,114,373 | `88b115cc48598882e0d3b6c815042f51f21e3de3dd62002e7253d76d1a23437f` |
| MD-swbd-panel-0A1w.stp | 35,457,959 | `887c45ce93d92390a7fa7ce8a5474c5900334ee1262cdd1bca3e6af4a9914932` |
| submarine-Tr-1700-S42-vela-Mast.stp | 16,131,389 | `da0df6fa2bd13088232ecde516738cc15985b8c6737806925976df516da988f5` |
| VM-vela-Mast.stp | 29,482,977 | `34709a07f4a8144df0a9672793dc550831af81d4d37801269b019ce00ee4a081` |

Total: 884,466,318 bytes. `submarine-Tr-1700-S42-vela-Mast.stp` is a second
export of the sail assembly (root product `VM-vela-Mast`), matching
`JOIN_ROOTS` in `p32_w9_step_oracle_join.py`.

## Addendum (2026-12-13): corrected total

The total above is a mental-arithmetic error in the original note. The sum
of the nine per-file sizes in the table (and of the release asset sizes
reported by the GitHub API) is **884,272,318 bytes**, which supersedes both
total figures (884,466,318) stated earlier in this note. Every per-file
size and sha256 above is unchanged and correct.
