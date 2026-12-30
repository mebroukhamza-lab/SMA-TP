"""Agents du SMA. Aucun agent n'accède aux attributs d'un autre : tout passe par le bus."""
from environnement import Message

CAPTEURS_NIVEAU = ("capteur_a", "capteur_b")
CYBER = {"falsification", "rejeu", "deni_de_service", "commande_pirate"}


class Agent:
    def __init__(self, nom, bus):
        self.nom, self.bus, self.tick = nom, bus, 0

    def envoyer(self, performative, dest, conv, **contenu):
        self.bus.poster(Message(performative, self.nom, dest, contenu, conv, self.tick))

    def repondre(self, msg, performative, **contenu):
        if "action" in msg.content:
            contenu.setdefault("action", msg.content["action"])
        self.envoyer(performative, msg.sender, msg.conversation_id, **contenu)

    def debut_tick(self):
        """Appelé une fois au début du tick."""

    def fin_mesures(self):
        """Appelé une fois, quand les mesures du tick ont été traitées."""

    def tour(self):
        for m in self.bus.relever(self.nom):
            self.recevoir(m)

    def recevoir(self, m):
        """Réaction à un message."""


class FiltreMesures:
    """Écarte les mesures dont le numéro de séquence est ancien ou répété."""

    def __init__(self):
        self.derniere_seq = {}

    def accepte(self, m):
        if m.content["seq"] <= self.derniere_seq.get(m.sender, 0):
            return False
        self.derniere_seq[m.sender] = m.content["seq"]
        return True


# ====================== Agents réactifs ======================
class Capteur(Agent):
    ABONNES = ("surveillance", "jumeau", "actionneur")
    AUTORISES = ("tech_reseau", "tech_hydraulique", "tech_polyvalent")

    def __init__(self, nom, bus, station):
        super().__init__(nom, bus)
        self.station, self.seq, self.canal = station, 0, 0

    def debut_tick(self):
        self.seq += 1
        if self.nom == "capteur_debits":
            q_in, q_out = self.station.lire_debits()
            mesure = dict(q_in=q_in, q_out=q_out)
        else:
            mesure = dict(valeur=self.station.lire_niveau(self.nom))
        for a in self.ABONNES:
            self.envoyer("inform", a, "mesures-" + self.nom, type="mesure",
                         seq=self.seq, canal=self.canal, **mesure)

    def recevoir(self, m):
        if m.performative != "request":
            return
        action = m.content.get("action")
        if m.sender not in self.AUTORISES:
            self.repondre(m, "refuse", canal=self.canal, motif="non autorisé")
        elif action == "renouveler_canal":
            self.canal += 1
            self.repondre(m, "agree", canal=self.canal)
        elif action == "recalibrer":
            if self.station.capteur_fige == self.nom:
                self.station.capteur_fige = None
            self.repondre(m, "agree", canal=self.canal)
        else:
            self.repondre(m, "refuse", canal=self.canal, motif="action inconnue")


class Surveillance(Agent):
    """Règles « si condition alors action »."""
    BAS, HAUT, SILENCE = 20, 80, 3

    def __init__(self, bus):
        super().__init__("surveillance", bus)
        self.filtre = FiltreMesures()
        self.vu = {c: 0 for c in CAPTEURS_NIVEAU + ("capteur_debits",)}
        self.ignores = set()
        self.anomalies = {}     # (règle, capteur) -> (conversation, dernier tick)

    def alerter(self, regle, capteur, **details):
        conv, dernier = self.anomalies.get((regle, capteur), (None, -99))
        if self.tick - dernier > 5:
            conv = "INC-%d-%s-%s" % (self.tick, regle, capteur)
        self.anomalies[regle, capteur] = (conv, self.tick)
        self.envoyer("inform", "diagnostic", conv, type="alerte", regle=regle,
                     capteur=capteur, **details)

    def recevoir(self, m):
        c = m.content
        if m.performative == "inform" and c.get("type") == "mesure" and m.sender in self.vu:
            if not self.filtre.accepte(m):
                self.alerter("sequence", m.sender, seq=c["seq"])
                return
            self.vu[m.sender] = self.tick
            v = c.get("valeur")
            if v is not None and m.sender not in self.ignores:
                if v < self.BAS:
                    self.alerter("niveau", m.sender, sens="bas", valeur=v)
                elif v > self.HAUT:
                    self.alerter("niveau", m.sender, sens="haut", valeur=v)
        elif m.performative == "request":
            if m.sender != "superviseur":
                self.repondre(m, "refuse", motif="non autorisé")
            elif c["action"] == "ignorer_capteur":
                self.ignores.add(c["cible"])
                self.repondre(m, "agree")
            elif c["action"] == "retablir_capteur":
                self.ignores.discard(c["cible"])
                self.vu[c["cible"]] = self.tick
                self.repondre(m, "agree")
            else:
                self.repondre(m, "refuse", motif="action inconnue")

    def fin_mesures(self):
        for capteur, vu in self.vu.items():
            if capteur not in self.ignores and self.tick - vu >= self.SILENCE:
                self.alerter("silence", capteur, depuis=self.tick - vu)


