#!/usr/bin/env python3
"""Independent recount of dyn-782 (which recounted dyn-756).

Observed values are recomputed row by row from the committed sources:
dyn-131 phase-2a status / negative-volume CSVs, crossed against
dyn-125 dev parts and dyn-52 topology refusals. The dyn-782 checks
CSV (``git show`` from its branch
``origin/fleet/dyn-782-dyn756-recount``, commit
``fe7e617b``) supplies only the expected column under audit plus the
composition/sha gates; no dyn-782 aggregate is an input to any
observed value. Predecessor checks CSVs in the dyn-195..dyn-756 chain
are read read-only for their composition/sha gates (the dyn-756 CSV
backs the C503/C504 sub-gates inherited from dyn-782).

The check definitions and the observed-value derivations follow the
code lineage of the dyn-756 recount (the same chain every link of
dyn-195..dyn-782 uses); what changes here is the audited expected
source and the output, so every observed value is still recomputed
from the four primary sources and the predecessor CSVs, never copied
from dyn-782's aggregates.

Run::

    python scripts/triage/audit_dyn797_dyn782_recount.py

Writes ``docs/evidence/data/dyn-797-dyn782-recount-checks.csv`` and
exits non-zero on any mismatch. CSV only: no corpus, no OCCT, no
held-out data.
"""


from __future__ import annotations

import csv
import hashlib
import io
import math
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
STATUS = DATA / "dyn-131-phase2a-checkfail-statuses.csv"
MEASURE = DATA / "dyn-131-phase2a-negative-volume.csv"
DEV125 = DATA / "dyn-125-dev-parts.csv"
REFUSALS52 = DATA / "topology-refusals-parts.csv"
ORACLE391_PATH = "docs/evidence/data/dyn-391-dyn378-recount-checks.csv"
ORACLE391_REFS = ("origin/fleet/dyn-391-dyn378-recount",
                  "fleet/dyn-391-dyn378-recount",
                  "origin/t3/dyn-391-dyn378-recount",
                  "t3/dyn-391-dyn378-recount", "origin/main", "main",
                  "0e74d9691f6cd993d1f521c140b36b518ba123aa")
ORACLE406_PATH = "docs/evidence/data/dyn-406-dyn391-recount-checks.csv"
ORACLE406_REFS = ("origin/fleet/dyn-406-dyn391-recount",
                  "fleet/dyn-406-dyn391-recount",
                  "origin/t3/dyn-406-dyn391-recount",
                  "t3/dyn-406-dyn391-recount", "origin/main", "main",
                  "87bfc06b2138b6fcc952c732aa18eb7938aeca3c")
ORACLE406_SHA = "cd068d5edc7d860342721c8d52ee1cb7b2ff286b66890e387db69983acbf3e74"
ORACLE378_PATH = "docs/evidence/data/dyn-378-dyn368-recount-checks.csv"
ORACLE378_REFS = ("origin/fleet/dyn-378-dyn368-recount",
                  "fleet/dyn-378-dyn368-recount",
                  "origin/t3/dyn-378-dyn368-recount",
                  "t3/dyn-378-dyn368-recount", "origin/main", "main",
                  "92bce2d2507f58d724ce1b36338cf0563cb1c32d")
ORACLE368_PATH = "docs/evidence/data/dyn-368-dyn357-recount-checks.csv"
ORACLE368_REFS = ("origin/fleet/dyn-368-dyn357-recount",
                  "fleet/dyn-368-dyn357-recount",
                  "origin/t3/dyn-368-dyn357-recount",
                  "t3/dyn-368-dyn357-recount", "origin/main", "main",
                  "424d9bb5bc665d8a59664292d59f9b22c04fd1c3")
ORACLE357_PATH = "docs/evidence/data/dyn-357-dyn343-recount-checks.csv"
ORACLE357_REFS = ("origin/fleet/dyn-357-dyn343-recount",
                  "fleet/dyn-357-dyn343-recount",
                  "origin/t3/dyn-357-dyn343-recount",
                  "t3/dyn-357-dyn343-recount", "origin/main", "main",
                  "2a1cfa91aa8b06cf3c0e1855c4fb488b6c5f5b29")
ORACLE343_PATH = "docs/evidence/data/dyn-343-dyn332-recount-checks.csv"
ORACLE343_REFS = ("origin/fleet/dyn-343-dyn332-recount",
                  "fleet/dyn-343-dyn332-recount",
                  "origin/t3/dyn-343-dyn332-recount",
                  "t3/dyn-343-dyn332-recount", "origin/main", "main",
                  "6ecfe015b7d1384a1a49d43032f78b1defa56a0c")
ORACLE332_PATH = "docs/evidence/data/dyn-332-dyn267-recount-checks.csv"
ORACLE332_REFS = ("origin/fleet/dyn-332-dyn267-recount",
                  "fleet/dyn-332-dyn267-recount",
                  "origin/t3/dyn-332-dyn267-recount",
                  "t3/dyn-332-dyn267-recount", "origin/main", "main",
                  "52043a4eae2b09fe330b7bc1b0c0aa194cd79e9e")
D267_PATH = "docs/evidence/data/dyn-267-dyn263-recount-checks.csv"
D267_REFS = ("origin/fleet/dyn-267-dyn263-recount",
             "fleet/dyn-267-dyn263-recount",
             "origin/t3/dyn-267-dyn263-recount",
             "t3/dyn-267-dyn263-recount", "origin/main", "main",
             "88eae8e1e37addbae065f3c53bcb9ffbe5b342e2")
PREV_PATH = "docs/evidence/data/dyn-263-dyn260-recount-checks.csv"
PREV_REFS = ("origin/fleet/dyn-263-dyn260-recount",
             "fleet/dyn-263-dyn260-recount",
             "origin/t3/dyn-263-dyn260-recount",
             "t3/dyn-263-dyn260-recount", "origin/main", "main",
             "69a103f55a269601d20c6a64e2553a18c5baebcb")
ORACLE420_PATH = "docs/evidence/data/dyn-420-dyn406-recount-checks.csv"
ORACLE420_REFS = ("origin/fleet/dyn-420-dyn406-recount",
                  "fleet/dyn-420-dyn406-recount",
                  "origin/t3/dyn-420-dyn406-recount",
                  "t3/dyn-420-dyn406-recount", "origin/main", "main",
                  "867613827a090c4a55372209b301612cee089588")
ORACLE420_SHA = "c2a16772324567c9dbed42c7a603987f6258f412cbc6e0e03298bf9f4e5ac4a4"
ORACLE434_PATH = "docs/evidence/data/dyn-434-dyn420-recount-checks.csv"
ORACLE434_REFS = ("origin/fleet/dyn-434-dyn420-recount",
                  "fleet/dyn-434-dyn420-recount",
                  "origin/t3/dyn-434-dyn420-recount",
                  "t3/dyn-434-dyn420-recount", "origin/main", "main",
                  "91103f1102897a450d236a6a9444cf471d6e8a5e")
ORACLE434_SHA = "f3e011245d8da75436a7949a96c3e9e2de26452563864255e42b356d186e3c0c"
ORACLE451_PATH = "docs/evidence/data/dyn-451-dyn434-recount-checks.csv"
ORACLE451_REFS = ("origin/fleet/dyn-451-dyn434-recount",
                  "fleet/dyn-451-dyn434-recount",
                  "origin/t3/dyn-451-dyn434-recount",
                  "t3/dyn-451-dyn434-recount", "origin/main", "main",
                  "8c99a52f338de6fcd9099c53e3a776fe5f714a7f")
ORACLE451_SHA = "69db7ed49997e13a11ee712de693ce4b944aaf837140691b94529d7f63eefa27"
ORACLE461_PATH = "docs/evidence/data/dyn-461-dyn451-recount-checks.csv"
ORACLE461_REFS = ("origin/fleet/dyn-461-dyn451-recount",
                  "fleet/dyn-461-dyn451-recount",
                  "origin/t3/dyn-461-dyn451-recount",
                  "t3/dyn-461-dyn451-recount", "origin/main", "main",
                  "27313c8310dc4b1682e694164544eeeca4fac562")
ORACLE461_SHA = "5df8c1a4c0290af0efab90f02cbb87f2c670bdf4ee1e74f68b149eb540b70c50"
ORACLE475_PATH = "docs/evidence/data/dyn-475-dyn461-recount-checks.csv"
ORACLE475_REFS = ("origin/fleet/dyn-475-dyn461-recount",
                  "fleet/dyn-475-dyn461-recount",
                  "origin/t3/dyn-475-dyn461-recount",
                  "t3/dyn-475-dyn461-recount", "origin/main", "main",
                  "a47e5f8ab22c91ebda0a075d17ce80f4d22f1f1d")
ORACLE475_SHA = "d37c3ff34064ea2a7cc99ed56a5c03bf2c8d9ad2a60d35a60963c866928c3669"
ORACLE490_PATH = "docs/evidence/data/dyn-490-dyn475-recount-checks.csv"
ORACLE490_REFS = ("origin/fleet/dyn-490-dyn475-recount",
                  "fleet/dyn-490-dyn475-recount",
                  "origin/t3/dyn-490-dyn475-recount",
                  "t3/dyn-490-dyn475-recount", "origin/main", "main",
                  "6349b358c8ded1cfd8c8061c9466eb445cf89048")
ORACLE490_SHA = "e68a57309439b6e19ce66e6a6fdae92e904581cd8dc5b2ba44a8f68578ad5ebf"
ORACLE501_PATH = "docs/evidence/data/dyn-501-dyn490-recount-checks.csv"
ORACLE501_REFS = ("origin/fleet/dyn-501-dyn490-recount",
                  "fleet/dyn-501-dyn490-recount",
                  "origin/t3/dyn-501-dyn490-recount",
                  "t3/dyn-501-dyn490-recount", "origin/main", "main",
                  "0c28f1211060969301746d4624136f1fa72c1947")
ORACLE501_SHA = "a38c6bb1b89f2862aa79f6f1852ab686331f310055cb0994c58aa915d8e904d8"
ORACLE516_PATH = "docs/evidence/data/dyn-516-dyn501-recount-checks.csv"
ORACLE516_REFS = ("origin/fleet/dyn-516-dyn501-recount",
                  "fleet/dyn-516-dyn501-recount",
                  "origin/t3/dyn-516-dyn501-recount",
                  "t3/dyn-516-dyn501-recount", "origin/main", "main",
                  "8933f6d0fa3e9e36bff81aaff0003e19189aa073")
ORACLE516_SHA = "7d6ff8bf8e6dab597154e9345c388a436d42fb032912a9d741580394b0b0ffd0"
ORACLE532_PATH = "docs/evidence/data/dyn-532-dyn516-recount-checks.csv"
ORACLE532_REFS = ("origin/fleet/dyn-532-dyn516-recount",
                  "fleet/dyn-532-dyn516-recount",
                  "origin/t3/dyn-532-dyn516-recount",
                  "t3/dyn-532-dyn516-recount", "origin/main", "main",
                  "df9ff5b1c30a00e3212d400b0b12a83994935d74")
ORACLE532_SHA = "4ead7723849d65aab663c0a9605f0f35538e9dbfc873aa14cf96db5cda221f99"
ORACLE545_PATH = "docs/evidence/data/dyn-545-dyn532-recount-checks.csv"
ORACLE545_REFS = ("origin/fleet/dyn-545-dyn532-recount",
                  "fleet/dyn-545-dyn532-recount",
                  "origin/t3/dyn-545-dyn532-recount",
                  "t3/dyn-545-dyn532-recount", "origin/main", "main",
                  "edd60d831d2938f9e92daff9226f6fca335eb7db")
ORACLE545_SHA = "bc0a9549640c07ada761621a2f8b2deb9b8b730cf6d176dd674bf9c3964039f9"
ORACLE556_PATH = "docs/evidence/data/dyn-556-dyn545-recount-checks.csv"
ORACLE556_REFS = ("origin/fleet/dyn-556-dyn545-recount",
                  "fleet/dyn-556-dyn545-recount",
                  "origin/t3/dyn-556-dyn545-recount",
                  "t3/dyn-556-dyn545-recount", "origin/main", "main",
                  "61499a445ffec49fe9c6d76a388826504bdc1d92")
ORACLE556_SHA = "e24c84687823b7d59d20e0ac174ac21b6d1ae30356b8b3d58b08bba47e8b3673"
ORACLE571_PATH = "docs/evidence/data/dyn-571-dyn556-recount-checks.csv"
ORACLE571_REFS = ("origin/fleet/dyn-571-dyn556-recount",
                  "fleet/dyn-571-dyn556-recount",
                  "origin/t3/dyn-571-dyn556-recount",
                  "t3/dyn-571-dyn556-recount", "origin/main", "main",
                  "523d6cc7d532ce091d8d73bd5def0ca8b871d068")
ORACLE571_SHA = "967e55bff765ff2f19970c85f1caeb68d0e57b5be392cc943a189b6e440661ed"
ORACLE591_PATH = "docs/evidence/data/dyn-591-dyn571-recount-checks.csv"
ORACLE591_REFS = ("origin/fleet/dyn-591-dyn571-recount",
                  "fleet/dyn-591-dyn571-recount",
                  "origin/t3/dyn-591-dyn571-recount",
                  "t3/dyn-591-dyn571-recount", "origin/main", "main",
                  "1b040a826f6ab30bac0fd9529b83204e02f96074")
ORACLE591_SHA = "5a0cb60fc3def6c5ff3234195b2b8e9b578434c0ba8b65a212bd2f9bf0fe2fe2"
ORACLE604_PATH = "docs/evidence/data/dyn-604-dyn591-recount-checks.csv"
ORACLE604_REFS = ("origin/fleet/dyn-604-dyn591-recount",
                  "fleet/dyn-604-dyn591-recount",
                  "origin/t3/dyn-604-dyn591-recount",
                  "t3/dyn-604-dyn591-recount", "origin/main", "main",
                  "361bd7761eb28a5dfca586d527b0fa09edc3edac")
ORACLE604_SHA = "e92496a3a71271277c9df4ec66705aeb08f93c5b14a8521e3a2086986e340b02"
ORACLE615_PATH = "docs/evidence/data/dyn-615-dyn604-recount-checks.csv"
ORACLE615_REFS = ("7710079685cb066acf57dba129930b1256c59869",
                  "origin/fleet/dyn-615-dyn604-recount",
                  "fleet/dyn-615-dyn604-recount",
                  "origin/t3/dyn-615-dyn604-recount",
                  "t3/dyn-615-dyn604-recount")
ORACLE615_SHA = "1711a9eac151f64f361936854ac7a601b5575c1e0430e48e37e5f84ba3549302"
ORACLE627_PATH = "docs/evidence/data/dyn-627-dyn615-recount-checks.csv"
ORACLE627_REFS = ("54d90b77a46df5ef6309167b2f98f4e9bcf8b20b",
                  "origin/fleet/dyn-627-dyn615-recount",
                  "fleet/dyn-627-dyn615-recount",
                  "origin/t3/dyn-627-dyn615-recount",
                  "t3/dyn-627-dyn615-recount")
ORACLE627_SHA = "2b06283046c4e7f32441e635181732b0a67d95239a08801885ac13df248be864"
ORACLE645_PATH = "docs/evidence/data/dyn-645-dyn627-recount-checks.csv"
ORACLE645_REFS = ("bcc3d49bcbaf9859330c187fbd9732a1d6fc1e93",
                  "origin/fleet/dyn-645-dyn627-recount",
                  "fleet/dyn-645-dyn627-recount",
                  "origin/t3/dyn-645-dyn627-recount",
                  "t3/dyn-645-dyn627-recount")
ORACLE645_SHA = "e47a06738656835a3d3749aa1af24dc238a0b2e932021629882f183b37eabadc"
ORACLE650_PATH = "docs/evidence/data/dyn-650-dyn645-recount-checks.csv"
ORACLE650_REFS = ("e8b2ce27685663706e164c1fbea39e8092d3919f",
                  "origin/fleet/dyn-650-dyn645-recount",
                  "fleet/dyn-650-dyn645-recount",
                  "origin/t3/dyn-650-dyn645-recount",
                  "t3/dyn-650-dyn645-recount")
ORACLE650_SHA = "d0c317974ace32b4148120c01a9e5c589e299901431d0e057f02253024abf010"
ORACLE667_PATH = "docs/evidence/data/dyn-667-dyn650-recount-checks.csv"
ORACLE667_REFS = ("ae04a4ea827918a64a1a40139e6df722a9a808f3",
                  "origin/fleet/dyn-667-dyn650-recount",
                  "fleet/dyn-667-dyn650-recount",
                  "origin/t3/dyn-667-dyn650-recount",
                  "t3/dyn-667-dyn650-recount", "origin/main", "main")
ORACLE667_SHA = "d6c8903779b74fd9a0b5d26234c42e39f484b04d0d242ee1340ff7846f528466"
ORACLE674_PATH = "docs/evidence/data/dyn-674-dyn667-recount-checks.csv"
ORACLE674_REFS = ("38028120d71ad3ac68522101be0f021905fa3a26",
                   "origin/fleet/dyn-674-dyn667-recount",
                   "fleet/dyn-674-dyn667-recount",
                   "origin/t3/dyn-674-dyn667-recount",
                   "t3/dyn-674-dyn667-recount", "origin/main", "main")
ORACLE674_SHA = "721eda90088fb154d816fd861e9078d373f506dfa81cb13cace89f71709b5bfb"
ORACLE692_PATH = "docs/evidence/data/dyn-692-dyn674-recount-checks.csv"
ORACLE692_REFS = ("7b444beaafff29e20713dfc005723699a9b83dbd",
                  "origin/fleet/dyn-692-dyn674-recount",
                  "fleet/dyn-692-dyn674-recount",
                  "origin/t3/dyn-692-dyn674-recount",
                  "t3/dyn-692-dyn674-recount", "origin/main", "main")
ORACLE692_SHA = "22a013f549bb7efe2d1978c6df1daf9553c3c35b381c312f771fa78cf0b739f9"
ORACLE701_PATH = "docs/evidence/data/dyn-701-dyn692-recount-checks.csv"
ORACLE701_REFS = ("d1f31d39594e3395ff44c86f6064ec2a5728d18a",
                  "origin/fleet/dyn-701-dyn692-recount",
                  "fleet/dyn-701-dyn692-recount",
                  "origin/t3/dyn-701-dyn692-recount",
                  "t3/dyn-701-dyn692-recount", "origin/main", "main")
