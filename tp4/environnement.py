"""Station de pompage (environnement), bus de messages et attaquant."""
import random
from collections import defaultdict
from dataclasses import dataclass, field, replace

PERFORMATIVES = {"inform", "request", "agree", "refuse", "failure", "cfp",
                 "propose", "accept-proposal", "reject-proposal"}


class Station:
    """Modèle physique : niveau (en %) et débits (en % par tick)."""
    Q_POMPE, Q_DEMANDE = 3.0, 1.5
    BRUIT_NIVEAU, BRUIT_DEBIT = 0.3, 0.1

    def __init__(self, graine):
        self.rng = random.Random(graine)
        self.level = self.rng.uniform(45, 65)
        self.pompe, self.vanne = True, True
        self.leak = 0.0
        self.capteur_fige = None        # panne : nom du capteur bloqué
        self.q_in = self.q_out = 0.0
        self._derniere = {}

    def evoluer(self):
        self.q_in = self.Q_POMPE if self.pompe else 0.0
        self.q_out = self.Q_DEMANDE + self.rng.uniform(-0.3, 0.3) if self.vanne else 0.0
        self.level += self.q_in - self.q_out - self.leak
        self.level = min(100.0, max(0.0, self.level))

    def lire_niveau(self, capteur):
        if self.capteur_fige != capteur:
            self._derniere[capteur] = round(self.level + self.rng.gauss(0, self.BRUIT_NIVEAU), 2)
        return self._derniere[capteur]

    def lire_debits(self):
        def b():
            return self.rng.gauss(0, self.BRUIT_DEBIT)
        return round(self.q_in + b(), 2), round(self.q_out + b(), 2)


@dataclass(frozen=True)
class Message:
    performative: str
    sender: str
    receiver: str
    content: dict = field(default_factory=dict)
    conversation_id: str = ""
    tick: int = 0

    def __post_init__(self):
        if self.performative not in PERFORMATIVES:
            raise ValueError("performative inconnue : " + self.performative)


class Bus:
    """Transport asynchrone : un message posté n'est lisible qu'au tour suivant."""

    def __init__(self, attaque=None):
        self.boites = defaultdict(list)
        self.en_transit = []
        self.journal = []
        self.attaque = attaque

    def poster(self, msg):
        recus = self.attaque.intercepter(msg) if self.attaque else [msg]
        self.en_transit.extend(recus)
        self.journal.extend(recus)

    def distribuer(self):
        """Livre les messages en transit ; renvoie False s'il n'y en avait pas."""
        lot, self.en_transit = self.en_transit, []
        for m in lot:
            self.boites[m.receiver].append(m)
        return bool(lot)

    def relever(self, nom):
        return self.boites.pop(nom, [])


class Attaque:
    """Attaquant placé sur le canal réseau du capteur A.

    Il ne connaît que le canal 0 : dès que le capteur renouvelle son canal,
    il ne peut plus ni modifier, ni supprimer, ni rejouer de message.
    """

    def __init__(self, mode, debut):
        self.mode, self.debut = mode, debut
        self.actif = False
        self.enregistres = defaultdict(list)

    def intercepter(self, m):
        if m.sender != "capteur_a":
            return [m]
        if m.content.get("canal") != 0:
            self.actif = False
            return [m]
        if m.tick < self.debut:
            if m.performative == "inform":
                self.enregistres[m.receiver].append(m)
            return [m]
        self.actif = True
        if self.mode == "deni":
            return []
        if m.performative != "inform":
            return [m]
        if self.mode == "biais":
            biais = 0.8 * (m.tick - self.debut + 1)
            return [replace(m, content=dict(m.content, valeur=round(m.content["valeur"] + biais, 2)))]
        if self.mode == "rejeu":
            anciens = self.enregistres[m.receiver]
            return [m, anciens[(m.tick - self.debut) % len(anciens)]]
        return [m]
