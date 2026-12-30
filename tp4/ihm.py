"""Interface graphique du TP4.  Usage : python ihm.py

La fenêtre ne fait qu'observer : elle lit l'état des agents et le journal, sans agir sur eux.
"""
import tkinter as tk
from tkinter import ttk
from agents import CAPTEURS_NIVEAU, Diagnostic
from simulation import DEBUT, SCENARIOS, Simulation, ligne

FOND, SOMBRE, GRIS = "#F1EEE6", "#3A4250", "#8A7F72"
EAU, DANGER, OK, ORANGE = "#2563A8", "#D9532C", "#1F8A5B", "#E0A030"
COUL = {"capteur_a": DANGER, "capteur_b": EAU}
NOMS = {"capteur_a": "Niveau A", "capteur_b": "Niveau B", "capteur_debits": "Débits"}


def fr(x, signe=False):
    return "–" if x is None else (("%+.2f" if signe else "%.2f") % x).replace(".", ",")


def hypothese(cause, cible):
    if cible is None and cause == "falsification":
        cible = "capteur inconnu"
    return cause.replace("_", " ") + (", " + cible if cible else "")


class VueStation(tk.Canvas):
    """Schéma de la station (en haut) et courbes de niveau (en bas)."""

    def __init__(self, parent):
        super().__init__(parent, width=720, height=430, bg="white", highlightthickness=0)

    def dessiner(self, f):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        self.schema(f, w, h * 0.55)
        self.courbes(f, w, h * 0.55 + 8, h - 22)

    def boite(self, x, y, titre, etat, couleur):
        self.create_rectangle(x - 48, y - 20, x + 48, y + 20, fill=couleur, outline="")
        self.create_text(x, y - 7, text=titre, fill="white", font=("Segoe UI", 9, "bold"))
        self.create_text(x, y + 8, text=etat, fill="white", font=("Segoe UI", 8))

    def schema(self, f, w, h):
        st, act = f.sim.station, f.agent["actionneur"]
        g, d, haut, bas = w / 2 - 85, w / 2 + 85, 24, h - 16
        y_in, y_out = haut + 30, bas - 26

        def y(n):
            return bas - (bas - haut) * n / 100

        self.create_line(w * 0.13, y_in, g, y_in, width=9, fill=EAU if st.pompe else "#C9CDD3")
        self.create_line(d, y_out, w * 0.87, y_out, width=9, fill=EAU if st.vanne else "#C9CDD3")
        self.boite(w * 0.13, y_in, "Pompe", "marche" if st.pompe else "arrêt", OK if st.pompe else SOMBRE)
        self.boite(w * 0.87, y_out, "Vanne", "ouverte" if st.vanne else "fermée", OK if st.vanne else SOMBRE)
        self.create_text(w * 0.13, y_in + 32, text="q_in = " + fr(st.q_in))
        self.create_text(w * 0.87, y_out + 32 if y_out + 40 < h else y_out - 32, text="q_out = " + fr(st.q_out))

        self.create_rectangle(g, haut, d, bas, fill=FOND, outline="")
        self.create_rectangle(g, y(st.level), d, bas, fill="#7FB0DD", outline="")
        for n, coul in ((20, DANGER), (40, GRIS), (70, GRIS), (80, DANGER)):
            self.create_line(g, y(n), d, y(n), dash=(3, 3), fill=coul)
            self.create_text(g + 4, y(n) - 6, text=str(n), anchor="w", fill=coul, font=("Segoe UI", 7))
        self.create_rectangle(g, haut, d, bas, width=3, outline=SOMBRE)
        self.create_text(w / 2, haut - 12, text="Réservoir : %s %%" % fr(st.level), font=("Segoe UI", 10, "bold"))
        if st.leak:
            self.create_line(g, bas - 8, g - 34, bas - 2, width=6, fill=DANGER, arrow="last")
            self.create_text(g - 40, bas - 18, text="FUITE", fill=DANGER, anchor="e", font=("Segoe UI", 10, "bold"))
        # niveaux reçus par l'Actionneur : l'écart avec l'eau montre la falsification
        for c, x in (("capteur_a", d - 70), ("capteur_b", d - 28)):
            n = act.niveaux.get(c)
            if n is not None:
                yy, coul = y(max(0, min(100, n))), GRIS if c in act.ignores else COUL[c]
                self.create_oval(x - 11, yy - 11, x + 11, yy + 11, fill=coul, outline="white", width=2)
                self.create_text(x, yy, text=c[-1].upper(), fill="white", font=("Segoe UI", 9, "bold"))
        attaque = f.attaque_en_cours()
        if attaque:
            self.create_rectangle(w - 190, 6, w - 6, 30, fill=DANGER, outline="")
            self.create_text(w - 98, 18, text=attaque, fill="white", font=("Segoe UI", 9, "bold"))

    def courbes(self, f, w, haut, bas):
        g, d = 34, w - 10

        def pt(t, n):
            return g + (d - g) * t / f.sim.duree, bas - (bas - haut) * n / 100

        self.create_rectangle(g, haut, d, bas, fill=FOND, outline="")
        for n in (20, 40, 70, 80):
            x, y = pt(0, n)
            self.create_line(g, y, d, y, fill="#D5D0C4")
            self.create_text(g - 4, y, text=str(n), anchor="e", font=("Segoe UI", 7))
        for t in range(0, f.sim.duree + 1, 10):
            self.create_text(pt(t, 0)[0], bas + 9, text=str(t), font=("Segoe UI", 7))
        if f.sim.scenario != "S0" and f.sim.tick >= DEBUT:
            x = pt(DEBUT, 0)[0]
            self.create_line(x, haut, x, bas, fill=DANGER, dash=(2, 2))
            self.create_text(x + 3, haut + 7, text="injection", anchor="w", fill=DANGER, font=("Segoe UI", 7))
        for t, genre in f.reperes:
            x = pt(t, 0)[0]
            self.create_line(x, haut, x, bas, fill=ORANGE if genre == "diagnostic" else OK, width=2)
        series = [([(t, n) for t, n, _ in f.sim.histo], "black", ())]
        series += [(f.mesures[c], COUL[c], (4, 2)) for c in CAPTEURS_NIVEAU]
        for pts, coul, tirets in series:
            if len(pts) > 1:
                self.create_line([pt(t, max(0, min(100, n))) for t, n in pts], fill=coul, width=2, dash=tirets)