ORACLE701_SHA = "9b7a69f3f73df017c0b55eb58eb428d6a58ab227f51cbbd6e8e712e6c9176655"
ORACLE712_PATH = "docs/evidence/data/dyn-712-dyn701-recount-checks.csv"
ORACLE712_REFS = ("370415f1fffdca64b80da08cbc3edecf2812ca07",
                  "origin/fleet/dyn-712-dyn701-recount",
                  "fleet/dyn-712-dyn701-recount",
                  "origin/t3/dyn-712-dyn701-recount",
                  "t3/dyn-712-dyn701-recount", "origin/main", "main")
ORACLE712_SHA = "8c17556bfa3e09028f4a4af9f92eb770f794021498abe54605df096e3d2fd5ad"
ORACLE729_PATH = "docs/evidence/data/dyn-729-dyn712-recount-checks.csv"
ORACLE729_REFS = ("a48a4b9f34ce438b43539b209ba7b27c5dc494f8",
                  "origin/fleet/dyn-729-dyn712-recount",
                  "fleet/dyn-729-dyn712-recount",
                  "origin/t3/dyn-729-dyn712-recount",
                  "t3/dyn-729-dyn712-recount", "origin/main", "main")
ORACLE729_SHA = "4b4f7fe5a910c5e8e5970b140205277aae03b2b6628a2594c54f2cc0f411019a"
ORACLE740_PATH = "docs/evidence/data/dyn-740-dyn729-recount-checks.csv"
ORACLE740_REFS = ("0d8f5541a3793079aa27eb3f128b464f9dda0352",
                  "origin/fleet/dyn-740-dyn729-recount",
                  "fleet/dyn-740-dyn729-recount",
                  "origin/t3/dyn-740-dyn729-recount",
                  "t3/dyn-740-dyn729-recount")
ORACLE740_SHA = "fac393926eb4ad63e5878ad78d80d759a252781bd6ab54680002bcf6546a1805"
ORACLE756_PATH = "docs/evidence/data/dyn-756-dyn740-recount-checks.csv"
ORACLE756_REFS = ("489171778ea17416b597df1570d04a4a62d39a48",
                  "origin/fleet/dyn-756-dyn740-recount",
                  "fleet/dyn-756-dyn740-recount",
                  "origin/t3/dyn-756-dyn740-recount",
                  "t3/dyn-756-dyn740-recount", "origin/main", "main")
ORACLE756_SHA = "50329094052faee601289703349c1371e87b2ab9b7b0b381039f449ec79b148c"
ORACLE782_PATH = "docs/evidence/data/dyn-782-dyn756-recount-checks.csv"
ORACLE782_REFS = ("fe7e617b",
                  "origin/fleet/dyn-782-dyn756-recount",
                  "fleet/dyn-782-dyn756-recount",
                  "origin/t3/dyn-782-dyn756-recount",
                  "t3/dyn-782-dyn756-recount")
OUT = DATA / "dyn-797-dyn782-recount-checks.csv"
INV = "BRepCheck_InvalidWire"
SLF = "BRepCheck_SelfIntersectingWire"
NEG_PREFIX = "75756ce67e"


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def rows_of(raw):
    return list(csv.reader(io.StringIO(raw.decode("utf-8"))))[1:]


def resolve(repo_path, refs):
    local = ROOT / repo_path
    if local.exists():
        return local.read_bytes()
    for ref in refs:
        got = subprocess.run(["git", "show", f"{ref}:{repo_path}"], cwd=ROOT,
                             capture_output=True, check=False)
        if got.returncode == 0 and got.stdout:
            return got.stdout
    raise SystemExit(f"not found locally or on {refs}")


def prefix_rows(ticket):
    matches = sorted(DATA.glob(f"dyn-{ticket}-*-checks.csv"))
    if not matches:
        raise SystemExit(f"dyn-{ticket} checks CSV missing in tree")
    return matches[0]