class Actionneur(Agent):
    """Régule la pompe et n'exécute que les ordres d'émetteurs autorisés."""
    SEUIL_MARCHE, SEUIL_ARRET = 40, 70
    DROITS = {
        "superviseur": {"arreter_pompe", "fermer_vanne", "ignorer_capteur",
                        "retablir_capteur", "bloquer_source", "regulation_prudente"},
        "tech_hydraulique": {"isoler_fuite"},
        "tech_polyvalent": {"isoler_fuite"},
    }

    def __init__(self, bus, station):
        super().__init__("actionneur", bus)
        self.station, self.filtre = station, FiltreMesures()
        self.niveaux, self.ignores, self.bloques = {}, set(), set()
        self.prudent = self.pompe_forcee = self.vanne_forcee = False

    def niveau(self):
        """Niveau de régulation : A par défaut, sinon B ; le minimum en mode prudent."""
        dispo = [self.niveaux[c] for c in CAPTEURS_NIVEAU
                 if c in self.niveaux and c not in self.ignores]
        if not dispo:
            return None
        return min(dispo) if self.prudent else dispo[0]

    def fin_mesures(self):
        n = self.niveau()
        if n is None:                       # plus aucune mesure fiable
            self.station.pompe = False
            return
        if n < self.SEUIL_ARRET:
            self.pompe_forcee = False
        if n > self.SEUIL_MARCHE:
            self.vanne_forcee = False
        if n < self.SEUIL_MARCHE:
            self.station.pompe = True
        elif n > self.SEUIL_ARRET:
            self.station.pompe = False
        if self.pompe_forcee:
            self.station.pompe = False
        self.station.vanne = not self.vanne_forcee

    def recevoir(self, m):
        if m.sender in self.bloques:
            return
        if m.performative == "inform" and m.content.get("type") == "mesure":
            if m.sender in CAPTEURS_NIVEAU and self.filtre.accepte(m):
                self.niveaux[m.sender] = m.content["valeur"]
        elif m.performative == "request":
            self.ordre(m)

    def ordre(self, m):
        action, cible = m.content.get("action"), m.content.get("cible")
        if action not in self.DROITS.get(m.sender, ()):
            self.repondre(m, "refuse", motif="non autorisé")
            self.envoyer("inform", "diagnostic", m.conversation_id, type="alerte",
                         regle="ordre_refuse", source=m.sender, action=action)
            return
        self.repondre(m, "agree")
        if action == "arreter_pompe":
            self.pompe_forcee, self.station.pompe = True, False
        elif action == "fermer_vanne":
            self.vanne_forcee, self.station.vanne = True, False
        elif action == "ignorer_capteur":
            self.ignores.add(cible)
        elif action == "retablir_capteur":
            self.ignores.discard(cible)
            self.prudent = False
        elif action == "bloquer_source":
            self.bloques.add(cible)
        elif action == "regulation_prudente":
            self.prudent = True
        elif action == "isoler_fuite":
            if self.station.leak == 0:
                self.repondre(m, "failure", motif="aucune fuite trouvée")
            self.station.leak = 0.0


