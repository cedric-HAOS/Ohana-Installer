# CHANGELOG

Toutes les évolutions notables de ce projet seront documentées dans ce fichier.

Le format s'inspire de **Keep a Changelog** et respecte le **Versioning Sémantique (SemVer)**.

---

## Non publié

## [1.22.0] — 2026-12-23 — Restauration

- Restauration : la date d'une sauvegarde est affichée à l'heure de Paris, et non plus en UTC.
- Qualité : les types sont vérifiés par `mypy` dans la CI.
- Les releases doivent être signées par la clé Ohana (`SHA256SUMS.sig`, vérifiée avec `ssh-keygen`). L'empreinte donnée par GitHub ne révélait pas une release remplacée depuis un compte piraté. Une release non signée, modifiée, ou signée pour un autre dépôt ou une autre version est refusée, à l'installation comme à la mise à jour. Les compositions antérieures sont à signer avant de pouvoir être réinstallées.
- `ohana-vision.service` est isolé du reste du système : il n'écrit que dans `/var/lib/ohana-vision`, ne voit ni les dossiers personnels ni les périphériques et ne peut obtenir aucun privilège. L'unité est remplacée au prochain `ohana update` qui met Vision à jour. Celle de l'Agent ne change pas : son assistant réseau, lancé par `sudo`, hériterait de ces restrictions.
- Nouvelle commande `sudo ohana vision-access` : définit le mot de passe de Vision, crée son certificat avec une autorité locale dédiée, active HTTPS et revient à l'accès précédent si Vision ne répond pas. Relancée, elle ne change que le mot de passe. `ohana update` n'active rien de lui-même.
- `ohana update` renouvelle le certificat de Vision quand il lui reste moins de 60 jours, sans changer l'autorité installée sur les appareils. Le contrôle après redémarrage vérifie aussi l'écoute HTTPS.
- `ohana update` revient seul aux versions précédentes quand la mise à jour échoue. L'installation en place est renommée en `<chemin>.previous` pendant l'opération, puis supprimée si tout fonctionne, ou remise avec ses configurations YAML et ses unités systemd. Une base (Vision, file d'envoi d'Agent) n'est remise que si la nouvelle version a changé son schéma ; sinon les dernières données sont gardées.
- Après le redémarrage, les services doivent répondre en HTTP sous 120 s, sans erreur 500. `systemctl is-active` seul laissait passer un service actif qui répondait 500 à tout (4 décembre). Un service déjà en panne avant la mise à jour ne provoque pas de retour arrière : la nouvelle version, peut-être son correctif, est gardée et la commande rend le code 4, que `ohana restore` accepte.
- Les dépendances Python sont téléchargées avant l'arrêt des services : une panne de réseau n'interrompt plus rien.
- Agent et Vision sont installés, à l'installation comme à la mise à jour, avec les versions exactes de dépendances de la release Platform (`runtime.python.constraints`). Une release Platform sans cette liste (1.0.169 et antérieures) garde l'ancien comportement : les versions les plus récentes.
- Une mise à jour coupée net (courant, plantage) est reprise au `ohana update` suivant, qui remet d'abord les versions précédentes. Une session SSH fermée déclenche le retour arrière. Deux mises à jour simultanées sont refusées.

## [1.21.0] — 2026-12-13 — Assistant de redémarrage

