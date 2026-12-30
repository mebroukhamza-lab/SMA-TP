"""Évaluation : tableaux (resultats.json) et figures du rapport."""
import json
import os
from multiprocessing import Pool
from statistics import mean
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from simulation import DEBUT, SCENARIOS, Simulation

GRAINES = 200
SEUILS = (1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 5.0)


def essai(args):
    scenario, graine, seuil = args
    i = Simulation(scenario, graine, seuil).executer().indicateurs()
    del i["causes"]
    return i


def moyenne(r, cle):
    v = [i[cle] for i in r if i[cle] is not None]
    return round(mean(v), 2) if v else None


def resume(r):
    return dict(detectes=sum(i["detection"] is not None for i in r) / len(r),
                exact=sum(i["exact"] for i in r) / len(r),
                avec_fausse=sum(i["fausses"] > 0 for i in r) / len(r),
                **{k: moyenne(r, k) for k in ("detection", "diagnostic", "resolution", "fausses",
                                              "messages", "hors_mesures")},
                niveau_min=round(min(i["niveau_min"] for i in r), 1),
                niveau_max=round(max(i["niveau_max"] for i in r), 1))


def tracer_scenario(ax, axr, nom):
    s = Simulation(nom, 0).executer()
    j = s.bus.journal
    for c, coul in (("capteur_a", "tab:red"), ("capteur_b", "tab:blue")):
        pts = [(m.tick, m.content["valeur"]) for m in j if m.sender == c and m.receiver == "jumeau"
               and m.content.get("type") == "mesure"]
        ax.plot(*zip(*pts), color=coul, lw=1, label=c.replace("_", " ").replace(" a", " A").replace(" b", " B"))
        n, b = dict(pts), {m.tick: m.content["q_in"] - m.content["q_out"] for m in j
                           if m.sender == "capteur_debits" and m.receiver == "jumeau"}
        axr.plot(range(6, s.duree + 1), [n[t] - n[t - 5] - sum(b[k] for k in range(t - 4, t + 1))
                                         for t in range(6, s.duree + 1)], color=coul, lw=1)
    ax.plot([h[0] for h in s.histo], [h[1] for h in s.histo], "k--", lw=1, label="niveau réel")
    for m in j:
        if m.content.get("type") in ("diagnostic", "incident_clos"):
            for x in (ax, axr):
                x.axvline(m.tick, color="tab:orange" if m.content["type"] == "diagnostic" else "tab:green",
                          lw=1, ls=":")
    axr.axhspan(-2.5, 2.5, color="0.9")
    ax.set_title("%s : %s" % (nom, SCENARIOS[nom][0]), fontsize=10)
    axr.set_xlabel("tick")


def figures(seuils):
    fig, axes = plt.subplots(2, 3, figsize=(10, 4.6), sharex=True, sharey="row")
    for k, nom in enumerate(("S1", "S2", "S6")):
        tracer_scenario(axes[0, k], axes[1, k], nom)
    axes[0, 0].set_ylabel("niveau (%)")
    axes[1, 0].set_ylabel("résidu r")
    axes[0, 0].legend(fontsize=7)
    fig.tight_layout()
    fig.savefig("figures/scenarios.pdf")

    fig, (g, d) = plt.subplots(1, 2, figsize=(9, 3))
    g.plot(SEUILS, [seuils[str(s)]["S0"]["fausses"] for s in SEUILS], "o-")
    g.set(xlabel="seuil", ylabel="fausses alertes par exécution (S0)")
    for nom, m in (("S1", "o-"), ("S2", "s-")):
        pts = [(s, seuils[str(s)][nom]["detection"]) for s in SEUILS if seuils[str(s)][nom]["detectes"] > 0.5]
        d.plot(*zip(*pts), m, label=nom)
    d.set(xlabel="seuil", ylabel="délai de détection (ticks)")
    d.legend()
    fig.tight_layout()
    fig.savefig("figures/seuils.pdf")


if __name__ == "__main__":
    os.makedirs("figures", exist_ok=True)
    plan = [(s, g, 2.5) for s in SCENARIOS for g in range(GRAINES)]
    plan += [(s, g, x) for x in SEUILS for s in ("S0", "S1", "S2") for g in range(GRAINES)]
    with Pool(max(1, min(4, os.cpu_count() - 1))) as p:
        res = dict(zip(plan, p.map(essai, plan, chunksize=20)))
    # le temps de calcul est mesuré à part, sans exécutions concurrentes
    durees = {s: round(mean(essai((s, g, 2.5))["duree_ms"] for g in range(20)), 1) for s in SCENARIOS}
    sortie = dict(
        graines=GRAINES,
        scenarios={s: dict(resume([res[s, g, 2.5] for g in range(GRAINES)]), duree_ms=durees[s])
                   for s in SCENARIOS},
        seuils={str(x): {s: resume([res[s, g, x] for g in range(GRAINES)]) for s in ("S0", "S1", "S2")}
                for x in SEUILS})
    with open("resultats.json", "w", encoding="utf-8") as f:
        json.dump(sortie, f, indent=1, ensure_ascii=False)
    figures(sortie["seuils"])