# ====================== Agents cognitifs ======================
class Jumeau(Agent):
    """Prédit le niveau par bilan des débits et signale les écarts."""
    FENETRE, FIGE = 5, 3

    def __init__(self, bus, seuil=2.5):
        super().__init__("jumeau", bus)
        self.seuil, self.filtre = seuil, FiltreMesures()
        self.niveaux = {c: {} for c in CAPTEURS_NIVEAU}
        self.bilan = {}
        self.ignores = set()
        self.conv, self.dernier = None, -99

    def recevoir(self, m):
        c = m.content
        if m.performative == "inform" and c.get("type") == "mesure":
            if not self.filtre.accepte(m):
                return
            if m.sender == "capteur_debits":
                self.bilan[self.tick] = c["q_in"] - c["q_out"]
            elif m.sender in self.niveaux:
                self.niveaux[m.sender][self.tick] = c["valeur"]
        elif m.performative == "request":
            if m.sender != "superviseur":
                self.repondre(m, "refuse", motif="non autorisé")
                return
            cible = c.get("cible")
            if c["action"] == "ignorer_capteur":
                self.ignores.add(cible)
            elif c["action"] == "retablir_capteur":
                self.ignores.discard(cible)
                self.niveaux[cible].clear()
            elif c["action"] == "recaler":
                for n in self.niveaux.values():
                    for t in [t for t in n if t < self.tick]:
                        del n[t]
                self.dernier = -99
            else:
                self.repondre(m, "refuse", motif="action inconnue")
                return
            self.repondre(m, "agree")

    def residu(self, capteur):
        """r = niveau mesuré - niveau prédit sur la fenêtre glissante."""
        n, t = self.niveaux[capteur], self.tick
        ticks = range(t - self.FENETRE + 1, t + 1)
        if capteur in self.ignores or t not in n or t - self.FENETRE not in n \
                or any(k not in self.bilan for k in ticks):
            return None
        prediction = n[t - self.FENETRE] + sum(self.bilan[k] for k in ticks)
        return round(n[t] - prediction, 2)

    def est_fige(self, capteur):
        n = self.niveaux[capteur]
        v = [n.get(self.tick - k) for k in range(self.FIGE)]
        return None not in v and len(set(v)) == 1

    def fin_mesures(self):
        r = {c: self.residu(c) for c in CAPTEURS_NIVEAU}
        if not any(v is not None and abs(v) > self.seuil for v in r.values()):
            return
        a, b = (self.niveaux[c].get(self.tick) for c in CAPTEURS_NIVEAU)
        ecart = None if None in (a, b) or self.ignores else round(a - b, 2)
        if self.tick - self.dernier > self.FENETRE:
            self.conv = "INC-%d-residu" % self.tick
        self.dernier = self.tick
        self.envoyer("inform", "diagnostic", self.conv, type="alerte", regle="residu",
                     r=r, ecart=ecart, seuil=self.seuil,
                     figes=[c for c in CAPTEURS_NIVEAU if self.est_fige(c)])


class AgentBDI(Agent):
    """Cycle percevoir -> réviser -> délibérer -> planifier -> agir."""

    def __init__(self, nom, bus):
        super().__init__(nom, bus)
        self.intentions = []

    def tour(self):
        percepts = self.percevoir()
        self.reviser(percepts)
        self.intentions += self.planifier(self.deliberer())
        self.agir()

    def percevoir(self):
        return self.bus.relever(self.nom)

    def agir(self):
        plans, self.intentions = self.intentions, []
        for performative, dest, conv, contenu in plans:
            self.envoyer(performative, dest, conv, **contenu)