def main():
    status = read_csv(STATUS)
    measure = read_csv(MEASURE)
    dev_all = read_csv(DEV125)
    ref_all = read_csv(REFUSALS52)
    oracle391_raw = resolve(ORACLE391_PATH, ORACLE391_REFS)
    oracle406_raw = resolve(ORACLE406_PATH, ORACLE406_REFS)
    oracle420_raw = resolve(ORACLE420_PATH, ORACLE420_REFS)
    oracle434_raw = resolve(ORACLE434_PATH, ORACLE434_REFS)
    oracle451_raw = resolve(ORACLE451_PATH, ORACLE451_REFS)
    oracle461_raw = resolve(ORACLE461_PATH, ORACLE461_REFS)
    oracle475_raw = resolve(ORACLE475_PATH, ORACLE475_REFS)
    oracle490_raw = resolve(ORACLE490_PATH, ORACLE490_REFS)
    oracle501_raw = resolve(ORACLE501_PATH, ORACLE501_REFS)
    oracle516_raw = resolve(ORACLE516_PATH, ORACLE516_REFS)
    oracle532_raw = resolve(ORACLE532_PATH, ORACLE532_REFS)
    oracle545_raw = resolve(ORACLE545_PATH, ORACLE545_REFS)
    oracle556_raw = resolve(ORACLE556_PATH, ORACLE556_REFS)
    oracle571_raw = resolve(ORACLE571_PATH, ORACLE571_REFS)
    oracle591_raw = resolve(ORACLE591_PATH, ORACLE591_REFS)
    oracle604_raw = resolve(ORACLE604_PATH, ORACLE604_REFS)
    oracle615_raw = resolve(ORACLE615_PATH, ORACLE615_REFS)
    oracle627_raw = resolve(ORACLE627_PATH, ORACLE627_REFS)
    oracle645_raw = resolve(ORACLE645_PATH, ORACLE645_REFS)
    oracle650_raw = resolve(ORACLE650_PATH, ORACLE650_REFS)
    oracle667_raw = resolve(ORACLE667_PATH, ORACLE667_REFS)
    oracle674_raw = resolve(ORACLE674_PATH, ORACLE674_REFS)
    oracle692_raw = resolve(ORACLE692_PATH, ORACLE692_REFS)
    oracle701_raw = resolve(ORACLE701_PATH, ORACLE701_REFS)
    oracle712_raw = resolve(ORACLE712_PATH, ORACLE712_REFS)
    oracle729_raw = resolve(ORACLE729_PATH, ORACLE729_REFS)
    oracle740_raw = resolve(ORACLE740_PATH, ORACLE740_REFS)
    oracle756_raw = resolve(ORACLE756_PATH, ORACLE756_REFS)
    oracle782_raw = resolve(ORACLE782_PATH, ORACLE782_REFS)
    oracle = {r[0]: r for r in rows_of(oracle782_raw)}
    oracle378_raw = resolve(ORACLE378_PATH, ORACLE378_REFS)
    oracle368_raw = resolve(ORACLE368_PATH, ORACLE368_REFS)
    oracle357_raw = resolve(ORACLE357_PATH, ORACLE357_REFS)
    by_id = {r["part_id"]: r for r in status}
    dev = {r["sha256"]: r for r in dev_all}
    ref52 = {r["sha256"]: r for r in ref_all}
    neg_id = next(p for p in by_id if p.startswith(NEG_PREFIX))
    out_rows = []
    obs = {}

    def emit(cid):
        exp = oracle[cid]
        row = [cid, exp[1], exp[2], exp[3], str(obs[cid]),
               "MATCH" if exp[3] == str(obs[cid]) else "MISMATCH"]
        out_rows.append(row)

    def emit_extra(cid, category, description, expected, observed):
        if cid in oracle:
            exp_row = oracle[cid]
            category, description, expected = exp_row[1], exp_row[2], exp_row[3]
        exp, got = str(expected), str(observed)
        out_rows.append([cid, category, description, exp, got,
                         "MATCH" if exp == got else "MISMATCH"])

    # C001-C004 hashes of the four primary sources
    for cid, path in zip(("C001", "C002", "C003", "C004"),
                         (STATUS, MEASURE, DEV125, REFUSALS52)):
        obs[cid] = sha(path.read_bytes())
        emit(cid)

    short = [r["primary_cause"].removeprefix("BRepCheck_") for r in status]
    tokens = [set(r["occt_statuses"].split(";")) for r in status]
    obs.update({
        "C005": len(status), "C006": len(by_id),
        "C007": sum(r["status"] == "validation_failed" for r in status),
        "C008": sum(r["status"] == "exact_ok" for r in status),
        "C009": sum(p == "InvalidWire" for p in short),
        "C010": sum(p == "SelfIntersectingWire" for p in short),
        "C011": ";".join(sorted({r["primary_cause"] for r in status})),
        "C012": sum(r["brepcheck_source"] == "wire-census" for r in status),
        "C013": sum("BRepCheck_CheckFail" in r["primary_cause"] + r["occt_statuses"]
                    for r in status),
        "C014": sum(r["primary_cause"] == r["occt_statuses"].split(";")[0]
                    for r in status),
        "C015": sum(t == {SLF} for t in tokens),
        "C016": sum(t == {INV} for t in tokens),
        "C017": sum(t == {INV, SLF} for t in tokens),
        "C018": sum(r["rule1_ok"] == "True" for r in status),
        "C019": sum(r["rule2_ok"] == "False" for r in status),
        "C020": sum(r["rule3_ok"] == "True" for r in status),
        "C021": sum(r["rule3_ok"] == "False" for r in status),
        "C022": ";".join(r["part_id"][:10] for r in status
                         if r["rule3_ok"] == "False"),
        "C025": sum(int(r["brepcheck_bad_wires"]) > 0 for r in status),
        "C026": sum(int(r["n_solids"]) for r in status),
    })
    total_bad = sum(int(r["brepcheck_bad_wires"]) for r in status)
    total_seam = sum(int(r["brepcheck_seam_edges"]) for r in status)
    obs["C023"], obs["C024"] = total_bad, total_seam
    for cid in [f"C{i:03d}" for i in range(5, 27)]:
        emit(cid)

    def rep(prefix):
        r = next(x for x in status if x["part_id"].startswith(prefix))
        return ";".join((r["brepcheck_bad_wires"], r["brepcheck_seam_edges"],
                         r["n_solids"], r["rule3_ok"]))

    obs["C027"], obs["C028"] = rep("04adbcb7d6"), rep(NEG_PREFIX)
    emit("C027")
    emit("C028")

    def refusal_rebuilt(r):
        return (f"rule2: solids={r['n_solids']} valid=False free_edges=0 "
                f"volume={r['volume_mm3']} "
                f"statuses={r['occt_statuses'].split(';')} "
                f"brepcheck=wire-census:bad_wires={r['brepcheck_bad_wires']},"
                f"seam_edges={r['brepcheck_seam_edges']}")

    obs["C029"] = sum(refusal_rebuilt(r) == r["refusal"] for r in status)
    obs["C030"] = sum(math.isclose(
        abs(float(r["volume_mm3"]) - float(r["mesh_volume_mm3"]))
        / float(r["mesh_volume_mm3"]), float(r["rel_volume_err"]),
        rel_tol=1e-12, abs_tol=1e-18) for r in status)
    emit("C029")
    emit("C030")

    group = [r for r in dev_all if r["primary_cause"] == "BRepCheck_CheckFail"]
    flag = {"1": "True", "0": "False", "True": "True", "False": "False"}
    obs.update({
        "C031": len(group), "C032": set(by_id) == {r["sha256"] for r in group},
        "C033": sum(r["occt_statuses"] == "BRepCheck_CheckFail" for r in group),
        "C034": sum((flag[dev[p]["rule1_ok"]], flag[dev[p]["rule2_ok"]],
                     flag[dev[p]["rule3_ok"]])
                    == (r["rule1_ok"], r["rule2_ok"], r["rule3_ok"])
                    for p, r in by_id.items()),
        "C035": sum(all(dev[p][k] == r[k] for k in
                        ("n_solids", "n_faces", "mesh_volume_mm3",
                         "max_vertex_dist_mm")) for p, r in by_id.items()),
        "C036": sum(dev[p]["volume_mm3"] == r["volume_mm3"]
                    for p, r in by_id.items()),
        "C037": sum(dev[p]["rel_volume_err"] == r["rel_volume_err"]
                    for p, r in by_id.items()),
        "C038": ";".join(r["part_id"][:10] for p, r in by_id.items()
                         if dev[p]["volume_mm3"] != r["volume_mm3"]),
        "C039": sum(dev[p]["local_path"].startswith("corpus/")
                    for p in by_id),
        "C040": sum("heldout" in dev[p]["local_path"].lower()
                    for p in by_id),
    })
    for cid in [f"C{i:03d}" for i in range(31, 41)]:
        emit(cid)

    summary = {r["metric"]: r["value"] for r in measure
               if r["scope"] == "summary"}
    per_solid = {}
    for r in measure:
        if r["scope"] != "summary":
            per_solid.setdefault(r["scope"], {})[r["metric"]] = r["value"]
    s0, s1 = per_solid.get("solid-0", {}), per_solid.get("solid-1", {})
    obs.update({
        "C041": len(measure), "C042": len({r["part_id"] for r in measure}),
        "C043": measure[0]["part_id"] if measure else "",
        "C044": sum(r["scope"] == "summary" for r in measure),
        "C045": sum(r["scope"] == "solid-0" for r in measure),
        "C046": sum(r["scope"] == "solid-1" for r in measure),
        "C047": sum(n - 1 for n in Counter((r["scope"], r["metric"])
                                           for r in measure).values() if n > 1),
    })
    for cid in [f"C{i:03d}" for i in range(41, 48)]:
        emit(cid)
    for cid, metric in zip([f"C{i:03d}" for i in range(48, 64)],
                           ("step_sha256", "step_bytes", "n_solids", "n_shells",
                            "n_faces_step", "n_faces_occt", "is_valid",
                            "total_volume_mm3", "solid_volume_sum_mm3",
                            "reversed_solid_volume_sum_mm3",
                            "total_minus_solid_sum_mm3",
                            "per_solid_negative_count", "has_voids",
                            "shared_faces", "faces_extent_gt_10mm",
                            "mesh_volume_mm3")):
        obs[cid] = summary.get(metric, "")
        emit(cid)
    solid_sum = float(s0["volume_mm3"]) + float(s1["volume_mm3"])
    obs.update({
        "C064": s0.get("volume_mm3", ""), "C065": s1.get("volume_mm3", ""),
        "C066": repr(-float(s0.get("volume_mm3", "nan"))),
        "C067": repr(-float(s1.get("volume_mm3", "nan"))),
        "C068": repr(solid_sum),
        "C069": repr(float(s0["reversed_volume_mm3"])
                     + float(s1["reversed_volume_mm3"])),
        "C070": repr(float(summary["total_volume_mm3"]) - solid_sum),
        "C071": sum(float(s["volume_mm3"]) < 0 for s in (s0, s1)),
        "C072": f"{s0.get('shell_orientation', '')};{s1.get('shell_orientation', '')}",
        "C073": f"{s0.get('solid_orientation', '')};{s1.get('solid_orientation', '')}",
        "C074": int(s0["n_shells"]) + int(s1["n_shells"]),
        "C075": int(s0["n_faces"]) + int(s1["n_faces"]),
        "C076": int(s0["faces_extent_gt_10mm"]) + int(s1["faces_extent_gt_10mm"]),
        "C077": f"{s0.get('is_valid', '')};{s1.get('is_valid', '')}",
        "C078": by_id[neg_id]["volume_mm3"],
        "C079": by_id[neg_id]["mesh_volume_mm3"],
        "C080": by_id[neg_id]["n_solids"], "C081": by_id[neg_id]["n_faces"],
    })
    for cid in [f"C{i:03d}" for i in range(64, 82)]:
        emit(cid)
    exact_axes, within_all, nonexact = 0, True, []
    for ax in ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax"):
        pool = (float(s0[f"bbox_{ax}"]), float(s1[f"bbox_{ax}"]))
        union = min(pool) if ax.endswith("min") else max(pool)
        step_val = float(summary[f"step_bbox_{ax}"])
        if step_val == union:
            exact_axes += 1
        else:
            nonexact.append(ax)
        within_all &= abs(step_val - union) <= 1e-9
    obs["C082"], obs["C083"] = exact_axes, within_all
    emit("C082")
    emit("C083")
    for cid, metric in zip([f"C{i:03d}" for i in range(84, 90)],
                           ("mesh_bbox_xmin", "mesh_bbox_xmax", "step_bbox_xmin",
                            "step_bbox_xmax", "step_bbox_zmin", "step_bbox_zmax")):
        obs[cid] = summary.get(metric, "")
        emit(cid)

    family = [r for r in group
              if (r["rule1_ok"], r["rule2_ok"], r["rule3_ok"]) == ("1", "0", "1")]
    family_ids = {r["sha256"] for r in family}
    join_ids = [p for p in by_id
                if ref52.get(p, {}).get("sub_mechanism") == "occt-checkfail"]
    pid04 = next(p for p in by_id if p.startswith("04adbcb7d6"))
    pid358 = next(p for p in by_id if p.startswith("3586266398"))
    join_bad = sum(int(by_id[p]["brepcheck_bad_wires"]) for p in join_ids)
    join_seam = sum(int(by_id[p]["brepcheck_seam_edges"]) for p in join_ids)
    join52_bad = sum(int(ref52[p]["deep_bad_wires"]) for p in join_ids)
    join52_seam = sum(int(ref52[p]["deep_seam_edges"]) for p in join_ids)
    obs.update({
        "C090": len(family), "C091": family_ids == set(by_id) - {neg_id},
        "C092": family_ids <= set(by_id), "C093": len(join_ids),
        "C094": join52_bad, "C095": join52_seam,
        "C096": sum(int(ref52[p]["deep_bad_shells"]) for p in join_ids),
        "C097": set(join_ids) <= family_ids <= set(by_id),
        "C098": ";".join(p[:10] for p in by_id if p in family_ids - set(join_ids)),
        "C099": ref52[pid04]["sub_mechanism"],
        "C100": ref52[neg_id]["sub_mechanism"],
        "C101": len(join_ids),
        "C102": ";".join(r["part_id"][:10] for r in status
                         if r["part_id"] not in set(join_ids)),
        "C103": join_bad, "C104": join_seam,
        "C105": join_bad + int(by_id[pid04]["brepcheck_bad_wires"])
        + int(by_id[neg_id]["brepcheck_bad_wires"]),
        "C106": join_seam + int(by_id[pid04]["brepcheck_seam_edges"])
        + int(by_id[neg_id]["brepcheck_seam_edges"]),
        "C107": sum(by_id[p]["brepcheck_bad_wires"] == ref52[p]["deep_bad_wires"]
                    for p in join_ids),
        "C108": sum(by_id[p]["brepcheck_seam_edges"] == ref52[p]["deep_seam_edges"]
                    for p in join_ids),
        "C109": ";".join(p[:10] for p in join_ids
                         if by_id[p]["brepcheck_bad_wires"]
                         != ref52[p]["deep_bad_wires"]),
        "C110": f"{by_id[pid358]['brepcheck_bad_wires']};{ref52[pid358]['deep_bad_wires']}",
        "C111": join_bad - join52_bad,
    })
    for cid in [f"C{i:03d}" for i in range(90, 112)]:
        emit(cid)

    raw195 = prefix_rows(195).read_bytes()
    rows195 = rows_of(raw195)
    obs["C112"] = len(rows195)
    obs["C113"] = sum(r[3] == r[4] and r[5] == "MATCH" for r in rows195)
    obs["C114"] = sha(raw195)
    for cid in ("C112", "C113", "C114"):
        emit(cid)
    lines = {t: prefix_rows(t).read_bytes().splitlines()
             for t in (206, 213, 220, 225)}
    rows213 = rows_of(prefix_rows(213).read_bytes())
    obs["C115"] = (f"{len(rows213)} rows; first111==dyn206:"
                   f"{lines[213][1:112] == lines[206][1:112]}; "
                   f"tail3==provenance:{rows213[-3:] == out_rows[111:114]}")
    emit("C115")
    rows220 = rows_of(prefix_rows(220).read_bytes())
    obs["C116"] = (f"{len(rows220)} rows; first114==dyn213:"
                   f"{lines[220][1:115] == lines[213][1:115]}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in rows220)}")
    emit("C116")

    for i, cid in enumerate([f"C{j:03d}" for j in range(117, 129)]):
        r = status[i]
        obs[cid] = ";".join((r["primary_cause"].removeprefix("BRepCheck_"),
                             r["brepcheck_bad_wires"], r["brepcheck_seam_edges"],
                             r["n_solids"], r["rule3_ok"]))
        emit(cid)

    # Composition gates C129+ : predecessor CSV vs lines / recomputed rows.
    def comp_gate(cid, sha_cid, ticket, n_rows, label):
        matches = sorted(DATA.glob(f"dyn-{ticket}-*-checks.csv"))
        if matches:
            raw = matches[0].read_bytes()
        elif ticket == 260:
            raw = resolve(
                "docs/evidence/data/dyn-260-dyn256-recount-checks.csv",
                ("origin/fleet/dyn-260-dyn256-recount",
                 "fleet/dyn-260-dyn256-recount",
                 "origin/t3/dyn-260-dyn256-recount",
                 "t3/dyn-260-dyn256-recount", "origin/main", "main"))
        else:
            raise SystemExit(f"dyn-{ticket} checks CSV missing")
        obs[cid] = (f"{n_rows} rows; first{n_rows}=={label}:"
                    f"{rows_of(raw) == out_rows}; "
                    f"allMATCH:{all(r[5] == 'MATCH' for r in rows_of(raw))}")
        emit(cid)
        obs[sha_cid] = sha(raw)
        emit(sha_cid)
        return raw

    raw231 = prefix_rows(231).read_bytes()
    rows231 = rows_of(raw231)
    obs["C129"] = (f"{len(rows231)} rows; first128==dyn225:"
                   f"{raw231.splitlines()[1:129] == lines[225][1:129]}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in rows231)}")
    emit("C129")
    obs["C130"] = sha(raw231)
    emit("C130")
    for cid, prefix in zip([f"C{i:03d}" for i in range(131, 141)],
                           ("2b7d5e73dd", "3586266398", "5eac5773b3", "6a53ddc2d2",
                            "998e4b3944", "9da604ebd4", "b04ed01f8a", "c0315f35c8",
                            "c93c92f909", "e4f41b6c48")):
        pid = next(p for p in by_id if p.startswith(prefix))
        obs[cid] = f"{ref52[pid]['deep_bad_wires']};{ref52[pid]['deep_seam_edges']}"
        emit(cid)

    def decomp(cid):
        emit(cid)

    def blk(cid, value):
        obs[cid] = value
        decomp(cid)

    bad_prim, seam_prim = defaultdict(int), defaultdict(int)
    bad_sol, seam_sol, faces_sol, sum_sol = (defaultdict(int) for _ in range(4))
    faces_prim, sum_prim, bad_pat, seam_pat, pat_fg = (defaultdict(int)
                                                       for _ in range(5))

    def pattern(r):
        toks = tuple(t.removeprefix("BRepCheck_")
                     for t in r["occt_statuses"].split(";"))
        if toks == ("InvalidWire",):
            return "InvPure"
        if toks == ("SelfIntersectingWire",):
            return "SelfPure"
        return "Mixed"

    for r in status:
        b, s = int(r["brepcheck_bad_wires"]), int(r["brepcheck_seam_edges"])
        bad_prim[r["primary_cause"]] += b
        seam_prim[r["primary_cause"]] += s
        bad_sol[r["n_solids"]] += b
        seam_sol[r["n_solids"]] += s
        faces_sol[r["n_solids"]] += int(r["n_faces"])
        sum_sol[r["n_solids"]] += b + s
        faces_prim[r["primary_cause"]] += int(r["n_faces"])
        sum_prim[r["primary_cause"]] += b + s
        bad_pat[pattern(r)] += b
        seam_pat[pattern(r)] += s
        pat_fg[pattern(r)] += b + s
    rel_desc = sorted(status, key=lambda r: float(r["rel_volume_err"]),
                      reverse=True)
    rel_asc = sorted(status, key=lambda r: float(r["rel_volume_err"]))

    def rel_at(k):
        return (f"{rel_desc[k]['part_id'][:10]}:{rel_desc[k]['rel_volume_err']};"
                f"{rel_asc[k]['part_id'][:10]}:{rel_asc[k]['rel_volume_err']}")

    def full_list(cid, key, fmt):
        ordered = sorted(status, key=key, reverse=True)
        blk(cid, ";".join(fmt(r) for r in ordered))

    def median(vals):
        ordered = sorted(vals)
        return (ordered[5] + ordered[6]) / 2

    def subset(cid, pred):
        sel = [r for r in status if pred(r)]
        blk(cid, f"{len(sel)};" + ";".join(r["part_id"][:10] for r in sel))

    def spans(scope_map, prefix):
        return ";".join(repr(float(scope_map[f"{prefix}{ax}max"])
                             - float(scope_map[f"{prefix}{ax}min"]))
                        for ax in ("x", "y", "z"))

    def centers(scope_map, prefix):
        return ";".join(repr((float(scope_map[f"{prefix}{ax}min"])
                              + float(scope_map[f"{prefix}{ax}max"])) / 2)
                        for ax in ("x", "y", "z"))

    comp_gate("C141", "C142", 235, 140, "recomputed")
    blk("C143", f"{bad_prim[INV]};{bad_prim[SLF]};{bad_prim[INV] + bad_prim[SLF]}")
    blk("C144", f"{seam_prim[INV]};{seam_prim[SLF]};{seam_prim[INV] + seam_prim[SLF]}")
    blk("C145", f"{bad_sol['1']};{bad_sol['2']};{seam_sol['1']};{seam_sol['2']}")
    blk("C146", f"{faces_sol['1'] + faces_sol['2']};{faces_sol['1']};{faces_sol['2']}")
    blk("C147", ";".join(r["part_id"][:10] for r in status
                         if int(r["brepcheck_seam_edges"]) == 0))
    js = sorted(join_ids, key=lambda p: p[:10])
    blk("C148", ";".join(str(int(by_id[p]["brepcheck_bad_wires"])
                            - int(ref52[p]["deep_bad_wires"])) for p in js)
        + "|" + ";".join(str(int(by_id[p]["brepcheck_seam_edges"])
                             - int(ref52[p]["deep_seam_edges"])) for p in js))
    blk("C149", ";".join(nonexact))
    blk("C150", f"{by_id[pid04]['volume_mm3']};{dev[pid04]['volume_mm3']}")
    comp_gate("C151", "C152", 239, 150, "recomputed")
    blk("C153", f"{faces_prim[INV]};{faces_prim[SLF]};{faces_prim[INV] + faces_prim[SLF]}")
    blk("C154", f"{sum_prim[INV]};{sum_prim[SLF]};{sum_prim[INV] + sum_prim[SLF]}")
    max_bad = max(int(r["brepcheck_bad_wires"]) for r in status)
    max_seam = max(int(r["brepcheck_seam_edges"]) for r in status)
    blk("C155", ";".join(f"{r['part_id'][:10]}:{r['brepcheck_bad_wires']}"
                         for r in status if int(r["brepcheck_bad_wires"]) == max_bad)
        + ";" + ",".join(f"{r['part_id'][:10]}:{r['brepcheck_seam_edges']}"
                         for r in status if int(r["brepcheck_seam_edges"]) == max_seam))
    subset("C156", lambda r: int(r["brepcheck_bad_wires"]) >= 10)
    subset("C157", lambda r: int(r["brepcheck_seam_edges"]) >= 20)
    blk("C158", f"{rel_desc[0]['part_id'][:10]}:{rel_desc[0]['rel_volume_err']};"
                f"{rel_desc[-1]['part_id'][:10]}:{rel_desc[-1]['rel_volume_err']}")
    blk("C159", f"{repr(float(s0['volume_mm3']) - float(s1['volume_mm3']))};"
                f"{int(s0['n_faces']) - int(s1['n_faces'])};"
                f"{int(s0['faces_extent_gt_10mm']) - int(s1['faces_extent_gt_10mm'])}")
    tok_counts = Counter(t for r in status for t in r["occt_statuses"].split(";"))
    blk("C160", f"{tok_counts[INV]};{tok_counts[SLF]}")
    comp_gate("C161", "C162", 241, 160, "recomputed")
    blk("C163", f"{sum_sol['1']};{sum_sol['2']};{sum_sol['1'] + sum_sol['2']}")
    fmax = max(status, key=lambda r: int(r["n_faces"]))
    fmin = min(status, key=lambda r: int(r["n_faces"]))
    blk("C164", f"{fmax['part_id'][:10]}:{fmax['n_faces']};"
                f"{fmin['part_id'][:10]}:{fmin['n_faces']}")
    subset("C165", lambda r: int(r["brepcheck_bad_wires"])
           + int(r["brepcheck_seam_edges"]) >= 20)
    blk("C166", f"{join52_bad + join52_seam};{join_bad + join_seam}")
    mesh_vol, total_vol = float(summary["mesh_volume_mm3"]), float(summary["total_volume_mm3"])
    blk("C167", f"{repr(mesh_vol - total_vol)};{repr(abs(total_vol) / mesh_vol)}")
    cross = Counter()
    for r in status:
        cross[(r["primary_cause"], pattern(r))] += 1
    blk("C168", f"{cross[(INV, 'InvPure')]};{cross[(INV, 'Mixed')]};"
                f"{cross[(SLF, 'SelfPure')]}")
    full_list("C169", lambda r: int(r["brepcheck_bad_wires"]),
              lambda r: f"{r['part_id'][:10]}:{r['brepcheck_bad_wires']}")
    blk("C170", rel_at(1))
    comp_gate("C171", "C172", 244, 170, "recomputed")
    full_list("C173", lambda r: int(r["brepcheck_seam_edges"]),
              lambda r: f"{r['part_id'][:10]}:{r['brepcheck_seam_edges']}")
    full_list("C174", lambda r: int(r["brepcheck_bad_wires"])
              + int(r["brepcheck_seam_edges"]),
              lambda r: f"{r['part_id'][:10]}:"
                        f"{int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges'])}")
    dmax = max(status, key=lambda r: float(r["max_vertex_dist_mm"]))
    dmin = min(status, key=lambda r: float(r["max_vertex_dist_mm"]))
    blk("C175", f"{dmax['part_id'][:10]}:{dmax['max_vertex_dist_mm']};"
                f"{dmin['part_id'][:10]}:{dmin['max_vertex_dist_mm']}")
    subset("C176", lambda r: int(r["brepcheck_bad_wires"])
           + int(r["brepcheck_seam_edges"]) < 10)
    blk("C177", repr(float(s1["volume_mm3"]) / float(s0["volume_mm3"])))
    blk("C178", spans(summary, "step_bbox_"))
    join_faces = sum(int(by_id[p]["n_faces"]) for p in join_ids)
    nonjoin = [r for r in status if r["part_id"] not in set(join_ids)]
    nonjoin_faces = sum(int(r["n_faces"]) for r in nonjoin)
    blk("C179", f"{join_faces};{nonjoin_faces};{join_faces + nonjoin_faces}")
    blk("C180", rel_at(2))
    comp_gate("C181", "C182", 247, 180, "recomputed")
    full_list("C183", lambda r: float(r["max_vertex_dist_mm"]),
              lambda r: f"{r['part_id'][:10]}:{r['max_vertex_dist_mm']}")
    full_list("C184", lambda r: int(r["n_faces"]),
              lambda r: f"{r['part_id'][:10]}:{r['n_faces']}")
    seam10 = [r for r in status if int(r["brepcheck_seam_edges"]) >= 10]
    subset("C185", lambda r: int(r["brepcheck_seam_edges"]) >= 10)
    blk("C186", spans(summary, "mesh_bbox_"))
    abs_total = abs(total_vol)
    blk("C187", f"{repr(abs(float(s0['volume_mm3'])) / abs_total)};"
                f"{repr(abs(float(s1['volume_mm3'])) / abs_total)}")
    blk("C188", f"{join_bad + join_seam};"
                f"{sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in nonjoin)};"
                f"{total_bad + total_seam}")
    blk("C189", spans(s0, "bbox_") + "|" + spans(s1, "bbox_"))
    blk("C190", rel_at(3))
    comp_gate("C191", "C192", 250, 190, "recomputed")
    blk("C193", rel_at(4))
    full_list("C194", lambda r: float(r["volume_mm3"]),
              lambda r: f"{r['part_id'][:10]}:{r['volume_mm3']}")
    blk("C195", f"{pat_fg['InvPure']};{pat_fg['Mixed']};{pat_fg['SelfPure']};"
                f"{pat_fg['InvPure'] + pat_fg['Mixed'] + pat_fg['SelfPure']}")
    subset("C196", lambda r: int(r["brepcheck_bad_wires"]) >= 5
           and int(r["brepcheck_seam_edges"]) >= 5)
    rev_sum = float(summary["reversed_solid_volume_sum_mm3"])
    blk("C197", f"{repr(abs(float(s0['volume_mm3'])) / rev_sum)};"
                f"{repr(abs(float(s1['volume_mm3'])) / rev_sum)}")
    blk("C198", centers(summary, "step_bbox_"))
    blk("C199", ";".join(f"{median([int(r[k]) for r in status]):g}"
                         for k in ("brepcheck_bad_wires", "brepcheck_seam_edges",
                                   "n_faces")))
    rest = [r for r in status if int(r["brepcheck_seam_edges"]) < 10]
    blk("C200", f"{sum(int(r['n_faces']) for r in seam10)};"
                f"{sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in seam10)};"
                f"{sum(int(r['n_faces']) for r in rest)};"
                f"{sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in rest)}")
    comp_gate("C201", "C202", 254, 200, "recomputed")
    blk("C203", rel_at(5))
    full_list("C204", lambda r: float(r["mesh_volume_mm3"]),
              lambda r: f"{r['part_id'][:10]}:{r['mesh_volume_mm3']}")
    blk("C205", f"{bad_pat['InvPure']};{bad_pat['Mixed']};{bad_pat['SelfPure']};"
                f"{bad_pat['InvPure'] + bad_pat['Mixed'] + bad_pat['SelfPure']}")
    blk("C206", f"{seam_pat['InvPure']};{seam_pat['Mixed']};{seam_pat['SelfPure']};"
                f"{seam_pat['InvPure'] + seam_pat['Mixed'] + seam_pat['SelfPure']}")
    subset("C207", lambda r: int(r["brepcheck_bad_wires"])
           + int(r["brepcheck_seam_edges"]) >= 30)
    blk("C208", centers(summary, "mesh_bbox_"))
    blk("C209", centers(s0, "bbox_") + "|" + centers(s1, "bbox_"))
    blk("C210", repr(median([float(r["rel_volume_err"]) for r in status])))
    comp_gate("C211", "C212", 256, 210, "recomputed")
    blk("C213", rel_at(6))
    mesh_asc = sorted(status, key=lambda r: float(r["mesh_volume_mm3"]))
    blk("C214", ";".join(f"{r['part_id'][:10]}:{r['mesh_volume_mm3']}"
                         for r in mesh_asc))
    vol_asc = sorted(status, key=lambda r: float(r["volume_mm3"]))
    blk("C215", ";".join(f"{r['part_id'][:10]}:{r['volume_mm3']}" for r in vol_asc))
    bs_asc = sorted(status, key=lambda r: int(r["brepcheck_bad_wires"])
                    + int(r["brepcheck_seam_edges"]))
    blk("C216", ";".join(f"{r['part_id'][:10]}:"
                         f"{int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges'])}"
                         for r in bs_asc))
    blk("C217", ";".join(repr(median([float(r[k]) for r in status]))
                         for k in ("mesh_volume_mm3", "volume_mm3",
                                   "max_vertex_dist_mm")))
    bad_gt = [r for r in status if int(r["brepcheck_bad_wires"])
              > int(r["brepcheck_seam_edges"])]
    seam_gt = [r for r in status if int(r["brepcheck_seam_edges"])
               > int(r["brepcheck_bad_wires"])]
    blk("C218", f"{len(bad_gt)};" + ";".join(r["part_id"][:10] for r in bad_gt)
        + "|" + f"{len(seam_gt)};"
        + ";".join(r["part_id"][:10] for r in seam_gt))
    blk("C219", ";".join(repr((float(s0[f"bbox_{ax}max"]) - float(s0[f"bbox_{ax}min"]))
                              - (float(s1[f"bbox_{ax}max"]) - float(s1[f"bbox_{ax}min"])))
                         for ax in ("x", "y", "z")))
    subset("C220", lambda r: int(r["n_faces"]) >= 100)
    comp_gate("C221", "C222", 260, 220, "recomputed")
    blk("C223", rel_at(7))
    vd_asc = sorted(status, key=lambda r: float(r["max_vertex_dist_mm"]))
    blk("C224", ";".join(f"{r['part_id'][:10]}:{r['max_vertex_dist_mm']}"
                         for r in vd_asc))
    faces_asc = sorted(status, key=lambda r: int(r["n_faces"]))
    blk("C225", ";".join(f"{r['part_id'][:10]}:{r['n_faces']}" for r in faces_asc))
    mm_asc = sorted(status, key=lambda r: float(r["mesh_volume_mm3"])
                    - float(r["volume_mm3"]))
    blk("C226", ";".join(f"{r['part_id'][:10]}:"
                         f"{float(r['mesh_volume_mm3']) - float(r['volume_mm3'])!r}"
                         for r in mm_asc))
    blk("C227", ";".join(repr(sum(float(r[k]) for r in status) / len(status))
                         for k in ("rel_volume_err", "max_vertex_dist_mm")))
    vol_neg = [r for r in status if float(r["volume_mm3"]) < 0]
    vol_pos = [r for r in status if float(r["volume_mm3"]) > 0]
    mesh_neg = [r for r in status if float(r["mesh_volume_mm3"]) < 0]
    blk("C228", f"{len(vol_neg)};" + ";".join(r["part_id"][:10] for r in vol_neg)
        + f"|{len(vol_pos)}|{len(mesh_neg)}")
    lt50 = [r for r in status if int(r["n_faces"]) < 50]
    blk("C229", f"{len(lt50)};" + ";".join(r["part_id"][:10] for r in lt50)
        + "|" + str(sum(int(r["n_faces"]) for r in lt50)))
    blk("C230", ";".join(repr((float(s0[f"bbox_{ax}max"]) + float(s0[f"bbox_{ax}min"])) / 2
                             - (float(s1[f"bbox_{ax}max"]) + float(s1[f"bbox_{ax}min"])) / 2)
                         for ax in ("x", "y", "z")))

    prev_raw = resolve(PREV_PATH, PREV_REFS)
    prev_rows = rows_of(prev_raw)
    obs["C231"] = (f"{len(prev_rows)} rows; "
                   f"first230==recomputed:{prev_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in prev_rows)}")
    emit("C231")
    obs["C232"] = sha(prev_raw)
    emit("C232")
    obs["C233"] = rel_at(8)
    emit("C233")
    obs["C234"] = (f"{repr(sum(float(r['volume_mm3']) for r in status))};"
                   f"{repr(sum(float(r['mesh_volume_mm3']) for r in status))}")
    emit("C234")
    bad_asc = sorted(status, key=lambda r: int(r["brepcheck_bad_wires"]))
    obs["C235"] = ";".join(f"{r['part_id'][:10]}:{r['brepcheck_bad_wires']}"
                           for r in bad_asc)
    emit("C235")

    def bbox_volume(prefix):
        vol = 1.0
        for ax in ("x", "y", "z"):
            vol *= (float(summary[f"{prefix}{ax}max"])
                    - float(summary[f"{prefix}{ax}min"]))
        return repr(vol)

    obs["C236"] = f"{bbox_volume('step_bbox_')};{bbox_volume('mesh_bbox_')}"
    emit("C236")
    lt5 = [r for r in status if int(r["brepcheck_bad_wires"]) < 5]
    obs["C237"] = (f"{len(lt5)};" + ";".join(r["part_id"][:10] for r in lt5)
                   + "|" + str(sum(int(r["brepcheck_bad_wires"]) for r in lt5)))
    emit("C237")
    obs["C238"] = (
        f"{repr(sum(int(r['n_faces']) for r in status) / len(status))};"
        f"{repr(sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in status) / len(status))}")
    emit("C238")
    d267_raw = resolve(D267_PATH, D267_REFS)
    d267_rows = rows_of(d267_raw)
    obs["C239"] = (f"{len(d267_rows)} rows; "
                   f"first238==recomputed:{d267_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in d267_rows)}")
    emit("C239")
    obs["C240"] = sha(d267_raw)
    emit("C240")
    obs["C241"] = rel_at(9)
    emit("C241")
    obs["C242"] = (f"{repr(sum(float(r['rel_volume_err']) for r in status))};"
                   f"{repr(sum(float(r['max_vertex_dist_mm']) for r in status))}")
    emit("C242")
    seam_asc = sorted(status, key=lambda r: int(r["brepcheck_seam_edges"]))
    obs["C243"] = ";".join(f"{r['part_id'][:10]}:{r['brepcheck_seam_edges']}"
                           for r in seam_asc)
    emit("C243")

    def span_sum(prefix):
        return repr(sum(float(summary[f"{prefix}{ax}max"])
                        - float(summary[f"{prefix}{ax}min"])
                        for ax in ("x", "y", "z")))

    def solid_span_sum(scope_map):
        return repr(sum(float(scope_map[f"bbox_{ax}max"])
                        - float(scope_map[f"bbox_{ax}min"])
                        for ax in ("x", "y", "z")))

    obs["C244"] = f"{span_sum('step_bbox_')};{span_sum('mesh_bbox_')}"
    emit("C244")
    lt100 = [r for r in status if int(r["n_faces"]) < 100]
    obs["C245"] = (f"{len(lt100)};" + ";".join(r["part_id"][:10] for r in lt100)
                   + "|" + str(sum(int(r["n_faces"]) for r in lt100)))
    emit("C245")
    obs["C246"] = (
        f"{repr(sum(float(r['volume_mm3']) for r in status) / len(status))};"
        f"{repr(sum(float(r['mesh_volume_mm3']) for r in status) / len(status))}")
    emit("C246")
    oracle332_raw = resolve(ORACLE332_PATH, ORACLE332_REFS)
    oracle332_rows = rows_of(oracle332_raw)
    obs["C247"] = (f"{len(oracle332_rows)} rows; "
                   f"first246==recomputed:{oracle332_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle332_rows)}")
    emit("C247")
    obs["C248"] = sha(oracle332_raw)
    emit("C248")
    obs["C249"] = rel_at(10)
    emit("C249")
    obs["C250"] = f"{solid_span_sum(s0)};{solid_span_sum(s1)}"
    emit("C250")
    diffs = [float(r["mesh_volume_mm3"]) - float(r["volume_mm3"])
             for r in status]
    obs["C251"] = (f"{repr(sum(abs(d) for d in diffs))};"
                   f"{repr(sum(diffs))}")
    emit("C251")
    obs["C252"] = ";".join(repr(
        (float(summary[f"step_bbox_{ax}min"])
         + float(summary[f"step_bbox_{ax}max"])) / 2
        - (float(summary[f"mesh_bbox_{ax}min"])
           + float(summary[f"mesh_bbox_{ax}max"])) / 2)
        for ax in ("x", "y", "z"))
    emit("C252")
    equal_bs = [r for r in status
                if int(r["brepcheck_bad_wires"])
                == int(r["brepcheck_seam_edges"])]
    obs["C253"] = (f"{sum(int(r['n_faces']) for r in bad_gt)};"
                   f"{sum(int(r['n_faces']) for r in seam_gt)};"
                   f"{len(equal_bs)};"
                   f"{sum(int(r['n_faces']) for r in equal_bs)}")
    emit("C253")
    surface_cols = ("n_planes", "n_cylinders", "n_cones", "n_spheres",
                    "n_tori", "n_other_surfaces")
    obs["C254"] = ";".join(str(sum(int(dev[r["part_id"]][k]) for r in status))
                           for k in surface_cols)
    emit("C254")
    oracle343_raw = resolve(ORACLE343_PATH, ORACLE343_REFS)
    oracle343_rows = rows_of(oracle343_raw)
    obs["C255"] = (f"{len(oracle343_rows)} rows; "
                   f"first254==recomputed:{oracle343_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle343_rows)}")
    emit("C255")
    obs["C256"] = sha(oracle343_raw)
    emit("C256")
    obs["C257"] = rel_at(11)
    emit("C257")

    def solid_bbox_volume(scope_map):
        vol = 1.0
        for ax in ("x", "y", "z"):
            vol *= (float(scope_map[f"bbox_{ax}max"])
                    - float(scope_map[f"bbox_{ax}min"]))
        return repr(vol)

    obs["C258"] = f"{solid_bbox_volume(s0)};{solid_bbox_volume(s1)}"
    emit("C258")
    mesh_inv = sum(float(r["mesh_volume_mm3"]) for r in status
                   if r["primary_cause"] == INV)
    mesh_slf = sum(float(r["mesh_volume_mm3"]) for r in status
                   if r["primary_cause"] == SLF)
    obs["C259"] = (f"{repr(mesh_inv)};{repr(mesh_slf)};"
                   f"{repr(mesh_inv + mesh_slf)}")
    emit("C259")
    obs["C260"] = (
        f"{repr(median([int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in status]))};"
        f"{repr(median([abs(d) for d in diffs]))}")
    emit("C260")
    abs_pairs = [(abs(d), r) for d, r in zip(diffs, status)]
    abs_max = max(abs_pairs)
    abs_min = min(abs_pairs)
    obs["C261"] = (f"{abs_max[1]['part_id'][:10]}:{abs_max[0]!r};"
                   f"{abs_min[1]['part_id'][:10]}:{abs_min[0]!r}")
    emit("C261")

    def solid_center(scope_map):
        return [(float(scope_map[f"bbox_{ax}min"])
                 + float(scope_map[f"bbox_{ax}max"])) / 2
                for ax in ("x", "y", "z")]

    center_dist = math.sqrt(sum((a - b) ** 2 for a, b in zip(
        solid_center(s0), solid_center(s1))))
    obs["C262"] = repr(center_dist)
    emit("C262")
    oracle357_rows = rows_of(oracle357_raw)
    obs["C263"] = (f"{len(oracle357_rows)} rows; "
                   f"first262==recomputed:{oracle357_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle357_rows)}")
    emit("C263")
    obs["C264"] = sha(oracle357_raw)
    emit("C264")

    def sum_by_primary(col):
        inv_sum = sum(float(r[col]) for r in status
                      if r["primary_cause"] == INV)
        slf_sum = sum(float(r[col]) for r in status
                      if r["primary_cause"] == SLF)
        return (f"{repr(inv_sum)};{repr(slf_sum)};"
                f"{repr(inv_sum + slf_sum)}")

    obs["C265"] = sum_by_primary("volume_mm3")
    emit("C265")
    obs["C266"] = sum_by_primary("max_vertex_dist_mm")
    emit("C266")
    obs["C267"] = sum_by_primary("rel_volume_err")
    emit("C267")
    step_bbox_vol = float(bbox_volume("step_bbox_"))
    mesh_bbox_vol = float(bbox_volume("mesh_bbox_"))
    obs["C268"] = (f"{repr(step_bbox_vol - mesh_bbox_vol)};"
                   f"{repr(step_bbox_vol / mesh_bbox_vol)}")
    emit("C268")
    obs["C269"] = repr(median(diffs))
    emit("C269")
    obs["C270"] = repr(step_bbox_vol - (float(solid_bbox_volume(s0))
                                        + float(solid_bbox_volume(s1))))
    emit("C270")
    oracle368_rows = rows_of(oracle368_raw)
    obs["C271"] = (f"{len(oracle368_rows)} rows; "
                   f"first270==recomputed:{oracle368_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle368_rows)}")
    emit("C271")
    obs["C272"] = sha(oracle368_raw)
    emit("C272")

    def sum_diff_by_primary(abs_flag):
        def term(r):
            d = float(r["mesh_volume_mm3"]) - float(r["volume_mm3"])
            return abs(d) if abs_flag else d
        inv_sum = sum(term(r) for r in status
                      if r["primary_cause"] == INV)
        slf_sum = sum(term(r) for r in status
                      if r["primary_cause"] == SLF)
        return (f"{repr(inv_sum)};{repr(slf_sum)};"
                f"{repr(inv_sum + slf_sum)}")

    obs["C273"] = sum_diff_by_primary(False)
    emit("C273")
    obs["C274"] = sum_diff_by_primary(True)
    emit("C274")

    def sum_by_pattern(col):
        parts = [sum(float(r[col]) for r in status
                     if pattern(r) == name)
                 for name in ("InvPure", "Mixed", "SelfPure")]
        return ";".join(repr(v) for v in parts) + ";" + repr(sum(parts))

    obs["C275"] = sum_by_pattern("volume_mm3")
    emit("C275")
    obs["C276"] = sum_by_pattern("rel_volume_err")
    emit("C276")
    obs["C277"] = repr(mesh_bbox_vol - (float(solid_bbox_volume(s0))
                                        + float(solid_bbox_volume(s1))))
    emit("C277")
    obs["C278"] = repr(float(summary["total_volume_mm3"])
                       / float(summary["mesh_volume_mm3"]))
    emit("C278")
    oracle378_rows = rows_of(oracle378_raw)
    emit_extra("C279", "dyn378_composition",
               "dyn-378 checks = 278 rows (first 278 == recomputed "
               "C001-C278, all MATCH)",
               oracle["C279"][3],
               f"{len(oracle378_rows)} rows; "
               f"first278==recomputed:{oracle378_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle378_rows)}")
    emit_extra("C280", "dyn378_composition", "dyn-378 checks sha256",
               oracle["C280"][3], sha(oracle378_raw))
    emit_extra("C281", "new_decomposition",
               "sum mesh_volume_mm3 by occt pattern "
               "InvPure;Mixed;SelfPure;total mm3",
               oracle["C281"][3],
               sum_by_pattern("mesh_volume_mm3"))

    def sum_diff_by_pattern(abs_flag):
        def term(r):
            d = float(r["mesh_volume_mm3"]) - float(r["volume_mm3"])
            return abs(d) if abs_flag else d
        parts = [sum(term(r) for r in status if pattern(r) == name)
                 for name in ("InvPure", "Mixed", "SelfPure")]
        return ";".join(repr(v) for v in parts) + ";" + repr(sum(parts))

    emit_extra("C282", "new_decomposition",
               "sum signed (mesh-volume) by occt pattern "
               "InvPure;Mixed;SelfPure;total mm3",
               oracle["C282"][3],
               sum_diff_by_pattern(False))
    emit_extra("C283", "new_decomposition",
               "sum abs(mesh-volume) by occt pattern "
               "InvPure;Mixed;SelfPure;total mm3",
               oracle["C283"][3],
               sum_diff_by_pattern(True))
    prod_inv = sum(int(r["brepcheck_bad_wires"])
                   * int(r["brepcheck_seam_edges"])
                   for r in status if r["primary_cause"] == INV)
    prod_slf = sum(int(r["brepcheck_bad_wires"])
                   * int(r["brepcheck_seam_edges"])
                   for r in status if r["primary_cause"] == SLF)
    emit_extra("C284", "new_decomposition",
               "sum bad_wires*seam_edges by primary InvalidWire;"
               "SelfIntersectingWire;total",
               oracle["C284"][3],
               f"{prod_inv};{prod_slf};{prod_inv + prod_slf}")

    def bbox_center(prefix):
        return [(float(summary[f"{prefix}{ax}min"])
                 + float(summary[f"{prefix}{ax}max"])) / 2
                for ax in ("x", "y", "z")]

    center_gap = math.sqrt(sum((a - b) ** 2 for a, b in zip(
        bbox_center("mesh_bbox_"), bbox_center("step_bbox_"))))
    emit_extra("C285", "new_decomposition",
               "negvol distance between mesh bbox centre and "
               "step bbox centre mm",
               oracle["C285"][3],
               repr(center_gap))
    emit_extra("C286", "new_decomposition",
               "negvol step span minus mesh span per axis x;y;z mm",
               oracle["C286"][3],
               ";".join(repr(
                   (float(summary[f"step_bbox_{ax}max"])
                    - float(summary[f"step_bbox_{ax}min"]))
                   - (float(summary[f"mesh_bbox_{ax}max"])
                      - float(summary[f"mesh_bbox_{ax}min"])))
                   for ax in ("x", "y", "z")))

    oracle391_rows = rows_of(oracle391_raw)
    obs["C287"] = (f"{len(oracle391_rows)} rows; "
                   f"first286==recomputed:{oracle391_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle391_rows)}")
    emit("C287")
    obs["C288"] = sha(oracle391_raw)
    emit("C288")

    def sum_int_by_pattern(col):
        parts = [sum(int(r[col]) for r in status if pattern(r) == name)
                 for name in ("InvPure", "Mixed", "SelfPure")]
        return ";".join(str(v) for v in parts) + ";" + str(sum(parts))

    obs["C289"] = sum_int_by_pattern("brepcheck_bad_wires")
    emit("C289")
    obs["C290"] = sum_int_by_pattern("brepcheck_seam_edges")
    emit("C290")
    faces_inv = sum(int(r["n_faces"]) for r in status
                    if r["primary_cause"] == INV)
    faces_slf = sum(int(r["n_faces"]) for r in status
                    if r["primary_cause"] == SLF)
    obs["C291"] = f"{faces_inv};{faces_slf};{faces_inv + faces_slf}"
    emit("C291")
    obs["C292"] = repr(abs(float(s0["volume_mm3"]))
                       + abs(float(s1["volume_mm3"])))
    emit("C292")

    def sum_by_rule3(col):
        return ";".join(repr(sum(float(r[col]) for r in status
                                 if r["rule3_ok"] == flag))
                        for flag in ("True", "False"))

    obs["C293"] = sum_by_rule3("mesh_volume_mm3")
    emit("C293")
    obs["C294"] = sum_by_rule3("volume_mm3")
    emit("C294")

    oracle406_rows = rows_of(oracle406_raw)
    emit_extra("C295", "dyn406_composition",
               "dyn-406 checks = 294 rows (first 294 == recomputed "
               "C001-C294, all MATCH)",
               "294 rows; first294==recomputed:True; allMATCH:True",
               f"{len(oracle406_rows)} rows; "
               f"first294==recomputed:{oracle406_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle406_rows)}")
    emit_extra("C296", "dyn406_composition", "dyn-406 checks sha256",
               ORACLE406_SHA, sha(oracle406_raw))

    sol_inv = sum(int(r["n_solids"]) for r in status
                  if r["primary_cause"] == INV)
    sol_slf = sum(int(r["n_solids"]) for r in status
                  if r["primary_cause"] == SLF)
    emit_extra("C297", "new_decomposition",
               "sum n_solids by primary InvalidWire;"
               "SelfIntersectingWire;total",
               "7;6;13",
               f"{sol_inv};{sol_slf};{sol_inv + sol_slf}")
    prod_pat = [sum(int(r["brepcheck_bad_wires"])
                    * int(r["brepcheck_seam_edges"])
                    for r in status if pattern(r) == name)
                for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C298", "new_decomposition",
               "sum bad_wires*seam_edges by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "252;481;580;1313",
               ";".join(str(v) for v in prod_pat) + ";" + str(sum(prod_pat)))
    emit_extra("C299", "new_decomposition",
               "sum n_faces by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "62;872;708;1642",
               sum_int_by_pattern("n_faces"))
    emit_extra("C300", "new_decomposition",
               "sum max_vertex_dist_mm by rule3 True;False mm",
               "0.0004956882678877149;0.9731502144079843",
               sum_by_rule3("max_vertex_dist_mm"))

    def bbox_diagonal(prefix):
        return math.sqrt(sum(
            (float(summary[f"{prefix}{ax}max"])
             - float(summary[f"{prefix}{ax}min"])) ** 2
            for ax in ("x", "y", "z")))

    emit_extra("C301", "new_decomposition",
               "negvol step bbox diagonal mm",
               "1600.2655213643275",
               repr(bbox_diagonal("step_bbox_")))
    emit_extra("C302", "new_decomposition",
               "negvol step bbox diagonal minus mesh bbox diagonal mm",
               "1597.1929524158322",
               repr(bbox_diagonal("step_bbox_")
                    - bbox_diagonal("mesh_bbox_")))

    oracle420_rows = rows_of(oracle420_raw)
    emit_extra("C303", "dyn420_composition",
               "dyn-420 checks = 302 rows (first 302 == recomputed "
               "C001-C302, all MATCH)",
               "302 rows; first302==recomputed:True; allMATCH:True",
               f"{len(oracle420_rows)} rows; "
               f"first302==recomputed:{oracle420_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle420_rows)}")
    emit_extra("C304", "dyn420_composition", "dyn-420 checks sha256",
               ORACLE420_SHA, sha(oracle420_raw))
    sol_pat = [sum(int(r["n_solids"]) for r in status if pattern(r) == name)
               for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C305", "new_decomposition",
               "sum n_solids by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "2;5;6;13",
               ";".join(str(v) for v in sol_pat) + ";" + str(sum(sol_pat)))

    def sum_int_by_rule3(col):
        return ";".join(str(sum(int(r[col]) for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False"))

    emit_extra("C306", "new_decomposition",
               "sum brepcheck_bad_wires by rule3 True;False",
               "193;49", sum_int_by_rule3("brepcheck_bad_wires"))
    emit_extra("C307", "new_decomposition",
               "sum brepcheck_seam_edges by rule3 True;False",
               "170;4", sum_int_by_rule3("brepcheck_seam_edges"))
    emit_extra("C308", "new_decomposition",
               "sum n_faces by rule3 True;False",
               "1307;335", sum_int_by_rule3("n_faces"))
    emit_extra("C309", "new_decomposition",
               "negvol mesh bbox diagonal mm",
               "3.0725689484953387", repr(bbox_diagonal("mesh_bbox_")))

    def solid_diagonal(scope_map):
        return math.sqrt(sum(
            (float(scope_map[f"bbox_{ax}max"])
             - float(scope_map[f"bbox_{ax}min"])) ** 2
            for ax in ("x", "y", "z")))

    emit_extra("C310", "new_decomposition",
               "negvol solid-0 bbox diagonal minus solid-1 bbox diagonal mm",
               "45.10074073015244",
               repr(solid_diagonal(s0) - solid_diagonal(s1)))

    oracle434_rows = rows_of(oracle434_raw)
    emit_extra("C311", "dyn434_composition",
               "dyn-434 checks = 310 rows (first 310 == recomputed "
               "C001-C310, all MATCH)",
               "310 rows; first310==recomputed:True; allMATCH:True",
               f"{len(oracle434_rows)} rows; "
               f"first310==recomputed:{oracle434_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle434_rows)}")
    emit_extra("C312", "dyn434_composition", "dyn-434 checks sha256",
               ORACLE434_SHA, sha(oracle434_raw))
    emit_extra("C313", "new_decomposition",
               "sum n_solids by rule3 True;False",
               "11;2", sum_int_by_rule3("n_solids"))

    def sum_diff_by_rule3(abs_flag):
        def term(r):
            d = float(r["mesh_volume_mm3"]) - float(r["volume_mm3"])
            return abs(d) if abs_flag else d
        return ";".join(repr(sum(term(r) for r in status
                                 if r["rule3_ok"] == flag))
                        for flag in ("True", "False"))

    emit_extra("C314", "new_decomposition",
               "sum signed (mesh-volume) by rule3 True;False mm3",
               "-2163.0564375132517;8.243800481018749",
               sum_diff_by_rule3(False))
    emit_extra("C315", "new_decomposition",
               "sum abs(mesh-volume) by rule3 True;False mm3",
               "2308.0779118427854;8.243800481018749",
               sum_diff_by_rule3(True))
    emit_extra("C316", "new_decomposition",
               "sum max_vertex_dist_mm by occt pattern "
               "InvPure;Mixed;SelfPure;total mm",
               "1.8032952146031764e-06;0.9731606233748491;"
               "0.00048347600580829443;0.973645902675872",
               sum_by_pattern("max_vertex_dist_mm"))
    emit_extra("C317", "new_decomposition",
               "negvol solid-0 bbox diagonal mm",
               "1164.6141828310015", repr(solid_diagonal(s0)))
    emit_extra("C318", "new_decomposition",
               "negvol solid-1 bbox diagonal mm",
               "1119.513442100849", repr(solid_diagonal(s1)))

    oracle451_rows = rows_of(oracle451_raw)
    emit_extra("C319", "dyn451_composition",
               "dyn-451 checks = 318 rows (first 318 == recomputed "
               "C001-C318, all MATCH)",
               "318 rows; first318==recomputed:True; allMATCH:True",
               f"{len(oracle451_rows)} rows; "
               f"first318==recomputed:{oracle451_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle451_rows)}")
    emit_extra("C320", "dyn451_composition", "dyn-451 checks sha256",
               ORACLE451_SHA, sha(oracle451_raw))

    def sum_abs_by_primary(col):
        parts = [sum(abs(float(r[col])) for r in status
                     if r["primary_cause"] == prim)
                 for prim in (INV, SLF)]
        return (";".join(repr(v) for v in parts)
                + ";" + repr(parts[0] + parts[1]))

    emit_extra("C321", "new_decomposition",
               "sum abs(volume_mm3) by primary InvalidWire;"
               "SelfIntersectingWire;total mm3",
               "260001.5225843273;283624.24082729174;543625.763411619",
               sum_abs_by_primary("volume_mm3"))
    emit_extra("C322", "new_decomposition",
               "sum abs(mesh_volume_mm3) by primary InvalidWire;"
               "SelfIntersectingWire;total mm3",
               "257849.2616109725;283609.72277889587;541458.9843898683",
               sum_abs_by_primary("mesh_volume_mm3"))
    diff_pat = [sum(int(r["brepcheck_bad_wires"])
                    - int(r["brepcheck_seam_edges"])
                    for r in status if pattern(r) == name)
                for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C323", "new_decomposition",
               "sum (bad_wires-seam_edges) by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "-29;113;-16;68",
               ";".join(str(v) for v in diff_pat) + ";" + str(sum(diff_pat)))
    emit_extra("C324", "new_decomposition",
               "sum (bad_wires+seam_edges) by rule3 True;False",
               "363;53",
               ";".join(str(sum(int(r["brepcheck_bad_wires"])
                                 + int(r["brepcheck_seam_edges"])
                                 for r in status
                                 if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    emit_extra("C325", "new_decomposition",
               "negvol solid-0 bbox volume minus solid-1 bbox volume mm3",
               "50798.179320787895",
               repr(float(solid_bbox_volume(s0))
                    - float(solid_bbox_volume(s1))))
    emit_extra("C326", "new_decomposition",
               "sum rel_volume_err by rule3 True;False",
               "0.08968148518761976;3.646718067317807",
               sum_by_rule3("rel_volume_err"))

    oracle461_rows = rows_of(oracle461_raw)
    emit_extra("C327", "dyn461_composition",
               "dyn-461 checks = 326 rows (first 326 == recomputed "
               "C001-C326, all MATCH)",
               "326 rows; first326==recomputed:True; allMATCH:True",
               f"{len(oracle461_rows)} rows; "
               f"first326==recomputed:{oracle461_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle461_rows)}")
    emit_extra("C328", "dyn461_composition", "dyn-461 checks sha256",
               ORACLE461_SHA, sha(oracle461_raw))
    obs["C329"] = ";".join(str(sum(int(r["brepcheck_bad_wires"])
                                   * int(r["brepcheck_seam_edges"])
                                   for r in status
                                   if r["rule3_ok"] == flag))
                          for flag in ("True", "False"))
    emit("C329")
    sum_prim = [sum(int(r["brepcheck_bad_wires"])
                    + int(r["brepcheck_seam_edges"])
                    for r in status if r["primary_cause"] == prim)
                for prim in (INV, SLF)]
    obs["C330"] = ";".join(str(v) for v in sum_prim) + ";" + str(sum(sum_prim))
    emit("C330")
    obs["C331"] = ";".join(str(sum(int(r["brepcheck_bad_wires"])
                                   - int(r["brepcheck_seam_edges"])
                                   for r in status
                                   if r["rule3_ok"] == flag))
                          for flag in ("True", "False"))
    emit("C331")
    abs_rel_pat = [sum(abs(float(r["rel_volume_err"])) for r in status
                       if pattern(r) == name)
                   for name in ("InvPure", "Mixed", "SelfPure")]
    obs["C332"] = (";".join(repr(v) for v in abs_rel_pat)
                   + ";" + repr(sum(abs_rel_pat)))
    emit("C332")
    obs["C333"] = repr(float(solid_bbox_volume(s0))
                       / float(solid_bbox_volume(s1)))
    emit("C333")
    obs["C334"] = repr(float(solid_bbox_volume(s0))
                       + float(solid_bbox_volume(s1)))
    emit("C334")

    oracle475_rows = rows_of(oracle475_raw)
    obs["C335"] = (f"{len(oracle475_rows)} rows; "
                   f"first334==recomputed:{oracle475_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle475_rows)}")
    emit("C335")
    obs["C336"] = sha(oracle475_raw)
    emit("C336")
    abs_vol_pat = [sum(abs(float(r["volume_mm3"])) for r in status
                       if pattern(r) == name)
                   for name in ("InvPure", "Mixed", "SelfPure")]
    obs["C337"] = (";".join(repr(v) for v in abs_vol_pat)
                   + ";" + repr(sum(abs_vol_pat)))
    emit("C337")
    obs["C338"] = ";".join(repr(sum(abs(float(r["mesh_volume_mm3"]))
                                    for r in status
                                    if r["rule3_ok"] == flag))
                           for flag in ("True", "False"))
    emit("C338")
    weighted_prim = [sum((int(r["brepcheck_bad_wires"])
                          + int(r["brepcheck_seam_edges"]))
                         * int(r["n_faces"])
                         for r in status if r["primary_cause"] == prim)
                     for prim in (INV, SLF)]
    obs["C339"] = (";".join(str(v) for v in weighted_prim)
                   + ";" + str(sum(weighted_prim)))
    emit("C339")
    obs["C340"] = repr(float(solid_bbox_volume(s0))
                       / float(bbox_volume("step_bbox_")))
    emit("C340")
    obs["C341"] = repr(math.sqrt(sum((a - b) ** 2 for a, b in zip(
        solid_center(s0), bbox_center("step_bbox_")))))
    emit("C341")
    sq_diff_pat = [sum((int(r["brepcheck_bad_wires"])
                        - int(r["brepcheck_seam_edges"])) ** 2
                       for r in status if pattern(r) == name)
                   for name in ("InvPure", "Mixed", "SelfPure")]
    obs["C342"] = (";".join(str(v) for v in sq_diff_pat)
                   + ";" + str(sum(sq_diff_pat)))
    emit("C342")

    oracle490_rows = rows_of(oracle490_raw)
    emit_extra("C343", "dyn490_composition",
               "dyn-490 checks = 342 rows (first 342 == recomputed "
               "C001-C342, all MATCH)",
               "342 rows; first342==recomputed:True; allMATCH:True",
               f"{len(oracle490_rows)} rows; "
               f"first342==recomputed:{oracle490_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle490_rows)}")
    emit_extra("C344", "dyn490_composition", "dyn-490 checks sha256",
               ORACLE490_SHA, sha(oracle490_raw))
    sq_sum_prim = [sum((int(r["brepcheck_bad_wires"])
                        + int(r["brepcheck_seam_edges"])) ** 2
                       for r in status if r["primary_cause"] == prim)
                   for prim in (INV, SLF)]
    emit_extra("C345", "new_decomposition",
               "sum (bad_wires+seam_edges)^2 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "10606;8932;19538",
               ";".join(str(v) for v in sq_sum_prim)
               + ";" + str(sum(sq_sum_prim)))
    bad_faces_pat = [sum(int(r["brepcheck_bad_wires"]) * int(r["n_faces"])
                         for r in status if pattern(r) == name)
                     for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C346", "new_decomposition",
               "sum bad_wires*n_faces by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "368;41154;26050;67572",
               ";".join(str(v) for v in bad_faces_pat)
               + ";" + str(sum(bad_faces_pat)))
    emit_extra("C347", "new_decomposition",
               "negvol solid-1 bbox volume / step bbox volume ratio",
               "0.5029404245004574",
               repr(float(solid_bbox_volume(s1))
                    / float(bbox_volume("step_bbox_"))))
    emit_extra("C348", "new_decomposition",
               "negvol distance between solid-1 bbox centre and "
               "step bbox centre mm",
               "299.06897478033557",
               repr(math.sqrt(sum((a - b) ** 2 for a, b in zip(
                   solid_center(s1), bbox_center("step_bbox_"))))))
    emit_extra("C349", "new_decomposition",
               "sum seam_edges*n_faces by rule3 True;False",
               "11139;1340",
               ";".join(str(sum(int(r["brepcheck_seam_edges"])
                                * int(r["n_faces"])
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    emit_extra("C350", "new_decomposition",
               "sum bad_wires^2 by rule3 True;False",
               "9793;2401",
               ";".join(str(sum(int(r["brepcheck_bad_wires"]) ** 2
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))

    oracle501_rows = rows_of(oracle501_raw)
    emit_extra("C351", "dyn501_composition",
               "dyn-501 checks = 350 rows (first 350 == recomputed "
               "C001-C350, all MATCH)",
               "350 rows; first350==recomputed:True; allMATCH:True",
               f"{len(oracle501_rows)} rows; "
               f"first350==recomputed:{oracle501_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle501_rows)}")
    emit_extra("C352", "dyn501_composition", "dyn-501 checks sha256",
               ORACLE501_SHA, sha(oracle501_raw))
    seam_sq_prim = [sum(int(r["brepcheck_seam_edges"]) ** 2
                        for r in status if r["primary_cause"] == prim)
                    for prim in (INV, SLF)]
    emit_extra("C353", "new_decomposition",
               "sum seam_edges^2 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "1393;3325;4718",
               ";".join(str(v) for v in seam_sq_prim)
               + ";" + str(sum(seam_sq_prim)))
    seam_sq_pat = [sum(int(r["brepcheck_seam_edges"]) ** 2
                       for r in status if pattern(r) == name)
                   for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C354", "new_decomposition",
               "sum seam_edges^2 by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "900;493;3325;4718",
               ";".join(str(v) for v in seam_sq_pat)
               + ";" + str(sum(seam_sq_pat)))
    sum_faces_pat = [sum((int(r["brepcheck_bad_wires"])
                          + int(r["brepcheck_seam_edges"]))
                         * int(r["n_faces"])
                         for r in status if pattern(r) == name)
                     for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C355", "new_decomposition",
               "sum (bad_wires+seam_edges)*n_faces by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "1700;45017;33334;80051",
               ";".join(str(v) for v in sum_faces_pat)
               + ";" + str(sum(sum_faces_pat)))
    emit_extra("C356", "new_decomposition",
               "negvol distance between solid-1 bbox centre and "
               "mesh bbox centre mm",
               "521.3999010971842",
               repr(math.sqrt(sum((a - b) ** 2 for a, b in zip(
                   solid_center(s1), bbox_center("mesh_bbox_"))))))
    bad_sq_prim = [sum(int(r["brepcheck_bad_wires"]) ** 2
                       for r in status if r["primary_cause"] == prim)
                   for prim in (INV, SLF)]
    emit_extra("C357", "new_decomposition",
               "sum bad_wires^2 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "7747;4447;12194",
               ";".join(str(v) for v in bad_sq_prim)
               + ";" + str(sum(bad_sq_prim)))
    emit_extra("C358", "new_decomposition",
               "sum bad_wires*n_faces by rule3 True;False",
               "51157;16415",
               ";".join(str(sum(int(r["brepcheck_bad_wires"])
                                * int(r["n_faces"])
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))

    oracle516_rows = rows_of(oracle516_raw)
    emit_extra("C359", "dyn516_composition",
               "dyn-516 checks = 358 rows (first 358 == recomputed "
               "C001-C358, all MATCH)",
               "358 rows; first358==recomputed:True; allMATCH:True",
               f"{len(oracle516_rows)} rows; "
               f"first358==recomputed:{oracle516_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle516_rows)}")
    emit_extra("C360", "dyn516_composition", "dyn-516 checks sha256",
               ORACLE516_SHA, sha(oracle516_raw))
    seam_faces_prim = [sum(int(r["brepcheck_seam_edges"]) * int(r["n_faces"])
                           for r in status if r["primary_cause"] == prim)
                       for prim in (INV, SLF)]
    emit_extra("C361", "new_decomposition",
               "sum seam_edges*n_faces by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "5195;7284;12479",
               ";".join(str(v) for v in seam_faces_prim)
               + ";" + str(sum(seam_faces_prim)))
    seam_faces_pat = [sum(int(r["brepcheck_seam_edges"]) * int(r["n_faces"])
                          for r in status if pattern(r) == name)
                      for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C362", "new_decomposition",
               "sum seam_edges*n_faces by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "1332;3863;7284;12479",
               ";".join(str(v) for v in seam_faces_pat)
               + ";" + str(sum(seam_faces_pat)))
    bad_sq_pat = [sum(int(r["brepcheck_bad_wires"]) ** 2
                      for r in status if pattern(r) == name)
                  for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C363", "new_decomposition",
               "sum bad_wires^2 by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "109;7638;4447;12194",
               ";".join(str(v) for v in bad_sq_pat)
               + ";" + str(sum(bad_sq_pat)))
    emit_extra("C364", "new_decomposition",
               "sum (bad_wires+seam_edges)^2 by rule3 True;False",
               "16729;2809",
               ";".join(str(sum((int(r["brepcheck_bad_wires"])
                                 + int(r["brepcheck_seam_edges"])) ** 2
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    emit_extra("C365", "new_decomposition",
               "negvol distance between solid-0 bbox centre and "
               "mesh bbox centre mm",
               "543.1454402406706",
               repr(math.sqrt(sum((a - b) ** 2 for a, b in zip(
                   solid_center(s0), bbox_center("mesh_bbox_"))))))
    diff_sq_prim = [sum((int(r["brepcheck_bad_wires"])
                         - int(r["brepcheck_seam_edges"])) ** 2
                        for r in status if r["primary_cause"] == prim)
                    for prim in (INV, SLF)]
    emit_extra("C366", "new_decomposition",
               "sum (bad_wires-seam_edges)^2 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "7674;6612;14286",
               ";".join(str(v) for v in diff_sq_prim)
               + ";" + str(sum(diff_sq_prim)))

    oracle532_rows = rows_of(oracle532_raw)
    emit_extra("C367", "dyn532_composition",
               "dyn-532 checks = 366 rows (first 366 == recomputed "
               "C001-C366, all MATCH)",
               "366 rows; first366==recomputed:True; allMATCH:True",
               f"{len(oracle532_rows)} rows; "
               f"first366==recomputed:{oracle532_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle532_rows)}")
    emit_extra("C368", "dyn532_composition", "dyn-532 checks sha256",
               ORACLE532_SHA, sha(oracle532_raw))
    emit_extra("C369", "new_decomposition",
               "sum seam_edges^2 by rule3 True;False",
               "4702;16",
               ";".join(str(sum(int(r["brepcheck_seam_edges"]) ** 2
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    emit_extra("C370", "new_decomposition",
               "sum (bad_wires-seam_edges)^2 by rule3 True;False",
               "12261;2025",
               ";".join(str(sum((int(r["brepcheck_bad_wires"])
                                  - int(r["brepcheck_seam_edges"])) ** 2
                                 for r in status
                                 if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    absdiff_pat = [sum(abs(int(r["brepcheck_bad_wires"])
                           - int(r["brepcheck_seam_edges"]))
                       for r in status if pattern(r) == name)
                   for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C371", "new_decomposition",
               "sum abs(bad_wires-seam_edges) by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "29;137;144;310",
               ";".join(str(v) for v in absdiff_pat)
               + ";" + str(sum(absdiff_pat)))
    absdiff_prim = [sum(abs(int(r["brepcheck_bad_wires"])
                            - int(r["brepcheck_seam_edges"]))
                        for r in status if r["primary_cause"] == prim)
                    for prim in (INV, SLF)]
    emit_extra("C372", "new_decomposition",
               "sum abs(bad_wires-seam_edges) by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "166;144;310",
               ";".join(str(v) for v in absdiff_prim)
               + ";" + str(sum(absdiff_prim)))
    sum_ns_pat = [sum((int(r["brepcheck_bad_wires"])
                       + int(r["brepcheck_seam_edges"]))
                      * int(r["n_solids"])
                      for r in status if pattern(r) == name)
                  for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C373", "new_decomposition",
               "sum (bad_wires+seam_edges)*n_solids by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "55;228;186;469",
               ";".join(str(v) for v in sum_ns_pat)
               + ";" + str(sum(sum_ns_pat)))
    seam_ns_prim = [sum(int(r["brepcheck_seam_edges"]) * int(r["n_solids"])
                        for r in status if r["primary_cause"] == prim)
                    for prim in (INV, SLF)]
    emit_extra("C374", "new_decomposition",
               "sum seam_edges*n_solids by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "77;101;178",
               ";".join(str(v) for v in seam_ns_prim)
               + ";" + str(sum(seam_ns_prim)))

    oracle545_rows = rows_of(oracle545_raw)
    emit_extra("C375", "dyn545_composition",
               "dyn-545 checks = 374 rows (first 374 == recomputed "
               "C001-C374, all MATCH)",
               "374 rows; first374==recomputed:True; allMATCH:True",
               f"{len(oracle545_rows)} rows; "
               f"first374==recomputed:{oracle545_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle545_rows)}")
    emit_extra("C376", "dyn545_composition", "dyn-545 checks sha256",
               ORACLE545_SHA, sha(oracle545_raw))
    bad_seam_prim = [sum(int(r["brepcheck_bad_wires"])
                         * int(r["brepcheck_seam_edges"])
                         for r in status if r["primary_cause"] == prim)
                     for prim in (INV, SLF)]
    emit_extra("C377", "new_decomposition",
               "sum bad_wires*seam_edges by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "733;580;1313",
               ";".join(str(v) for v in bad_seam_prim)
               + ";" + str(sum(bad_seam_prim)))
    emit_extra("C378", "new_decomposition",
               "sum bad_wires^2 by rule3 True;False",
               "9793;2401",
               ";".join(str(sum(int(r["brepcheck_bad_wires"]) ** 2
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    seam_faces_pat = [sum(int(r["brepcheck_seam_edges"]) * int(r["n_faces"])
                          for r in status if pattern(r) == name)
                      for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C379", "new_decomposition",
               "sum seam_edges*n_faces by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "1332;3863;7284;12479",
               ";".join(str(v) for v in seam_faces_pat)
               + ";" + str(sum(seam_faces_pat)))
    diff_ns = [sum(int(r["brepcheck_bad_wires"])
                   - int(r["brepcheck_seam_edges"])
                   for r in status if int(r["n_solids"]) == n_sol)
               for n_sol in (1, 2)]
    emit_extra("C380", "new_decomposition",
               "sum signed (bad_wires-seam_edges) by n_solids 1;2;total",
               "23;45;68",
               ";".join(str(v) for v in diff_ns)
               + ";" + str(sum(diff_ns)))
    emit_extra("C381", "new_decomposition",
               "sum bad_wires*n_solids by rule3 True;False",
               "193;98",
               ";".join(str(sum(int(r["brepcheck_bad_wires"])
                                * int(r["n_solids"])
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    sqdiff_prim = [sum(int(r["brepcheck_bad_wires"]) ** 2
                       - int(r["brepcheck_seam_edges"]) ** 2
                       for r in status if r["primary_cause"] == prim)
                   for prim in (INV, SLF)]
    emit_extra("C382", "new_decomposition",
               "sum (bad_wires^2-seam_edges^2) by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "6354;1122;7476",
               ";".join(str(v) for v in sqdiff_prim)
               + ";" + str(sum(sqdiff_prim)))

    oracle556_rows = rows_of(oracle556_raw)
    emit_extra("C383", "dyn556_composition",
               "dyn-556 checks = 382 rows (first 382 == recomputed "
               "C001-C382, all MATCH)",
               "382 rows; first382==recomputed:True; allMATCH:True",
               f"{len(oracle556_rows)} rows; "
               f"first382==recomputed:{oracle556_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle556_rows)}")
    emit_extra("C384", "dyn556_composition", "dyn-556 checks sha256",
               ORACLE556_SHA, sha(oracle556_raw))
    diff_faces_prim = [sum((int(r["brepcheck_bad_wires"])
                            - int(r["brepcheck_seam_edges"]))
                           * int(r["n_faces"])
                           for r in status if r["primary_cause"] == prim)
                       for prim in (INV, SLF)]
    emit_extra("C385", "new_decomposition",
               "sum (bad_wires-seam_edges)*n_faces by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "36327;18766;55093",
               ";".join(str(v) for v in diff_faces_prim)
               + ";" + str(sum(diff_faces_prim)))
    bad_ns_prim = [sum(int(r["brepcheck_bad_wires"]) * int(r["n_solids"])
                       for r in status if r["primary_cause"] == prim)
                   for prim in (INV, SLF)]
    emit_extra("C386", "new_decomposition",
               "sum bad_wires*n_solids by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "206;85;291",
               ";".join(str(v) for v in bad_ns_prim)
               + ";" + str(sum(bad_ns_prim)))
    emit_extra("C387", "new_decomposition",
               "sum abs(bad_wires-seam_edges)*n_solids by rule3 True;False",
               "265;90",
               ";".join(str(sum(abs(int(r["brepcheck_bad_wires"])
                                   - int(r["brepcheck_seam_edges"]))
                               * int(r["n_solids"])
                               for r in status
                               if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    seam_ns_pat = [sum(int(r["brepcheck_seam_edges"]) * int(r["n_solids"])
                       for r in status if pattern(r) == name)
                   for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C388", "new_decomposition",
               "sum seam_edges*n_solids by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "42;35;101;178",
               ";".join(str(v) for v in seam_ns_pat)
               + ";" + str(sum(seam_ns_pat)))
    sqdiff_pat = [sum(int(r["brepcheck_bad_wires"]) ** 2
                      - int(r["brepcheck_seam_edges"]) ** 2
                      for r in status if pattern(r) == name)
                  for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C389", "new_decomposition",
               "sum (bad_wires^2-seam_edges^2) by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "-791;7145;1122;7476",
               ";".join(str(v) for v in sqdiff_pat)
               + ";" + str(sum(sqdiff_pat)))
    emit_extra("C390", "new_decomposition",
               "sum (bad_wires+seam_edges)*n_faces by rule3 True;False",
               "62296;17755",
               ";".join(str(sum((int(r["brepcheck_bad_wires"])
                                  + int(r["brepcheck_seam_edges"]))
                                 * int(r["n_faces"])
                                 for r in status
                                 if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))

    oracle571_rows = rows_of(oracle571_raw)
    emit_extra("C391", "dyn571_composition",
               "dyn-571 checks = 390 rows (first 390 == recomputed "
               "C001-C390, all MATCH)",
               "390 rows; first390==recomputed:True; allMATCH:True",
               f"{len(oracle571_rows)} rows; "
               f"first390==recomputed:{oracle571_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle571_rows)}")
    emit_extra("C392", "dyn571_composition", "dyn-571 checks sha256",
               ORACLE571_SHA, sha(oracle571_raw))
    bad_seam_ns_prim = [sum(int(r["brepcheck_bad_wires"])
                            * int(r["brepcheck_seam_edges"])
                            * int(r["n_solids"])
                            for r in status if r["primary_cause"] == prim)
                        for prim in (INV, SLF)]
    emit_extra("C393", "new_decomposition",
               "sum bad_wires*seam_edges*n_solids by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "929;580;1509",
               ";".join(str(v) for v in bad_seam_ns_prim)
               + ";" + str(sum(bad_seam_ns_prim)))
    absdiff_faces_pat = [sum(abs(int(r["brepcheck_bad_wires"])
                                 - int(r["brepcheck_seam_edges"]))
                             * int(r["n_faces"])
                             for r in status if pattern(r) == name)
                         for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C394", "new_decomposition",
               "sum abs(bad_wires-seam_edges)*n_faces by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "964;39139;28572;68675",
               ";".join(str(v) for v in absdiff_faces_pat)
               + ";" + str(sum(absdiff_faces_pat)))
    sum_ns_prim = [sum((int(r["brepcheck_bad_wires"])
                        + int(r["brepcheck_seam_edges"]))
                       * int(r["n_solids"])
                       for r in status if r["primary_cause"] == prim)
                   for prim in (INV, SLF)]
    emit_extra("C395", "new_decomposition",
               "sum (bad_wires+seam_edges)*n_solids by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "283;186;469",
               ";".join(str(v) for v in sum_ns_prim)
               + ";" + str(sum(sum_ns_prim)))
    emit_extra("C396", "new_decomposition",
               "sum bad_wires^2*n_solids by rule3 True;False",
               "9793;4802",
               ";".join(str(sum(int(r["brepcheck_bad_wires"]) ** 2
                                * int(r["n_solids"])
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    diff_ns_pat = [sum((int(r["brepcheck_bad_wires"])
                        - int(r["brepcheck_seam_edges"]))
                       * int(r["n_solids"])
                       for r in status if pattern(r) == name)
                   for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C397", "new_decomposition",
               "sum signed (bad_wires-seam_edges)*n_solids by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "-29;158;-16;113",
               ";".join(str(v) for v in diff_ns_pat)
               + ";" + str(sum(diff_ns_pat)))
    bad_faces_ns = [sum(int(r["brepcheck_bad_wires"]) * int(r["n_faces"])
                        for r in status if int(r["n_solids"]) == n_sol)
                    for n_sol in (1, 2)]
    emit_extra("C398", "new_decomposition",
               "sum bad_wires*n_faces by n_solids 1;2;total",
               "51157;16415;67572",
               ";".join(str(v) for v in bad_faces_ns)
               + ";" + str(sum(bad_faces_ns)))

    oracle591_rows = rows_of(oracle591_raw)
    emit_extra("C399", "dyn591_composition",
               "dyn-591 checks = 398 rows (first 398 == recomputed "
               "C001-C398, all MATCH)",
               "398 rows; first398==recomputed:True; allMATCH:True",
               f"{len(oracle591_rows)} rows; "
               f"first398==recomputed:{oracle591_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle591_rows)}")
    emit_extra("C400", "dyn591_composition", "dyn-591 checks sha256",
               ORACLE591_SHA, sha(oracle591_raw))
    seam_sq_ns_prim = [sum(int(r["brepcheck_seam_edges"]) ** 2
                           * int(r["n_solids"])
                           for r in status if r["primary_cause"] == prim)
                       for prim in (INV, SLF)]
    emit_extra("C401", "new_decomposition",
               "sum seam_edges^2*n_solids by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "1409;3325;4734",
               ";".join(str(v) for v in seam_sq_ns_prim)
               + ";" + str(sum(seam_sq_ns_prim)))
    emit_extra("C402", "new_decomposition",
               "sum (bad_wires+seam_edges)^2 by rule3 True;False",
               "16729;2809",
               ";".join(str(sum((int(r["brepcheck_bad_wires"])
                                  + int(r["brepcheck_seam_edges"])) ** 2
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    bad_faces_prim = [sum(int(r["brepcheck_bad_wires"]) * int(r["n_faces"])
                          for r in status if r["primary_cause"] == prim)
                      for prim in (INV, SLF)]
    emit_extra("C403", "new_decomposition",
               "sum bad_wires*n_faces by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "41522;26050;67572",
               ";".join(str(v) for v in bad_faces_prim)
               + ";" + str(sum(bad_faces_prim)))
    absdiff_ns_prim = [sum(abs(int(r["brepcheck_bad_wires"])
                               - int(r["brepcheck_seam_edges"]))
                           * int(r["n_solids"])
                           for r in status if r["primary_cause"] == prim)
                       for prim in (INV, SLF)]
    emit_extra("C404", "new_decomposition",
               "sum abs(bad_wires-seam_edges)*n_solids by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "211;144;355",
               ";".join(str(v) for v in absdiff_ns_prim)
               + ";" + str(sum(absdiff_ns_prim)))
    sqsum_ns_pat = [sum((int(r["brepcheck_bad_wires"]) ** 2
                         + int(r["brepcheck_seam_edges"]) ** 2)
                        * int(r["n_solids"])
                        for r in status if pattern(r) == name)
                    for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C405", "new_decomposition",
               "sum (bad_wires^2+seam_edges^2)*n_solids by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "1009;10548;7772;19329",
               ";".join(str(v) for v in sqsum_ns_pat)
               + ";" + str(sum(sqsum_ns_pat)))
    seam_faces_ns = [sum(int(r["brepcheck_seam_edges"]) * int(r["n_faces"])
                         for r in status if int(r["n_solids"]) == n_sol)
                     for n_sol in (1, 2)]
    emit_extra("C406", "new_decomposition",
               "sum seam_edges*n_faces by n_solids 1;2;total",
               "11139;1340;12479",
               ";".join(str(v) for v in seam_faces_ns)
               + ";" + str(sum(seam_faces_ns)))

    oracle604_rows = rows_of(oracle604_raw)
    emit_extra("C407", "dyn604_composition",
               "dyn-604 checks = 406 rows (first 406 == recomputed "
               "C001-C406, all MATCH)",
               "406 rows; first406==recomputed:True; allMATCH:True",
               f"{len(oracle604_rows)} rows; "
               f"first406==recomputed:{oracle604_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle604_rows)}")
    emit_extra("C408", "dyn604_composition", "dyn-604 checks sha256",
               ORACLE604_SHA, sha(oracle604_raw))
    bad2_seam_prim = [sum(int(r["brepcheck_bad_wires"]) ** 2
                          * int(r["brepcheck_seam_edges"])
                          for r in status if r["primary_cause"] == prim)
                      for prim in (INV, SLF)]
    emit_extra("C409", "new_decomposition",
               "sum bad_wires^2*seam_edges by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "14857;14686;29543",
               ";".join(str(v) for v in bad2_seam_prim)
               + ";" + str(sum(bad2_seam_prim)))
    bad_seam2_pat = [sum(int(r["brepcheck_bad_wires"])
                         * int(r["brepcheck_seam_edges"]) ** 2
                         for r in status if pattern(r) == name)
                     for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C410", "new_decomposition",
               "sum bad_wires*seam_edges^2 by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "4968;5329;13758;24055",
               ";".join(str(v) for v in bad_seam2_pat)
               + ";" + str(sum(bad_seam2_pat)))
    sum3_ns = [sum((int(r["brepcheck_bad_wires"])
                    + int(r["brepcheck_seam_edges"])) ** 3
                   for r in status if int(r["n_solids"]) == n_sol)
               for n_sol in (1, 2)]
    emit_extra("C411", "new_decomposition",
               "sum (bad_wires+seam_edges)^3 by n_solids 1;2;total",
               "924429;148877;1073306",
               ";".join(str(v) for v in sum3_ns)
               + ";" + str(sum(sum3_ns)))
    seam2_faces_prim = [sum(int(r["brepcheck_seam_edges"]) ** 2
                            * int(r["n_faces"])
                            for r in status if r["primary_cause"] == prim)
                        for prim in (INV, SLF)]
    emit_extra("C412", "new_decomposition",
               "sum seam_edges^2*n_faces by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "73913;202130;276043",
               ";".join(str(v) for v in seam2_faces_prim)
               + ";" + str(sum(seam2_faces_prim)))
    emit_extra("C413", "new_decomposition",
               "sum bad_wires^3 by rule3 True;False",
               "636847;117649",
               ";".join(str(sum(int(r["brepcheck_bad_wires"]) ** 3
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    emit_extra("C414", "new_decomposition",
               "sum (bad_wires^2+seam_edges^2)*n_faces by rule3 True;False",
               "3469128;809695",
               ";".join(str(sum((int(r["brepcheck_bad_wires"]) ** 2
                                   + int(r["brepcheck_seam_edges"]) ** 2)
                                  * int(r["n_faces"])
                                  for r in status
                                  if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))

    oracle615_rows = rows_of(oracle615_raw)
    emit_extra("C415", "dyn615_composition",
               "dyn-615 checks = 414 rows (first 414 == recomputed "
               "C001-C414, all MATCH)",
               "414 rows; first414==recomputed:True; allMATCH:True",
               f"{len(oracle615_rows)} rows; "
               f"first414==recomputed:{oracle615_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle615_rows)}")
    emit_extra("C416", "dyn615_composition", "dyn-615 checks sha256",
               ORACLE615_SHA, sha(oracle615_raw))
    prod2_prim = [sum((int(r["brepcheck_bad_wires"])
                       * int(r["brepcheck_seam_edges"])) ** 2
                      for r in status if r["primary_cause"] == prim)
                  for prim in (INV, SLF)]
    emit_extra("C417", "new_decomposition",
               "sum (bad_wires*seam_edges)^2 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "120937;92376;213313",
               ";".join(str(v) for v in prod2_prim)
               + ";" + str(sum(prod2_prim)))
    bad3_seam_pat = [sum(int(r["brepcheck_bad_wires"]) ** 3
                         * int(r["brepcheck_seam_edges"])
                         for r in status if pattern(r) == name)
                     for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C418", "new_decomposition",
               "sum bad_wires^3*seam_edges by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "18648;510481;869782;1398911",
               ";".join(str(v) for v in bad3_seam_pat)
               + ";" + str(sum(bad3_seam_pat)))
    seam3_ns = [sum(int(r["brepcheck_seam_edges"]) ** 3
                    for r in status if int(r["n_solids"]) == n_sol)
                for n_sol in (1, 2)]
    emit_extra("C419", "new_decomposition",
               "sum seam_edges^3 by n_solids 1;2;total",
               "157952;64;158016",
               ";".join(str(v) for v in seam3_ns)
               + ";" + str(sum(seam3_ns)))
    diff3_prim = [sum((int(r["brepcheck_bad_wires"])
                        - int(r["brepcheck_seam_edges"])) ** 3
                       for r in status if r["primary_cause"] == prim)
                  for prim in (INV, SLF)]
    emit_extra("C420", "new_decomposition",
               "sum (bad_wires-seam_edges)^3 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "423624;156392;580016",
               ";".join(str(v) for v in diff3_prim)
               + ";" + str(sum(diff3_prim)))
    emit_extra("C421", "new_decomposition",
               "sum bad_wires*seam_edges*n_faces by rule3 True;False",
               "134691;65660",
               ";".join(str(sum(int(r["brepcheck_bad_wires"])
                                * int(r["brepcheck_seam_edges"])
                                * int(r["n_faces"])
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    sq_faces_prim = [sum((int(r["brepcheck_bad_wires"]) ** 2
                          + int(r["brepcheck_seam_edges"]) ** 2)
                         * int(r["n_faces"])
                         for r in status if r["primary_cause"] == prim)
                     for prim in (INV, SLF)]
    emit_extra("C422", "new_decomposition",
               "sum (bad_wires^2+seam_edges^2)*n_faces by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "2440165;1838658;4278823",
               ";".join(str(v) for v in sq_faces_prim)
               + ";" + str(sum(sq_faces_prim)))


    oracle627_rows = rows_of(oracle627_raw)
    emit_extra("C423", "dyn627_composition",
               "dyn-627 checks = 422 rows (first 422 == recomputed "
               "C001-C422, all MATCH)",
               "422 rows; first422==recomputed:True; allMATCH:True",
               f"{len(oracle627_rows)} rows; "
               f"first422==recomputed:{oracle627_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle627_rows)}")
    emit_extra("C424", "dyn627_composition", "dyn-627 checks sha256",
               ORACLE627_SHA, sha(oracle627_raw))
    prod3_prim = [sum((int(r["brepcheck_bad_wires"])
                       * int(r["brepcheck_seam_edges"])) ** 3
                      for r in status if r["primary_cause"] == prim)
                  for prim in (INV, SLF)]
    emit_extra("C425", "new_decomposition",
               "sum (bad_wires*seam_edges)^3 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "21370789;16030720;37401509",
               ";".join(str(v) for v in prod3_prim)
               + ";" + str(sum(prod3_prim)))
    bad2seam2_pat = [sum(int(r["brepcheck_bad_wires"]) ** 2
                         * int(r["brepcheck_seam_edges"]) ** 2
                         for r in status if pattern(r) == name)
                     for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C426", "new_decomposition",
               "sum bad_wires^2*seam_edges^2 by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "37584;83353;92376;213313",
               ";".join(str(v) for v in bad2seam2_pat)
               + ";" + str(sum(bad2seam2_pat)))
    sum2_faces_ns = [sum((int(r["brepcheck_bad_wires"])
                          + int(r["brepcheck_seam_edges"])) ** 2
                         * int(r["n_faces"])
                         for r in status if int(r["n_solids"]) == n_sol)
                     for n_sol in (1, 2)]
    emit_extra("C427", "new_decomposition",
               "sum (bad_wires+seam_edges)^2*n_faces by n_solids 1;2;total",
               "3738510;941015;4679525",
               ";".join(str(v) for v in sum2_faces_ns)
               + ";" + str(sum(sum2_faces_ns)))
    emit_extra("C428", "new_decomposition",
               "sum bad_wires^4 by rule3 True;False",
               "43069909;5764801",
               ";".join(str(sum(int(r["brepcheck_bad_wires"]) ** 4
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    seam4_prim = [sum(int(r["brepcheck_seam_edges"]) ** 4
                      for r in status if r["primary_cause"] == prim)
                  for prim in (INV, SLF)]
    emit_extra("C429", "new_decomposition",
               "sum seam_edges^4 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "632785;5125729;5758514",
               ";".join(str(v) for v in seam4_prim)
               + ";" + str(sum(seam4_prim)))
    diff2_ns_pat = [sum((int(r["brepcheck_bad_wires"])
                         - int(r["brepcheck_seam_edges"])) ** 2
                        * int(r["n_solids"])
                        for r in status if pattern(r) == name)
                     for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C430", "new_decomposition",
               "sum (bad_wires-seam_edges)^2*n_solids by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "505;9194;6612;16311",
               ";".join(str(v) for v in diff2_ns_pat)
               + ";" + str(sum(diff2_ns_pat)))

    oracle645_rows = rows_of(oracle645_raw)
    emit_extra("C431", "dyn645_composition",
               "dyn-645 checks = 430 rows (first 430 == recomputed "
               "C001-C430, all MATCH)",
               "430 rows; first430==recomputed:True; allMATCH:True",
               f"{len(oracle645_rows)} rows; "
               f"first430==recomputed:{oracle645_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle645_rows)}")
    emit_extra("C432", "dyn645_composition", "dyn-645 checks sha256",
               ORACLE645_SHA, sha(oracle645_raw))
    bad3_prim = [sum(int(r["brepcheck_bad_wires"]) ** 3
                     for r in status if r["primary_cause"] == prim)
                 for prim in (INV, SLF)]
    emit_extra("C433", "new_decomposition",
               "sum bad_wires^3 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "466501;287995;754496",
               ";".join(str(v) for v in bad3_prim)
               + ";" + str(sum(bad3_prim)))
    seam3_prim = [sum(int(r["brepcheck_seam_edges"]) ** 3
                      for r in status if r["primary_cause"] == prim)
                  for prim in (INV, SLF)]
    emit_extra("C434", "new_decomposition",
               "sum seam_edges^3 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "29197;128819;158016",
               ";".join(str(v) for v in seam3_prim)
               + ";" + str(sum(seam3_prim)))
    emit_extra("C435", "new_decomposition",
               "sum bad_wires*seam_edges^3 by rule3 True;False",
               "702595;3136",
               ";".join(str(sum(int(r["brepcheck_bad_wires"])
                                * int(r["brepcheck_seam_edges"]) ** 3
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    bad2seam_pat = [sum(int(r["brepcheck_bad_wires"]) ** 2
                        * int(r["brepcheck_seam_edges"])
                        for r in status if pattern(r) == name)
                    for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C436", "new_decomposition",
               "sum bad_wires^2*seam_edges by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "2016;12841;14686;29543",
               ";".join(str(v) for v in bad2seam_pat)
               + ";" + str(sum(bad2seam_pat)))
    diff2_faces_ns = [sum((int(r["brepcheck_bad_wires"])
                           - int(r["brepcheck_seam_edges"])) ** 2
                          * int(r["n_faces"])
                          for r in status if int(r["n_solids"]) == n_sol)
                      for n_sol in (1, 2)]
    emit_extra("C437", "new_decomposition",
               "sum (bad_wires-seam_edges)^2*n_faces by n_solids 1;2;total",
               "3199746;678375;3878121",
               ";".join(str(v) for v in diff2_faces_ns)
               + ";" + str(sum(diff2_faces_ns)))
    prod_ns = [sum(int(r["brepcheck_bad_wires"])
                   * int(r["brepcheck_seam_edges"])
                   for r in status if int(r["n_solids"]) == n_sol)
               for n_sol in (1, 2)]
    emit_extra("C438", "new_decomposition",
               "sum bad_wires*seam_edges by n_solids 1;2;total",
               "1117;196;1313",
               ";".join(str(v) for v in prod_ns)
               + ";" + str(sum(prod_ns)))

    oracle650_rows = rows_of(oracle650_raw)
    emit_extra("C439", "dyn650_composition",
               "dyn-650 checks = 438 rows (first 438 == recomputed "
               "C001-C438, all MATCH)",
               "438 rows; first438==recomputed:True; allMATCH:True",
               f"{len(oracle650_rows)} rows; "
               f"first438==recomputed:{oracle650_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle650_rows)}")
    emit_extra("C440", "dyn650_composition", "dyn-650 checks sha256",
               ORACLE650_SHA, sha(oracle650_raw))
    bad5_prim = [sum(int(r["brepcheck_bad_wires"]) ** 5
                     for r in status if r["primary_cause"] == prim)
                 for prim in (INV, SLF)]
    emit_extra("C441", "new_decomposition",
               "sum bad_wires^5 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "1964383117;1252351675;3216734792",
               ";".join(str(v) for v in bad5_prim)
               + ";" + str(sum(bad5_prim)))
    emit_extra("C442", "new_decomposition",
               "sum seam_edges^5 by rule3 True;False",
               "218785880;1024",
               ";".join(str(sum(int(r["brepcheck_seam_edges"]) ** 5
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    prod2_ns = [sum(int(r["brepcheck_bad_wires"])
                    * int(r["brepcheck_seam_edges"]) ** 2
                    for r in status if int(r["n_solids"]) == n_sol)
                for n_sol in (1, 2)]
    emit_extra("C443", "new_decomposition",
               "sum bad_wires*seam_edges^2 by n_solids 1;2;total",
               "23271;784;24055",
               ";".join(str(v) for v in prod2_ns)
               + ";" + str(sum(prod2_ns)))
    sumpat3 = [sum((int(r["brepcheck_bad_wires"])
                     + int(r["brepcheck_seam_edges"])) ** 3
                    for r in status if pattern(r) == name)
               for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C444", "new_decomposition",
               "sum (bad_wires+seam_edges)^3 by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "41635;529525;502146;1073306",
               ";".join(str(v) for v in sumpat3)
               + ";" + str(sum(sumpat3)))
    bad2seam2_prim = [sum(int(r["brepcheck_bad_wires"]) ** 2
                           * int(r["brepcheck_seam_edges"]) ** 2
                           for r in status if r["primary_cause"] == prim)
                       for prim in (INV, SLF)]
    emit_extra("C445", "new_decomposition",
               "sum bad_wires^2*seam_edges^2 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "120937;92376;213313",
               ";".join(str(v) for v in bad2seam2_prim)
               + ";" + str(sum(bad2seam2_prim)))
    diff2seam_pat = [sum((int(r["brepcheck_bad_wires"])
                           - int(r["brepcheck_seam_edges"])) ** 2
                          * int(r["brepcheck_seam_edges"])
                          for r in status if pattern(r) == name)
                     for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C446", "new_decomposition",
               "sum (bad_wires-seam_edges)^2*seam_edges by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "11736;11724;115989;139449",
               ";".join(str(v) for v in diff2seam_pat)
               + ";" + str(sum(diff2seam_pat)))

    oracle667_rows = rows_of(oracle667_raw)
    emit_extra("C447", "dyn667_composition",
               "dyn-667 checks = 446 rows (first 446 == recomputed "
               "C001-C446, all MATCH)",
               "446 rows; first446==recomputed:True; allMATCH:True",
               f"{len(oracle667_rows)} rows; "
               f"first446==recomputed:{oracle667_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle667_rows)}")
    emit_extra("C448", "dyn667_composition", "dyn-667 checks sha256",
               ORACLE667_SHA, sha(oracle667_raw))
    bad6_prim = [sum(int(r["brepcheck_bad_wires"]) ** 6
                     for r in status if r["primary_cause"] == prim)
                 for prim in (INV, SLF)]
    emit_extra("C449", "new_decomposition",
               "sum bad_wires^6 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "131508596587;82654076587;214162673174",
               ";".join(str(v) for v in bad6_prim)
               + ";" + str(sum(bad6_prim)))
    emit_extra("C450", "new_decomposition",
               "sum seam_edges^6 by rule3 True;False",
               "8503241602;4096",
               ";".join(str(sum(int(r["brepcheck_seam_edges"]) ** 6
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    sumpat4 = [sum((int(r["brepcheck_bad_wires"])
                    + int(r["brepcheck_seam_edges"])) ** 4
                   for r in status if pattern(r) == name)
               for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C451", "new_decomposition",
               "sum (bad_wires+seam_edges)^4 by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "1146097;32944737;30200836;64291670",
               ";".join(str(v) for v in sumpat4)
               + ";" + str(sum(sumpat4)))
    bad3seam2_prim = [sum(int(r["brepcheck_bad_wires"]) ** 3
                          * int(r["brepcheck_seam_edges"]) ** 2
                          for r in status if r["primary_cause"] == prim)
                      for prim in (INV, SLF)]
    emit_extra("C452", "new_decomposition",
               "sum bad_wires^3*seam_edges^2 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "2690881;2805108;5495989",
               ";".join(str(v) for v in bad3seam2_prim)
               + ";" + str(sum(bad3seam2_prim)))
    diff4_ns = [sum((int(r["brepcheck_bad_wires"])
                     - int(r["brepcheck_seam_edges"])) ** 4
                    for r in status if int(r["n_solids"]) == n_sol)
                for n_sol in (1, 2)]
    emit_extra("C453", "new_decomposition",
               "sum (bad_wires-seam_edges)^4 by n_solids 1;2;total",
               "43353909;4100625;47454534",
               ";".join(str(v) for v in diff4_ns)
               + ";" + str(sum(diff4_ns)))
    bad2seam3_ns = [sum(int(r["brepcheck_bad_wires"]) ** 2
                        * int(r["brepcheck_seam_edges"]) ** 3
                        for r in status if int(r["n_solids"]) == n_sol)
                    for n_sol in (1, 2)]
    emit_extra("C454", "new_decomposition",
               "sum bad_wires^2*seam_edges^3 by n_solids 1;2;total",
               "3690337;153664;3844001",
               ";".join(str(v) for v in bad2seam3_ns)
               + ";" + str(sum(bad2seam3_ns)))

    oracle674_rows = rows_of(oracle674_raw)
    emit_extra("C455", "dyn674_composition",
               "dyn-674 checks = 454 rows (first 454 == recomputed "
               "C001-C454, all MATCH)",
               "454 rows; first454==recomputed:True; allMATCH:True",
               f"{len(oracle674_rows)} rows; "
               f"first454==recomputed:{oracle674_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle674_rows)}")
    emit_extra("C456", "dyn674_composition", "dyn-674 checks sha256",
               ORACLE674_SHA, sha(oracle674_raw))
    bad7_prim = [sum(int(r["brepcheck_bad_wires"]) ** 7
                     for r in status if r["primary_cause"] == prim)
                 for prim in (INV, SLF)]
    emit_extra("C457", "new_decomposition",
               "sum bad_wires^7 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "8913936293461;5455161559555;14369097853016",
               ";".join(str(v) for v in bad7_prim)
               + ";" + str(sum(bad7_prim)))
    emit_extra("C458", "new_decomposition",
               "sum seam_edges^7 by rule3 True;False",
               "334682455592;16384",
               ";".join(str(sum(int(r["brepcheck_seam_edges"]) ** 7
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    sumpat5 = [sum((int(r["brepcheck_bad_wires"])
                    + int(r["brepcheck_seam_edges"])) ** 5
                   for r in status if pattern(r) == name)
               for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C459", "new_decomposition",
               "sum (bad_wires+seam_edges)^5 by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "31559275;2128349125;1894310946;4054219346",
               ";".join(str(v) for v in sumpat5)
               + ";" + str(sum(sumpat5)))
    bad4seam3_prim = [sum(int(r["brepcheck_bad_wires"]) ** 4
                          * int(r["brepcheck_seam_edges"]) ** 3
                          for r in status if r["primary_cause"] == prim)
                      for prim in (INV, SLF)]
    emit_extra("C460", "new_decomposition",
               "sum bad_wires^4*seam_edges^3 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "503304205;545610184;1048914389",
               ";".join(str(v) for v in bad4seam3_prim)
               + ";" + str(sum(bad4seam3_prim)))
    diff5_ns = [sum((int(r["brepcheck_bad_wires"])
                     - int(r["brepcheck_seam_edges"])) ** 5
                    for r in status if int(r["n_solids"]) == n_sol)
                for n_sol in (1, 2)]
    emit_extra("C461", "new_decomposition",
               "sum (bad_wires-seam_edges)^5 by n_solids 1;2;total",
               "2547921683;184528125;2732449808",
               ";".join(str(v) for v in diff5_ns)
               + ";" + str(sum(diff5_ns)))
    bad_seam4_ns = [sum(int(r["brepcheck_bad_wires"])
                        * int(r["brepcheck_seam_edges"]) ** 4
                        for r in status if int(r["n_solids"]) == n_sol)
                    for n_sol in (1, 2)]
    emit_extra("C462", "new_decomposition",
               "sum bad_wires*seam_edges^4 by n_solids 1;2;total",
               "24315435;12544;24327979",
               ";".join(str(v) for v in bad_seam4_ns)
               + ";" + str(sum(bad_seam4_ns)))

    oracle692_rows = rows_of(oracle692_raw)
    emit_extra("C463", "dyn692_composition",
               "dyn-692 checks = 462 rows (first 462 == recomputed "
               "C001-C462, all MATCH)",
               "462 rows; first462==recomputed:True; allMATCH:True",
               f"{len(oracle692_rows)} rows; "
               f"first462==recomputed:{oracle692_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle692_rows)}")
    emit_extra("C464", "dyn692_composition", "dyn-692 checks sha256",
               ORACLE692_SHA, sha(oracle692_raw))
    bad8_prim = [sum(int(r["brepcheck_bad_wires"]) ** 8
                     for r in status if r["primary_cause"] == prim)
                 for prim in (INV, SLF)]
    emit_extra("C465", "new_decomposition",
               "sum bad_wires^8 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "609717468590179;360040612172131;969758080762310",
               ";".join(str(v) for v in bad8_prim)
               + ";" + str(sum(bad8_prim)))
    emit_extra("C466", "new_decomposition",
               "sum seam_edges^8 by rule3 True;False",
               "13266138342658;65536",
               ";".join(str(sum(int(r["brepcheck_seam_edges"]) ** 8
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    sumpat6 = [sum((int(r["brepcheck_bad_wires"])
                    + int(r["brepcheck_seam_edges"])) ** 6
                   for r in status if pattern(r) == name)
               for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C467", "new_decomposition",
               "sum (bad_wires+seam_edges)^6 by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "869310793;140655741033;122436266692;263961318518",
               ";".join(str(v) for v in sumpat6)
               + ";" + str(sum(sumpat6)))
    bad5seam2_prim = [sum(int(r["brepcheck_bad_wires"]) ** 5
                          * int(r["brepcheck_seam_edges"]) ** 2
                          for r in status if r["primary_cause"] == prim)
                      for prim in (INV, SLF)]
    emit_extra("C468", "new_decomposition",
               "sum bad_wires^5*seam_edges^2 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "4615933297;11274878988;15890812285",
               ";".join(str(v) for v in bad5seam2_prim)
               + ";" + str(sum(bad5seam2_prim)))
    diff6_ns = [sum((int(r["brepcheck_bad_wires"])
                     - int(r["brepcheck_seam_edges"])) ** 6
                    for r in status if int(r["n_solids"]) == n_sol)
                for n_sol in (1, 2)]
    emit_extra("C469", "new_decomposition",
               "sum (bad_wires-seam_edges)^6 by n_solids 1;2;total",
               "184616198781;8303765625;192919964406",
               ";".join(str(v) for v in diff6_ns)
               + ";" + str(sum(diff6_ns)))
    bad2seam5_ns = [sum(int(r["brepcheck_bad_wires"]) ** 2
                        * int(r["brepcheck_seam_edges"]) ** 5
                        for r in status if int(r["n_solids"]) == n_sol)
                    for n_sol in (1, 2)]
    emit_extra("C470", "new_decomposition",
               "sum bad_wires^2*seam_edges^5 by n_solids 1;2;total",
               "3871704769;2458624;3874163393",
               ";".join(str(v) for v in bad2seam5_ns)
               + ";" + str(sum(bad2seam5_ns)))

    oracle701_rows = rows_of(oracle701_raw)
    emit_extra("C471", "dyn701_composition",
               "dyn-701 checks = 470 rows (first 470 == recomputed "
               "C001-C470, all MATCH)",
               "470 rows; first470==recomputed:True; allMATCH:True",
               f"{len(oracle701_rows)} rows; "
               f"first470==recomputed:{oracle701_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle701_rows)}")
    emit_extra("C472", "dyn701_composition", "dyn-701 checks sha256",
               ORACLE701_SHA, sha(oracle701_raw))
    bad9_prim = [sum(int(r["brepcheck_bad_wires"]) ** 9
                     for r in status if r["primary_cause"] == prim)
                 for prim in (INV, SLF)]
    emit_extra("C473", "new_decomposition",
               "sum bad_wires^9 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "41982090704827357;23762680054697515;65744770759524872",
               ";".join(str(v) for v in bad9_prim)
               + ";" + str(sum(bad9_prim)))
    emit_extra("C474", "new_decomposition",
               "sum seam_edges^9 by rule3 True;False",
               "527922601532120;262144",
               ";".join(str(sum(int(r["brepcheck_seam_edges"]) ** 9
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    sumpat7 = [sum((int(r["brepcheck_bad_wires"])
                    + int(r["brepcheck_seam_edges"])) ** 7
                   for r in status if pattern(r) == name)
               for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C475", "new_decomposition",
               "sum (bad_wires+seam_edges)^7 by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "23953281715;9434505497725;8084977226946;17543436006386",
               ";".join(str(v) for v in sumpat7)
               + ";" + str(sum(sumpat7)))
    bad6seam2_prim = [sum(int(r["brepcheck_bad_wires"]) ** 6
                          * int(r["brepcheck_seam_edges"]) ** 2
                          for r in status if r["primary_cause"] == prim)
                      for prim in (INV, SLF)]
    emit_extra("C476", "new_decomposition",
               "sum bad_wires^6*seam_edges^2 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "222623360377;743902904436;966526264813",
               ";".join(str(v) for v in bad6seam2_prim)
               + ";" + str(sum(bad6seam2_prim)))
    diff7_ns = [sum((int(r["brepcheck_bad_wires"])
                     - int(r["brepcheck_seam_edges"])) ** 7
                    for r in status if int(r["n_solids"]) == n_sol)
                for n_sol in (1, 2)]
    emit_extra("C477", "new_decomposition",
               "sum (bad_wires-seam_edges)^7 by n_solids 1;2;total",
               "12015852469931;373669453125;12389521923056",
               ";".join(str(v) for v in diff7_ns)
               + ";" + str(sum(diff7_ns)))
    bad3seam5_ns = [sum(int(r["brepcheck_bad_wires"]) ** 3
                        * int(r["brepcheck_seam_edges"]) ** 5
                        for r in status if int(r["n_solids"]) == n_sol)
                    for n_sol in (1, 2)]
    emit_extra("C478", "new_decomposition",
               "sum bad_wires^3*seam_edges^5 by n_solids 1;2;total",
               "18293508085;120472576;18413980661",
               ";".join(str(v) for v in bad3seam5_ns)
               + ";" + str(sum(bad3seam5_ns)))

    oracle712_rows = rows_of(oracle712_raw)
    emit_extra("C479", "dyn712_composition",
               "dyn-712 checks = 478 rows (first 478 == recomputed "
               "C001-C478, all MATCH)",
               "478 rows; first478==recomputed:True; allMATCH:True",
               f"{len(oracle712_rows)} rows; "
               f"first478==recomputed:{oracle712_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle712_rows)}")
    emit_extra("C480", "dyn712_composition", "dyn-712 checks sha256",
               ORACLE712_SHA, sha(oracle712_raw))
    bad10_prim = [sum(int(r["brepcheck_bad_wires"]) ** 10
                      for r in status if r["primary_cause"] == prim)
                  for prim in (INV, SLF)]
    emit_extra("C481", "new_decomposition",
               "sum bad_wires^10 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "2904545869296083227;1568336881195427227;4472882750491510454",
               ";".join(str(v) for v in bad10_prim)
               + ";" + str(sum(bad10_prim)))
    emit_extra("C482", "new_decomposition",
               "sum seam_edges^10 by rule3 True;False",
               "21055174924952002;1048576",
               ";".join(str(sum(int(r["brepcheck_seam_edges"]) ** 10
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    sumpat8 = [sum((int(r["brepcheck_bad_wires"])
                    + int(r["brepcheck_seam_edges"])) ** 8
                   for r in status if pattern(r) == name)
               for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C483", "new_decomposition",
               "sum (bad_wires+seam_edges)^8 by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "660231534817;639450766284897;541895686221316;1182006684041030",
               ";".join(str(v) for v in sumpat8)
               + ";" + str(sum(sumpat8)))
    bad7seam2_prim = [sum(int(r["brepcheck_bad_wires"]) ** 7
                          * int(r["brepcheck_seam_edges"]) ** 2
                          for r in status if r["primary_cause"] == prim)
                      for prim in (INV, SLF)]
    emit_extra("C484", "new_decomposition",
               "sum bad_wires^7*seam_edges^2 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "10866583391041;49096528420908;59963111811949",
               ";".join(str(v) for v in bad7seam2_prim)
               + ";" + str(sum(bad7seam2_prim)))
    diff8_ns = [sum((int(r["brepcheck_bad_wires"])
                     - int(r["brepcheck_seam_edges"])) ** 8
                    for r in status if int(r["n_solids"]) == n_sol)
                for n_sol in (1, 2)]
    emit_extra("C485", "new_decomposition",
               "sum (bad_wires-seam_edges)^8 by n_solids 1;2;total",
               "830316475465509;16815125390625;847131600856134",
               ";".join(str(v) for v in diff8_ns)
               + ";" + str(sum(diff8_ns)))
    bad4seam5_ns = [sum(int(r["brepcheck_bad_wires"]) ** 4
                        * int(r["brepcheck_seam_edges"]) ** 5
                        for r in status if int(r["n_solids"]) == n_sol)
                    for n_sol in (1, 2)]
    emit_extra("C486", "new_decomposition",
               "sum bad_wires^4*seam_edges^5 by n_solids 1;2;total",
               "103904493877;5903156224;109807650101",
               ";".join(str(v) for v in bad4seam5_ns)
               + ";" + str(sum(bad4seam5_ns)))

    oracle729_rows = rows_of(oracle729_raw)
    emit_extra("C487", "dyn729_composition",
               "dyn-729 checks = 486 rows (first 486 == recomputed "
               "C001-C486, all MATCH)",
               "486 rows; first486==recomputed:True; allMATCH:True",
               f"{len(oracle729_rows)} rows; "
               f"first486==recomputed:{oracle729_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle729_rows)}")
    emit_extra("C488", "dyn729_composition", "dyn-729 checks sha256",
               ORACLE729_SHA, sha(oracle729_raw))
    bad11_prim = [sum(int(r["brepcheck_bad_wires"]) ** 11
                      for r in status if r["primary_cause"] == prim)
                  for prim in (INV, SLF)]
    emit_extra("C489", "new_decomposition",
               "sum bad_wires^11 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "201642513072150269221;103510234142098413715;"
               "305152747214248682936",
               ";".join(str(v) for v in bad11_prim)
               + ";" + str(sum(bad11_prim)))
    emit_extra("C490", "new_decomposition",
               "sum seam_edges^11 by rule3 True;False",
               "840797036373690632;4194304",
               ";".join(str(sum(int(r["brepcheck_seam_edges"]) ** 11
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    sumpat9 = [sum((int(r["brepcheck_bad_wires"])
                    + int(r["brepcheck_seam_edges"])) ** 9
                   for r in status if pattern(r) == name)
               for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C491", "new_decomposition",
               "sum (bad_wires+seam_edges)^9 by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "18204053438395;43674260861019925;36688342546868706;"
               "80380807461327026",
               ";".join(str(v) for v in sumpat9)
               + ";" + str(sum(sumpat9)))
    bad8seam2_prim = [sum(int(r["brepcheck_bad_wires"]) ** 8
                          * int(r["brepcheck_seam_edges"]) ** 2
                          for r in status if r["primary_cause"] == prim)
                      for prim in (INV, SLF)]
    emit_extra("C492", "new_decomposition",
               "sum bad_wires^8*seam_edges^2 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "531932895319369;3240365873780340;3772298769099709",
               ";".join(str(v) for v in bad8seam2_prim)
               + ";" + str(sum(bad8seam2_prim)))
    diff9_ns = [sum((int(r["brepcheck_bad_wires"])
                     - int(r["brepcheck_seam_edges"])) ** 9
                    for r in status if int(r["n_solids"]) == n_sol)
                for n_sol in (1, 2)]
    emit_extra("C493", "new_decomposition",
               "sum (bad_wires-seam_edges)^9 by n_solids 1;2;total",
               "55783502629118723;756680642578125;56540183271696848",
               ";".join(str(v) for v in diff9_ns)
               + ";" + str(sum(diff9_ns)))
    bad5seam5_ns = [sum(int(r["brepcheck_bad_wires"]) ** 5
                        * int(r["brepcheck_seam_edges"]) ** 5
                        for r in status if int(r["n_solids"]) == n_sol)
                    for n_sol in (1, 2)]
    emit_extra("C494", "new_decomposition",
               "sum bad_wires^5*seam_edges^5 by n_solids 1;2;total",
               "954370513357;289254654976;1243625168333",
               ";".join(str(v) for v in bad5seam5_ns)
               + ";" + str(sum(bad5seam5_ns)))

    oracle740_rows = rows_of(oracle740_raw)
    emit_extra("C495", "dyn740_composition",
               "dyn-740 checks = 494 rows (first 494 == recomputed "
               "C001-C494, all MATCH)",
               "494 rows; first494==recomputed:True; allMATCH:True",
               f"{len(oracle740_rows)} rows; "
               f"first494==recomputed:{oracle740_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle740_rows)}")
    emit_extra("C496", "dyn740_composition", "dyn-740 checks sha256",
               ORACLE740_SHA, sha(oracle740_raw))

    bad12_prim = [sum(int(r["brepcheck_bad_wires"]) ** 12
                      for r in status if r["primary_cause"] == prim)
                  for prim in (INV, SLF)]
    emit_extra("C497", "new_decomposition",
               "sum bad_wires^12 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "14032868715137973192979;6831675453261301773331;"
               "20864544168399274966310",
               ";".join(str(v) for v in bad12_prim)
               + ";" + str(sum(bad12_prim)))
    seam12_rule3 = ";".join(str(sum(int(r["brepcheck_seam_edges"]) ** 12
                                   for r in status
                                   if r["rule3_ok"] == flag))
                            for flag in ("True", "False"))
    emit_extra("C498", "new_decomposition",
               "sum seam_edges^12 by rule3 True;False",
               "33599465079419219458;16777216", seam12_rule3)
    sumpat10 = [sum((int(r["brepcheck_bad_wires"])
                     + int(r["brepcheck_seam_edges"])) ** 10
                    for r in status if pattern(r) == name)
                for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C499", "new_decomposition",
               "sum (bad_wires+seam_edges)^10 by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "502087898790073;3000257010288304473;2500588924159347652;"
               "5501348022346442198",
               ";".join(str(v) for v in sumpat10)
               + ";" + str(sum(sumpat10)))
    bad10seam3_prim = [sum(int(r["brepcheck_bad_wires"]) ** 10
                           * int(r["brepcheck_seam_edges"]) ** 3
                           for r in status if r["primary_cause"] == prim)
                       for prim in (INV, SLF)]
    emit_extra("C500", "new_decomposition",
               "sum bad_wires^10*seam_edges^3 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "5107033149485398717;42345095979827647384;"
               "47452129129313046101",
               ";".join(str(v) for v in bad10seam3_prim)
               + ";" + str(sum(bad10seam3_prim)))
    diff10_ns = [sum((int(r["brepcheck_bad_wires"])
                      - int(r["brepcheck_seam_edges"])) ** 10
                     for r in status if int(r["n_solids"]) == n_sol)
                 for n_sol in (1, 2)]
    emit_extra("C501", "new_decomposition",
               "sum (bad_wires-seam_edges)^10 by n_solids 1;2;total",
               "3817011851916476301;34050628916015625;3851062480832491926",
               ";".join(str(v) for v in diff10_ns)
               + ";" + str(sum(diff10_ns)))
    bad6seam6_ns = [sum(int(r["brepcheck_bad_wires"]) ** 6
                        * int(r["brepcheck_seam_edges"]) ** 6
                        for r in status if int(r["n_solids"]) == n_sol)
                    for n_sol in (1, 2)]
    emit_extra("C502", "new_decomposition",
               "sum bad_wires^6*seam_edges^6 by n_solids 1;2;total",
               "174328582811097;56693912375296;231022495186393",
               ";".join(str(v) for v in bad6seam6_ns)
               + ";" + str(sum(bad6seam6_ns)))

    oracle756_rows = rows_of(oracle756_raw)
    emit_extra("C503", "dyn756_composition",
               "dyn-756 checks = 502 rows (first 502 == recomputed "
               "C001-C502, all MATCH)",
               "502 rows; first502==recomputed:True; allMATCH:True",
               f"{len(oracle756_rows)} rows; "
               f"first502==recomputed:{oracle756_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle756_rows)}")
    emit_extra("C504", "dyn756_composition", "dyn-756 checks sha256",
               ORACLE756_SHA, sha(oracle756_raw))

    bad13_prim = [sum(int(r["brepcheck_bad_wires"]) ** 13
                      for r in status if r["primary_cause"] == prim)
                  for prim in (INV, SLF)]
    emit_extra("C505", "new_decomposition",
               "sum bad_wires^13 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "978277588923789249098797;450890579914427167239355;"
               "1429168168838216416338152",
               ";".join(str(v) for v in bad13_prim)
               + ";" + str(sum(bad13_prim)))
    emit_extra("C506", "new_decomposition",
               "sum seam_edges^13 by rule3 True;False",
               "1343229064257016053560;67108864",
               ";".join(str(sum(int(r["brepcheck_seam_edges"]) ** 13
                                for r in status
                                if r["rule3_ok"] == flag))
                        for flag in ("True", "False")))
    sumpat11 = [sum((int(r["brepcheck_bad_wires"])
                     + int(r["brepcheck_seam_edges"])) ** 11
                    for r in status if pattern(r) == name)
                for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C507", "new_decomposition",
               "sum (bad_wires+seam_edges)^11 by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               "13852570034027395;207020009247673602925;"
               "171180759773278006146;378214621590985636466",
               ";".join(str(v) for v in sumpat11)
               + ";" + str(sum(sumpat11)))
    bad11seam4_prim = [sum(int(r["brepcheck_bad_wires"]) ** 11
                            * int(r["brepcheck_seam_edges"]) ** 4
                           for r in status if r["primary_cause"] == prim)
                       for prim in (INV, SLF)]
    emit_extra("C508", "new_decomposition",
               "sum bad_wires^11*seam_edges^4 by primary "
               "InvalidWire;SelfIntersectingWire;total",
               "1000953588588985444681;8384328989386611511152;"
               "9385282577975596955833",
               ";".join(str(v) for v in bad11seam4_prim)
               + ";" + str(sum(bad11seam4_prim)))
    diff11_ns = [sum((int(r["brepcheck_bad_wires"])
                      - int(r["brepcheck_seam_edges"])) ** 11
                     for r in status if int(r["n_solids"]) == n_sol)
                 for n_sol in (1, 2)]
    emit_extra("C509", "new_decomposition",
               "sum (bad_wires-seam_edges)^11 by n_solids 1;2;total",
               "259519688349792114971;1532278301220703125;"
               "261051966651012818096",
               ";".join(str(v) for v in diff11_ns)
               + ";" + str(sum(diff11_ns)))
    bad7seam7_ns = [sum(int(r["brepcheck_bad_wires"]) ** 7
                        * int(r["brepcheck_seam_edges"]) ** 7
                        for r in status if int(r["n_solids"]) == n_sol)
                    for n_sol in (1, 2)]
    emit_extra("C510", "new_decomposition",
               "sum bad_wires^7*seam_edges^7 by n_solids 1;2;total",
               "32121302489145013;11112006825558016;43233309314703029",
               ";".join(str(v) for v in bad7seam7_ns)
               + ";" + str(sum(bad7seam7_ns)))

    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["check_id", "category", "description",
                         "expected", "observed", "result"])
        writer.writerows(out_rows)
    mism = [r for r in out_rows if r[5] != "MATCH"]
    print(f"dyn-797 recount of dyn-782: {len(status)} parts, {total_bad} "
          f"bad wires, {total_seam} seam edges, {len(out_rows)} checks, "
          f"{len(mism)} mismatches")
    for r in mism:
        print("MISMATCH", r)
    return 1 if mism else 0


if __name__ == "__main__":
    raise SystemExit(main())
