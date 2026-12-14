# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Generates this use case's figures as draw.io files, from inside a platform checkout.

    python3 build.py
    for f in *.drawio; do drawio -x -f png -e -s 2 -b 16 -o "$f.png" "$f"; done; rm *.drawio

Most figures are the platform's architecture figure (the accelerator's
docs/start/architecture/build.py) with everything but one path faded, so each shows where it
sits on the platform. Each PNG embeds its diagram, so a small edit can also be made in draw.io.
"""

import importlib.util
from pathlib import Path

HERE = Path(__file__).parent
_SRC = HERE.parents[3] / "docs" / "start" / "architecture" / "build.py"
_spec = importlib.util.spec_from_file_location("platform_figures", _SRC)
A = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(A)

A.ICON["appsync"] = (
    "sketch=0;outlineConnect=0;dashed=0;html=1;aspect=fixed;strokeColor=#ffffff;fillColor=#E7157B;"
    "shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.appsync;"
)
A.ICON["kbsearch"] = A.ICON["kb"]

PATH = ("ppl", "app", "procs", "start", "q", "cases", "find", "rt", "gw", "runchecks")
PATH += ("policy", "chk", "mcp", "sap", "bus", "ai")
WIRES = ("ppl", "find-cases", "cases-q", "q-start", "start", "rt", "gw", "chk", "mcp")
WIRES += ("read", "sap-bus", "bus-find", "ai")


def focus(d, n, w, nodes=(), wires=(), extra=()):
    d.dim(*[n[k] for k in nodes], *[w[k] for k in wires], *extra)


def steps(d, *pts):
    for i, (a, b) in enumerate(pts, 1):
        d.step(i, a, b)


def quickstart():
    d, n, w, x = A.quickstart_base()
    focus(d, n, w, PATH, WIRES, (x["opt"], x["legend"]))
    steps(d, (893, 137), (545, 137), (655, 372), (810, 538), (905, 612), (270, 140))
    return d


def production():
    d, n, w, x = A.production()
    focus(
        d,
        n,
        w,
        ("ppl", "app", "procs", "start", "q", "cases", "find", "runchecks", "policy"),
        ("ppl", "find-cases", "cases-q", "q-start", "email", "pause", "alarms"),
        (
            n["gw"],
            n["sap"],
            w["oper"],
            w["read"],
            *[x[k] for k in ("guard", "ses", "waf", "contain", "ak", "ops")],
            *[x[k] for k in ("alarms", "oper", "legend")],
            x["vpc"][2],
            x["vpc"][3],
            x["opt"][2],
            x["opt"][4],
        ),
    )
    t = A.top_of(d)
    steps(
        d,
        (310, 270),
        (745, 285),
        (655, 587),
        (655, 639),
        (893, 137),
        (822, t + 34),
        (425, 270),
    )
    return d


def case_walkthrough():
    d, n, w, x = A.quickstart_base()
    focus(
        d,
        n,
        w,
        ("ppl", "app", "find", "cases", "q", "start", "rt", "gw", "runchecks"),
        WIRES[:-1],
        (n["chk"], n["mcp"], n["sap"], n["bus"], x["opt"]),
    )
    steps(
        d,
        (1272, 330),
        (895, 140),
        (645, 140),
        (655, 372),
        (655, 420),
        (270, 140),
        (1272, 612),
    )
    return d


def authorization():
    d, n, w, _ = A.quickstart_base()
    focus(
        d,
        n,
        w,
        ("id", "rt", "gw", "runchecks", "policy", "chk", "mcp", "sap", "kchk", "kb"),
        ("rt", "gw", "chk", "mcp", "kn", "kb"),
    )
    steps(d, (655, 372), (760, 322), (655, 420), (655, 472), (810, 538), (915, 612))
    return d


def opened():
    """The quickstart with a second line in the use case's row, for the use case's own parts."""
    d, n, w, x = A.quickstart_base()
    d.grow(270, A.D1)
    return d, n, w, x


def run_grant():
    d, n, w, _ = opened()
    g = d.icon(
        "dynamodb",
        710,
        300,
        "Run grants",
        "One per run, gone when it ends",
        lw=130,
        size=48,
    )
    e1 = d.e(
        n["start"],
        d.img[g],
        "Writes, then deletes",
        thin=True,
        ex=(1, 0.8),
        pts=[(650, 300)],
        en=(0, 0.5),
    )
    e2 = d.e(
        n["runchecks"],
        d.img[g],
        "Reads",
        thin=True,
        ex=(1, 0.5),
        pts=[(925, 535), (925, 300)],
        en=(1, 0.5),
    )
    focus(
        d,
        n,
        w,
        ("start", "rt", "gw", "runchecks", "cases", "chk", "mcp", "sap"),
        ("start", "rt", "gw", "chk", "mcp"),
        (g, e1, e2),
    )
    steps(d, (545, 137), (555, 340), (655, 487), (905, 515), (810, 653), (760, 270))
    return d


def run_streaming():
    d, n, w, _ = opened()
    ch = d.icon(
        "appsync",
        440,
        300,
        "Run events",
        "AWS AppSync Events",
        lw=120,
        size=48,
    )
    e1 = d.e(
        d.img[n["rt"]],
        d.img[ch],
        thin=True,
        ex=(0, 0.5),
        pts=[(525, 510), (525, 300)],
        en=(1, 0.5),
    )
    e2 = d.e(
        d.img[ch],
        n["app"],
        "Shows the run live",
        thin=True,
        ex=(0, 0.5),
        pts=[(345, 300)],
        en=(0.5, 1),
    )
    e3 = d.e(
        d.img[n["app"]],
        d.img[n["start"]],
        "Starts a run",
        thin=True,
        ex=(0.5, 0),
        pts=[(345, 112), (580, 112)],
        en=(0.5, 0),
    )
    focus(
        d,
        n,
        w,
        ("ppl", "app", "start", "q", "rt"),
        ("ppl", "q-start", "start"),
        (ch, e1, e2, e3),
    )
    steps(d, (270, 140), (545, 137), (545, 470), (410, 270))
    return d


def knowledge_flow():
    d, n, w, x = opened()
    A.relabel(d, n["procs"], "Procedures", "Every version kept")
    ks = d.icon(
        "kbsearch",
        455,
        300,
        "Procedure search",
        "Amazon Bedrock Knowledge Bases",
        lw=150,
        size=48,
    )
    e1 = d.e(n["procs"], ks, thin=True, h="v")
    e2 = d.e(n["app"], n["procs"], thin=True, h="r")
    e3 = d.e(
        n["gw"],
        d.img[ks],
        "Searches",
        thin=True,
        ex=(0.2, 0),
        pts=[(716, 300)],
        en=(1, 0.5),
        jump=True,
    )
    e4 = d.e(
        n["procs"],
        n["start"],
        thin=True,
        h="r",
    )
    focus(
        d,
        n,
        w,
        ("ppl", "app", "procs", "start", "rt", "gw", "kchk", "kb", "docs"),
        ("ppl", "start", "rt", "kn", "kb", "sync"),
        (ks, e1, e2, e3, e4, x["legend"]),
    )
    steps(
        d,
        (270, 140),
        (410, 290),
        (518, 137),
        (740, 330),
        (1150, 960),
    )
    return d


def run_start():
    d, n, w, x = A.quickstart_base()
    e = d.e(
        d.img[n["app"]],
        d.img[n["start"]],
        "Starts a run",
        thin=True,
        ex=(0.5, 0),
        pts=[(345, 112), (580, 112)],
        en=(0.5, 0),
    )
    focus(
        d,
        n,
        w,
        ("ppl", "app", "find", "cases", "q", "start", "rt", "bus"),
        ("ppl", "find-cases", "cases-q", "q-start", "start", "sap-bus", "bus-find"),
        (e, n["sap"], w["read"], x["opt"]),
    )
    steps(d, (895, 140), (772, 140), (270, 140), (545, 137))
    return d


def write_approval():
    d, n, w, _ = A.quickstart_base()
    e = d.e(
        d.img[n["app"]],
        d.img[n["start"]],
        "Approves, the run resumes",
        thin=True,
        ex=(0.5, 0),
        pts=[(345, 112), (580, 112)],
        en=(0.5, 0),
    )
    focus(
        d,
        n,
        w,
        ("ppl", "app", "cases", "start", "rt", "gw", "runchecks", "chk", "mcp", "sap"),
        ("ppl", "start", "rt", "gw", "chk", "mcp"),
        (e,),
    )
    steps(d, (655, 372), (655, 420), (800, 140), (270, 140), (545, 137), (1272, 612))
    return d


def sap_access_limits():
    """Five limits, each inside the one that sets a wider bound."""
    d = A.D()
    rows = [
        (
            "Access row",
            "The operator: which SAP systems the use case may read and change",
        ),
        ("SAP access claim", "The use case author: which of its apps use which access"),
        ("Policy", "The security engineer: which app may call which tool"),
        ("Run checks", "The pack admin: the case's own document, and the limit"),
        ("SAP authorizations", "SAP Basis: the roles of the SAP user"),
    ]
    for i, (title, sub) in enumerate(rows):
        pad = 34 * i
        d.group(pad, 70 * i, 760 - 2 * pad, 460 - 80 * i, title, sub, dashed=i == 4)
    d.box(290, 350, 180, 44, "One SAP call", size=13)
    return d


def case_states():
    d = A.D()

    def state(x, y, name, sub, w=230, color="#879196"):
        b = d.box(x, y, w, 76, name, sub, size=14)
        for c in d.r.iter("mxCell"):
            if c.get("id") == b:
                c.set(
                    "style",
                    c.get("style").replace(
                        "strokeColor=#879196", f"strokeColor={color}"
                    ),
                )
        return b

    start = d.v("ellipse;html=1;fillColor=#232F3E;strokeColor=none;", 0, 32, 24, 24)
    det = state(60, 6, "detected", "The case exists, no run yet")
    pro = state(380, 6, "processing", "A run is working the case", color="#8C4FFF")
    d.group(700, -40, 290, 230, "Settled", "never moved on again", dashed=True)
    com = state(730, 10, "complete", "Closed by the agent", color="#1D8102")
    upd = state(
        730, 106, "sap_updated", "The agent's SAP write was accepted", color="#1D8102"
    )
    d.group(
        30,
        220,
        960,
        160,
        "Waiting for a person",
        "a reply or a rerun queues it again",
        dashed=True,
    )
    ask = state(
        60,
        280,
        "awaiting_human_input",
        "Asked for an approval or an answer",
        w=270,
        color="#D86613",
    )
    rev = state(
        370,
        280,
        "manual_review_required",
        "Handed over, or stopped at a limit",
        w=280,
        color="#D86613",
    )
    err = state(
        690, 280, "error", "A tool call or the SAP write failed", w=270, color="#D13212"
    )
    d.e(start, det, ex=(1, 0.5), en=(0, 0.5))
    d.e(det, pro, "A run starts", ex=(1, 0.5), en=(0, 0.5))
    d.e(pro, com, ex=(1, 0.3), en=(0, 0.5))
    d.e(pro, upd, ex=(1, 0.7), en=(0, 0.5))
    for b, x, bx in ((ask, 0.2, 195), (rev, 0.5, 510), (err, 0.8, 825)):
        st = "startArrow=open;startFill=0;startSize=9;"
        px = 380 + 230 * x
        e = d.e(pro, b, ex=(x, 1), pts=[(px, 205), (bx, 205)], en=(0.5, 0))
        for c in d.r.iter("mxCell"):
            if c.get("id") == e:
                c.set("style", c.get("style") + st)
    return d


FIGURES = {
    "architecture": quickstart,
    "architecture-production": production,
    "case-walkthrough": case_walkthrough,
    "authorization": authorization,
    "run-grant": run_grant,
    "run-streaming": run_streaming,
    "knowledge-flow": knowledge_flow,
    "run-start": run_start,
    "write-approval": write_approval,
    "sap-access-limits": sap_access_limits,
    "case-states": case_states,
}

if __name__ == "__main__":
    for name, build in FIGURES.items():
        build().save(HERE / f"{name}.drawio")
