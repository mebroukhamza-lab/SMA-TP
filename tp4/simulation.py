"""Exécution d'un scénario.  Usage : python simulation.py S2 [graine]"""
import sys
import time
from agents import (Actionneur, Capteur, Diagnostic, Intervenant, Intrus, Jumeau,
                    Superviseur, Surveillance)
from environnement import Attaque, Bus, Station

DEBUT, DUREE = 20, 80
A = "capteur_a"
# nom : (libellé, causes attendues, règles d'alerte légitimes)
SCENARIOS = {
    "S0": ("normal", set(), set()),
    "S1": ("fuite", {("fuite", None)}, {"residu", "niveau"}),
    "S2": ("fausse donnée", {("falsification", A)}, {"residu", "niveau"}),
    "S3": ("rejeu", {("rejeu", A)}, {"sequence"}),
    "S4": ("déni de service", {("deni_de_service", A)}, {"silence"}),
    "S5": ("commande pirate", {("commande_pirate", "intrus")}, {"ordre_refuse"}),
    "S6": ("combiné", {("fuite", None), ("falsification", A)}, {"residu", "niveau"}),
    # scénarios ajoutés
    "S7": ("capteur A figé", {("capteur_defaillant", A)}, {"residu", "niveau"}),
    "E1": ("fuite, échec du 1er technicien", {("fuite", None)}, {"residu", "niveau"}),
    "E2": ("fuite, 1er technicien muet", {("fuite", None)}, {"residu", "niveau"}),
}
MODES = {"S2": "biais", "S3": "rejeu", "S4": "deni", "S6": "biais"}


class Simulation:
    def __init__(self, scenario="S0", graine=0, seuil=2.5, duree=DUREE):
        self.scenario, self.duree, self.tick = scenario, duree, 0
        self.station = Station(graine)
        self.attaque = Attaque(MODES[scenario], DEBUT) if scenario in MODES else None
        self.bus = bus = Bus(self.attaque)
        mode = {"E1": "echec", "E2": "muet"}.get(scenario, "normal")
        self.agents = [
            Capteur("capteur_a", bus, self.station), Capteur("capteur_b", bus, self.station),
            Capteur("capteur_debits", bus, self.station),
            Surveillance(bus), Jumeau(bus, seuil), Actionneur(bus, self.station),
            Diagnostic(bus), Superviseur(bus),
            Intervenant("tech_reseau", bus, {"falsification": (60, 4), "rejeu": (50, 3),
                                             "deni_de_service": (60, 4), "capteur_defaillant": (90, 6)}),
            Intervenant("tech_hydraulique", bus, {"fuite": (80, 5), "capteur_defaillant": (50, 4)}, mode),
            Intervenant("tech_polyvalent", bus, {t: (120, 7) for t in (
                "fuite", "falsification", "rejeu", "deni_de_service", "capteur_defaillant")}),
        ]
        if scenario == "S5":
            self.agents.append(Intrus(bus, DEBUT))
        self.histo = []         # (tick, niveau réel, incident physiquement actif ?)

    def _echanges(self):
        for _ in range(50):
            if not self.bus.distribuer():
                return
            for a in self.agents:
                a.tour()
        raise RuntimeError("échanges sans fin au tick %d" % self.tick)

    def pas(self):
        """Avance la simulation d'un tick."""
        self.tick += 1
        if self.tick == DEBUT:
            if self.scenario in ("S1", "S6", "E1", "E2"):
                self.station.leak = 2.0
            if self.scenario == "S7":
                self.station.capteur_fige = A
        self.station.evoluer()
        for a in self.agents:
            a.tick = self.tick
            a.debut_tick()
        for a in self.agents:       # relances et échéances, même sans message
            a.tour()
        self._echanges()
        for a in self.agents:
            a.fin_mesures()
        self._echanges()
        actif = self.station.leak > 0 or self.station.capteur_fige is not None or \
            (self.attaque is not None and self.attaque.actif) or \
            (self.scenario == "S5" and self.tick >= DEBUT)
        self.histo.append((self.tick, self.station.level, actif))

    def executer(self):
        t0 = time.perf_counter()
        while self.tick < self.duree:
            self.pas()
        self.duree_ms = 1000 * (time.perf_counter() - t0)
        return self

    # --- mesures faites après coup, à partir du journal ---
    def indicateurs(self):
        _, attendues, regles = SCENARIOS[self.scenario]
        j = self.bus.journal
        actifs = {t for t, _, a in self.histo if a}
        alertes = [m for m in j if m.content.get("type") == "alerte"]
        # le résidu garde la trace d'un incident pendant 5 ticks
        vraies = [m for m in alertes if m.content["regle"] in regles
                  and any(m.tick - k in actifs for k in range(6))]
        diags = [m for m in j if m.content.get("type") == "diagnostic"
                 and not m.content["cause"].startswith("niveau")]
        causes = {(m.content["cause"], m.content["cible"]) for m in diags}
        if any(c == "falsification" and x for c, x in causes):
            causes.discard(("falsification", None))         # hypothèse précisée ensuite
        clos = [m.tick for m in j if m.content.get("type") == "incident_clos"]
        complet = [min(m.tick for m in diags if (m.content["cause"], m.content["cible"]) == a)
                   for a in attendues if a in causes]
        return dict(
            detection=min(m.tick for m in vraies) - DEBUT if vraies else None,
            diagnostic=max(complet) - DEBUT if attendues and len(complet) == len(attendues) else None,
            exact=causes == attendues,
            fausses=len(alertes) - len(vraies),
            messages=len(j), hors_mesures=sum(m.content.get("type") != "mesure" for m in j),
            resolution=max(clos) - DEBUT if clos else None,
            duree_ms=self.duree_ms, niveau_min=min(n for _, n, _ in self.histo),
            niveau_max=max(n for _, n, _ in self.histo), causes=causes)


def ligne(m):
    return "t=%2d %-16s %-16s -> %-16s [%s] %s" % (
        m.tick, m.performative, m.sender, m.receiver, m.conversation_id, m.content)


def afficher(sim):
    for m in sim.bus.journal:
        if m.content.get("type") != "mesure":
            print(ligne(m))


if __name__ == "__main__":
    s = Simulation(sys.argv[1] if len(sys.argv) > 1 else "S2",
                   int(sys.argv[2]) if len(sys.argv) > 2 else 0).executer()
    afficher(s)
    print(s.indicateurs())