class Fenetre(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("TP4 SMA : sécurité d'un jumeau numérique (station de pompage)")
        self.minsize(1000, 600)
        # certaines versions de Tk ignorent les couleurs de ligne sans ce filtre
        style = ttk.Style(self)
        style.map("Treeview", **{o: [e for e in style.map("Treeview", query_opt=o)
                                     if e[:2] != ("!disabled", "!selected")]
                                 for o in ("foreground", "background")})
        self.sim, self.minuterie = None, None
        self.scenario = tk.StringVar(value="S2 : " + SCENARIOS["S2"][0])
        self.graine, self.seuil = tk.StringVar(value="0"), tk.StringVar(value="2.5")
        self.en_pause = tk.BooleanVar(value=False)
        self.etat = tk.StringVar()

        haut = ttk.Frame(self, padding=(8, 6))
        haut.pack(fill="x")
        choix = ttk.Combobox(haut, textvariable=self.scenario, state="readonly", width=32,
                             values=["%s : %s" % (k, v[0]) for k, v in SCENARIOS.items()])
        choix.bind("<<ComboboxSelected>>", lambda e: self.lancer())
        self.vitesse = ttk.Scale(haut, from_=1, to=20, value=4, length=130)
        for element in (ttk.Label(haut, text="Scénario"), choix,
                        ttk.Label(haut, text="Graine"),
                        ttk.Spinbox(haut, from_=0, to=99999, width=6, textvariable=self.graine),
                        ttk.Label(haut, text="Seuil Jumeau"),
                        ttk.Spinbox(haut, from_=0.5, to=10, increment=0.5, width=5, textvariable=self.seuil),
                        ttk.Button(haut, text="Nouvelle simulation", command=self.lancer),
                        ttk.Checkbutton(haut, text="Pause", variable=self.en_pause),
                        ttk.Button(haut, text="Pas à pas", command=self.un_pas),
                        ttk.Label(haut, text="Vitesse"), self.vitesse):
            element.pack(side="left", padx=4)
        ttk.Label(haut, textvariable=self.etat, font=("Segoe UI", 9, "bold")).pack(side="right")

        # le journal est placé avant le centre pour rester visible si la fenêtre est petite
        bas = ttk.LabelFrame(self, text="Journal des messages (hors mesures)")
        bas.pack(side="bottom", fill="x", padx=6, pady=(0, 6))
        self.journal = self.texte(bas, 8)
        for perf, coul in (("refuse", DANGER), ("failure", DANGER), ("cfp", EAU), ("propose", EAU),
                           ("accept-proposal", OK), ("diagnostic", "#A86400"), ("alerte", DANGER)):
            self.journal.tag_configure(perf, foreground=coul)

        droite = ttk.Frame(self)
        droite.pack(side="right", fill="y", padx=(0, 6))
        self.t_capteurs = self.table(droite, "Capteurs", 3, Capteur=75, Mesure=95, Résidu=60, Fiabilité=65, État=115)
        self.t_incidents = self.table(droite, "Incidents (Superviseur)", 3, Cause=130, Cible=75, État=95, Attribué=110)
        self.t_inter = self.table(droite, "Intervenants (Contract Net)", 3, Agent=115, Charge=125, Réponse=170)
        cadre = ttk.LabelFrame(droite, text="Diagnostic (BDI)")
        cadre.pack(fill="both", expand=True, pady=(0, 4))
        self.bdi = self.texte(cadre, 8, 50)

        gauche = ttk.LabelFrame(self, text="Station de pompage")
        gauche.pack(fill="both", expand=True, padx=6, pady=(0, 4))
        legende = ttk.Frame(gauche)
        legende.pack(side="bottom", fill="x")
        for coul, nom in (("black", "Niveau réel"), (DANGER, "Capteur A"), (EAU, "Capteur B"),
                          (GRIS, "Capteur ignoré"), (ORANGE, "Diagnostic"), (OK, "Incident clos")):
            tk.Frame(legende, bg=coul, width=12, height=12).pack(side="left", padx=(10, 4), pady=4)
            ttk.Label(legende, text=nom).pack(side="left")
        self.vue = VueStation(gauche)
        self.vue.pack(fill="both", expand=True)
        self.vue.bind("<Configure>", lambda e: self.sim and self.vue.dessiner(self))
        self.lancer()

    # --- construction ---
    @staticmethod
    def texte(parent, lignes, largeur=100):
        t = tk.Text(parent, height=lignes, width=largeur, font=("Consolas", 9), state="disabled", wrap="word",
                    relief="flat")
        barre = ttk.Scrollbar(parent, command=t.yview)
        t.configure(yscrollcommand=barre.set)
        barre.pack(side="right", fill="y")
        t.pack(fill="both", expand=True)
        return t

    @staticmethod
    def table(parent, titre, lignes, **colonnes):
        cadre = ttk.LabelFrame(parent, text=titre)
        cadre.pack(fill="x", pady=(0, 4))
        t = ttk.Treeview(cadre, columns=list(colonnes), show="headings", height=lignes)
        for nom, largeur in colonnes.items():
            t.heading(nom, text=nom, anchor="w")
            t.column(nom, width=largeur)
        t.tag_configure("alerte", foreground=DANGER)
        t.tag_configure("bien", foreground=OK)
        t.pack(fill="x")
        return t

    # --- déroulement ---
    def lancer(self):
        try:
            graine, seuil = int(self.graine.get()), float(self.seuil.get().replace(",", "."))
            if seuil <= 0:
                raise ValueError
        except ValueError:
            self.etat.set("Graine ou seuil invalide")
            return
        if self.minuterie:
            self.after_cancel(self.minuterie)
        self.sim = Simulation(self.scenario.get()[:2], graine, seuil)
        self.agent = {a.nom: a for a in self.sim.agents}
        self.lus, self.reperes, self.reponses = 0, [], {}
        self.mesures = {c: [] for c in CAPTEURS_NIVEAU}
        self.en_pause.set(False)
        self.ecrire(self.journal, "")
        self.rafraichir()
        self.minuterie = self.after(300, self.boucle)

    def boucle(self):
        if not self.en_pause.get():
            self.avancer()
        self.minuterie = self.after(int(1000 / self.vitesse.get()), self.boucle)

    def un_pas(self):
        self.en_pause.set(True)
        self.avancer()

    def avancer(self):
        if self.sim.tick < self.sim.duree:
            self.sim.pas()
            self.rafraichir()

    def attaque_en_cours(self):
        """Attaque ou panne réellement active (connue du simulateur, pas des agents)."""
        s = self.sim
        if s.attaque and s.attaque.actif:
            return {"biais": "ATTAQUE : fausse donnée", "rejeu": "ATTAQUE : rejeu",
                    "deni": "ATTAQUE : déni de service"}[s.attaque.mode]
        if s.station.capteur_fige:
            return "PANNE : capteur A figé"
        if s.scenario == "S5" and s.tick >= DEBUT:
            return "ATTAQUE : intrus" + (" (bloqué)" if "intrus" in self.agent["actionneur"].bloques else "")
        return None

    # --- affichage ---
    def rafraichir(self):
        self.lire_journal()
        self.afficher_tables()
        self.afficher_bdi()
        self.vue.dessiner(self)
        fini = self.sim.tick >= self.sim.duree
        self.etat.set("Tick %d / %d%s" % (self.sim.tick, self.sim.duree, "  (terminé)" if fini else ""))

    def lire_journal(self):
        nouveaux = self.sim.bus.journal[self.lus:]
        self.lus += len(nouveaux)
        lignes = []
        for m in nouveaux:
            genre = m.content.get("type")
            if genre == "mesure":
                if m.receiver == "jumeau" and m.sender in self.mesures and \
                        (not self.mesures[m.sender] or m.content["seq"] == m.tick):
                    self.mesures[m.sender].append((m.tick, m.content["valeur"]))
                continue
            lignes.append((ligne(m), genre if genre in ("alerte", "diagnostic") else m.performative))
            if genre in ("diagnostic", "incident_clos"):
                self.reperes.append((m.tick, genre))
            if m.sender.startswith("tech_") and m.receiver == "superviseur":
                c = m.content
                self.reponses[m.sender] = "coût %d, délai %d" % (c["cout"], c["delai"]) \
                    if m.performative == "propose" else c.get("motif") or "terminé"
        if lignes:
            self.journal.configure(state="normal")
            for texte, tag in lignes:
                self.journal.insert("end", texte + "\n", tag)
            self.journal.configure(state="disabled")
            self.journal.see("end")

    @staticmethod
    def remplir(table, lignes):
        table.delete(*table.get_children())
        for valeurs, tag in lignes:
            table.insert("", "end", values=valeurs, tags=(tag,))

    def afficher_tables(self):
        jumeau, diag, surv = self.agent["jumeau"], self.agent["diagnostic"], self.agent["surveillance"]
        t, lignes = self.sim.tick, []
        for c in NOMS:
            if c == "capteur_debits":
                mesure, residu = "bilan " + fr(jumeau.bilan.get(t), True), None
            else:
                mesure = fr(jumeau.niveaux[c].get(t))
                residu = jumeau.residu(c)
            if c in surv.ignores:
                etat, tag = "ignoré", "alerte"
            elif t - surv.vu[c] > 0:
                etat, tag = "muet (%d ticks)" % (t - surv.vu[c]), "alerte"
            elif residu is not None and abs(residu) > jumeau.seuil:
                etat, tag = "résidu anormal", "alerte"
            else:
                etat, tag = "normal", ""
            lignes.append(((NOMS[c], mesure, fr(residu, True), "%d %%" % round(100 * diag.fiabilite[c]), etat), tag))
        self.remplir(self.t_capteurs, lignes)

        self.remplir(self.t_incidents, [
            ((i["cause"].replace("_", " "), i["cible"] or "–", i["etat"].replace("_", " "), i["gagnant"] or "–"),
             "bien" if i["etat"] == "clos" else "alerte")
            for i in self.agent["superviseur"].incidents.values()])

        lignes = []
        for nom, a in self.agent.items():
            if nom.startswith("tech_"):
                charge = "%s (t=%d)" % (a.tache["tache"].replace("_", " "), a.tache["fin"]) if a.tache else "libre"
                lignes.append(((nom, charge, self.reponses.get(nom, "–")), "bien" if a.tache else ""))
        self.remplir(self.t_inter, lignes)

    def afficher_bdi(self):
        d = self.agent["diagnostic"]
        regles = {}
        for a in d.alertes:
            regles[a.content["regle"]] = regles.get(a.content["regle"], 0) + 1
        s = "CROYANCES\n  alertes récentes : "
        s += ", ".join("%s × %d" % (r.replace("_", " "), n) for r, n in regles.items()) or "aucune"
        s += "\nDÉSIRS\n  " + ", ".join(x.replace("_", " ") for x in Diagnostic.DESIRS)
        s += "\nHYPOTHÈSES OUVERTES\n"
        derniere = "aucun"
        for m in self.sim.bus.journal:
            if m.content.get("type") == "diagnostic":
                derniere = "t=%d : %s (conf. %s)" % (
                    m.tick, hypothese(m.content["cause"], m.content["cible"]), fr(m.content["confiance"]))
        s += "\n".join("  " + hypothese(*h) for h in d.ouverts) or "  aucune"
        s += "\nDERNIER DIAGNOSTIC\n  " + derniere
        self.ecrire(self.bdi, s)

    @staticmethod
    def ecrire(zone, texte):
        zone.configure(state="normal")
        zone.delete("1.0", "end")
        zone.insert("1.0", texte)
        zone.configure(state="disabled")


if __name__ == "__main__":
    Fenetre().mainloop()