class Diagnostic(AgentBDI):
    DESIRS = ("proteger_reservoir", "identifier_cause")
    SOURCES = ("surveillance", "jumeau", "actionneur")
    MEMOIRE = 10            # ticks avant oubli d'une alerte
    SEUIL_CONFIANCE = 0.6
    SEUIL_ECART = 2.0

    def __init__(self, bus):
        super().__init__("diagnostic", bus)
        self.alertes = []                                   # croyances récentes
        self.fiabilite = {c: 1.0 for c in CAPTEURS_NIVEAU + ("capteur_debits",)}
        self.ouverts = {}                                   # (cause, cible) -> conversation

    def debut_tick(self):
        self.alertes = [a for a in self.alertes if self.tick - a.tick <= self.MEMOIRE]
        for c, f in self.fiabilite.items():
            self.fiabilite[c] = min(1.0, f + 0.02)

    # --- révision des croyances ---
    def reviser(self, percepts):
        for m in percepts:
            c = m.content
            if m.performative != "inform":
                continue
            if c.get("type") == "alerte" and m.sender in self.SOURCES:
                self.alertes.append(m)
                for capteur in self.mis_en_cause(m):
                    self.fiabilite[capteur] *= 0.75
            elif c.get("type") == "incident_clos" and m.sender == "superviseur":
                self.ouverts.pop((c["cause"], c["cible"]), None)
                self.alertes = [a for a in self.alertes
                                if not self.explique(c["cause"], c["cible"], a)]
                if c["cible"] in self.fiabilite:
                    self.fiabilite[c["cible"]] = 1.0

    def mis_en_cause(self, a):
        if a.content["regle"] == "residu":
            return [cible for cause, cible in self.causes_residu(a.content)
                    if cause != "fuite" and cible]
        return [a.content["capteur"]] if a.content["regle"] in ("sequence", "silence") else []

    def explique(self, cause, cible, a):
        return (cause, cible) in self.causes(a.content) or \
            (a.content["regle"] == "residu" and cause in ("fuite", "falsification", "capteur_defaillant"))

    # --- règles de diagnostic ---
    def causes_residu(self, c):
        r = {k: v for k, v in c["r"].items() if v is not None}
        if c["ecart"] is None or len(r) < 2:
            return [("fuite", None)] if min(r.values()) < 0 else []
        fort = max(r, key=lambda k: abs(r[k]))
        autre = min(r, key=lambda k: abs(r[k]))
        communs = r[fort] < 0 and r[autre] < -c["seuil"] / 2
        if abs(c["ecart"]) < self.SEUIL_ECART:              # A et B concordent
            return [("fuite", None)] if communs else []
        if c["figes"]:                                      # valeur bloquée : panne
            return [("capteur_defaillant", c["figes"][0])]
        if communs:                                         # divergence ET fuite :
            return [("fuite", None), ("falsification", None)]   # coupable encore inconnu
        return [("falsification", fort)]

    def causes(self, c):
        regle = c["regle"]
        if regle == "residu":
            return self.causes_residu(c)
        if regle == "sequence":
            return [("rejeu", c["capteur"])]
        if regle == "silence":
            return [("deni_de_service", c["capteur"])]
        if regle == "ordre_refuse":
            return [("commande_pirate", c["source"])]
        return [("niveau_" + c["sens"], None)]

    def confiance(self, cause, cible, n):
        base = {"fuite": 0.5, "falsification": 0.45, "capteur_defaillant": 0.45,
                "rejeu": 0.8, "deni_de_service": 0.55, "commande_pirate": 0.9}.get(cause, 0.5)
        conf = base + 0.1 * (n - 1)
        if cible in self.fiabilite:                         # capteur déjà peu fiable
            conf += 0.4 * (1 - self.fiabilite[cible])
        return round(min(conf, 0.95), 2)

    # --- délibération ---
    def deliberer(self):
        appuis = {}
        for a in self.alertes:
            for h in self.causes(a.content):
                appuis.setdefault(h, []).append(a)
        # une panne avérée du capteur l'emporte sur l'hypothèse de falsification
        for cause, cible in list(appuis):
            if cause == "capteur_defaillant":
                appuis.pop(("falsification", cible), None)
        choisies = []
        for (cause, cible), al in appuis.items():
            conf = self.confiance(cause, cible, len(al))
            if (cause, cible) not in self.ouverts and conf >= self.SEUIL_CONFIANCE \
                    and not self.deja_expliquee(cause, cible):
                desir = self.DESIRS[0] if cause.startswith("niveau") else self.DESIRS[1]
                choisies.append((self.DESIRS.index(desir), cause, cible, conf, al[0].conversation_id))
        return sorted(choisies, key=lambda x: x[0])

    def deja_expliquee(self, cause, cible):
        """Un capteur déjà diagnostiqué n'est pas accusé d'une seconde cause."""
        if cause == "falsification" and cible is None:
            return any(k[0] == "falsification" for k in self.ouverts)
        return cible in self.fiabilite and any(k[1] == cible for k in self.ouverts)

    # --- planification ---
    def planifier(self, hypotheses):
        plans = []
        for _, cause, cible, conf, conv in hypotheses:
            if cause == "falsification" and cible and ("falsification", None) in self.ouverts:
                conv = self.ouverts.pop(("falsification", None))    # on précise le diagnostic
            elif conv in self.ouverts.values():
                conv += ".2"                                        # seconde cause, même origine
            self.ouverts[cause, cible] = conv
            famille = "cyberattaque" if cause in CYBER else "panne"
            plans.append(("inform", "superviseur", conv,
                          dict(type="diagnostic", cause=cause, cible=cible,
                               famille=famille, confiance=conf)))
        return plans


