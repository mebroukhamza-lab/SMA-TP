"""Tests : python -m unittest test_tp4"""
import unittest
from agents import Actionneur, Diagnostic, Jumeau, Superviseur, Surveillance
from environnement import Bus, Message, Station
from simulation import A, DEBUT, SCENARIOS, Simulation


def echange(agent, tick, *msgs):
    """Livre des messages à un agent isolé et renvoie ce qu'il émet."""
    agent.tick = tick
    debut = len(agent.bus.journal)
    agent.debut_tick()
    agent.bus.boites[agent.nom] = [Message(p, s, agent.nom, c, "T", tick) for p, s, c in msgs]
    agent.tour()
    agent.fin_mesures()
    return agent.bus.journal[debut:]


def mesure(seq, valeur, capteur=A):
    return "inform", capteur, dict(type="mesure", seq=seq, valeur=valeur, canal=0)


class Reactifs(unittest.TestCase):
    def test_surveillance(self):
        s = Surveillance(Bus())
        self.assertEqual(echange(s, 1, mesure(1, 50)), [])
        self.assertEqual(echange(s, 2, mesure(2, 81))[0].content["regle"], "niveau")
        self.assertEqual(echange(s, 2, mesure(2, 50))[0].content["regle"], "sequence")
        self.assertEqual(echange(s, 2, mesure(1, 50))[0].content["regle"], "sequence")
        muets = [m.content["capteur"] for m in echange(s, 3, mesure(3, 50))]
        self.assertEqual(muets, ["capteur_b", "capteur_debits"])

    def test_regulation(self):
        st = Station(0)
        a = Actionneur(Bus(), st)
        for seq, (niveau, pompe) in enumerate([(39, True), (55, True), (71, False), (55, False), (39, True)], 1):
            echange(a, seq, mesure(seq, niveau))
            self.assertEqual(st.pompe, pompe)

    def test_ordres(self):
        st = Station(0)
        a = Actionneur(Bus(), st)
        echange(a, 1, mesure(1, 60))
        r = echange(a, 2, ("request", "intrus", dict(action="arreter_pompe")))
        self.assertEqual([m.performative for m in r], ["refuse", "inform"])
        self.assertTrue(st.pompe)
        r = echange(a, 3, ("request", "superviseur", dict(action="arreter_pompe")))
        self.assertEqual(r[0].performative, "agree")
        r = echange(a, 4, ("request", "tech_hydraulique", dict(action="isoler_fuite")))
        self.assertEqual([m.performative for m in r], ["agree", "failure"])


class Cognitifs(unittest.TestCase):
    def test_residu(self):
        j = Jumeau(Bus())
        for t in range(1, 7):       # bilan +1 par tick, niveau A constant, B conforme
            msgs = [mesure(t, 50), mesure(t, 50 + t, "capteur_b"),
                    ("inform", "capteur_debits", dict(type="mesure", seq=t, q_in=2, q_out=1))]
            r = echange(j, t, *msgs)
            self.assertEqual(len(r), 1 if t == 6 else 0)
        self.assertEqual(r[0].content["r"], {"capteur_a": -5, "capteur_b": 0})
        self.assertEqual(r[0].content["ecart"], -6)

    def test_oubli(self):
        d = Diagnostic(Bus())
        al = ("inform", "surveillance", dict(type="alerte", regle="niveau", sens="bas", capteur=A))
        self.assertEqual(echange(d, 1, al), [])
        self.assertEqual(echange(d, 12, al), [])            # la première est oubliée
        self.assertEqual(echange(d, 13, al)[0].content["cause"], "niveau_bas")

    def test_emetteur_illegitime(self):
        faux = ("inform", "intrus", dict(type="diagnostic", cause="niveau_haut", cible=None))
        self.assertEqual(echange(Superviseur(Bus()), 1, faux), [])
        vrai = ("inform", "diagnostic", faux[2])
        self.assertEqual(echange(Superviseur(Bus()), 1, vrai)[0].content["action"], "arreter_pompe")


class Scenarios(unittest.TestCase):
    def test_tous(self):
        for s in SCENARIOS:
            for g in range(5):
                with self.subTest(scenario=s, graine=g):
                    i = Simulation(s, 1000 + g).executer().indicateurs()
                    self.assertTrue(i["exact"], i["causes"])
                    self.assertEqual(i["fausses"], 0)
                    if s != "S0":
                        self.assertIsNotNone(i["resolution"])

    def test_bascule_sur_b(self):
        for s in ("S2", "S4"):
            sim = Simulation(s, 0, duree=DEBUT + 5).executer()
            act = next(a for a in sim.agents if a.nom == "actionneur")
            self.assertEqual(act.ignores, {A})
            self.assertEqual(act.niveau(), act.niveaux["capteur_b"])

    def test_reattribution(self):
        for s in ("E1", "E2"):
            j = Simulation(s, 0).executer().bus.journal
            gagnants = [m.receiver for m in j if m.performative == "accept-proposal"]
            self.assertEqual(gagnants, ["tech_hydraulique", "tech_polyvalent"])


if __name__ == "__main__":
    unittest.main()