- Assistant de redémarrage : `ohana-system-reboot.service` (commande fixe `systemctl reboot`, précédée de 5 s pour laisser l'Agent répondre) et son unité de chemin `ohana-system-reboot.path` sont installés avec les assistants apt. Le contenu de la demande ne choisit rien ; c'est l'Agent qui n'écrit la demande que sur confirmation du propriétaire et si un redémarrage est requis.

## [1.20.0] — 2026-11-09 — `plugins/power-plug

- `plugins/power-plug.yaml` (plugin « Prise connectée » de l'Agent, qui porte le jeton Home Assistant de la prise de Bubule) rejoint les configurations de plugin que l'Installer rend modifiables par l'Agent (groupe `ohana-agent`, mode 660) à l'installation, à la mise à jour et à la restauration. Le fichier lui-même est créé par la mise à jour depuis le modèle `power-plug.example.yaml` livré par l'Agent, jamais écrasé s'il existe.

## [1.19.0] — 2026-11-07 — `plugins/zwave

- `plugins/zwave.yaml` reçoit les réglages que le modèle livré ajoute (Agent 1.57.0 ou plus récent : délais d'alerte sans contact) : à l'installation et à la mise à jour, les clés absentes du fichier local sont ajoutées en fin de fichier avec leurs commentaires. Une clé déjà présente, sa valeur et les commentaires locaux ne sont jamais modifiés ; les autres fichiers de configuration restent conservés tels quels.

## [1.18.0] — 2026-11-04 — Assistants apt demandés depuis Vision (Agent 1

- Assistants apt demandés depuis Vision (Agent 1.54.0 ou plus récent et `/usr/bin/apt-get` présent) : `ohana-system-refresh` (`apt-get update`) et `ohana-system-upgrade` (`apt-get -y --with-new-pkgs`, fichiers de configuration locaux conservés). Chaque service root a une commande fixe et sa propre unité de chemin sur `/run/ohana-agent/system-refresh.request` ou `system-upgrade.request` : le contenu d'une demande ne choisit ni l'action ni un argument. Aucun paquet n'est supprimé et la machine n'est jamais redémarrée.
- `/etc/apt/apt.conf.d/20ohana-lists` active `APT::Periodic::Update-Package-Lists "1"` : les minuteurs `apt-daily` déjà présents rafraîchissent enfin les listes chaque jour (ils ne faisaient rien sans cette option). Aucune mise à jour automatique des paquets n'est configurée.

## [1.17.0] — 2026-10-25 — `ohana restore` écrit un compte rendu JSON sans secret dans

- `ohana restore` écrit un compte rendu JSON sans secret dans
  `/var/lib/ohana-installer/restore-reports` : résultat (`ok`, `partial` après
  l'installation, `failed` avant), étape atteinte, sauvegarde utilisée et détail
  nettoyé. L'Agent 1.50.0 le lit pour tenir son registre des restaurations. Une
  annulation ne laisse aucun compte rendu, et un échec d'écriture ne fait jamais
  échouer la restauration.
- Copies de validation alignées sur Platform 1.0.146, Agent 1.49.0 et
  Vision 1.39.0. Installer 1.16.0 reste compatible et ne nécessite pas de
  nouvelle release.

- Copies de validation alignées sur Platform 1.0.145, Agent 1.48.0 et
  Vision 1.38.1. Documentation de la surveillance AdGuard sans test DNS ;
  Installer 1.16.0 reste compatible et ne nécessite pas de nouvelle release.

- Contrôle documentaire D05 : copies du manifeste et du catalogue synchronisées
  avec Platform 1.0.143 ; attentes des tests actualisées, dont la configuration
  et l'argument de lancement du plugin AdGuard. Les versions publiées restent
  celles de la composition sélectionnée.

## [1.16.0] — 2026-10-10 — Capacité de synchronisation AdGuard

- Capacité `adguard-sync` dans le profil INFRA-01 : moteur officiel 0.9.4 fixé
  et vérifié par SHA-256 (amd64, arm64, armv7), service, timer et configuration.
- Installation neuve inactive ; fichiers, unités personnalisées et choix
  existants conservés. Administration via le helper Agent à privilèges limités.
- Restauration : reconstruction du moteur même pour une ancienne sauvegarde,
  réactivation d’un choix durable uniquement après validation des accès ; absence
  de ce choix traitée comme inactive. Permissions de lecture et d’administration
  des paramètres AdGuard rétablies ; retour arrière en cas d’échec.
- Composition embarquée alignée sur Platform 1.0.144, Agent 1.47.0, Vision 1.38.0
  et Shizune 0.5.0 ; minimum Agent 1.47.0 pour l’activation administrée.

# [1.15.6] — Permissions iCloud restaurées — 2026-10-09

- Restauration : `rclone.conf` appartient à `ohana-agent` en mode `600`, afin que
  le service puisse lire et renouveler la session iCloud sans élargir l'accès.

# [1.15.5] — Restauration et autorisations — 2026-10-09

- Restauration : contrôle SQLite avant application, sauvegarde et retrait des
  fichiers WAL/SHM résiduels, avec remise en place lors d'un retour arrière.
- Réconciliation des permissions DHCP et des configurations administrables
  après application des fichiers sauvegardés.
- Import optionnel des autorisations durables Katsuyu/Shizune exportées par Agent,
  dans des copies des bases installées, sans restauration des anciens jobs.
- Une restauration iCloud récupère sa clé cloud sauf si `--identity` est explicite,
  même si une installation neuve a déjà créé une identité locale.

- Restauration : une rupture du flux vers age affiche maintenant son diagnostic
  de déchiffrement, au lieu du seul `Broken pipe`. Le flux est fermé avant de
  collecter l'erreur du processus, y compris lorsque la fermeture échoue.

# [1.15.4] — Type du répertoire DHCP restauré — 2026-10-09

- Correction du contrôle de présence de `etc/dnsmasq.d`, désormais explicitement
  reconnu comme un dossier. Le suffixe `.d` ne doit pas être interprété comme
  une extension de fichier. Test de restauration avec les vrais types du contrat.


# [1.15.3] — Restauration INFRA-01 — 2026-10-09

- Correction du refus des descripteurs chiffrés contenant `contents` : inventaire
  et présence des éléments validés séparément des métadonnées du manifeste.
  Les anciens descripteurs restent compatibles, les incohérences restent refusées.
- Guides actualisés : Trixie, identité age récupérée automatiquement sur iCloud,
  remplacement de la carte SD et bascule DHCP.


# [1.15.2] — Copie iCloud non bloquante — 2026-09-28

- Mise à jour : une copie de récupération iCloud impossible ne bloque plus le
  déploiement quand l'identité age existait déjà (sa copie iCloud date d'une
  installation ou d'une mise à jour précédente). L'échec s'affiche en
  avertissement avec la commande `rclone config reconnect`, et la mise à jour
  continue. Le 28 septembre, une session iCloud expirée (rclone 421
  « Invalid global session ») a arrêté le déploiement de Platform 1.0.131
  avant l'arrêt des services. Une identité créée pendant la mise à jour n'a
  aucune copie : l'échec reste bloquant.
- Copies de validation du manifeste et du catalogue alignées sur Platform
  1.0.131 : Agent 1.38.1, Vision 1.29.1 et Shizune 0.3.0. Le catalogue
  ajoute les compositions 1.0.129 à 1.0.131.

# [1.15.1] — Copies de Platform 1.0.128 — 2026-09-26

- Menu interactif : installation et bascule de la mise à jour automatique
  extraites de la boucle du menu (complexité 30 → 19), sans changement de
  comportement.
- Copies de validation du manifeste et du catalogue alignées sur Platform
  1.0.128 : Agent 1.36.1, Vision 1.27.1 et Shizune 0.3.0. Le catalogue
  ajoute les compositions 1.0.124 à 1.0.128.

# [1.15.0] — Assistant de redémarrage de chrony — 2026-09-25

- Assistant privilégié de redémarrage de chrony, pour Agent 1.34.0 et suivants
  sur un hôte où `/usr/sbin/chronyd` est présent : `ohana-chrony-restart.path`
  surveille `/run/ohana-agent/chrony-restart.request` et lance
  `ohana-chrony-restart.service`, dont la seule commande est
  `systemctl restart chrony.service`. Le contenu de la demande n'est pas lu.
  L'installation et la mise à jour activent l'unité de chemin.
- Copies de validation du manifeste et du catalogue alignées sur Platform
  1.0.123 : Agent 1.34.0, Vision 1.25.0 et Shizune 0.3.0. Le catalogue
  ajoute les compositions 1.0.107 à 1.0.123.
- CI GitHub Actions : Ruff et pytest sous Linux, Ruff aligné sur `~=0.16.0`,
  titres de commit vérifiés (Conventional Commits).
- Les tests de désinstallation et du menu interactif n'accèdent plus aux
  chemins système réels (`/etc/sudoers.d`, vérification de mise à jour).
- `install.run` et `update.run` sont découpés en étapes nommées
  (complexité 43 → moins de 15 et 51 → moins de 15). Les erreurs sont
  traduites par une table ordonnée et l'affichage est partagé entre les deux
  commandes. Les messages restent identiques.

# [1.14.4] — Composition Agent 1.29.7 — 2026-09-19

- Manifeste et catalogue alignés sur Platform 1.0.106 : Agent 1.29.7,
  Vision 1.22.14 et Shizune 0.3.0. Le catalogue ajoute les compositions
  1.0.98 à 1.0.106 et conserve l’historique.
- Le délai maximal des commandes `pip` passe de 120 à 300 secondes.

# [1.14.3] — Composition Tsunade/Shizune — 2026-09-11

- Manifeste et catalogue alignés sur Platform 1.0.97 : Agent 1.26.16,
  Vision 1.22.13 et Shizune 0.2.3. L’historique du catalogue est conservé.
- Aucun changement de configuration locale requis. Katsuyu 0.8.6 se met à jour
  séparément sur son hôte, après Agent, pour activer l’arrêt en fin de cycle.

# [1.14.2] — Migration de journaux sûre — 2026-08-30

## Corrigé

- La migration des sources de journaux répare les éléments de liste historiques
  alignés avec `sources:` avant d’ajouter `infra-01`, sans supprimer ni remplacer
  les sources locales.
- Le YAML migré est validé en mémoire avant toute écriture ; en cas d’erreur, le
  fichier `shikamaru.yaml` existant reste intact et Agent peut continuer à
  démarrer avec sa configuration précédente.

## Compatibilité

- La migration reste additive et idempotente pour les configurations déjà
  valides d’Agent 1.26.12 et suivants.

# [1.14.1] — Journaux propres de Tsunade — 2026-08-29

## Ajouté

- Pour Agent 1.26.12 et suivants, la migration ajoute `infra-01` aux sources
  existantes de contrôle des journaux sans modifier leurs autres valeurs.
- L’unité `ohana-agent.service` rejoint le groupe `systemd-journal` afin de lire
  uniquement les journaux bornés par le contrat Agent.

## Compatibilité

- La migration est additive et idempotente ; les versions Agent antérieures ne
  reçoivent pas une source qu’elles ne comprennent pas.

# [1.14.0] — Intégration de Shizune PWA — 2026-08-27

## Ajouté

- support des composants web statiques déclarés par le manifeste Platform ;
- téléchargement et extraction sûre de l’archive Shizune ;
- validation de `version.json` et installation dans `/var/www/shizune` ;
- désinstallation du répertoire statique Shizune avec les autres composants.
- copie publique et dédiée de la CA compagnon vers
  `/etc/ohana-vision/companion-ca.crt` ;
- activation idempotente de la passerelle Shizune dans la configuration Vision.

## Sécurité

- refus des chemins absolus, traversals et liens dans les archives PWA ;
- aucune réponse API privée n’est mise en cache par Installer.

# [1.11.1] — Migration Wake-on-LAN Katsuyu — 2026-08-25

## Corrigé

- À partir d’Agent 1.18.0, l’installation et la mise à jour ajoutent
  `administration.jobs.wake_on_lan` à `shikamaru.yaml` lorsqu’elle est absente.
- La migration reprend les valeurs de référence Agent et reste désactivée par
  défaut tant qu’aucune adresse MAC Wake-on-LAN n’est configurée.

## Compatibilité

- Une section `wake_on_lan` déjà présente est conservée intégralement, y compris
  ses valeurs locales ; la migration est idempotente.
- Les Agents 1.17.x conservent uniquement le contrat jobs/TLS existant et ne
  reçoivent pas de section Wake-on-LAN qu’ils ne connaissent pas.

# [1.11.0] — Migration du canal Shizune — 2026-08-24

## Ajouté

- À partir d’Agent 1.24.0, l’installation et la mise à jour ajoutent le listener
  compagnon HTTPS `8767` à `shikamaru.yaml` lorsqu’il est absent.
- Le listener réutilise l’autorité et le certificat TLS déjà provisionnés pour
  Katsuyu ; aucun nouveau système d’authentification n’est introduit.

## Compatibilité

- Les valeurs locales et une éventuelle section `administration.companion`
  existante sont conservées sans modification.
- APNs reste désactivé tant que les identifiants Apple et la clé `.p8` réels ne
  sont pas configurés ; la migration est idempotente.

# [1.10.0] — Provisionnement TLS Katsuyu — 2026-08-20

## Ajouté

- À partir d'Agent 1.17.0, l'installation et la mise à jour provisionnent le
  listener worker HTTPS dédié sur le port 8766.
- Installer génère une autorité locale privée, un certificat serveur limité à
  `infra-01.ohana.lan` et `192.168.1.10`, ainsi qu'un jeton worker distinct.

## Sécurité

- La clé de l'autorité reste accessible uniquement à root ; Agent ne reçoit
  que le certificat public, son certificat serveur et sa clé de service.
- Les permissions des secrets et du répertoire TLS sont réconciliées à chaque
  installation, et des matériaux partiels provoquent un échec explicite.

## Validation

- 297 tests réussis, dont une validation OpenSSL réelle de la chaîne serveur,
  Ruff et contrôles de distribution validés.

# [1.9.7] — Restauration des archives INFRA-01 compressées — 2026-08-13

## Corrigé

- La restauration détecte automatiquement les tar compressés produits par
  Agent 1.14.3, tout en conservant la compatibilité avec les archives tar non
  compressées antérieures.

## Validation

- 294 tests réussis, Ruff et contrôles de distribution validés.

# [1.9.6] — Accès sauvegarde aux données Vision — 2026-08-13

## Corrigé

- `ohana-agent.service` rejoint le groupe supplémentaire `ohana-vision` afin
  que la sauvegarde INFRA-01 puisse lire la configuration et la base Vision,
  sans rendre ces données accessibles aux autres comptes du système.
- Une mise à jour manuelle réconcilie cette permission même lorsque les paquets
  Agent et Vision utilisent déjà les versions recommandées.

## Validation

- 293 tests réussis, Ruff et contrôles de distribution validés.

# [1.9.5] — Identité visuelle du terminal — 2026-08-13

## Corrigé

- Le grand lettrage ASCII générique est remplacé par une adaptation terminal du
  logo officiel Ohana, associant le symbole à quatre pétales au mot-symbole.
- Les pétales reprennent leurs couleurs officielles : bleu en haut, vert à
  gauche, orange à droite et rouge en bas.
- Les couleurs ANSI sont limitées aux terminaux compatibles et respectent
  `NO_COLOR` ; les sorties redirigées restent sans séquences de contrôle.

## Validation

- 292 tests réussis, Ruff et contrôles de distribution validés.

# [1.9.4] — Restauration iCloud et alignement du logo — 2026-08-13

## Corrigé

- Le mot-symbole et son sous-titre sont alignés visuellement avec le centre du
  cadre du menu, y compris lorsque leurs largeurs ont une parité différente.
- Le menu de restauration ne demande plus inutilement l'Apple ID avant de
  laisser la commande réutiliser la connexion iCloud existante.
- L'absence du dossier distant des sauvegardes INFRA-01 est présentée comme une
  absence de sauvegarde, sans exposer l'erreur technique `directory not found`.

## Validation

- 290 tests réussis, Ruff et contrôles de distribution validés.

# [1.9.3] — Vérification au démarrage et connexion iCloud — 2026-08-13

## Modifié

- `sudo ohana` vérifie désormais immédiatement si une nouvelle version
  d'Ohana-Installer est disponible, propose son installation avant d'afficher
  le menu, puis redémarre automatiquement ce menu avec la nouvelle version.

## Corrigé

- La restauration iCloud réutilise automatiquement la connexion enregistrée
  dans `/etc/ohana-agent/rclone.conf`. Les identifiants Apple ne sont demandés
  que sur une machine neuve ou dépourvue de configuration iCloud locale.

## Validation

- 288 tests réussis, Ruff et contrôles de distribution validés.

# [1.9.2] — Sélection des sauvegardes iCloud — 2026-08-13

## Ajouté

- Le choix d'une sauvegarde iCloud affiche désormais les sauvegardes INFRA-01
  valides, de la plus récente à la plus ancienne, avec date, versions et
  identifiant technique, puis propose une sélection numérotée.
- Les parcours « dernière sauvegarde » et « choisir une sauvegarde » indiquent
  explicitement lorsqu'aucune sauvegarde INFRA-01 n'est disponible dans iCloud.

## Corrigé

- Le mot-symbole Ohana est centré comme un bloc unique : ses cinq lignes
  partagent désormais la même origine horizontale dans le terminal.

## Validation

- 284 tests réussis, Ruff et contrôles de distribution validés.

# [1.9.1] — Identité age pendant la mise à jour directe — 2026-08-13

## Corrigé

- Le parcours direct `sudo ohana update` crée, valide et synchronise désormais
  l'identité `age` d'INFRA-01 après la migration de `backup.yaml`, sans imposer
  un second lancement du menu interactif.

# [1.9.0] — Identité age et menus contextualisés — 2026-08-13

## Ajouté

- Une installation neuve installe `age` si nécessaire, crée l'identité
  d'INFRA-01 et enregistre sa copie de récupération dans iCloud dès que la
  connexion rclone est disponible.
- Au lancement du menu sur une installation existante, Installer valide une
  seule fois l'identité locale, la répare si nécessaire et la synchronise.
- Une restauration iCloud récupère automatiquement l'identité avant le
  déchiffrement et l'installe sur la nouvelle machine ; aucune clé ne doit être
  saisie dans ce parcours.
- Le passage à Installer 1.9.0 migre atomiquement le fichier `backup.yaml`
  existant : seuls les anciens paramètres `age` d'INFRA-01 sont remplacés par
  les chemins gérés, sans perdre les cibles, secrets, horaires ni rétention.

## Modifié

- Le menu principal s'ouvre sur un mot-symbole Ohana en ASCII, centré et
  compatible avec sa largeur de 72 colonnes.
- Chacune des huit actions du menu dispose de sa propre illustration ASCII
  compacte pour identifier visuellement le parcours sélectionné.
- Le menu des capacités diagnostique automatiquement DHCP et la référence
  temporelle, affiche leur état, puis ne propose pour chacune que l'action
  opposée : activer ou désactiver.
- Le menu interactif ne présente plus les compositions historiques : il reste
  limité aux neuf versions antérieures les plus récentes portant le statut
  `supported`.
- Les entrées `legacy` restent dans le catalogue et demeurent sélectionnables
  par leur version exacte pour restaurer une sauvegarde existante.

## Validation

- 279 tests réussis, Ruff et contrôles de distribution validés.

# [1.8.1] — Visibilité de l'utilitaire age — 2026-08-13

## Corrigé

- Le manifeste affiché mentionne désormais les utilitaires requis par le
  profil, notamment `age`.
- Le résultat du provisionnement indique si chaque utilitaire a été installé
  ou s'il était déjà présent.

# [1.8.0] — Capacités et restauration d'INFRA-01 — 2026-08-13

## Ajouté

- Le profil Platform provisionne les capacités DHCP avec dnsmasq et référence
  temporelle avec Chrony, ainsi que l'utilitaire `age`.
- Le menu distingue installation, restauration, mise à jour, capacités et
  configuration réseau.
- La commande `ohana restore` reconstruit INFRA-01 depuis une sauvegarde locale
  ou iCloud et réinstalle la composition Agent/Vision sauvegardée.
- La restauration vérifie la taille, le SHA-256, le périmètre des chemins et la
  correspondance entre le manifeste public et le descripteur chiffré.

## Sécurité

- Les traitements temporaires sont refusés hors `tmpfs`.
- L'application des fichiers est atomique avec retour arrière si dnsmasq ou
  Chrony refuse la configuration restaurée.
- Le DHCP reste inactif après restauration et exige la confirmation que
  l'ancien serveur DHCP a été désactivé.

## Validation

- 269 tests réussis, Ruff, manifeste Platform et contrats validés.

# [1.7.3] — Installation rclone inter-systèmes — 2026-08-11

## Corrigé

- Le binaire rclone est d'abord copié dans un fichier temporaire situé dans
  son répertoire de destination, puis remplacé atomiquement. L'installation
  fonctionne ainsi lorsque `/tmp` et `/usr` appartiennent à des systèmes de
  fichiers différents et ne déclenche plus l'erreur `EXDEV`.

## Qualité

- Le test d'installation exige désormais que le fichier intermédiaire et la
  destination partagent le même répertoire parent.

# [1.7.2] — Dépendance rclone vérifiée — 2026-08-11

## Ajouté

- Installation automatique de rclone lors de l'installation d'Agent et lors
  d'une mise à jour qui remplace Agent.
- Sélection des archives Linux AMD64, ARM64, ARMv7 ou ARMv6 et validation de
  leur SHA-256 officiel avant installation atomique dans `/usr/bin/rclone`.

## Modifié

- La préparation de rclone précède l'arrêt des services afin de ne pas allonger
  leur indisponibilité réseau.

# [1.7.1] — Stockage persistant des composants — 2026-08-10

## Modifié

- Les unités systemd d'Ohana-Agent et d'Ohana-Vision déclarent désormais leurs
  répertoires d'état avec `StateDirectory` et le mode `0750`.
- systemd crée `/var/lib/ohana-agent` et `/var/lib/ohana-vision` avec le
  propriétaire de service attendu avant leur démarrage, afin d'héberger
  l'outbox Agent et la base d'observations Vision.

## Qualité

- Tests des unités générées pour Agent et Vision, lint et suite complète
  validés avant publication.

---

# [1.7.0] — Mise à jour automatique — 2026-08-01

## Ajouté

- Option interactive d'activation et de désactivation de la mise à jour automatique.
- Commande scriptable `ohana automatic-update enable|disable|status`.
- Timer systemd quotidien à 04:00, persistant et décalé aléatoirement jusqu'à
  30 minutes, avec journaux centralisés dans systemd-journald.
- Mode `ohana update --if-needed` utilisé par le timer.

## Modifié

- Une exécution automatique ne réconcilie plus les configurations et ne redémarre
  plus Agent ou Vision lorsque Installer et les composants sont déjà à jour.
- La désinstallation supprime également le timer et son service.

## Qualité

- Tests des unités systemd, des commandes enable/disable et du chemin non disruptif.
- 247 tests réussis.

---

# [1.6.1] — Application fiable des réservations DHCP — 2026-07-31

## Corrigé

- Déploiement du helper `ohana-agent-dhcp-reload-helper` fourni par
  Ohana-Agent 1.11.1 afin de supprimer uniquement les anciens baux incompatibles
  avec une réservation nouvelle ou modifiée.
- Conservation de l’ancien rechargement dnsmasq pour les compositions
  historiques utilisant Ohana-Agent 1.11.0.
- Unité `ohana-agent.service` compatible avec l’appel du helper NetworkManager
  restreint par sudo.

## Modifié

- Composition recommandée alignée sur Ohana-Platform 1.0.23,
  Ohana-Agent 1.11.1 et Ohana-Vision 1.10.0.
- Retrait du catalogue des versions Platform qui ne possèdent aucune release
  GitHub téléchargeable.

## Qualité

- Validation des unités systemd modernes et historiques.
- 243 tests réussis.

---

# [1.6.0] — Interface interactive — 2026-07-30

## Ajouté

- Ouverture directe du menu interactif avec `ohana` sans argument.
- Installation ou mise à jour automatique de la composition recommandée.
- Liste sélectionnable des compositions antérieures publiées par Platform.
- Formulaire réseau prérempli pour l’adresse, le masque, la passerelle et les DNS.
- Commande autonome `ohana network` pour lire ou modifier NetworkManager sans
  installer Agent ou Vision.
- Acceptation des masques IPv4 en notation CIDR ou décimale dans le formulaire.

## Sécurité

- Retour automatique NetworkManager après 180 secondes sans confirmation.
- Confirmation supplémentaire avant une composition historique ou une
  rétrogradation.
- Conservation intégrale des commandes CLI pour les scripts et le dépannage.

## Qualité

- Interface sans dépendance graphique supplémentaire, adaptée au terminal local et à SSH.
- 242 tests réussis.

---

# [1.5.0] — Catalogue des couples Agent/Vision — 2026-07-30

## Ajouté

- Commande `ohana versions` listant les compositions publiées par Ohana-Platform.
- Sélection d’une composition avec `--platform-version`.
- Sélection directe d’un couple officiel avec `--agent-version` et
  `--vision-version`.
- Téléchargement du manifeste immuable de la release Platform correspondant au
  couple choisi.
- Option `--allow-downgrade` pour une rétrogradation explicitement sélectionnée.

## Sécurité

- Refus de tout couple Agent/Vision absent du catalogue officiel.
- Vérification de concordance entre le catalogue, la release Platform et son
  manifeste avant le téléchargement des composants.
- Conservation des sélecteurs de version après l’auto-mise à jour de l’Installer.

## Modifié

- Composition recommandée alignée sur Ohana-Platform 1.0.22, Ohana-Agent 1.11.0
  et Ohana-Vision 1.10.0.

## Qualité

- 230 tests réussis.

---

# [1.0.13] — Déploiement du Lot C — 2026-07-30

## Ajouté

- Préparation du helper NetworkManager privilégié et d’une règle `sudoers`
  strictement limitée à ce helper.
- Provisionnement IPv4 initial facultatif avec `--network-interface`,
  `--network-address`, `--network-gateway` et `--network-dns`, ou mode DHCP.
- Activation automatique de l’administration réseau Agent lorsque
  NetworkManager et le helper installé sont disponibles.

## Modifié

- Composition alignée sur Ohana-Platform 1.0.21, Ohana-Agent 1.11.0 et
  Ohana-Vision 1.10.0.

## Qualité

- Validation du sous-réseau, de la passerelle et des DNS avant application.
- Vérification de la règle `sudoers` avec `visudo` lorsqu’il est disponible.

---

# [1.0.12] — Déploiement du Lot B — 2026-07-30

## Modifié

- Composition alignée sur Ohana-Platform 1.0.20, Ohana-Agent 1.10.0 et
  Ohana-Vision 1.9.0.
- Déploiement du profil Téléinformation comprenant le mode HTTP direct vers
  Agent et maintien de la configuration historique lors d’une mise à jour.
- Conservation des métadonnées de plages horaires dans le fichier
  d’infrastructure administré par Agent.

## Compatibilité

- Les configurations locales Téléinformation existantes ne sont pas écrasées.
- Une nouvelle installation déploie le plugin direct désactivé jusqu’à la
  définition du jeton commun avec l’add-on `teleinfo2mqtt Ohana`.

---

# [1.0.11] — Déploiement du Lot A — 2026-07-30

## Modifié

- Manifestes Agent 1.9.0 et Vision 1.8.0.
- Migration automatique de `shelly-telemetry.yaml` vers `home-assistant-telemetry.yaml`.

---

# [1.0.10] - 2026-07-29

## Modifié

* Manifeste aligné sur Ohana-Platform 1.0.18.
* Ohana-Agent reste aligné sur 1.8.1.
* Ohana-Vision est aligné sur 1.7.1.
* La validation des noms DNS des réservations DHCP est désormais effectuée
  dans Vision avant l’appel à Agent.

## Validation

* Concordance stricte avec le manifeste officiel de Platform.

# [1.0.9] - 2026-07-29

## Modifié

* Manifeste aligné sur Ohana-Platform 1.0.17.
* Ohana-Agent aligné sur 1.8.1.
* Ohana-Vision reste aligné sur 1.7.0.
* La mise à jour Téléinformation n’exige aucun nouveau fichier de
  configuration : elle corrige la logique de fraîcheur du plugin Agent.

## Validation

* Concordance stricte avec le manifeste officiel de Platform.

# [1.0.8] - 2026-07-29

## Modifié

* Manifeste aligné sur Ohana-Platform 1.0.16.
* Ohana-Agent aligné sur 1.8.0.
* Ohana-Vision aligné sur 1.7.0.
* Déploiement de `teleinformation.example.yaml` vers
  `plugins/teleinformation.yaml`.
* Ajout de `--teleinformation-config` au service systemd Agent.

## Validation

* Concordance stricte avec le manifeste officiel de Platform.

# [1.0.7] - 2026-07-29

## Modifié

* Manifeste aligné sur Ohana-Platform 1.0.15.
* Ohana-Agent aligné sur 1.7.5.
* Ohana-Vision reste aligné sur 1.6.3.
* Tests d'auto-mise à jour préparés pour une future version 1.0.8.

## Validation

* Concordance stricte avec le manifeste officiel de Platform.
* 199 tests réussis.

# [1.0.6] - 2026-07-29

## Modifié

* Manifeste aligné sur Ohana-Platform 1.0.14.
* Ohana-Agent aligné sur 1.7.4.
* Ohana-Vision aligné sur 1.6.3.
* Tests d'auto-mise à jour préparés pour une future version 1.0.7.

## Validation

* Concordance stricte avec le manifeste officiel de Platform.
* 199 tests réussis.

# [1.0.5] - 2026-07-28

## Ajouté

* Déploiement des configurations Z-Wave, WireGuard et Shelly Telemetry.
* Ajout des arguments `--zwave-config`, `--wireguard-config` et
  `--shelly-telemetry-config` au service systemd d'Ohana-Agent.

## Modifié

* Manifeste aligné sur Ohana-Platform 1.0.13.
* Ohana-Agent aligné sur 1.7.3.
* Ohana-Vision aligné sur 1.6.2.
* Tests d'auto-mise à jour préparés pour une future version 1.0.6.

## Validation

* 199 tests réussis.

# [1.0.4] - 2026-07-27

## Ajouté

* Déploiement de la configuration du plugin de présence réseau d'Ohana-Agent.
* Déploiement de la configuration du plugin DHCP d'Ohana-Agent.
* Ajout des arguments `--network-config` et `--dhcp-config` à l'unité
  systemd d'Ohana-Agent.

## Modifié

* Manifest aligné sur Ohana-Platform 1.0.7, Ohana-Agent 1.5.0 et
  Ohana-Vision 1.4.0.
* Version publique de la commande `ohana` alignée sur la version du package.
* Tests d'auto-mise à jour préparés pour une future version 1.0.5.

## Validation

* Vérification des sept configurations Agent déployées par le manifeste.
* Vérification de la ligne de commande systemd complète d'Ohana-Agent.
* 199 tests réussis.

---

# [1.0.3] - 2026-07-27

## Ajouté

* Déploiement des configurations officielles des plugins DNS, NTP et MQTT.
* Ajout des arguments `--ntp-config` et `--mqtt-config` à l'unité systemd
  d'Ohana-Agent.

## Modifié

* Manifest aligné sur Ohana-Platform 1.0.6, Ohana-Agent 1.3.0 et
  Ohana-Vision 1.3.0.
* Les configurations de plugins sont préparées avec les droits nécessaires aux
  écritures atomiques réalisées par Ohana-Agent.
* `ohana update` réconcilie désormais les configurations et les unités systemd
  même lorsque les packages Python sont déjà à la version cible.
* Les packages déjà à jour restent conservés sans téléchargement ni
  réinstallation.

## Validation

* Vérification du téléchargement des cinq configurations Agent depuis une même
  release GitHub.
* Vérification de l'installation des configurations DNS, NTP et MQTT.
* Vérification de la ligne de commande systemd complète d'Ohana-Agent.
* 198 tests réussis.

---

# [1.0.2] - 2026-07-24

## Corrigé

* Les unités systemd de type `.path` peuvent désormais être activées et
  démarrées par le flux d'administration DHCP.
* La mise à jour ne s’interrompt plus lors de l’activation de
  `ohana-dhcp-reload.path`.

## Validation

* Compatibilité conservée avec Ohana-Platform 1.0.3, Ohana-Agent 1.2.0
  et Ohana-Vision 1.2.0.
* 197 tests réussis.

---

# [1.0.1] - 2026-07-24

## Ajouté

* Préparation automatique de l'administration graphique entre Vision et Agent.
* Création d'un secret partagé distinct pour chaque compte de service, sans
  exposition au navigateur.
* Préparation des droits minimaux nécessaires aux écritures atomiques de
  l'infrastructure et des fichiers DHCP gérés.
* Installation d'une unité systemd privilégiée dédiée au rechargement de
  dnsmasq après validation par Agent.
* Migration automatique de l'ancien fichier `00-ohanna.conf` vers
  `00-ohana.conf`.
* Vérification de la dernière release stable d'Ohana-Installer au début de
  `ohana update`.
* Mise à niveau de l'Installer dans son environnement virtuel courant avec
  reprise automatique de la commande avant la mise à jour d'Agent et Vision.

## Corrigé

* `ohana update` ne télécharge, n'arrête et ne réinstalle plus un composant
  lorsque sa version correspond déjà à la version cible du manifeste Platform.
* Le plan de mise à jour indique explicitement les composants conservés.
* Les erreurs HTTP GitHub transitoires, notamment `502`, `503` et `504`, sont
  retentées avant d'abandonner le téléchargement.

## Validation

* Manifeste aligné sur Ohana-Platform 1.0.3, Ohana-Agent 1.2.0 et
  Ohana-Vision 1.2.0.
* 195 tests réussis.

---

# [1.0.0] - 2026-07-24

Première version officielle d'**Ohana-Installer**.

## Modifié

* Passage du runtime minimal à Python 3.13.
* Ciblage du manifeste Ohana-Platform `v1.0.1`.
* Alignement sur Ohana-Agent et Ohana-Vision `v1.1.1`.
* Utilisation de comptes systemd dédiés à chaque composant.
* Modernisation des métadonnées de licence du package.

## Ajouté

### Projet

* Création du dépôt Ohana-Installer.
* Mise en place de l'architecture du projet.
* Packaging Python.
* Commande CLI `ohana`.

### Installation

* Vérification de l'environnement.
* Découverte automatique de la dernière release stable d'Ohana-Platform.
* Vérification SHA-256 du manifeste, des wheels et des configurations avant écriture.
* Téléchargement des releases officielles épinglées par le manifeste Platform.
* Installation d'Ohana-Agent.
* Installation d'Ohana-Vision.
* Génération des fichiers de configuration.
* Installation des services système.
* Validation automatique de l'installation.
* Confirmation négative par défaut et option d'automatisation `--yes`.

### Mise à jour

* Détection des versions installées.
* Recherche des nouvelles releases.
* Absence de modification lorsque les versions sont déjà à jour.
* Refus des rétrogradations automatiques.
* Mise à jour des composants.
* Redémarrage automatique des services.
* Validation de la mise à jour.
* Confirmation négative par défaut et option d'automatisation `--yes`.

### Désinstallation

* Arrêt des services.
* Désinstallation des composants.
* Suppression des services système.
* Nettoyage de l'installation.
* Conservation des fichiers de configuration locale.
* Confirmation négative par défaut et option d'automatisation `--yes`.

### Documentation

* README.
* ROADMAP.
* CHANGELOG.
* Documentation d'architecture.
* Guide d'installation sur Raspberry Pi, de mise à jour et de désinstallation.

### Qualité

* Tests unitaires.
* Tests d'intégration.
* Audit final.
* Première release officielle.

---

# Versions antérieures

Aucune.