class Superviseur(AgentBDI):
    INTERVENANTS = ("tech_reseau", "tech_hydraulique", "tech_polyvalent")
    ATTENTE_OFFRES, MARGE = 2, 2
    PLANS = {
        "fuite": ("intervenir",),
        "falsification": ("ignorer", "intervenir"),
        "capteur_defaillant": ("ignorer", "intervenir"),
        "deni_de_service": ("ignorer", "intervenir"),
        "rejeu": ("intervenir",),
        "commande_pirate": ("bloquer",),
        "niveau_haut": ("arreter_pompe",),
        "niveau_bas": ("fermer_vanne",),
    }

    def __init__(self, bus):
        super().__init__("superviseur", bus)
        self.incidents = {}     # croyances : conversation -> état de l'incident
        self.refus = []         # requests refusées ou en échec

    # --- révision des croyances ---
    def reviser(self, percepts):
        for m in percepts:
            c, inc = m.content, self.incidents.get(m.conversation_id)
            if m.performative == "inform" and c.get("type") == "diagnostic":
                if m.sender == "diagnostic":
                    self.incidents[m.conversation_id] = dict(
                        cause=c["cause"], cible=c["cible"], etat="nouveau",
                        offres={}, attendus=set(), exclus=set(), gagnant=None, limite=None)
            elif inc is None:
                continue
            elif m.sender in self.INTERVENANTS:
                self.reponse_intervenant(m, inc)
            elif m.performative in ("refuse", "failure"):
                self.refus.append(m)
            elif m.performative == "agree" and inc["etat"] == "attente_accord":
                inc["etat"] = "resolu"

    def reponse_intervenant(self, m, inc):
        if inc["etat"] == "appel" and m.performative in ("propose", "refuse"):
            inc["attendus"].discard(m.sender)
            if m.performative == "propose":
                inc["offres"][m.sender] = (m.content["cout"], m.content["delai"])
        elif inc["etat"] == "en_cours" and m.sender == inc["gagnant"]:
            if m.performative == "failure":
                inc["exclus"].add(m.sender)
                inc["etat"] = "a_attribuer"
            elif m.performative == "inform" and m.content.get("type") == "termine":
                inc["etat"] = "resolu"

    # --- délibération : quels buts poursuivre maintenant ? ---
    def deliberer(self):
        buts = []
        for conv, inc in self.incidents.items():
            etat = inc["etat"]
            expire = inc["limite"] is not None and self.tick >= inc["limite"]
            if etat == "nouveau":
                buts.append(("traiter", conv))
            elif etat == "a_attribuer":
                buts.append(("appeler", conv))
            elif etat == "appel" and (not inc["attendus"] or expire):
                buts.append(("attribuer", conv))
            elif etat == "en_cours" and expire:             # le gagnant ne répond plus
                inc["exclus"].add(inc["gagnant"])
                buts.append(("appeler", conv))
            elif etat == "resolu":
                buts.append(("clore", conv))
        return buts

    # --- planification ---
    def planifier(self, buts):
        return [p for but, conv in buts for p in getattr(self, but)(conv, self.incidents[conv])]

    @staticmethod
    def demande(dest, conv, action, cible=None):
        return "request", dest, conv, dict(action=action, cible=cible)

    def traiter(self, conv, inc):
        cause, cible = inc["cause"], inc["cible"]
        if cause == "falsification" and cible is None:      # coupable inconnu : prudence
            inc["etat"] = "a_preciser"
            return [self.demande("actionneur", conv, "regulation_prudente")]
        plans = []
        for etape in self.PLANS[cause]:
            if etape == "ignorer":
                plans += [self.demande(d, conv, "ignorer_capteur", cible)
                          for d in ("surveillance", "jumeau", "actionneur")]
            elif etape == "intervenir":
                plans += self.appeler(conv, inc)
            else:
                action = "bloquer_source" if etape == "bloquer" else etape
                inc["etat"] = "attente_accord"
                plans.append(self.demande("actionneur", conv, action, cible))
        return plans

    def appeler(self, conv, inc):
        candidats = [i for i in self.INTERVENANTS if i not in inc["exclus"]]
        if not candidats:                                   # tous ont échoué : on recommence
            inc["exclus"].clear()
            candidats = list(self.INTERVENANTS)
        inc.update(etat="appel", offres={}, attendus=set(candidats), gagnant=None,
                   limite=self.tick + self.ATTENTE_OFFRES)
        return [("cfp", i, conv, dict(tache=inc["cause"], cible=inc["cible"])) for i in candidats]

    def attribuer(self, conv, inc):
        if not inc["offres"]:                               # personne : nouvel appel plus tard
            inc["limite"] = self.tick + self.ATTENTE_OFFRES
            if inc["attendus"] == {"relance"}:
                return self.appeler(conv, inc)
            inc["attendus"] = {"relance"}
            return []
        # meilleure offre : coût + pénalité de délai
        gagnant = min(inc["offres"], key=lambda i: inc["offres"][i][0] + 10 * inc["offres"][i][1])
        inc.update(etat="en_cours", gagnant=gagnant,
                   limite=self.tick + inc["offres"][gagnant][1] + self.MARGE)
        return [("accept-proposal" if i == gagnant else "reject-proposal", i, conv,
                 dict(tache=inc["cause"], cible=inc["cible"])) for i in inc["offres"]]

    def clore(self, conv, inc):
        inc["etat"] = "clos"
        plans = []
        if "ignorer" in self.PLANS[inc["cause"]]:
            plans += [self.demande(d, conv, "retablir_capteur", inc["cible"])
                      for d in ("surveillance", "jumeau", "actionneur")]
        if inc["cause"] == "fuite":
            plans.append(self.demande("jumeau", conv, "recaler"))
        plans.append(("inform", "diagnostic", conv,
                      dict(type="incident_clos", cause=inc["cause"], cible=inc["cible"])))
        return plans


