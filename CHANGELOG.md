# Journal des changements de ResearchPilot

Les entrées sont classées par date de modification. Le [README](README.md)
décrit l’installation, les commandes et la configuration actuelles.

## 1er janvier 2027

### Profondeur des rapports et couverture du sujet

- Le sélecteur affiche uniquement **Synthétique**, **Standard** (par défaut)
  et **Approfondi**. Les objectifs de longueur restent inchangés et figurent
  dans le README.
  Utiliser `--depth brief`, `--depth standard` ou `--depth deep` en ligne
  de commande. Le paramètre `depth` accepte ces mêmes valeurs dans l’API
  Python et dans `POST /api/research`. Le [README](README.md) détaille les réglages.
- Le chercheur décompose le sujet en questions. Selon le mode, l’analyste
  lit jusqu’à 6 000, 12 000 ou 20 000 caractères par page et vise 2, 4 ou 6
  faits distincts par thème. Une seule passe complémentaire peut cibler
  les thèmes les moins documentés. Les nouvelles pages passent par les mêmes
  contrôles des extraits et les références existantes gardent leur numéro.
- Le rédacteur développe séparément les thèmes documentés avant de rédiger
  la synthèse. Le validateur vérifie quelles questions trouvent une réponse
  dans les paragraphes étayés. Un oubli peut déclencher l’unique correction.
  L’onglet **Vérification** signale les lacunes qui subsistent. Une couverture
  partielle reste compatible avec une vérification factuelle réussie.
- La longueur reste indicative. Les recherches approfondies peuvent consommer
  plus de crédits et de temps. Le délai global reste inchangé. Sans extrait
  correspondant aux sources, la rédaction reste bloquée.
- Les 106 tests hors ligne, Ruff, Pyright, le contrôle de syntaxe JavaScript
  et la construction du paquet ont réussi. Les trois modes et l’affichage
  de la couverture ont été testés dans Chromium sur ordinateur et à deux
  largeurs mobiles avec des réponses simulées. Les longueurs produites
  par les services réels restent à mesurer.

### Agent Mémoire avec ChromaDB

- ResearchPilot conserve localement les rapports validés et leurs références.
  Avant une nouvelle recherche, il retrouve les questions proches et propose
  jusqu’à trois pages supplémentaires à l’analyste. Les pages sont relues et
  les extraits contrôlés avant toute nouvelle citation.
- La case **Mémoire locale** permet de désactiver la lecture et l’enregistrement
  pour une recherche. L’onglet **Vérification** indique le résultat de l’opération.
  La commande `--recall` retrouve les rapports sans appel à Gemini ou Tavily.
- Le [guide de la mémoire](docs/MEMOIRE.md) décrit le stockage, les limites
  et les réglages. Le projet inclut les dépendances compatibles avec Python 3.14
  et le runtime Visual C++ nécessaire à ChromaDB sur Windows x64.
- Les 94 tests hors ligne ont réussi, dont 10 nouveaux tests de mémoire.
  Un essai dans Chromium avec ChromaDB et MiniLM a confirmé la persistance
  entre deux recherches, la réutilisation d’une source et l’absence
  d’enregistrement quand la case est décochée. Les réponses des agents
  étaient simulées.

### Vérification des extraits dans les sources

- Avant la rédaction, ResearchPilot recherche chaque extrait dans le texte
  fourni par Tavily pour chacune des pages citées. Il retire les références
  sans correspondance et écarte les faits qui perdent toutes leurs références.
  Si aucun fait ne reste, la recherche s’arrête avant l’export.
- L’onglet **Vérification** affiche les faits retenus, les faits écartés et les
  références retirées. L’API Python fournit ces compteurs dans
  `result["validation"]["grounding"]`.
- Le contrôle porte sur les 6 000 premiers caractères extraits par page.
  Le validateur examine ensuite si le passage justifie l’affirmation.
  Le [guide des citations](docs/CORRECTIF_CITATIONS.md) détaille les règles
  de correspondance et leurs limites.
- Les 84 tests hors ligne ont réussi, dont 9 nouveaux. Ils couvrent notamment
  les chiffres modifiés et les extraits attribués à la mauvaise page.

### Documentation des évolutions

Ce journal rassemble les ajouts, corrections et changements techniques.
Les [consignes du dépôt](AGENTS.md) précisent comment le mettre à jour
avec chaque modification.

## 31 décembre 2026

### Délais et reprise après erreur

- Une recherche dispose de 180 secondes par défaut. Le délai transmis à
  chaque appel API est de 30 secondes au maximum, dans la limite du temps
  restant. Si un appel bloque, le processus de recherche est arrêté à l’échéance.
- Une panne temporaire déclenche jusqu’à deux nouvelles tentatives pour
  l’appel concerné. Les pauses par défaut sont de 2 puis 4 secondes. Les
  résultats des étapes déjà terminées sont conservés pendant la recherche.
- Les [paramètres de délai et de reprise](README.md#time-limits-and-retries)
  permettent de régler ces limites. Une recherche interrompue à l’échéance
  conserve le précédent rapport Markdown.

### Organisation des agents et des outils

- Le graphe LangGraph et l’orchestration se trouvent dans `agents/`. Les
  appels Tavily, le traitement des sources, les citations, la validation
  et le rendu Markdown se trouvent dans `tools/`. Les modèles de données
  partagés sont regroupés dans `schemas.py`.
- Pour les imports directs, remplacer `researchpilot.graph` par
  `researchpilot.agents.graph` et `writer.generate_report()` par
  `writer.writer_agent()`. L’import public
  `from researchpilot import run_research_pilot` reste disponible.

## 28 décembre 2026

### Interface web en français

- La commande `uv run --locked researchpilot-web` lance une interface locale
  pour suivre les agents, consulter les sources et télécharger le rapport.
- Le résumé de vérification s’affiche en français. Les commentaires détaillés
  suivent la langue du rapport. La vérification tient également compte de la
  question posée et du périmètre demandé.

## 27 décembre 2026

### Fiabilité des rapports

Le rédacteur dispose d’une correction pour les problèmes de citations,
de preuves ou de périmètre. Les tests automatisés utilisent des réponses
simulées pour contrôler le parcours complet sans clés API.

## 24 novembre 2026

### Citations et validation factuelle

Les faits et les paragraphes utilisent des identifiants de source stables.
La bibliographie conserve les sources citées. Un agent vérifie si les
preuves disponibles soutiennent les affirmations du rapport.

## Octobre 2026

### Première version du parcours de recherche

Le projet a intégré la recherche web avec Tavily, l’orchestration LangGraph,
le filtrage des sources et l’analyse des pages. Le rédacteur a ensuite ajouté
la production et l’export de rapports Markdown.