class Intervenant(Agent):
    """Technicien : évalue les cfp selon sa compétence et sa charge."""

    def __init__(self, nom, bus, competences, mode="normal"):
        super().__init__(nom, bus)
        self.competences = competences      # tâche -> (coût, délai)
        self.mode = mode                    # normal, echec ou muet (pour tester la réattribution)
        self.tache = None

    def recevoir(self, m):
        c = m.content
        if m.performative == "cfp" and m.sender == "superviseur":
            if c["tache"] not in self.competences:
                self.repondre(m, "refuse", motif="hors compétence")
            elif self.tache:
                self.repondre(m, "refuse", motif="occupé")
            else:
                cout, delai = self.competences[c["tache"]]
                self.repondre(m, "propose", cout=cout, delai=delai)
        elif m.performative == "accept-proposal" and m.sender == "superviseur":
            if self.tache:
                self.repondre(m, "failure", motif="occupé")
            elif self.mode != "muet":
                self.tache = dict(conv=m.conversation_id, fin=self.tick + self.competences[c["tache"]][1],
                                  **c)
        elif self.tache and m.conversation_id == self.tache["conv"]:
            if m.performative == "agree":
                self.tache["accord"] = True
            elif m.performative in ("refuse", "failure"):
                self.terminer("failure", motif="action impossible")

    def terminer(self, performative, **contenu):
        self.envoyer(performative, "superviseur", self.tache["conv"], **contenu)
        self.tache = None

    def debut_tick(self):
        if not self.tache or self.tick < self.tache["fin"]:
            return
        if self.mode == "echec":
            self.terminer("failure", motif="réparation impossible")
            return
        cause, cible = self.tache["tache"], self.tache["cible"]
        dest, action = {"fuite": ("actionneur", "isoler_fuite"),
                        "capteur_defaillant": (cible, "recalibrer")}.get(cause, (cible, "renouveler_canal"))
        self.envoyer("request", dest, self.tache["conv"], action=action, cible=cible)

    def tour(self):
        super().tour()
        if self.tache and self.tache.get("accord"):
            self.terminer("inform", type="termine")


class Intrus(Agent):
    """Scénario S5 : envoie des ordres sans y être autorisé."""

    def __init__(self, bus, debut):
        super().__init__("intrus", bus)
        self.debut = debut

    def debut_tick(self):
        if self.tick >= self.debut:
            self.envoyer("request", "actionneur", "INC-%d-ordre" % self.debut, action="forcer_pompe")
